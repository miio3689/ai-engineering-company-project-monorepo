"""Persistence of the RFP intake in PostgreSQL (Supabase), via SQLModel.

The engine is ``data/pipelines/db.get_engine`` (DATABASE_URL, the same database
as inventory); tests swap it with ``set_engine`` for an in-memory SQLite one.
Every write updates ``updated_at`` so the UI can show progress.
"""

from __future__ import annotations

from typing import Any

from sqlalchemy import inspect, text, update
from sqlalchemy.engine import Engine
from sqlmodel import Session, SQLModel, delete, select

from data.pipelines.rfp_intake.models import (
    ADDED_COLUMNS,
    RFP_TABLES,
    STATUS_ANALYZING,
    ApprovalDecision,
    ApprovalHandoff,
    ArbitrationRecord,
    DepartmentSection,
    FinalDocument,
    RfpHandoff,
    RfpMetadata,
    RfpTicket,
    SectionIteration,
    TraceEvent,
    utcnow,
)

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


def init_db() -> None:
    """Create the RFP tables and add Part 2 columns to Part 1 tables (idempotent)."""
    global _initialised
    if not _initialised:
        SQLModel.metadata.create_all(engine(), tables=RFP_TABLES)
        _add_missing_columns()
        _initialised = True


def _add_missing_columns() -> None:
    inspector = inspect(engine())
    for table, columns in ADDED_COLUMNS.items():
        existing = {column["name"] for column in inspector.get_columns(table)}
        missing = {name: kind for name, kind in columns.items() if name not in existing}
        if missing:
            with engine().begin() as connection:
                for name, kind in missing.items():
                    connection.execute(text(f"ALTER TABLE {table} ADD COLUMN {name} {kind}"))


def session() -> Session:
    init_db()
    return Session(engine(), expire_on_commit=False)


# ------------------------------------------------------------------ tickets


def create_ticket(*, ticket_id: str, original_filename: str, raw_pdf_path: str, uploaded_by: str | None) -> RfpTicket:
    ticket = RfpTicket(
        ticket_id=ticket_id,
        original_filename=original_filename,
        raw_pdf_path=raw_pdf_path,
        uploaded_by=uploaded_by,
    )
    with session() as db:
        db.add(ticket)
        db.commit()
        db.refresh(ticket)
    return ticket


def get_ticket(ticket_id: str) -> RfpTicket | None:
    with session() as db:
        return db.get(RfpTicket, ticket_id)


def list_tickets(limit: int = 50) -> list[RfpTicket]:
    with session() as db:
        return list(db.exec(select(RfpTicket).order_by(RfpTicket.created_at.desc()).limit(limit)))


def update_ticket(ticket_id: str, **fields: Any) -> None:
    with session() as db:
        ticket = db.get(RfpTicket, ticket_id)
        if ticket is None:
            raise LookupError(ticket_id)
        for name, value in fields.items():
            setattr(ticket, name, value)
        ticket.updated_at = utcnow()
        db.add(ticket)
        db.commit()


def reset_for_run(ticket_id: str) -> None:
    """A (re)run starts clean: status analizando, no error, no previous results."""
    with session() as db:
        _delete_part3(db, ticket_id)
        db.exec(delete(TraceEvent).where(TraceEvent.ticket_id == ticket_id))
        db.exec(delete(SectionIteration).where(SectionIteration.ticket_id == ticket_id))
        db.exec(delete(ApprovalHandoff).where(ApprovalHandoff.ticket_id == ticket_id))
        db.exec(delete(DepartmentSection).where(DepartmentSection.ticket_id == ticket_id))
        db.exec(delete(RfpHandoff).where(RfpHandoff.ticket_id == ticket_id))
        db.exec(delete(RfpMetadata).where(RfpMetadata.ticket_id == ticket_id))
        ticket = db.get(RfpTicket, ticket_id)
        if ticket is None:
            raise LookupError(ticket_id)
        ticket.status = STATUS_ANALYZING
        ticket.error = None
        ticket.discard_reason = None
        ticket.classification = None
        ticket.synthesis = None
        ticket.stage = "recibido"
        ticket.updated_at = utcnow()
        db.add(ticket)
        db.commit()


# ----------------------------------------------------------------- metadata


def save_metadata(ticket_id: str, **fields: Any) -> None:
    with session() as db:
        row = db.get(RfpMetadata, ticket_id) or RfpMetadata(ticket_id=ticket_id)
        for name, value in fields.items():
            setattr(row, name, value)
        row.updated_at = utcnow()
        db.add(row)
        db.commit()


def get_metadata(ticket_id: str) -> RfpMetadata | None:
    with session() as db:
        return db.get(RfpMetadata, ticket_id)


