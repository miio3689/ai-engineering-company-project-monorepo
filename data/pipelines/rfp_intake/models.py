"""PostgreSQL (Supabase) tables of the RFP intake (BRIEFING Hito 9, §2.3).

The ticket, the RFP metadata, the department sections and the Part 2 handoff
live in the same Supabase database as inventory, through SQLModel. JSON columns
use SQLAlchemy's generic ``JSON`` type (``json`` in PostgreSQL), so the tests
can run the same models on SQLite.

Lifecycle of ``RfpTicket.status`` in Part 1:

    analizando ──► descartado          (the classifier rejected the document)
               └─► analisis_completo   (the synthesizer finished; handoff written)

A failed run never invents a status: the ticket stays ``analizando`` with
``error`` set (and ``stage`` = the node that failed), so the UI shows the
failure and ``scripts/rfp_intake.py reprocess`` can run it again.
"""

from __future__ import annotations

import uuid
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import JSON, CheckConstraint, Column, Text, UniqueConstraint
from sqlmodel import Field, SQLModel

STATUS_ANALYZING = "analizando"
STATUS_DISCARDED = "descartado"
STATUS_COMPLETE = "analisis_completo"
# Full vocabulary of the ticket (Parts 1-3). Part 1 only writes the first three.
TICKET_STATUSES = (
    STATUS_ANALYZING,
    STATUS_DISCARDED,
    STATUS_COMPLETE,
    "generando_borrador",
    "en_evaluación",
    "needs_human_review",
    "esperando_aprobación",
    "terminado",
)


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def new_id(prefix: str) -> str:
    return f"{prefix}-{uuid.uuid4().hex[:12]}"


class RfpTicket(SQLModel, table=True):
    __tablename__ = "rfp_ticket"
    __table_args__ = (
        CheckConstraint(
            "status IN (" + ", ".join(f"'{s}'" for s in TICKET_STATUSES) + ")",
            name="ck_rfp_ticket_status",
        ),
    )

    ticket_id: str = Field(default_factory=lambda: new_id("TCK"), primary_key=True)
    rfp_id: str = Field(default_factory=lambda: new_id("RFP"), index=True, unique=True)
    status: str = Field(default=STATUS_ANALYZING, index=True)
    original_filename: str
    raw_pdf_path: str  # relative to the repository root: data/raw/rfp/<ticket_id>.pdf
    uploaded_by: str | None = None
    # Last node that finished (or the one running) and, on failure, why.
    stage: str = "recibido"
    error: str | None = Field(default=None, sa_column=Column(Text))
    discard_reason: str | None = Field(default=None, sa_column=Column(Text))
    # Classifier decision, kept for audit (es_rfp, confianza, motivo, señales).
    classification: dict[str, Any] | None = Field(default=None, sa_column=Column(JSON))
    # Synthesizer output for Marketing: qué pedir a quién.
    synthesis: dict[str, Any] | None = Field(default=None, sa_column=Column(JSON))
    created_at: datetime = Field(default_factory=utcnow)
    updated_at: datetime = Field(default_factory=utcnow)


class RfpMetadata(SQLModel, table=True):
    __tablename__ = "rfp_metadata"

    ticket_id: str = Field(foreign_key="rfp_ticket.ticket_id", primary_key=True)
    client_name: str | None = None
    location: str | None = None
    service_type: str | None = None
    scope: str | None = Field(default=None, sa_column=Column(Text))
    deadline: str | None = None  # as written in the RFP, plus ISO date when parseable
    deadline_iso: str | None = None
    budget_range: dict[str, Any] | None = Field(default=None, sa_column=Column(JSON))
    estimated_annual_value_usd: float | None = None
    requires_ceo_approval: bool | None = None
    contact: dict[str, Any] | None = Field(default=None, sa_column=Column(JSON))
    volume: dict[str, Any] | None = Field(default=None, sa_column=Column(JSON))
    departments_needed: list[str] = Field(default_factory=list, sa_column=Column(JSON))
    unmapped_departments: list[str] = Field(default_factory=list, sa_column=Column(JSON))
    missing_fields: list[str] = Field(default_factory=list, sa_column=Column(JSON))
    language: str | None = None
    # Readability and size of the converted Markdown: anticipate processing cost.
    readability: dict[str, Any] | None = Field(default=None, sa_column=Column(JSON))
    # The converted document: Part 2 never re-parses the PDF.
    markdown: str | None = Field(default=None, sa_column=Column(Text))
    markdown_path: str | None = None
    updated_at: datetime = Field(default_factory=utcnow)


