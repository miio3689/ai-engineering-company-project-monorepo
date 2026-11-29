"""Tool: look up support tickets in the incident manager (live, read-only).

Reads GET /api/incidents/{id} (one ticket) or GET /api/incidents with filters
(a list) of the incident manager built in an earlier milestone. Single
responsibility: incidents only (inventory has its own tool).
"""

from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field

from services.agent.tools.api_client import (
    ReadOnlyApiClient,
    ToolNotFound,
    ToolTimeout,
    ToolUnavailable,
    api_client,
)
from services.api.shared_paths import ensure_shared_python_path

ensure_shared_python_path()

from brasaland_shared.incidents import (  # noqa: E402
    BRANCH_LABELS,
    CATEGORY_LABELS,
    ORIGIN_LABELS,
    STATUS_LABELS,
    Branch,
    Category,
    IncidentOrigin,
    IncidentStatus,
)

MAX_LISTED = 10
ToolStatus = Literal["found", "not_found", "timeout", "unavailable"]


class IncidentQuery(BaseModel):
    """Input: one ticket by id, or filters over the list (same filters as the API)."""

    ticket_id: int | None = Field(default=None, gt=0)
    status: IncidentStatus | None = None
    category: Category | None = None
    branch: Branch | None = None
    origin: IncidentOrigin | None = None


class IncidentRecord(BaseModel):
    """Output: the fields the incident API exposes."""

    id: int
    title: str
    description: str
    category: Category
    status: IncidentStatus
    origin: IncidentOrigin
    branch: Branch
    created_at: datetime
    updated_at: datetime


class IncidentLookupResult(BaseModel):
    tool: Literal["incidents"] = "incidents"
    status: ToolStatus
    query: IncidentQuery
    incidents: list[IncidentRecord] = Field(default_factory=list)
    total: int = 0  # matches before truncating the list to MAX_LISTED
    detail: str | None = None  # why it failed (server-side trace only)


def lookup_incidents(query: IncidentQuery, client: ReadOnlyApiClient | None = None) -> IncidentLookupResult:
    """GET the incident manager. Never raises: failures come back as a status."""
    client = client or api_client()
    try:
        if query.ticket_id is not None:
            records = [IncidentRecord.model_validate(client.get(f"/api/incidents/{query.ticket_id}"))]
        else:
            filters = query.model_dump(mode="json", exclude={"ticket_id"}, exclude_none=True)
            records = [IncidentRecord.model_validate(item) for item in client.get("/api/incidents", params=filters)]
    except ToolNotFound:
        return IncidentLookupResult(status="not_found", query=query)
    except ToolTimeout as exc:
        return IncidentLookupResult(status="timeout", query=query, detail=str(exc))
    except (ToolUnavailable, ValueError) as exc:  # ValueError: unexpected payload
        return IncidentLookupResult(status="unavailable", query=query, detail=f"{type(exc).__name__}: {exc}")

    if not records:
        return IncidentLookupResult(status="not_found", query=query)
    records.sort(key=lambda record: record.updated_at, reverse=True)
    return IncidentLookupResult(status="found", query=query, incidents=records[:MAX_LISTED], total=len(records))


def incident_fact_text(result: IncidentLookupResult) -> str:
    """The tool result as plain text for the generation step (labels in Spanish)."""
    lines = []
    if result.query.ticket_id is None:
        lines.append(f"Incidencias que cumplen el filtro: {result.total} (se muestran las {len(result.incidents)} más recientes).")
    for record in result.incidents:
        lines.append(
            f"- Incidencia #{record.id} «{record.title}»: estado {STATUS_LABELS[record.status.value]}; "
            f"categoría {CATEGORY_LABELS[record.category.value]}; origen {ORIGIN_LABELS[record.origin.value]}; "
            f"sede {BRANCH_LABELS[record.branch.value]}; creada {record.created_at:%Y-%m-%d %H:%M} UTC; "
            f"última actualización {record.updated_at:%Y-%m-%d %H:%M} UTC."
        )
    return "\n".join(lines)


def incident_fallback_text(result: IncidentLookupResult) -> str:
    """Honest answer when the tool could not confirm the data: never an invented state."""
    target = f"la incidencia #{result.query.ticket_id}" if result.query.ticket_id else "las incidencias solicitadas"
    if result.status == "not_found":
        return f"No encontré {target} en el gestor de incidencias. Revisa el número o consúltalo en el gestor."
    return (
        f"No pude confirmar el estado de {target} ahora mismo: el gestor de incidencias no respondió. "
        "Inténtalo de nuevo en unos minutos o consúltalo directamente en el gestor."
    )