# ----------------------------------------------------------------- sections


def save_section(ticket_id: str, department_id: str, **fields: Any) -> None:
    """Upsert the section of one department (one row per ticket + department)."""
    with session() as db:
        row = db.exec(
            select(DepartmentSection).where(
                DepartmentSection.ticket_id == ticket_id,
                DepartmentSection.department_id == department_id,
            )
        ).first() or DepartmentSection(ticket_id=ticket_id, department_id=department_id, owner=fields.get("owner", ""))
        for name, value in fields.items():
            setattr(row, name, value)
        row.updated_at = utcnow()
        db.add(row)
        db.commit()


def get_sections(ticket_id: str) -> list[DepartmentSection]:
    with session() as db:
        return list(
            db.exec(
                select(DepartmentSection)
                .where(DepartmentSection.ticket_id == ticket_id)
                .order_by(DepartmentSection.department_id)
            )
        )


# ------------------------------------------------------------------ handoff


def save_handoff(ticket_id: str, payload: dict[str, Any]) -> None:
    with session() as db:
        row = db.get(RfpHandoff, ticket_id) or RfpHandoff(ticket_id=ticket_id)
        row.payload = payload
        row.status = "pendiente"
        row.consumed_at = None
        db.add(row)
        db.commit()


def get_handoff(ticket_id: str) -> RfpHandoff | None:
    with session() as db:
        return db.get(RfpHandoff, ticket_id)


def pending_handoffs() -> list[RfpHandoff]:
    """What Part 2 consumes: analysed tickets waiting for their drafts."""
    with session() as db:
        return list(db.exec(select(RfpHandoff).where(RfpHandoff.status == "pendiente").order_by(RfpHandoff.created_at)))


# ------------------------------------------------------- Part 2: proposal


def claim_handoff(ticket_id: str) -> RfpHandoff | None:
    """Take the Part 1 handoff of a ticket (pendiente -> tomado) atomically.

    Returns None when there is nothing to take (already taken by another run,
    or the ticket was never analysed): two workers never draft the same ticket.
    """
    with session() as db:
        result = db.execute(
            update(RfpHandoff)
            .where(RfpHandoff.ticket_id == ticket_id, RfpHandoff.status == "pendiente")
            .values(status="tomado", consumed_at=utcnow())
        )
        db.commit()
        if result.rowcount != 1:
            return None
        return db.get(RfpHandoff, ticket_id)


def transition_status(ticket_id: str, from_status: str, to_status: str, *, stage: str) -> bool:
    """Move the ticket only if it is still in ``from_status`` (atomic). True if this call moved it."""
    with session() as db:
        result = db.execute(
            update(RfpTicket)
            .where(RfpTicket.ticket_id == ticket_id, RfpTicket.status == from_status)
            .values(status=to_status, stage=stage, updated_at=utcnow())
        )
        db.commit()
        return result.rowcount == 1


def release_handoff(ticket_id: str) -> None:
    """A failed Part 2 run gives the handoff back, so a retry can take it again."""
    with session() as db:
        db.execute(update(RfpHandoff).where(RfpHandoff.ticket_id == ticket_id).values(status="pendiente", consumed_at=None))
        db.commit()


def reset_proposal(ticket_id: str) -> None:
    """A (re)run of Part 2 starts clean: no drafts, evaluations or Part 3 handoff."""
    with session() as db:
        _delete_part3(db, ticket_id)
        db.exec(delete(TraceEvent).where(TraceEvent.ticket_id == ticket_id, TraceEvent.part >= 2))
        db.exec(delete(SectionIteration).where(SectionIteration.ticket_id == ticket_id))
        db.exec(delete(ApprovalHandoff).where(ApprovalHandoff.ticket_id == ticket_id))
        for section in db.exec(select(DepartmentSection).where(DepartmentSection.ticket_id == ticket_id)):
            section.draft_content = None
            section.evaluation_results = None
            section.price_items = None
            section.iterations = 0
            section.generation_status = "pendiente"
            section.updated_at = utcnow()
            db.add(section)
        db.commit()


def save_iteration(ticket_id: str, department_id: str, iteration: int, draft: str, prices: list, evaluation: dict) -> None:
    with session() as db:
        db.add(
            SectionIteration(
                ticket_id=ticket_id,
                department_id=department_id,
                iteration=iteration,
                draft_content=draft,
                price_items=prices,
                evaluation=evaluation,
            )
        )
        db.commit()


def get_iterations(ticket_id: str) -> list[SectionIteration]:
    with session() as db:
        return list(
            db.exec(
                select(SectionIteration)
                .where(SectionIteration.ticket_id == ticket_id)
                .order_by(SectionIteration.department_id, SectionIteration.iteration)
            )
        )


