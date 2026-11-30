"""Reception of an uploaded RFP: validate the PDF, store it and open the ticket.

This is the fast, synchronous part of the upload (what ``POST /rfp/tickets``
does before answering 202). The slow part (conversion and agents) is
``graph.run_ticket``, which the Celery worker runs in the background.
"""

from __future__ import annotations

import re
from pathlib import Path

from data.pipelines.rfp_intake import store
from data.pipelines.rfp_intake.models import RfpTicket, new_id

REPOSITORY_ROOT = Path(__file__).resolve().parents[3]
RAW_DIR = REPOSITORY_ROOT / "data" / "raw" / "rfp"
MAX_PDF_BYTES = 15 * 1024 * 1024


class InvalidUpload(ValueError):
    """The upload is not a PDF Brasaland can process (400 for the API)."""


def validate_pdf(content: bytes, filename: str | None) -> str:
    """Check size and PDF signature; returns a safe display filename."""
    if not content:
        raise InvalidUpload("El fichero está vacío.")
    if len(content) > MAX_PDF_BYTES:
        raise InvalidUpload("El PDF supera el tamaño máximo de 15 MB.")
    if not content.lstrip()[:5].startswith(b"%PDF-"):
        raise InvalidUpload("Solo se aceptan RFPs en PDF.")
    name = Path(filename or "rfp.pdf").name
    name = re.sub(r"[^\w.\- ]+", "_", name).strip() or "rfp.pdf"
    return name[:200]


def receive_pdf(content: bytes, filename: str | None, uploaded_by: str | None) -> RfpTicket:
    """Save the PDF under data/raw/rfp/<ticket_id>.pdf and create the ticket (``analizando``)."""
    display_name = validate_pdf(content, filename)
    ticket_id = new_id("TCK")
    RAW_DIR.mkdir(parents=True, exist_ok=True)
    pdf_path = RAW_DIR / f"{ticket_id}.pdf"
    pdf_path.write_bytes(content)
    try:
        return store.create_ticket(
            ticket_id=ticket_id,
            original_filename=display_name,
            raw_pdf_path=pdf_path.relative_to(REPOSITORY_ROOT).as_posix(),
            uploaded_by=uploaded_by,
        )
    except Exception:
        pdf_path.unlink(missing_ok=True)  # no ticket, no orphan file
        raise
