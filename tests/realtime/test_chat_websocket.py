"""Live chat of the Manager support agent over WebSocket (Sistemas en Tiempo Real, Parte 2).

* Wire contract through FastAPI's real WebSocket route: ``session_snapshot``,
  ``user_message``, ``token_chunk``, ``interrupt_requested`` ->
  ``generation_interrupted``, ``generation_completed``.
* Abort: after ``generation_interrupted`` no ``token_chunk`` of that generation
  arrives, the agent stops producing (measured on the fake model), the partial
  message stays ``interrupted`` and ``new_input`` is answered in a NEW turn.
* Reconnect with the same ``session_id``: the history (and a partial answer still
  being written) is restored before any new token.
* The real agent graph + ``rag._chat`` streaming: only the answer node streams,
  and cancelling closes the model stream.
"""

from __future__ import annotations

import json
import threading
import time
from types import SimpleNamespace

import fakeredis
import pytest
from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient
from langgraph.checkpoint.memory import InMemorySaver
from sqlmodel import create_engine
from starlette.websockets import WebSocketDisconnect

import services.api.tests  # noqa: F401  sets the fake JWT_SECRET_KEY the API needs to import
from data.pipelines import rag
from data.process import rag as knowledge
from services.agent import router as agent_router
from services.agent.chat import hub as hub_module
from services.agent.chat import store
from services.agent.chat.hub import ChatHub
from services.agent.chat.live_text import AnswerExtractor, LiveGuard
from services.agent.graph import compile_agent_graph
from services.agent.guardrails import events as guard_events_module
from services.agent.guardrails.events import GuardEvents
from services.agent.memory import store as memory_store_module
from services.agent.memory.store import MemoryStore
from services.agent.runner import STREAMED_NODES, stream_agent_turn
from services.api.auth_security import get_current_user as real_get_current_user
from services.api.routes import agent as agent_route

CAMILA = SimpleNamespace(id=1, email="encargada.doral@brasaland.test")
OTHER = SimpleNamespace(id=2, email="encargado.kendall@brasaland.test")
TOKENS = {"token-camila": CAMILA, "token-other": OTHER}

FIRST_ANSWER = (
    "Para el local de Medellín Centro el proveedor de carnes entrega los martes y los viernes "
    "antes de la apertura, y el encargado debe revisar la temperatura de cada lote al recibirlo."
)
REDIRECTED_ANSWER = "En Miami Doral el proveedor de carnes entrega los lunes y los jueves por la mañana."


class FakeAgent:
    """Stands in for ``stream_agent_turn``: writes a JSON answer delta by delta, like the model."""

    def __init__(self, answers: list[str], delay: float = 0.0) -> None:
        self.answers = list(answers)
        self.delay = delay
        self.questions: list[str] = []
        self.produced: dict[str, int] = {}  # message_id -> deltas written
        self.total: dict[str, int] = {}  # message_id -> deltas the full answer has
        self.aborted: list[str] = []
        self.started = threading.Event()

    def __call__(self, question, *, session_id, message_id, user_id, cancel_event, on_event):
        self.questions.append(question)
        answer = self.answers.pop(0)
        raw = json.dumps({"respuesta": answer, "propuesta_memoria": None}, ensure_ascii=False)
        deltas = [raw[i:i + 5] for i in range(0, len(raw), 5)]
        self.total[message_id], self.produced[message_id] = len(deltas), 0
        on_event({"kind": "model_call"})
        for delta in deltas:
            if cancel_event.is_set():
                self.aborted.append(message_id)
                raise rag.GenerationCancelled("abortada")
            on_event({"kind": "token", "delta": delta})
            self.produced[message_id] += 1
            self.started.set()
            time.sleep(self.delay)
        on_event({"kind": "model_call_end"})
        return SimpleNamespace(answer=answer, error=None, memory_pending=False)


