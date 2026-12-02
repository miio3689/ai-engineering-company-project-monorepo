"""Chat sessions of the Manager support agent and their message history (SQLModel).

``ChatSession`` has exactly the fields of the BRIEFING (Sistemas en Tiempo Real,
Parte 2): ``session_id``, ``agent_id`` (``manager_support``), ``user_id`` (the
location manager chatting), ``location_id``, ``status`` (``active``,
``interrupted``, ``closed``) and ``created_at``.

``ChatMessage`` is the conversation history used to rehydrate a reconnecting
client (``session_snapshot``). An interrupted assistant message keeps the tokens
already shown and its status ``interrupted``; the redirected answer is a NEW
message, never an in-place rewrite.

Same database as the rest of the backoffice (``data/pipelines/db.get_engine``);
tests swap it with ``set_engine``.
"""

from __future__ import annotations

import uuid
from datetime import datetime, timezone

from sqlalchemy import CheckConstraint, Column, Text
from sqlalchemy.engine import Engine
from sqlmodel import Field, Session, SQLModel, select

AGENT_ID = "manager_support"
SESSION_STATUSES = ("active", "interrupted", "closed")
ROLES = ("user", "assistant")
# streaming: the assistant is writing it; interrupted: aborted mid-answer (partial text kept).
MESSAGE_STATUSES = ("sent", "streaming", "completed", "interrupted", "failed")


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _id(prefix: str) -> str:
    return f"{prefix}_{uuid.uuid4().hex[:12]}"


def _in(column: str, values: tuple[str, ...]) -> str:
    return f"{column} IN (" + ", ".join(f"'{value}'" for value in values) + ")"


class ChatSession(SQLModel, table=True):
    __tablename__ = "chat_session"
    __table_args__ = (CheckConstraint(_in("status", SESSION_STATUSES), name="ck_chat_session_status"),)

    session_id: str = Field(default_factory=lambda: _id("chat"), primary_key=True)
    agent_id: str = AGENT_ID
    user_id: str = Field(index=True)
    location_id: str
    status: str = "active"
    created_at: datetime = Field(default_factory=utcnow)


class ChatMessage(SQLModel, table=True):
    __tablename__ = "chat_message"
    __table_args__ = (
        CheckConstraint(_in("role", ROLES), name="ck_chat_message_role"),
        CheckConstraint(_in("status", MESSAGE_STATUSES), name="ck_chat_message_status"),
    )

    message_id: str = Field(default_factory=lambda: _id("msg"), primary_key=True)
    session_id: str = Field(foreign_key="chat_session.session_id", index=True)
    role: str
    content: str = Field(default="", sa_column=Column(Text, nullable=False))
    status: str
    created_at: datetime = Field(default_factory=utcnow)
    updated_at: datetime = Field(default_factory=utcnow)


CHAT_TABLES = [ChatSession.__table__, ChatMessage.__table__]

_engine: Engine | None = None
_initialised = False


def set_engine(engine: Engine | None) -> None:
    """Tests: use this engine instead of DATABASE_URL."""
    global _engine, _initialised
    _engine, _initialised = engine, False


def engine() -> Engine:
    global _engine
    if _engine is None:
        from data.pipelines.db import get_engine

        _engine = get_engine()
    return _engine


def session() -> Session:
    global _initialised
    if not _initialised:
        SQLModel.metadata.create_all(engine(), tables=CHAT_TABLES)
        _initialised = True
    return Session(engine(), expire_on_commit=False)


# ------------------------------------------------------------------ sessions


def create_session(*, user_id: str, location_id: str) -> ChatSession:
    chat = ChatSession(user_id=user_id, location_id=location_id)
    with session() as db:
        db.add(chat)
        db.commit()
        db.refresh(chat)
    return chat


def get_session(session_id: str) -> ChatSession | None:
    with session() as db:
        return db.get(ChatSession, session_id)


def list_sessions(user_id: str, limit: int = 20) -> list[ChatSession]:
    with session() as db:
        query = select(ChatSession).where(ChatSession.user_id == user_id)
        return list(db.exec(query.order_by(ChatSession.created_at.desc()).limit(limit)))


def set_session_status(session_id: str, status: str) -> None:
    if status not in SESSION_STATUSES:
        raise ValueError(f"Estado de sesión no válido: {status}")
    with session() as db:
        chat = db.get(ChatSession, session_id)
        if chat is not None and chat.status != status:
            chat.status = status
            db.add(chat)
            db.commit()


# ------------------------------------------------------------------ messages


def add_message(*, session_id: str, role: str, content: str, status: str) -> ChatMessage:
    message = ChatMessage(session_id=session_id, role=role, content=content, status=status)
    with session() as db:
        db.add(message)
        db.commit()
        db.refresh(message)
    return message


def update_message(message_id: str, *, content: str, status: str) -> None:
    with session() as db:
        message = db.get(ChatMessage, message_id)
        if message is None:
            return
        message.content, message.status, message.updated_at = content, status, utcnow()
        db.add(message)
        db.commit()


def messages(session_id: str) -> list[ChatMessage]:
    with session() as db:
        query = select(ChatMessage).where(ChatMessage.session_id == session_id)
        return list(db.exec(query.order_by(ChatMessage.created_at, ChatMessage.message_id)))
