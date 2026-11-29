"""Agent tool: look up support tickets THROUGH THE BRASALAND MCP SERVER.

Since the MCP milestone the agent has a single path to the Incidents
Manager: the MCP server's ``get_incident`` / ``list_incidents`` tools (see
services/agent/mcp_client.py). The previous direct HTTP client was removed.
The typed contract the graph uses (query in, result with a status out) is the
same as before, so the routing between the RAG and the tools did not change.
"""

from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field

from services.agent.mcp_client import AgentMcpClient, McpCallError, mcp_client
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
# MCP server / client error code -> status the graph understands.
ERROR_STATUS: dict[str, ToolStatus] = {
    "not_found": "not_found",
    "upstream_timeout": "timeout",
    "mcp_timeout": "timeout",
}


class IncidentQuery(BaseModel):
    """Input: one ticket by id, or filters over the list (same filters as the API)."""

    ticket_id: int | None = Field(default=None, gt=0)
    status: IncidentStatus | None = None
    category: Category | None = None
    branch: Branch | None = None
    origin: IncidentOrigin | None = None


class IncidentRecord(BaseModel):
    """Output: the fields the incident API (and the MCP tool) exposes."""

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
    via: str = ""  # MCP tool that answered, e.g. "mcp:get_incident" (shown in the trace)
    status: ToolStatus
    query: IncidentQuery
    incidents: list[IncidentRecord] = Field(default_factory=list)
    total: int = 0
    detail: str | None = None  # error code/message of the MCP call (server-side trace only)


def lookup_incidents(query: IncidentQuery, client: AgentMcpClient | None = None) -> IncidentLookupResult:
    """Call the MCP server. Never raises: failures come back as a status."""
    client = client or mcp_client()
    if query.ticket_id is not None:
        tool, arguments = "get_incident", {"ticket_id": query.ticket_id}
    else:
        tool = "list_incidents"
        arguments = query.model_dump(mode="json", exclude={"ticket_id"}, exclude_none=True)
    via = f"mcp:{tool}"
    try:
        data = client.call(tool, arguments)
        records = [IncidentRecord.model_validate(data)] if tool == "get_incident" else [
            IncidentRecord.model_validate(item) for item in data["incidents"]
        ]
    except McpCallError as exc:
        status = ERROR_STATUS.get(exc.code, "unavailable")
        return IncidentLookupResult(via=via, status=status, query=query, detail=f"{exc.code}: {exc.message}")
    except (ValueError, KeyError, TypeError) as exc:
        return IncidentLookupResult(via=via, status="unavailable", query=query, detail=f"respuesta inesperada: {exc}")

    if not records:
        return IncidentLookupResult(via=via, status="not_found", query=query)
    total = len(records) if tool == "get_incident" else int(data.get("total", len(records)))
    return IncidentLookupResult(via=via, status="found", query=query, incidents=records[:MAX_LISTED], total=total)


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