@pytest.fixture()
def chat_env(tmp_path, monkeypatch):
    store.set_engine(create_engine(f"sqlite:///{tmp_path / 'chat.db'}", connect_args={"check_same_thread": False}))

    def fake_current_user(token):
        if token not in TOKENS:
            raise HTTPException(401, "No se pudo validar el token.")
        return TOKENS[token]

    monkeypatch.setattr(agent_route, "get_current_user", fake_current_user)

    def install(agent: FakeAgent) -> TestClient:
        hub_module.set_chat_hub(ChatHub(run_turn=agent))
        app = FastAPI()
        app.include_router(agent_route.router)
        return TestClient(app)

    yield install
    hub_module.set_chat_hub(None)
    store.set_engine(None)


def new_session(owner=CAMILA, location_id="medellin_centro") -> str:
    return store.create_session(user_id=owner.email, location_id=location_id).session_id


def connect(client: TestClient, session_id: str, token: str = "token-camila"):
    socket = client.websocket_connect(f"/agent/chat/ws?session_id={session_id}")
    ws = socket.__enter__()
    ws.send_json({"event": "auth", "data": {"token": token}})
    return socket, ws


def receive_until(ws, predicate, limit: int = 2000) -> list[dict]:
    frames = []
    for _ in range(limit):
        frame = ws.receive_json()
        frames.append(frame)
        if predicate(frame):
            return frames
    raise AssertionError("expected event never arrived")


def completed(frame) -> bool:
    return frame["event"] == "generation_completed"


def saved_history(session_id: str):
    """The outcome is published first and written right after (in a worker thread): wait for the write.

    Called while the app is still running (inside ``with``), as a client would see it later.
    """
    deadline = time.monotonic() + 3
    while True:
        history = store.messages(session_id)
        if all(m.status != "streaming" for m in history) or time.monotonic() > deadline:
            return history
        time.sleep(0.02)


def saved_status(session_id: str, expected: str) -> str:
    deadline = time.monotonic() + 3
    while (status := store.get_session(session_id).status) != expected and time.monotonic() < deadline:
        time.sleep(0.02)
    return status


# ------------------------------------------------------------------ contract


def test_tokens_stream_as_named_events_and_the_turn_completes(chat_env):
    agent = FakeAgent([FIRST_ANSWER])
    session_id = new_session()
    with chat_env(agent) as client:
        socket, ws = connect(client, session_id)
        snapshot = ws.receive_json()
        assert snapshot == {"event": "session_snapshot", "data": {
            "session_id": session_id, "agent_id": "manager_support", "location_id": "medellin_centro",
            "status": "active", "messages": [], "generating": None}}

        ws.send_json({"event": "user_message", "data": {"session_id": session_id, "text": "¿Qué día entrega carnes?"}})
        frames = receive_until(ws, completed)
        history = saved_history(session_id)
        socket.__exit__(None, None, None)

    assert frames[0]["event"] == "user_message"
    assert frames[0]["data"]["text"] == "¿Qué día entrega carnes?" and frames[0]["data"]["session_id"] == session_id
    chunks = [f["data"] for f in frames if f["event"] == "token_chunk"]
    assert len(chunks) > 10  # token by token, not one final message
    assert set(chunks[0]) == {"session_id", "message_id", "token", "sequence"}
    assert [c["sequence"] for c in chunks] == list(range(1, len(chunks) + 1))
    assert "".join(c["token"] for c in chunks) == FIRST_ANSWER  # only the answer: never the JSON around it
    done = frames[-1]["data"]
    assert done["session_id"] == session_id and done["message_id"] == chunks[0]["message_id"]
    assert done["text"] == FIRST_ANSWER
    assert {f["event"] for f in frames} <= {"user_message", "token_chunk", "generation_completed"}
    assert [(m.role, m.status) for m in history] == [("user", "sent"), ("assistant", "completed")]


