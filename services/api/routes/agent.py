"""Brasaland support agent (LangGraph), next to the RAG endpoint POST /knowledge/query.

No business logic here: the route only invokes the compiled graph through
``run_agent`` and translates its outcome to HTTP. The response carries the
answer and the run_id of its trace; never chunks, scores or stack traces.
"""

from __future__ import annotations

import logging

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, Field

from services.agent.guardrails.events import guard_events
from services.agent.runner import AgentRunError, run_agent
from services.api.auth_security import get_current_user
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
    current_user: UserResponse = Depends(get_current_user),
) -> AgentAnswer:
    """Answer of the agent graph; ``run_id`` identifies the trace of this run."""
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
