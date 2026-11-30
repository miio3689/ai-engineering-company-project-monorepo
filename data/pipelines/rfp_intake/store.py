"""Persistence of the RFP intake in PostgreSQL (Supabase), via SQLModel.

The engine is ``data/pipelines/db.get_engine`` (DATABASE_URL, the same database
as inventory); tests swap it with ``set_engine`` for an in-memory SQLite one.
Every write updates ``updated_at`` so the UI can show progress.
"""

from __future__ import annotations

from typing import Any

from sqlalchemy.engine import Engine
from sqlmodel import Session, SQLModel, delete, select

from data.pipelines.rfp_intake.models import (
    RFP_TABLES,
    STATUS_ANALYZING,
    DepartmentSection,
    RfpHandoff,
    RfpMetadata,
    RfpTicket,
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
    """Create the four RFP tables if they do not exist (idempotent)."""
    global _initialised
    if not _initialised:
        SQLModel.metadata.create_all(engine(), tables=RFP_TABLES)
        _initialised = True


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