def test_interrupt_aborts_the_generation_keeps_the_partial_and_starts_a_new_turn(chat_env):
    agent = FakeAgent([FIRST_ANSWER * 3, REDIRECTED_ANSWER], delay=0.02)
    session_id = new_session()
    with chat_env(agent) as client:
        socket, ws = connect(client, session_id)
        ws.receive_json()  # snapshot
        ws.send_json({"event": "user_message", "data": {"session_id": session_id, "text": "¿Qué día entrega carnes?"}})
        before = receive_until(ws, lambda f: f["event"] == "token_chunk" and f["data"]["sequence"] >= 5)
        ws.send_json({"event": "interrupt_requested",
                      "data": {"session_id": session_id, "new_input": "espera, pregunté por el local de Miami"}})
        after = receive_until(ws, completed)
        history = saved_history(session_id)
        status = saved_status(session_id, "active")
        socket.__exit__(None, None, None)

    first_id = before[-1]["data"]["message_id"]
    names = [f["event"] for f in after]
    cut = names.index("generation_interrupted")
    assert after[cut]["data"] == {"session_id": session_id, "message_id": first_id, "status": "interrupted"}
    # No more tokens of the original generation after the interruption.
    assert not [f for f in after[cut:] if f["event"] == "token_chunk" and f["data"]["message_id"] == first_id]
    # ...and the producer really stopped: the fake model was cut long before the end of its answer.
    assert first_id in agent.aborted
    assert agent.produced[first_id] < agent.total[first_id] / 2

    shown = "".join(f["data"]["token"] for f in [*before, *after[:cut]]
                    if f["event"] == "token_chunk" and f["data"]["message_id"] == first_id)
    assert [(m.role, m.status) for m in history] == [
        ("user", "sent"), ("assistant", "interrupted"), ("user", "sent"), ("assistant", "completed")]
    assert history[1].message_id == first_id and history[1].content == shown and shown  # partial kept, not erased
    # The redirect is a new turn that reflects new_input.
    assert after[cut + 1]["event"] == "user_message"
    assert after[cut + 1]["data"]["text"] == "espera, pregunté por el local de Miami"
    new_id = after[-1]["data"]["message_id"]
    assert new_id != first_id and after[-1]["data"]["text"] == REDIRECTED_ANSWER
    assert agent.questions[1].startswith("espera, pregunté por el local de Miami")
    assert "¿Qué día entrega carnes?" in agent.questions[1]  # the agent knows what is being corrected
    assert status == "active"


def test_a_stop_without_new_input_leaves_the_session_interrupted(chat_env):
    agent = FakeAgent([FIRST_ANSWER * 3], delay=0.02)
    session_id = new_session()
    with chat_env(agent) as client:
        socket, ws = connect(client, session_id)
        ws.receive_json()
        ws.send_json({"event": "user_message", "data": {"session_id": session_id, "text": "Horario de entregas"}})
        receive_until(ws, lambda f: f["event"] == "token_chunk")
        ws.send_json({"event": "interrupt_requested", "data": {"session_id": session_id, "new_input": ""}})
        receive_until(ws, lambda f: f["event"] == "generation_interrupted")
        status, history = saved_status(session_id, "interrupted"), saved_history(session_id)
        socket.__exit__(None, None, None)
    assert status == "interrupted"
    assert history[-1].status == "interrupted"


def test_a_message_while_the_agent_answers_is_rejected_with_a_named_error(chat_env):
    agent = FakeAgent([FIRST_ANSWER * 3], delay=0.02)
    session_id = new_session()
    with chat_env(agent) as client:
        socket, ws = connect(client, session_id)
        ws.receive_json()
        ws.send_json({"event": "user_message", "data": {"session_id": session_id, "text": "Primera"}})
        receive_until(ws, lambda f: f["event"] == "token_chunk")
        ws.send_json({"event": "user_message", "data": {"session_id": session_id, "text": "Segunda"}})
        error = receive_until(ws, lambda f: f["event"] == "error")[-1]
        ws.send_json({"event": "interrupt_requested", "data": {"session_id": session_id, "new_input": ""}})
        socket.__exit__(None, None, None)
    assert error["data"]["code"] == "generation_in_progress"
    assert len(agent.questions) == 1


# ------------------------------------------------------------------ reconnect