class DepartmentSection(SQLModel, table=True):
    __tablename__ = "rfp_department_section"
    __table_args__ = (UniqueConstraint("ticket_id", "department_id", name="uq_rfp_section_department"),)

    id: int | None = Field(default=None, primary_key=True)
    ticket_id: str = Field(foreign_key="rfp_ticket.ticket_id", index=True)
    department_id: str
    owner: str
    reason: str | None = Field(default=None, sa_column=Column(Text))  # why the orchestrator routed it
    key_aspects: list[dict[str, Any]] = Field(default_factory=list, sa_column=Column(JSON))
    open_questions: list[str] = Field(default_factory=list, sa_column=Column(JSON))
    missing_data: list[str] = Field(default_factory=list, sa_column=Column(JSON))
    risks: list[str] = Field(default_factory=list, sa_column=Column(JSON))
    excerpts: list[str] = Field(default_factory=list, sa_column=Column(JSON))
    # Parts 2 and 3 fill these.
    draft_content: str | None = Field(default=None, sa_column=Column(Text))
    evaluation_results: dict[str, Any] | None = Field(default=None, sa_column=Column(JSON))
    # Part 2: where the section is in the generator-evaluator cycle (SECTION_STATUSES),
    # how many drafts it took and the structured prices of the last draft.
    generation_status: str | None = None
    iterations: int | None = None
    price_items: list[dict[str, Any]] | None = Field(default=None, sa_column=Column(JSON))
    approval_status: str = "pendiente"
    approver: str | None = None
    approved_at: datetime | None = None
    # Part 3: human-in-the-loop review of the section.
    approval_requested_at: datetime | None = None  # KPI: time to approval per department
    approval_comments: str | None = Field(default=None, sa_column=Column(Text))
    change_rounds: int | None = None  # request_changes rounds used (human or forced by arbitration)
    updated_at: datetime = Field(default_factory=utcnow)


class RfpHandoff(SQLModel, table=True):
    """Routing contract to Part 2: a DB queue row, no second API.

    Part 2 consumes rows with ``status='pendiente'`` and ``target_stage='generando_borrador'``;
    ``payload`` carries everything it needs (metadata + workstreams with
    ``key_aspects``), so the PDF is never parsed again.
    """

    __tablename__ = "rfp_handoff"

    ticket_id: str = Field(foreign_key="rfp_ticket.ticket_id", primary_key=True)
    target_stage: str = "generando_borrador"
    status: str = "pendiente"  # pendiente -> tomado (Part 2)
    payload: dict[str, Any] = Field(default_factory=dict, sa_column=Column(JSON))
    created_at: datetime = Field(default_factory=utcnow)
    consumed_at: datetime | None = None


class SectionIteration(SQLModel, table=True):
    """Every draft of the generator-evaluator cycle with its EvaluationResult (audit + KPI)."""

    __tablename__ = "rfp_section_iteration"
    __table_args__ = (
        UniqueConstraint("ticket_id", "department_id", "iteration", name="uq_rfp_iteration"),
    )

    id: int | None = Field(default=None, primary_key=True)
    ticket_id: str = Field(foreign_key="rfp_ticket.ticket_id", index=True)
    department_id: str
    iteration: int
    draft_content: str = Field(sa_column=Column(Text))
    price_items: list[dict[str, Any]] = Field(default_factory=list, sa_column=Column(JSON))
    evaluation: dict[str, Any] = Field(default_factory=dict, sa_column=Column(JSON))
    created_at: datetime = Field(default_factory=utcnow)


class ApprovalHandoff(SQLModel, table=True):
    """Routing contract Part 2 -> Part 3 (approvals): one row per ticket, no second API.

    ``payload`` carries, per active department, the last draft and its
    EvaluationResult; sections that ran out of iterations travel with
    ``needs_human_review`` (they are never dropped).
    """

    __tablename__ = "rfp_approval_handoff"

    ticket_id: str = Field(foreign_key="rfp_ticket.ticket_id", primary_key=True)
    target_stage: str = "esperando_aprobación"
    status: str = "pendiente"  # pendiente -> tomado (Part 3)
    payload: dict[str, Any] = Field(default_factory=dict, sa_column=Column(JSON))
    created_at: datetime = Field(default_factory=utcnow)
    consumed_at: datetime | None = None


# Part 2 statuses of the ticket (same row as Part 1).
STATUS_DRAFTING = "generando_borrador"
STATUS_EVALUATING = "en_evaluación"
STATUS_HUMAN_REVIEW = "needs_human_review"

