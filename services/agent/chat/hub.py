"""Live chat with the Manager support agent: turns, abort and pub/sub.

Producer and consumers are decoupled:

    WebSocket (client frames) ──► ChatHub.user_message / interrupt
                                      │ one Generation per session (asyncio task + worker thread)
                                      ▼  agent graph, stream_mode=["debug", "custom"]
                          ChatBroker.publish("chat.<session_id>", event)
                                      │ in-memory pub/sub, one asyncio.Queue per subscriber
                                      ▼
              every WebSocket subscribed to the session (manager, supervisor, a reconnected tab)

The generation belongs to the session, not to a socket: a dropped connection
does not stop it, a second subscriber does not start another agent call, and a
reconnecting client gets ``session_snapshot`` (history + the partial answer
being written + its last ``sequence``) before any new ``token_chunk``.

Abort (``interrupt_requested``): the generation is closed on the event loop
first (a gate: nothing else of it is published, so no ``token_chunk`` can follow
``generation_interrupted``), then its ``cancel_event`` is set, which closes the
model stream in ``rag._chat`` and stops the graph. The partial message keeps the
text already shown with status ``interrupted``; ``new_input`` starts a NEW turn.
This is not LangGraph ``interrupt()`` (a human-in-the-loop pause): nothing is
paused or resumed, the generation is cancelled.
"""

from __future__ import annotations

import asyncio
import logging
import threading
from dataclasses import dataclass, field
from typing import Any, Callable

from data.pipelines.rag import GenerationCancelled
from services.agent.chat import store
from services.agent.chat.live_text import AnswerExtractor, LiveGuard

logger = logging.getLogger("agent.chat")

MAX_TEXT_CHARS = 1000
REDIRECT_CONTEXT_CHARS = 300

# Server -> client events (same naming discipline as the SSE of Part 1, own payloads).
SESSION_SNAPSHOT = "session_snapshot"
USER_MESSAGE = "user_message"
TOKEN_CHUNK = "token_chunk"
GENERATION_INTERRUPTED = "generation_interrupted"
GENERATION_COMPLETED = "generation_completed"
GENERATION_FAILED = "generation_failed"
ERROR = "error"
# Client -> server events.
INTERRUPT_REQUESTED = "interrupt_requested"
AUTH = "auth"

FAILED_TEXT = "El agente no pudo responder en este momento. Inténtalo de nuevo."


def channel(session_id: str) -> str:
    return f"chat.{session_id}"


def event(name: str, data: dict[str, Any]) -> dict[str, Any]:
    return {"event": name, "data": data}


class ChatBroker:
    """In-memory pub/sub (single API process): channel -> subscriber queues."""

    def __init__(self) -> None:
        self._subscribers: dict[str, set[asyncio.Queue]] = {}

    def subscribe(self, name: str) -> asyncio.Queue:
        queue: asyncio.Queue = asyncio.Queue()
        self._subscribers.setdefault(name, set()).add(queue)
        return queue

    def unsubscribe(self, name: str, queue: asyncio.Queue) -> None:
        subscribers = self._subscribers.get(name)
        if subscribers is not None:
            subscribers.discard(queue)
            if not subscribers:
                del self._subscribers[name]

    def publish(self, name: str, message: dict[str, Any]) -> int:
        subscribers = self._subscribers.get(name, ())
        for queue in subscribers:
            queue.put_nowait(message)
        return len(subscribers)

    def subscribers(self, name: str) -> int:
        return len(self._subscribers.get(name, ()))


@dataclass
class Generation:
    session_id: str
    message_id: str
    question: str  # what the manager asked (shown); the agent may get it with redirect context
    cancel: threading.Event = field(default_factory=threading.Event)
    task: asyncio.Task | None = None
    text: str = ""  # text already published (the partial answer)
    sequence: int = 0
    closed: bool = False  # completed, failed or interrupted: nothing else is published
    model_calls: int = 0
    extractor: AnswerExtractor = field(default_factory=AnswerExtractor)
    guard: LiveGuard = field(default_factory=LiveGuard)


class ChatBusy(RuntimeError):
    """A user_message arrived while the agent is answering (use interrupt_requested)."""


RunTurn = Callable[..., Any]


