"""Brasaland support agent (LangGraph), next to the RAG endpoint POST /knowledge/query.

No business logic here: the route only invokes the compiled graph through
``run_agent`` and translates its outcome to HTTP. The response carries the
answer and the run_id of its trace; never chunks, scores or stack traces.

Live chat (Sistemas en Tiempo Real, Parte 2): the same agent through a
WebSocket, ``/agent/chat/ws?session_id=chat_…`` (see ``services/agent/chat``).
``POST /agent/query`` keeps working for one-shot callers.
"""

from __future__ import annotations

import asyncio
import logging
from datetime import datetime
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query, WebSocket, WebSocketDisconnect, status
from pydantic import BaseModel, Field

from services.agent.chat import store as chat_store
from services.agent.chat.hub import (
    AUTH,
    ERROR,
    INTERRUPT_REQUESTED,
    MAX_TEXT_CHARS,
    USER_MESSAGE,
    ChatBusy,
    already_in_snapshot,
    channel,
    chat_hub,
    event,
)
from services.agent.guardrails.events import guard_events
from services.agent.memory.policy import BRANCH_SCOPES
from services.agent.runner import AgentRunError, run_agent
from services.api.auth_security import get_current_user
from services.api.model_rate_limit import check_rate_limit, model_calls, rate_limited
from services.api.models import UserResponse

router = APIRouter(prefix="/agent", tags=["agent"])
logger = logging.getLogger("api.agent")


class AgentQuestion(BaseModel):
    # No minimum length here: an empty question is a route of the graph (receive_question).
    question: str = Field(max_length=1000, description="Pregunta en lenguaje natural.")
    # Ties consecutive messages together: a memory proposal made in one answer is
    # confirmed or rejected in the next message of the SAME conversation.
    conversation_id: str | None = Field(
        default=None, pattern=r"^[A-Za-z0-9-]{8,64}$", description="Devuelto por la respuesta anterior; omítelo para empezar."
    )


class AgentAnswer(BaseModel):
    answer: str
    run_id: str
    conversation_id: str
    memory_pending: bool = False  # the answer ends with a memory proposal awaiting confirmation


@router.post("/query", response_model=AgentAnswer)
def ask_agent(
    body: AgentQuestion,
    current_user: UserResponse = Depends(rate_limited("agent")),
) -> AgentAnswer:
    """Answer of the agent graph; ``run_id`` identifies the trace of this run.

    Rate limited per user (429 + Retry-After) before the graph, and so the model, runs.
    """
    try:
        run = run_agent(body.question, conversation_id=body.conversation_id,
                        user_id=getattr(current_user, "email", None) or str(current_user.id))
    except AgentRunError as exc:
        raise HTTPException(
            status.HTTP_503_SERVICE_UNAVAILABLE,
            f"El agente no pudo responder en este momento. Inténtalo más tarde (referencia {exc.run_id}).",
        ) from exc
    except Exception as exc:  # graph could not even start (settings, compilation)
        logger.error("Agent unavailable (type: %s).", type(exc).__name__)
        raise HTTPException(
            status.HTTP_503_SERVICE_UNAVAILABLE, "El agente no está disponible. Inténtalo más tarde."
        ) from exc

    if run.error:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, run.error)
    return AgentAnswer(answer=run.answer or "", run_id=run.run_id, conversation_id=run.conversation_id,
                       memory_pending=run.memory_pending)


@router.get("/guardrails/summary")
def guardrails_summary(
    since: str | None = Query(default=None, description="ISO 8601: solo eventos desde este momento (una sesión de pruebas)."),
    conversation_id: str | None = Query(default=None, pattern=r"^[A-Za-z0-9-]{8,64}$"),
    _current_user: UserResponse = Depends(get_current_user),
) -> dict:
    """How many times each guardrail blocked, redirected or sanitised, by failure type."""
    try:
        return guard_events().summary(since=since, conversation_id=conversation_id)
    except Exception as exc:  # Redis down
        logger.error("Guardrail summary unavailable (type: %s).", type(exc).__name__)
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, "El resumen de guardrails no está disponible.") from exc


# ------------------------------------------------------------------ live chat (WebSocket)

SESSION_ID_PATTERN = r"^chat_[0-9a-f]{12}$"
AUTH_TIMEOUT_SECONDS = 5
# Close codes (4000-4999: application). The client stops reconnecting on these four.
CLOSE_UNAUTHORIZED, CLOSE_FORBIDDEN, CLOSE_NOT_FOUND, CLOSE_CLOSED = 4401, 4403, 4404, 4409


class ChatSessionCreate(BaseModel):
    location_id: str = Field(description="Local del encargado (slug del gestor de incidencias, p. ej. miami_doral).")


class ChatSessionOut(BaseModel):
    session_id: str
    agent_id: str
    user_id: str
    location_id: str
    status: str
    created_at: datetime


def _user_id(user: UserResponse) -> str:
    return getattr(user, "email", None) or str(user.id)


def _own_session(session_id: str, user: UserResponse) -> chat_store.ChatSession:
    chat = chat_store.get_session(session_id)
    if chat is None or chat.user_id != _user_id(user):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Sesión de chat no encontrada.")
    return chat


@router.post("/chat/sessions", response_model=ChatSessionOut, status_code=status.HTTP_201_CREATED)
def create_chat_session(body: ChatSessionCreate, current_user: UserResponse = Depends(get_current_user)) -> Any:
    """A new chat of the location manager with the Manager support agent."""
    if body.location_id not in BRANCH_SCOPES:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "Local de Brasaland no válido.")
    return chat_store.create_session(user_id=_user_id(current_user), location_id=body.location_id)