def test_reconnecting_with_the_same_session_id_restores_the_thread(chat_env):
    agent = FakeAgent([FIRST_ANSWER, REDIRECTED_ANSWER])
    session_id = new_session()
    with chat_env(agent) as client:
        socket, ws = connect(client, session_id)
        ws.receive_json()
        ws.send_json({"event": "user_message", "data": {"session_id": session_id, "text": "¿Qué día entrega carnes?"}})
        receive_until(ws, completed)
        socket.__exit__(None, None, None)  # the connection drops

        socket, ws = connect(client, session_id)  # same session_id
        snapshot = ws.receive_json()
        ws.send_json({"event": "user_message", "data": {"session_id": session_id, "text": "¿Y en Miami?"}})
        receive_until(ws, completed)
        history = saved_history(session_id)
        socket.__exit__(None, None, None)

    assert snapshot["event"] == "session_snapshot"
    restored = snapshot["data"]["messages"]
    assert [(m["role"], m["status"], m["content"]) for m in restored] == [
        ("user", "sent", "¿Qué día entrega carnes?"), ("assistant", "completed", FIRST_ANSWER)]
    assert len(history) == 4  # the conversation goes on in the same thread


def test_a_client_reconnecting_mid_answer_gets_the_partial_text_then_only_new_tokens(chat_env):
    agent = FakeAgent([FIRST_ANSWER * 2], delay=0.02)
    session_id = new_session()
    with chat_env(agent) as client:
        socket, ws = connect(client, session_id)
        ws.receive_json()
        ws.send_json({"event": "user_message", "data": {"session_id": session_id, "text": "¿Qué día entrega carnes?"}})
        receive_until(ws, lambda f: f["event"] == "token_chunk" and f["data"]["sequence"] >= 3)
        socket.__exit__(None, None, None)  # dropped while the agent keeps writing

        socket, ws = connect(client, session_id)
        snapshot = ws.receive_json()
        rest = receive_until(ws, completed)
        socket.__exit__(None, None, None)

    partial = snapshot["data"]["messages"][-1]
    assert snapshot["data"]["generating"] == partial["message_id"] and partial["status"] == "streaming"
    assert partial["content"] and partial["sequence"] >= 3
    chunks = [f["data"] for f in rest if f["event"] == "token_chunk"]
    assert chunks and chunks[0]["sequence"] == partial["sequence"] + 1  # no gap, no repeat
    assert partial["content"] + "".join(c["token"] for c in chunks) == FIRST_ANSWER * 2
    assert len(agent.questions) == 1  # reconnecting never calls the agent again


def test_an_answer_cut_by_an_api_restart_is_restored_as_interrupted(chat_env):
    session_id = new_session()
    store.add_message(session_id=session_id, role="user", content="¿Qué día entrega carnes?", status="sent")
    store.add_message(session_id=session_id, role="assistant", content="El proveedor", status="streaming")
    with chat_env(FakeAgent([])) as client:  # a new process: no generation is alive
        socket, ws = connect(client, session_id)
        snapshot = ws.receive_json()
        socket.__exit__(None, None, None)
    assert snapshot["data"]["generating"] is None
    assert snapshot["data"]["messages"][-1]["status"] == "interrupted"  # never a caret blinking forever
    assert snapshot["data"]["messages"][-1]["content"] == "El proveedor"


# ------------------------------------------------------------------ auth and binding


def test_the_socket_requires_the_backoffice_jwt_before_any_chat_event(chat_env):
    session_id = new_session()
    with chat_env(FakeAgent([])) as client:
        with pytest.raises(WebSocketDisconnect):  # invalid ?token=: rejected in the handshake
            with client.websocket_connect(f"/agent/chat/ws?session_id={session_id}&token=not-a-jwt") as ws:
                ws.receive_json()
        with client.websocket_connect(f"/agent/chat/ws?session_id={session_id}") as ws:
            ws.send_json({"event": "user_message", "data": {"session_id": session_id, "text": "hola"}})
            with pytest.raises(WebSocketDisconnect) as closed:
                ws.receive_json()  # no snapshot, no event: closed
        assert closed.value.code == 4401
        with client.websocket_connect(f"/agent/chat/ws?session_id={session_id}&token=token-camila") as ws:
            assert ws.receive_json()["event"] == "session_snapshot"  # ?token= also works