class ChatHub:
    """Turns of every live chat of this API process (single event loop).

    Database writes run in a worker thread (``asyncio.to_thread``) so a slow
    write never holds back the tokens of any session; a lock per session keeps
    two frames of the same session from starting two turns at once.
    """

    def __init__(self, run_turn: RunTurn | None = None, broker: ChatBroker | None = None) -> None:
        if run_turn is None:
            from services.agent.runner import stream_agent_turn

            run_turn = stream_agent_turn
        self.run_turn = run_turn
        self.broker = broker or ChatBroker()
        self.generations: dict[str, Generation] = {}
        self._locks: dict[str, asyncio.Lock] = {}
        # Outcome already published but maybe not yet written: the snapshot must not go back in time.
        self._unsaved: dict[str, dict[str, str]] = {}

    def _lock(self, session_id: str) -> asyncio.Lock:
        return self._locks.setdefault(session_id, asyncio.Lock())

    # ------------------------------------------------------------ snapshot
    def snapshot(self, chat: store.ChatSession, history: list[store.ChatMessage]) -> dict[str, Any]:
        """History of the session; the message being written carries its partial text and sequence."""
        current = self.generations.get(chat.session_id)
        live = current if current is not None and not current.closed else None
        messages = []
        for message in history:
            item = {"message_id": message.message_id, "role": message.role, "content": message.content,
                    "status": message.status, "created_at": message.created_at.isoformat()}
            item.update(self._unsaved.get(message.message_id, {}))
            if live is not None and message.message_id == live.message_id:
                item.update(content=live.text, status="streaming", sequence=live.sequence)
            elif item["status"] == "streaming" and message.message_id not in self._unsaved:
                # No generation is writing it any more (e.g. the API restarted mid-answer): it was cut.
                item["status"] = "interrupted"
            messages.append(item)
        return event(SESSION_SNAPSHOT, {
            "session_id": chat.session_id, "agent_id": chat.agent_id, "location_id": chat.location_id,
            "status": chat.status, "messages": messages,
            "generating": live.message_id if live is not None else None,
        })

    async def subscribe(self, chat: store.ChatSession) -> tuple[asyncio.Queue, dict[str, Any]]:
        """Subscribe FIRST, then read the history: nothing published meanwhile can be lost.

        An event published while the history is read can be both in the queue and in
        the snapshot; ``already_in_snapshot`` lets the socket skip that repeat.
        """
        queue = self.broker.subscribe(channel(chat.session_id))
        history = await asyncio.to_thread(store.messages, chat.session_id)
        return queue, self.snapshot(chat, history)

    def is_generating(self, session_id: str) -> bool:
        current = self.generations.get(session_id)
        return current is not None and not current.closed

    # ------------------------------------------------------------ turns
    async def user_message(self, chat: store.ChatSession, text: str) -> Generation:
        async with self._lock(chat.session_id):
            return await self._start_turn(chat, text, None)

    async def interrupt(self, chat: store.ChatSession, new_input: str) -> Generation | None:
        """Abort the answer being written (if any) and start a new turn with ``new_input`` (if any)."""
        async with self._lock(chat.session_id):
            current = self.generations.get(chat.session_id)
            previous = None
            if current is not None and not current.closed:
                current.closed = True  # gate first: from here on nothing of this generation is published
                current.cancel.set()  # then stop the model stream and the graph (worker thread)
                self._publish(chat.session_id, GENERATION_INTERRUPTED, {
                    "session_id": chat.session_id, "message_id": current.message_id, "status": "interrupted"})
                await self._save(current.message_id, current.text, "interrupted")
                await asyncio.to_thread(store.set_session_status, chat.session_id, "interrupted")
                previous = current.question
            new_input = (new_input or "").strip()
            if not new_input:
                return None
            agent_question = redirected_question(previous, new_input) if previous else None
            return await self._start_turn(chat, new_input, agent_question)

    async def _start_turn(self, chat: store.ChatSession, text: str, agent_question: str | None) -> Generation:
        text = text.strip()[:MAX_TEXT_CHARS]
        if not text:
            raise ValueError("El mensaje está vacío.")
        if self.is_generating(chat.session_id):
            raise ChatBusy("El agente está respondiendo: envía interrupt_requested para redirigirlo.")
        await asyncio.to_thread(store.set_session_status, chat.session_id, "active")  # back from "interrupted"
        sent = await asyncio.to_thread(
            store.add_message, session_id=chat.session_id, role="user", content=text, status="sent")
        self._publish(chat.session_id, USER_MESSAGE, {"session_id": chat.session_id, "message_id": sent.message_id,
                                                      "text": sent.content})
        reply = await asyncio.to_thread(
            store.add_message, session_id=chat.session_id, role="assistant", content="", status="streaming")
        generation = Generation(session_id=chat.session_id, message_id=reply.message_id, question=sent.content)
        self.generations[chat.session_id] = generation
        generation.task = asyncio.create_task(self._run(chat, generation, agent_question or sent.content))
        return generation

    async def _save(self, message_id: str, content: str, status: str) -> None:
        self._unsaved[message_id] = {"content": content, "status": status}
        try:
            await asyncio.to_thread(store.update_message, message_id, content=content, status=status)
        finally:
            self._unsaved.pop(message_id, None)

    async def wait_idle(self, session_id: str) -> None:
        """Tests: wait until the current generation task of the session ends."""
        current = self.generations.get(session_id)
        if current is not None and current.task is not None:
            await asyncio.gather(current.task, return_exceptions=True)

    # ------------------------------------------------------------ producer
    async def _run(self, chat: store.ChatSession, generation: Generation, question: str) -> None:
        loop = asyncio.get_running_loop()

        def on_event(chunk: dict[str, Any]) -> None:  # worker thread -> event loop, in order
            loop.call_soon_threadsafe(self._on_model_event, generation, chunk)

        try:
            run = await asyncio.to_thread(
                self.run_turn, question, session_id=chat.session_id, message_id=generation.message_id,
                user_id=chat.user_id, cancel_event=generation.cancel, on_event=on_event,
            )
        except GenerationCancelled:
            run = None  # interrupt() already published and stored the partial message
        except Exception as exc:
            logger.error("chat turn %s failed (type: %s)", generation.message_id, type(exc).__name__)
            run = None
            if not generation.closed:
                generation.closed = True
                self._publish(chat.session_id, GENERATION_FAILED, {
                    "session_id": chat.session_id, "message_id": generation.message_id, "detail": FAILED_TEXT})
                await self._save(generation.message_id, generation.text, "failed")

        if run is not None and not generation.closed:  # closed here = interrupted while finishing: it wins
            generation.closed = True
            final = (run.answer or run.error or FAILED_TEXT).strip()
            # ``text`` is the agent's final answer after guard_output (authoritative: it may add the
            # memory question, an acknowledgement, a tool notice, or redact what the live guard held back).
            self._publish(chat.session_id, GENERATION_COMPLETED, {
                "session_id": chat.session_id, "message_id": generation.message_id, "text": final,
                "memory_pending": bool(getattr(run, "memory_pending", False))})
            await self._save(generation.message_id, final, "completed")
        if self.generations.get(chat.session_id) is generation and generation.closed:
            self.generations.pop(chat.session_id, None)

    def _on_model_event(self, generation: Generation, chunk: dict[str, Any]) -> None:
        if generation.closed:
            return  # aborted: late deltas from the worker thread are dropped, never published
        kind = chunk.get("kind")
        if kind == "model_call":
            generation.model_calls += 1
            return
        if generation.model_calls > 1:
            return  # a faithfulness retry is not streamed: generation_completed carries the result
        if kind == "token":
            visible = generation.guard.feed(generation.extractor.feed(chunk.get("delta", "")))
        elif kind == "model_call_end":
            visible = generation.guard.feed(generation.extractor.text, final=True)
        else:
            return
        if visible:
            generation.text += visible
            generation.sequence += 1
            self._publish(generation.session_id, TOKEN_CHUNK, {
                "session_id": generation.session_id, "message_id": generation.message_id,
                "token": visible, "sequence": generation.sequence})

    def _publish(self, session_id: str, name: str, data: dict[str, Any]) -> None:
        self.broker.publish(channel(session_id), event(name, data))