@router.get("/chat/sessions", response_model=list[ChatSessionOut])
def list_chat_sessions(current_user: UserResponse = Depends(get_current_user)) -> Any:
    """The manager's chats, most recent first (the UI resumes the last open one)."""
    return chat_store.list_sessions(_user_id(current_user))


@router.post("/chat/sessions/{session_id}/close", response_model=ChatSessionOut)
async def close_chat_session(session_id: str, current_user: UserResponse = Depends(get_current_user)) -> Any:
    chat = _own_session(session_id, current_user)
    hub = chat_hub()
    if hub.is_generating(session_id):
        await hub.interrupt(chat, "")
    chat_store.set_session_status(session_id, "closed")
    return chat_store.get_session(session_id)


def _authenticate(token: str | None) -> UserResponse | None:
    if not token:
        return None
    try:
        return get_current_user(token)
    except HTTPException:
        return None


@router.websocket("/chat/ws")
async def chat_socket(
    websocket: WebSocket,
    session_id: str = Query(pattern=SESSION_ID_PATTERN),
    token: str | None = Query(default=None),
) -> None:
    """Live chat of one session: same JWT as the backoffice API, bound to ``session_id``.

    Auth: ``?token=<JWT>`` (rejected in the handshake if invalid) or, so the JWT is
    not written in URLs and access logs, a first frame
    ``{"event": "auth", "data": {"token": "<JWT>"}}`` within 5 s. Nothing of the
    chat is sent before the user is authenticated and owns the session.
    """
    user = _authenticate(token)
    if token is not None and user is None:
        await websocket.close(code=CLOSE_UNAUTHORIZED)  # before accept: the handshake is rejected
        return
    await websocket.accept()
    if user is None:
        try:
            first = await asyncio.wait_for(websocket.receive_json(), AUTH_TIMEOUT_SECONDS)
            frame_token = first.get("data", {}).get("token") if first.get("event") == AUTH else None
        except Exception:  # timeout, not JSON, disconnected
            frame_token = None
        user = _authenticate(frame_token)
        if user is None:
            await websocket.close(code=CLOSE_UNAUTHORIZED, reason="No se pudo validar el token.")
            return

    chat = chat_store.get_session(session_id)
    if chat is None:
        await websocket.close(code=CLOSE_NOT_FOUND, reason="Sesión de chat no encontrada.")
        return
    if chat.user_id != _user_id(user):
        await websocket.close(code=CLOSE_FORBIDDEN, reason="Esta sesión de chat es de otro usuario.")
        return
    if chat.status == "closed":
        await websocket.close(code=CLOSE_CLOSED, reason="La sesión de chat está cerrada.")
        return

    hub = chat_hub()
    queue, snapshot = await hub.subscribe(chat)  # rehydration first, then only new events

    async def forward() -> None:
        await websocket.send_json(snapshot)
        while True:
            message = await queue.get()
            if not already_in_snapshot(snapshot, message):
                await websocket.send_json(message)

    sender = asyncio.create_task(forward())
    try:
        while True:
            frame = await websocket.receive_json()
            await _handle_frame(websocket, chat.session_id, frame, user)
    except WebSocketDisconnect:
        pass
    except Exception as exc:  # invalid JSON or a socket error: close this connection only
        logger.warning("chat socket %s closed (type: %s)", session_id, type(exc).__name__)
    finally:
        hub.broker.unsubscribe(channel(chat.session_id), queue)
        sender.cancel()  # the generation (if any) keeps running: it belongs to the session


async def _handle_frame(websocket: WebSocket, session_id: str, frame: Any, user: UserResponse | None = None) -> None:
    hub = chat_hub()

    async def reject(code: str, detail: str) -> None:
        await websocket.send_json(event(ERROR, {"session_id": session_id, "code": code, "detail": detail}))

    if not isinstance(frame, dict) or not isinstance(frame.get("data"), dict):
        return await reject("invalid_frame", 'Formato esperado: {"event": ..., "data": {...}}.')
    name, data = frame.get("event"), frame["data"]
    if data.get("session_id", session_id) != session_id:
        return await reject("session_mismatch", "El session_id no coincide con el de esta conexión.")
    chat = chat_store.get_session(session_id)
    if chat is None or chat.status == "closed":
        return await reject("session_closed", "La sesión de chat está cerrada.")

    if name == USER_MESSAGE:
        text = str(data.get("text") or "").strip()
        if not text or len(text) > MAX_TEXT_CHARS:
            return await reject("invalid_text", f"Escribe un mensaje de 1 a {MAX_TEXT_CHARS} caracteres.")
        if user is not None:
            # Same per-user budget as POST /agent/query: every message is one model call.
            try:
                check_rate_limit(model_calls, "agent", user)
            except HTTPException as exc:
                return await reject("rate_limited", f"{exc.detail} (reintenta en {exc.headers['Retry-After']} s)")
        try:
            # shield: if this socket drops right after the frame, the turn is still started and stored.
            await asyncio.shield(hub.user_message(chat, text))
        except ChatBusy as exc:
            await reject("generation_in_progress", str(exc))
    elif name == INTERRUPT_REQUESTED:
        new_input = str(data.get("new_input") or "")
        if len(new_input) > MAX_TEXT_CHARS:
            return await reject("invalid_text", f"Escribe un mensaje de hasta {MAX_TEXT_CHARS} caracteres.")
        if new_input.strip() and user is not None:  # the new input starts another model call
            try:
                check_rate_limit(model_calls, "agent", user)
            except HTTPException as exc:
                await asyncio.shield(hub.interrupt(chat, ""))  # still stop, just do not start a new turn
                return await reject("rate_limited", f"{exc.detail} (reintenta en {exc.headers['Retry-After']} s)")
        await asyncio.shield(hub.interrupt(chat, new_input))
    else:
        await reject("unknown_event", f"Evento no soportado: {name}.")