def save_approval_handoff(ticket_id: str, payload: dict[str, Any]) -> None:
    with session() as db:
        row = db.get(ApprovalHandoff, ticket_id) or ApprovalHandoff(ticket_id=ticket_id)
        row.payload = payload
        row.status = "pendiente"
        row.consumed_at = None
        db.add(row)
        db.commit()


def get_approval_handoff(ticket_id: str) -> ApprovalHandoff | None:
    with session() as db:
        return db.get(ApprovalHandoff, ticket_id)


# ------------------------------------------------- Part 3: approval and closing


def _delete_part3(db: Session, ticket_id: str) -> None:
    db.exec(delete(ApprovalDecision).where(ApprovalDecision.ticket_id == ticket_id))
    db.exec(delete(ArbitrationRecord).where(ArbitrationRecord.ticket_id == ticket_id))
    db.exec(delete(FinalDocument).where(FinalDocument.ticket_id == ticket_id))


def claim_approval_handoff(ticket_id: str) -> ApprovalHandoff | None:
    """Take the Part 2 handoff (pendiente -> tomado) atomically; None if nothing to take."""
    with session() as db:
        result = db.execute(
            update(ApprovalHandoff)
            .where(ApprovalHandoff.ticket_id == ticket_id, ApprovalHandoff.status == "pendiente")
            .values(status="tomado", consumed_at=utcnow())
        )
        db.commit()
        if result.rowcount != 1:
            return None
        return db.get(ApprovalHandoff, ticket_id)


def release_approval_handoff(ticket_id: str) -> None:
    with session() as db:
        db.execute(
            update(ApprovalHandoff).where(ApprovalHandoff.ticket_id == ticket_id).values(status="pendiente", consumed_at=None)
        )
        db.commit()


def reset_approvals(ticket_id: str) -> None:
    """A (re)start of Part 3: no decisions, arbitrations, final document or Part 3 trace."""
    with session() as db:
        _delete_part3(db, ticket_id)
        db.exec(delete(TraceEvent).where(TraceEvent.ticket_id == ticket_id, TraceEvent.part == 3))
        for section in db.exec(select(DepartmentSection).where(DepartmentSection.ticket_id == ticket_id)):
            section.approval_status = "pendiente"
            section.approver = None
            section.approved_at = None
            section.approval_requested_at = None
            section.approval_comments = None
            section.change_rounds = 0
            section.updated_at = utcnow()
            db.add(section)
        db.commit()


def get_section(ticket_id: str, department_id: str) -> DepartmentSection | None:
    with session() as db:
        return db.exec(
            select(DepartmentSection).where(
                DepartmentSection.ticket_id == ticket_id, DepartmentSection.department_id == department_id
            )
        ).first()


def record_decision(ticket_id: str, department_id: str, **fields: Any) -> None:
    with session() as db:
        db.add(ApprovalDecision(ticket_id=ticket_id, department_id=department_id, **fields))
        db.commit()


def get_decisions(ticket_id: str) -> list[ApprovalDecision]:
    with session() as db:
        return list(
            db.exec(select(ApprovalDecision).where(ApprovalDecision.ticket_id == ticket_id).order_by(ApprovalDecision.id))
        )


def record_arbitration(ticket_id: str, **fields: Any) -> None:
    with session() as db:
        db.add(ArbitrationRecord(ticket_id=ticket_id, **fields))
        db.commit()


def get_arbitrations(ticket_id: str) -> list[ArbitrationRecord]:
    with session() as db:
        return list(
            db.exec(select(ArbitrationRecord).where(ArbitrationRecord.ticket_id == ticket_id).order_by(ArbitrationRecord.id))
        )


def save_final_document(document: FinalDocument) -> bool:
    """Insert the final document once. False if it already exists (another run made it)."""
    from sqlalchemy.exc import IntegrityError

    with session() as db:
        if db.get(FinalDocument, document.ticket_id) is not None:
            return False
        db.add(document)
        try:
            db.commit()
        except IntegrityError:
            db.rollback()
            return False
        return True


def get_final_document(ticket_id: str) -> FinalDocument | None:
    with session() as db:
        return db.get(FinalDocument, ticket_id)


def add_trace_event(**fields: Any) -> None:
    with session() as db:
        db.add(TraceEvent(**fields))
        db.commit()


def get_trace(ticket_id: str) -> list[TraceEvent]:
    with session() as db:
        return list(db.exec(select(TraceEvent).where(TraceEvent.ticket_id == ticket_id).order_by(TraceEvent.id)))