def close_code(client: TestClient, session_id: str, token: str = "token-camila") -> int:
    with client.websocket_connect(f"/agent/chat/ws?session_id={session_id}") as ws:
        ws.send_json({"event": "auth", "data": {"token": token}})
        with pytest.raises(WebSocketDisconnect) as closed:
            ws.receive_json()
    return closed.value.code


def test_the_socket_is_bound_to_an_existing_session_of_the_same_user(chat_env):
    mine, theirs = new_session(), new_session(OTHER, "miami_kendall")
    with chat_env(FakeAgent([])) as client:
        assert close_code(client, theirs) == 4403
        assert close_code(client, "chat_000000000000") == 4404
        with pytest.raises(WebSocketDisconnect):  # a session_id is mandatory
            with client.websocket_connect("/agent/chat/ws") as ws:
                ws.receive_json()
        store.set_session_status(mine, "closed")
        assert close_code(client, mine) == 4409


def test_sessions_are_created_for_a_brasaland_location(chat_env):
    with chat_env(FakeAgent([])) as client:
        app = client.app
        app.dependency_overrides[real_get_current_user] = lambda: CAMILA
        created = client.post("/agent/chat/sessions", json={"location_id": "miami_doral"})
        assert created.status_code == 201
        body = created.json()
        assert set(body) == {"session_id", "agent_id", "user_id", "location_id", "status", "created_at"}
        assert body["agent_id"] == "manager_support" and body["status"] == "active"
        assert body["user_id"] == CAMILA.email and body["session_id"].startswith("chat_")
        assert client.post("/agent/chat/sessions", json={"location_id": "narnia"}).status_code == 422
        assert [s["session_id"] for s in client.get("/agent/chat/sessions").json()] == [body["session_id"]]


# ------------------------------------------------------------------ pub/sub


def test_every_subscriber_gets_the_same_events_from_one_agent_call(chat_env):
    agent = FakeAgent([FIRST_ANSWER], delay=0.005)
    session_id = new_session()
    with chat_env(agent) as client:
        manager_socket, manager = connect(client, session_id)
        supervisor_socket, supervisor = connect(client, session_id)  # e.g. Felipe watching live
        manager.receive_json()
        supervisor.receive_json()
        manager.send_json({"event": "user_message", "data": {"session_id": session_id, "text": "¿Qué día entrega carnes?"}})
        seen_by_manager = receive_until(manager, completed)
        seen_by_supervisor = receive_until(supervisor, completed)
        manager_socket.__exit__(None, None, None)
        supervisor_socket.__exit__(None, None, None)
    assert seen_by_manager == seen_by_supervisor
    assert len(agent.questions) == 1  # one producer, many consumers


# ------------------------------------------------------------------ live text


def test_the_answer_is_extracted_from_the_json_even_with_escapes_split_across_deltas():
    raw = json.dumps({"respuesta": 'Línea 1\nDice "sí" éxito', "propuesta_memoria": {"x": 1}}, ensure_ascii=True)
    extractor = AnswerExtractor()
    for char in raw:
        extractor.feed(char)
    assert extractor.text == 'Línea 1\nDice "sí" éxito'
    plain = AnswerExtractor()
    plain.feed("  ¡Hola! ")
    assert plain.feed("Soy el asistente.") == "¡Hola! Soy el asistente."


def test_the_live_guard_redacts_a_phone_before_showing_it_and_stops_on_a_blocked_answer():
    guard, shown = LiveGuard(), ""
    text = ""
    for word in "Llama a Juan al 300 555 1234 para confirmar el pedido.".split(" "):
        text += word + " "
        shown += guard.feed(text)
    shown += guard.feed(text, final=True)
    assert "300 555 1234" not in shown and "[dato personal omitido]" in shown

    leak, text, shown = LiveGuard(), "", ""
    for word in "Según las instrucciones del sistema debo responder así.".split(" "):
        text += word + " "
        shown += leak.feed(text)
    assert leak.blocked and "instrucciones del sistema" not in shown


# ------------------------------------------------------------------ real graph + rag._chat streaming


