"""RFP tickets (Hito 9, Part 1): upload and status, on the existing API.

The router only triggers and reads; it owns no agent logic:

* ``POST /rfp/tickets``  validates the PDF, saves it under ``data/raw/rfp/``,
  creates the ticket (``analizando``) in PostgreSQL and enqueues the Celery task
  that runs ``data/pipelines/rfp_intake``. Answers ``202`` with the ticket id at
  once; the pipeline runs in the worker.
* ``GET /rfp/tickets``  latest tickets (the UI polls it).
* ``GET /rfp/tickets/{ticket_id}``  ticket + metadata + key aspects per
  department + synthesis + Part 2 handoff + drafts, EvaluationResults and Part 3 handoff.
* ``POST /rfp/tickets/{ticket_id}/proposal``  enqueue Part 2 on demand (it also starts
  automatically when Part 1 finishes).
"""

from __future__ import annotations

import logging
import re
from typing import Any

from fastapi import APIRouter, Depends, File, HTTPException, Path, UploadFile, status
from fastapi.responses import PlainTextResponse
from pydantic import BaseModel, Field

from services.api.auth_security import get_current_user, require_manager
from services.api.model_rate_limit import rate_limited, rfp_runs
from services.api.models import UserResponse, UserRole

router = APIRouter(prefix="/rfp", tags=["rfp"])
logger = logging.getLogger("api.rfp")

UNAVAILABLE = "El servicio de RFPs no está disponible. Inténtalo más tarde."
TICKET_ID = re.compile(r"^TCK-[0-9a-f]{12}$")


class TicketAccepted(BaseModel):
    ticket_id: str
    rfp_id: str
    status: str
    status_url: str


class TicketSummary(BaseModel):
    ticket_id: str
    rfp_id: str
    status: str
    stage: str
    original_filename: str
    client_name: str | None = None
    service_type: str | None = None
    departments_needed: list[str] = []
    error: str | None = None
    discard_reason: str | None = None
    created_at: str
    updated_at: str


class TicketDetail(TicketSummary):
    raw_pdf_path: str
    classification: dict[str, Any] | None = None
    metadata: dict[str, Any] | None = None
    sections: list[dict[str, Any]] = []
    synthesis: dict[str, Any] | None = None
    handoff: dict[str, Any] | None = None
    approval_handoff: dict[str, Any] | None = None
    approval: dict[str, Any] | None = None


def _iso(value: Any) -> str:
    return value.isoformat() if value is not None else ""


def _summary(ticket: Any, metadata: Any | None) -> dict[str, Any]:
    return {
        "ticket_id": ticket.ticket_id,
        "rfp_id": ticket.rfp_id,
        "status": ticket.status,
        "stage": ticket.stage,
        "original_filename": ticket.original_filename,
        "client_name": metadata.client_name if metadata else None,
        "service_type": metadata.service_type if metadata else None,
        "departments_needed": list(metadata.departments_needed or []) if metadata else [],
        "error": ticket.error,
        "discard_reason": ticket.discard_reason,
        "created_at": _iso(ticket.created_at),
        "updated_at": _iso(ticket.updated_at),
    }


def _unavailable(exc: Exception, action: str) -> HTTPException:
    logger.error("RFP %s failed (type: %s).", action, type(exc).__name__)
    return HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, UNAVAILABLE)


@router.post("/tickets", response_model=TicketAccepted, status_code=status.HTTP_202_ACCEPTED)
async def upload_rfp(
    file: UploadFile = File(..., description="RFP en PDF"),
    current_user: UserResponse = Depends(rate_limited("rfp", rfp_runs)),  # several model calls per PDF
) -> dict[str, Any]:
    """Receive the PDF and open the ticket; the analysis runs in the background."""
    from data.pipelines.rfp_intake import intake, store

    content = await file.read()
    try:
        ticket = intake.receive_pdf(content, file.filename, uploaded_by=current_user.email)
    except intake.InvalidUpload as exc:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, str(exc)) from exc
    except Exception as exc:  # database unreachable or DATABASE_URL missing
        raise _unavailable(exc, "upload") from exc

    try:
        from services.async_tasks.rfp_tasks import process_rfp_ticket

        process_rfp_ticket.delay(ticket.ticket_id)
    except Exception as exc:  # Redis unreachable: the ticket says so, it is not lost
        try:
            store.update_ticket(
                ticket.ticket_id,
                error="No se pudo encolar el análisis (cola de tareas no disponible). Reprocesar con scripts/rfp_intake.py.",
            )
        except Exception:
            logger.exception("could not record the enqueue error on %s", ticket.ticket_id)
        raise _unavailable(exc, "enqueue") from exc

    return {
        "ticket_id": ticket.ticket_id,
        "rfp_id": ticket.rfp_id,
        "status": ticket.status,
        "status_url": f"/rfp/tickets/{ticket.ticket_id}",
    }