# Status of one section inside the generator-evaluator cycle.
SECTION_PENDING = "pendiente"
SECTION_DRAFTING = "generando"
SECTION_EVALUATING = "evaluando"
SECTION_PASSED = "evaluacion_superada"
SECTION_HUMAN_REVIEW = "needs_human_review"

class ApprovalDecision(SQLModel, table=True):
    """Every human (or arbiter-forced) decision of Part 3, in order: the approval audit."""

    __tablename__ = "rfp_approval_decision"

    id: int | None = Field(default=None, primary_key=True)
    ticket_id: str = Field(foreign_key="rfp_ticket.ticket_id", index=True)
    department_id: str  # a BRIEFING department_id, or "ceo"
    decision: str  # aprobar | solicitar_cambios | rechazar
    approver: str  # the named owner of the BRIEFING (or the CEO)
    decided_by: str | None = None  # backoffice user that clicked, or "arbitraje:<trigger>"
    comments: str | None = Field(default=None, sa_column=Column(Text))
    forced_by_trigger: str | None = None  # set when the arbitration node forced it
    created_at: datetime = Field(default_factory=utcnow)


class ArbitrationRecord(SQLModel, table=True):
    """One firing of a BRIEFING §7 conflict trigger and how its fixed arbiter resolved it."""

    __tablename__ = "rfp_arbitration"

    id: int | None = Field(default=None, primary_key=True)
    ticket_id: str = Field(foreign_key="rfp_ticket.ticket_id", index=True)
    trigger_id: str  # cost-vs-feasibility | setup-sla-breach | ceo-threshold
    arbiter: str
    resolution: str
    departments: list[str] = Field(default_factory=list, sa_column=Column(JSON))
    details: dict[str, Any] = Field(default_factory=dict, sa_column=Column(JSON))
    round: int = 1
    created_at: datetime = Field(default_factory=utcnow)


class FinalDocument(SQLModel, table=True):
    """The agreed proposal (BRIEFING §2.3 FinalDocument), generated only after every sign-off."""

    __tablename__ = "rfp_final_document"

    ticket_id: str = Field(foreign_key="rfp_ticket.ticket_id", primary_key=True)
    sections: list[dict[str, Any]] = Field(default_factory=list, sa_column=Column(JSON))
    total_estimated_value: dict[str, Any] | None = Field(default=None, sa_column=Column(JSON))
    content: str = Field(sa_column=Column(Text))  # Markdown, ready for Marketing
    file_path: str | None = None
    generated_at: datetime = Field(default_factory=utcnow)


class TraceEvent(SQLModel, table=True):
    """One node execution of any RFP graph (Parts 1-3): agent, input, output, timestamp."""

    __tablename__ = "rfp_trace_event"

    id: int | None = Field(default=None, primary_key=True)
    ticket_id: str = Field(index=True)
    part: int
    thread_id: str | None = None
    node: str
    agent: str
    input: dict[str, Any] = Field(default_factory=dict, sa_column=Column(JSON))
    output: dict[str, Any] = Field(default_factory=dict, sa_column=Column(JSON))
    error: str | None = Field(default=None, sa_column=Column(Text))
    created_at: datetime = Field(default_factory=utcnow)


# Part 3 statuses of the ticket.
STATUS_AWAITING_APPROVAL = "esperando_aprobación"
STATUS_DONE = "terminado"

# Section review states of Part 3 (generation_status keeps the Part 2 values while drafting).
SECTION_AWAITING_APPROVAL = "esperando_aprobacion"
APPROVAL_PENDING = "pendiente"
APPROVAL_APPROVED = "aprobado"
APPROVAL_REJECTED = "rechazado"

RFP_TABLES = [
    RfpTicket.__table__,
    RfpMetadata.__table__,
    DepartmentSection.__table__,
    RfpHandoff.__table__,
    SectionIteration.__table__,
    ApprovalHandoff.__table__,
    ApprovalDecision.__table__,
    ArbitrationRecord.__table__,
    FinalDocument.__table__,
    TraceEvent.__table__,
]

# Columns added to tables that Part 1 already created in Supabase (create_all does not alter).
ADDED_COLUMNS: dict[str, dict[str, str]] = {
    "rfp_department_section": {
        "generation_status": "VARCHAR",
        "iterations": "INTEGER",
        "price_items": "JSON",
        "approval_requested_at": "TIMESTAMP WITH TIME ZONE",
        "approval_comments": "TEXT",
        "change_rounds": "INTEGER",
    },
}