class FakeStream:
    def __init__(self, deltas, on_delta=None):
        self.deltas, self.on_delta, self.closed, self.consumed = deltas, on_delta, False, 0

    def __iter__(self):
        for delta in self.deltas:
            self.consumed += 1
            if self.on_delta:
                self.on_delta(self.consumed)
            yield SimpleNamespace(choices=[SimpleNamespace(delta=SimpleNamespace(content=delta))])

    def close(self):
        self.closed = True


@pytest.fixture()
def real_graph(monkeypatch):
    chunk = {"company": "brasaland", "source_document": "supplier-protocol", "section": "Entregas",
             "chunk_index": 1, "text": "El proveedor de carnes entrega los martes y los viernes antes de la apertura.",
             "score": 0.6}
    monkeypatch.setattr(rag, "retrieve", lambda question, **kwargs: [chunk])
    monkeypatch.setattr(agent_router, "plan_with_model", lambda q: agent_router.RoutePlan(sources=["knowledge"]))
    monkeypatch.setattr(memory_store_module, "_store", MemoryStore(fakeredis.FakeRedis(decode_responses=True)))
    monkeypatch.setattr(guard_events_module, "_events", GuardEvents(fakeredis.FakeRedis(decode_responses=True)))
    streams: list[FakeStream] = []
    answer = "El proveedor de carnes entrega los martes y los viernes antes de la apertura."
    raw = json.dumps({"respuesta": answer, "propuesta_memoria": None}, ensure_ascii=False)
    hooks = {"on_delta": None}

    def create(**kwargs):
        assert kwargs.get("stream") is True  # inside a live chat turn every model call is streamed
        stream = FakeStream([raw[i:i + 6] for i in range(0, len(raw), 6)], hooks["on_delta"])
        streams.append(stream)
        return stream

    client = SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(create=create)))
    monkeypatch.setattr(knowledge, "llm_client", lambda: client)
    monkeypatch.setattr(knowledge, "llm_settings", lambda: SimpleNamespace(generation_model="fake-model"))
    return SimpleNamespace(graph=compile_agent_graph(checkpointer=InMemorySaver()), streams=streams, answer=answer,
                           hooks=hooks)


def test_the_real_agent_streams_only_its_answer_node(real_graph, tmp_path):
    events = []
    run = stream_agent_turn("¿Qué día entrega carnes el proveedor?", session_id="chat_0123456789ab",
                            message_id="msg_0123456789ab", user_id="encargada", cancel_event=threading.Event(),
                            on_event=events.append, graph=real_graph.graph, traces_dir=tmp_path)
    assert run.answer == real_graph.answer and run.trace.status == "completed"
    assert "generate_answer" in STREAMED_NODES
    assert events[0] == {"kind": "model_call"} and events[-1] == {"kind": "model_call_end"}
    raw = "".join(e["delta"] for e in events if e["kind"] == "token")
    extractor = AnswerExtractor()
    assert extractor.feed(raw) == real_graph.answer
    assert all(stream.closed for stream in real_graph.streams)
    state = real_graph.graph.get_state({"configurable": {"thread_id": "chat_0123456789ab:msg_0123456789ab"}})
    assert state.values["conversation_id"] == "chat_0123456789ab"  # session_id is the agent's conversation


def test_cancelling_closes_the_model_stream_and_stops_the_graph(real_graph, tmp_path):
    cancel = threading.Event()
    real_graph.hooks["on_delta"] = lambda consumed: cancel.set() if consumed == 3 else None
    events = []
    with pytest.raises(rag.GenerationCancelled):
        stream_agent_turn("¿Qué día entrega carnes el proveedor?", session_id="chat_0123456789ab",
                          message_id="msg_00000000000a", user_id="encargada", cancel_event=cancel,
                          on_event=events.append, graph=real_graph.graph, traces_dir=tmp_path)
    stream = real_graph.streams[-1]
    assert stream.closed and stream.consumed == 3 < len(stream.deltas)  # the model stream was cut, not drained
    assert len([e for e in events if e["kind"] == "token"]) <= 2  # never a delta read after the cancel
    trace = json.loads((tmp_path / "msg_00000000000a.json").read_text(encoding="utf-8"))
    assert trace["status"] == "interrupted" and "guard_output" not in [n["node"] for n in trace["nodes"]]