@router.get("/tickets", response_model=list[TicketSummary])
def list_rfp_tickets(_current_user: UserResponse = Depends(get_current_user)) -> list[dict[str, Any]]:
    from data.pipelines.rfp_intake import store

    try:
        tickets = store.list_tickets()
        return [_summary(ticket, store.get_metadata(ticket.ticket_id)) for ticket in tickets]
    except Exception as exc:
        raise _unavailable(exc, "list") from exc


@router.get("/tickets/{ticket_id}", response_model=TicketDetail)
def get_rfp_ticket(
    ticket_id: str = Path(description="ticket_id devuelto al subir la RFP"),
    _current_user: UserResponse = Depends(get_current_user),
) -> dict[str, Any]:
    from data.pipelines.rfp_intake import store

    if not TICKET_ID.match(ticket_id):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Ticket no encontrado.")
    try:
        ticket = store.get_ticket(ticket_id)
        if ticket is None:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "Ticket no encontrado.")
        metadata = store.get_metadata(ticket_id)
        sections = store.get_sections(ticket_id)
        handoff = store.get_handoff(ticket_id)
        approval_handoff = store.get_approval_handoff(ticket_id)
        iterations = store.get_iterations(ticket_id)
        decisions = store.get_decisions(ticket_id)
        arbitrations = store.get_arbitrations(ticket_id)
        final_document = store.get_final_document(ticket_id)
    except HTTPException:
        raise
    except Exception as exc:
        raise _unavailable(exc, "detail") from exc

    meta = None
    if metadata is not None:
        meta = metadata.model_dump(exclude={"markdown", "ticket_id"})
        meta["updated_at"] = _iso(metadata.updated_at)
        meta["markdown_chars"] = len(metadata.markdown or "")
    return {
        **_summary(ticket, metadata),
        "raw_pdf_path": ticket.raw_pdf_path,
        "classification": ticket.classification,
        "metadata": meta,
        "sections": [
            {
                **section.model_dump(exclude={"id", "ticket_id", "updated_at", "approved_at"}),
                "updated_at": _iso(section.updated_at),
                # Part 2: every draft of the generator-evaluator cycle, oldest first.
                "history": [
                    {
                        "iteration": it.iteration,
                        "overall_pass": (it.evaluation or {}).get("overall_pass"),
                        "feedback_for_generator": (it.evaluation or {}).get("feedback_for_generator"),
                        "created_at": _iso(it.created_at),
                    }
                    for it in iterations
                    if it.department_id == section.department_id
                ],
            }
            for section in sections
        ],
        "synthesis": ticket.synthesis,
        "handoff": None
        if handoff is None
        else {
            "target_stage": handoff.target_stage,
            "status": handoff.status,
            "created_at": _iso(handoff.created_at),
            "payload": handoff.payload,
        },
        "approval_handoff": None
        if approval_handoff is None
        else {
            "target_stage": approval_handoff.target_stage,
            "status": approval_handoff.status,
            "created_at": _iso(approval_handoff.created_at),
            "needs_human_review": approval_handoff.payload.get("needs_human_review", []),
            "proposal_checks": approval_handoff.payload.get("proposal_checks"),
            "kpis": approval_handoff.payload.get("kpis"),
        },
        "approval": _approval_view(ticket, sections, approval_handoff, decisions, arbitrations, final_document),
    }