def already_in_snapshot(snapshot: dict[str, Any], message: dict[str, Any]) -> bool:
    """A queued event the snapshot of this connection already contains (read while subscribed)."""
    data = message.get("data", {})
    known = next((item for item in snapshot["data"]["messages"] if item["message_id"] == data.get("message_id")), None)
    if known is None:
        return False
    if message["event"] == TOKEN_CHUNK:
        return known["status"] != "streaming" or data["sequence"] <= known.get("sequence", 0)
    if message["event"] in (GENERATION_COMPLETED, GENERATION_INTERRUPTED, GENERATION_FAILED):
        return known["status"] != "streaming"
    return message["event"] == USER_MESSAGE


def redirected_question(previous: str, new_input: str) -> str:
    """The agent keeps no history in its state: a redirect carries the interrupted question."""
    context = previous if len(previous) <= REDIRECT_CONTEXT_CHARS else previous[:REDIRECT_CONTEXT_CHARS] + "…"
    return f"{new_input}\n\n(Corrijo mi pregunta anterior, que interrumpí: «{context}»)"[:MAX_TEXT_CHARS]


_hub: ChatHub | None = None


def chat_hub() -> ChatHub:
    global _hub
    if _hub is None:
        _hub = ChatHub()
    return _hub


def set_chat_hub(hub: ChatHub | None) -> None:
    """Tests: use a hub with a fake agent."""
    global _hub
    _hub = hub