def _approval_view(ticket: Any, sections: list, handoff: Any, decisions: list, arbitrations: list, final_document: Any) -> dict[str, Any] | None:
    """Part 3 at a glance: per-department review packets, CEO gate, arbitrations and final document."""
    from data.pipelines.rfp_intake import approval_rules as rules

    if not decisions and not arbitrations and ticket.status not in ("esperando_aprobación", "terminado"):
        return None
    metadata = (handoff.payload.get("metadata") if handoff else None) or {}
    active = {s.get("department_id") for s in (handoff.payload.get("sections", []) if handoff else [])}
    ceo_decisions = [d for d in decisions if d.department_id == rules.CEO]
    return {
        "departments": [
            {
                "department_id": section.department_id,
                "approver": section.owner,
                "approval_status": section.approval_status,
                "awaiting": section.generation_status == "esperando_aprobacion" and section.approval_status == "pendiente",
                "approved_at": _iso(section.approved_at) or None,
                "approval_requested_at": _iso(section.approval_requested_at) or None,
                "change_rounds": section.change_rounds or 0,
                "packet": rules.approval_packet(section, metadata),
            }
            for section in sections
            if section.department_id in active
        ],
        "max_change_rounds": rules.MAX_CHANGE_ROUNDS,
        "ceo": {
            "required": bool(metadata.get("requires_ceo_approval")),
            "approver": rules.approver_for(rules.CEO),
            "awaiting": ticket.stage == "aprobacion_ceo",
            "status": ({"aprobar": "aprobado", "rechazar": "rechazado"}.get(ceo_decisions[-1].decision) if ceo_decisions else "pendiente"),
        },
        "decisions": [
            {
                "department_id": d.department_id, "decision": d.decision, "approver": d.approver, "decided_by": d.decided_by,
                "comments": d.comments, "forced_by_trigger": d.forced_by_trigger, "created_at": _iso(d.created_at),
            }
            for d in decisions
        ],
        "arbitrations": [
            {
                "trigger_id": a.trigger_id, "arbiter": a.arbiter, "resolution": a.resolution, "departments": a.departments,
                "round": a.round, "created_at": _iso(a.created_at),
            }
            for a in arbitrations
        ],
        "final_document": None
        if final_document is None
        else {
            "generated_at": _iso(final_document.generated_at),
            "total_estimated_value": final_document.total_estimated_value,
            "sections": final_document.sections,
            "content": final_document.content,
            "download_url": f"/rfp/tickets/{ticket.ticket_id}/final-document",
        },
    }


class ApprovalRequest(BaseModel):
    decision: str = Field(description="aprobar | solicitar_cambios | rechazar")
    approver: str = Field(description="Responsable del BRIEFING: Camila Ospina, Felipe Guerrero, Lucía Fernández, Jake Morrison o Mariana Restrepo (CEO)")
    comments: str | None = Field(default=None, max_length=2000)


@router.post("/tickets/{ticket_id}/approvals/{department_id}", status_code=status.HTTP_202_ACCEPTED)
def decide_rfp_section(
    body: ApprovalRequest,
    ticket_id: str = Path(description="ticket en esperando_aprobación"),
    department_id: str = Path(description="department_id del BRIEFING o «ceo»"),
    current_user: UserResponse = Depends(require_manager),
) -> dict[str, Any]:
    """Human decision at the approval point. Validated here, then the branch is resumed in the worker."""
    from data.pipelines.rfp_intake import approval_rules as rules
    from data.pipelines.rfp_intake import store

    if department_id == rules.CEO and getattr(current_user.role, "value", current_user.role) != UserRole.admin.value:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Solo un administrador puede registrar la decisión de la CEO.")
    if not TICKET_ID.match(ticket_id):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Ticket no encontrado.")
    try:
        ticket = store.get_ticket(ticket_id)
        section = store.get_section(ticket_id, department_id) if department_id != rules.CEO else None
    except Exception as exc:
        raise _unavailable(exc, "approval") from exc
    if ticket is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Ticket no encontrado.")
    if ticket.status != "esperando_aprobación":
        raise HTTPException(status.HTTP_409_CONFLICT, "Este ticket no está esperando aprobaciones.")
    if department_id == rules.CEO:
        if ticket.stage != "aprobacion_ceo":
            raise HTTPException(status.HTTP_409_CONFLICT, "La aprobación de la CEO todavía no está abierta.")
        change_rounds = 0
    else:
        if section is None:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "Este departamento no participa en la propuesta.")
        if section.generation_status != "esperando_aprobacion" or section.approval_status != "pendiente":
            raise HTTPException(status.HTTP_409_CONFLICT, "Esta sección no está esperando aprobación ahora mismo.")
        change_rounds = section.change_rounds or 0
    raw = {**body.model_dump(), "decided_by": current_user.email}
    try:
        decision = rules.validate_decision(raw, department_id, change_rounds=change_rounds)
    except rules.InvalidDecision as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, str(exc)) from exc
    try:
        from services.async_tasks import rfp_tasks

        if department_id == rules.CEO:
            rfp_tasks.resume_rfp_ceo.delay(ticket_id, decision)
        else:
            rfp_tasks.resume_rfp_department.delay(ticket_id, department_id, decision)
    except Exception as exc:
        raise _unavailable(exc, "enqueue approval") from exc
    return {"ticket_id": ticket_id, "department_id": department_id, "decision": decision["decision"], "status": "registrada"}


@router.get("/tickets/{ticket_id}/final-document", response_class=PlainTextResponse)
def download_final_document(
    ticket_id: str = Path(description="ticket terminado"),
    _current_user: UserResponse = Depends(get_current_user),
) -> PlainTextResponse:
    from data.pipelines.rfp_intake import store

    if not TICKET_ID.match(ticket_id):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Ticket no encontrado.")
    try:
        document = store.get_final_document(ticket_id)
    except Exception as exc:
        raise _unavailable(exc, "final document") from exc
    if document is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "El documento final todavía no existe.")
    return PlainTextResponse(
        document.content,
        media_type="text/markdown; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{ticket_id}_propuesta.md"'},
    )


@router.get("/tickets/{ticket_id}/trace")
def get_rfp_trace(
    ticket_id: str = Path(description="ticket"),
    _current_user: UserResponse = Depends(get_current_user),
) -> list[dict[str, Any]]:
    """What each agent did and in which order, from the upload (Part 1) to the final document (Part 3)."""
    from data.pipelines.rfp_intake import store

    if not TICKET_ID.match(ticket_id):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Ticket no encontrado.")
    try:
        events = store.get_trace(ticket_id)
    except Exception as exc:
        raise _unavailable(exc, "trace") from exc
    return [
        {
            "id": e.id, "part": e.part, "thread_id": e.thread_id, "node": e.node, "agent": e.agent,
            "input": e.input, "output": e.output, "error": e.error, "timestamp": _iso(e.created_at),
        }
        for e in events
    ]


@router.post("/tickets/{ticket_id}/proposal", response_model=TicketAccepted, status_code=status.HTTP_202_ACCEPTED)
def generate_rfp_proposal(
    ticket_id: str = Path(description="ticket en analisis_completo con el handoff de la Parte 1 pendiente"),
    _current_user: UserResponse = Depends(rate_limited("rfp", rfp_runs)),  # one model run per department
) -> dict[str, Any]:
    """Part 2 on demand: enqueue the drafting of an analysed ticket (normally automatic)."""
    from data.pipelines.rfp_intake import store

    if not TICKET_ID.match(ticket_id):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Ticket no encontrado.")
    try:
        ticket = store.get_ticket(ticket_id)
        handoff = store.get_handoff(ticket_id)
    except Exception as exc:
        raise _unavailable(exc, "proposal") from exc
    if ticket is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Ticket no encontrado.")
    if handoff is None or handoff.status != "pendiente":
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            "Este ticket no tiene un análisis pendiente de redactar (no está analizado o ya se está redactando).",
        )
    try:
        from services.async_tasks.rfp_tasks import generate_rfp_proposal as task

        task.delay(ticket_id)
    except Exception as exc:
        raise _unavailable(exc, "enqueue proposal") from exc
    return {
        "ticket_id": ticket.ticket_id,
        "rfp_id": ticket.rfp_id,
        "status": ticket.status,
        "status_url": f"/rfp/tickets/{ticket.ticket_id}",
    }
