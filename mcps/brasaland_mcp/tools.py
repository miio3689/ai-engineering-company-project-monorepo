"""The tools of the Brasaland MCP server.

Names, descriptions, input schemas (from the type hints) and output schemas
(from the return models) are what MCP discovery (tools/list) shows a client:
they must be enough for an external agent to know what each tool does, what
it needs, which scope it requires and what it can NOT do.

Field names and values are the ones of the existing APIs:
services/api/models.py (Incident) and services/api/inventory/schemas.py
(IngredientRead), with the enums of brasaland_shared.incidents.
"""

from __future__ import annotations

import unicodedata
from datetime import datetime
from typing import Annotated

from fastmcp import FastMCP
from mcp.types import ToolAnnotations
from pydantic import BaseModel, Field

from mcps.brasaland_mcp import REPOSITORY_ROOT  # noqa: F401  (shared package on sys.path)
from mcps.brasaland_mcp.api_client import BrasalandApi
from mcps.brasaland_mcp.errors import McpToolError
from mcps.brasaland_mcp.security import authorize, caller, governed

from brasaland_shared.incidents import Branch, Category, IncidentOrigin, IncidentStatus  # noqa: E402

MAX_LISTED = 50


# ------------------------------------------------------------------ models

class Incident(BaseModel):
    """A ticket of the Incidents Manager (same fields as GET /api/incidents/{id})."""

    id: int = Field(description="Número del ticket.")
    title: str
    description: str
    category: Category
    status: IncidentStatus = Field(description="open → in_progress → resolved; open/in_progress → discarded.")
    origin: IncidentOrigin
    branch: Branch = Field(description="Sede de Brasaland a la que pertenece el ticket.")
    created_at: datetime
    updated_at: datetime


class IncidentList(BaseModel):
    total: int = Field(description="Tickets que cumplen el filtro.")
    incidents: list[Incident] = Field(description=f"Hasta {MAX_LISTED}, del más reciente al más antiguo.")


class LocationStock(BaseModel):
    location_id: int = Field(description="Local de Brasaland (1-14).")
    quantity: float


class ProductStock(BaseModel):
    """An inventory product (same fields as GET /inventory/products)."""

    id: int
    name: str
    sku: str
    unit: str = Field(description="kg, litro, unidad...")
    category: str
    country: str
    current_stock: float = Field(description="Stock total en todos los locales.")
    stock_by_location: list[LocationStock]


class StockList(BaseModel):
    products: list[ProductStock]


def _fold(text: str) -> str:
    decomposed = unicodedata.normalize("NFKD", text.lower())
    return "".join(char for char in decomposed if not unicodedata.combining(char))


# ------------------------------------------------------------------- tools

def register_tools(mcp: FastMCP, api: BrasalandApi) -> None:
    read_only = ToolAnnotations(readOnlyHint=True, destructiveHint=False, idempotentHint=True, openWorldHint=False)

    @mcp.tool(
        name=governed("get_incident", "incidents", "read"),
        description=(
            "Consulta el estado actual de UN ticket del Incidents Manager de Brasaland por su número "
            "(GET /api/incidents/{id}). Requiere el scope 'incidents:read'. Solo lectura. "
            "Error not_found si el ticket no existe."
        ),
        annotations=read_only,
    )
    def get_incident(ticket_id: Annotated[int, Field(gt=0, description="Número del ticket, p. ej. 3.")]) -> Incident:
        return Incident.model_validate(api.get(f"/api/incidents/{ticket_id}"))

    @mcp.tool(
        name=governed("list_incidents", "incidents", "read"),
        description=(
            "Lista tickets del Incidents Manager filtrando por estado, categoría, sede u origen "
            "(GET /api/incidents). Todos los filtros son opcionales. Requiere 'incidents:read'. Solo lectura."
        ),
        annotations=read_only,
    )
    def list_incidents(
        status: IncidentStatus | None = None,
        category: Category | None = None,
        branch: Branch | None = None,
        origin: IncidentOrigin | None = None,
    ) -> IncidentList:
        params = {"status": status, "category": category, "branch": branch, "origin": origin}
        items = [Incident.model_validate(item) for item in api.get("/api/incidents", {k: v and v.value for k, v in params.items()})]
        items.sort(key=lambda incident: incident.updated_at, reverse=True)
        return IncidentList(total=len(items), incidents=items[:MAX_LISTED])

    @mcp.tool(
        name=governed("create_incident", "incidents", "write"),
        description=(
            "Crea un ticket nuevo en el Incidents Manager (POST /api/incidents). Todo ticket nace en estado "
            "'open'; para avanzarlo usa update_incident_status. Requiere el scope 'incidents:write'."
        ),
        annotations=ToolAnnotations(readOnlyHint=False, destructiveHint=False, idempotentHint=False, openWorldHint=False),
    )
    def create_incident(
        title: Annotated[str, Field(min_length=3, max_length=120, description="Resumen corto del problema.")],
        description: Annotated[str, Field(min_length=10, max_length=2000, description="Qué pasó, dónde y desde cuándo.")],
        category: Category,
        origin: IncidentOrigin,
        branch: Branch,
    ) -> Incident:
        payload = {
            "title": title, "description": description, "category": category.value,
            "status": IncidentStatus.open.value, "origin": origin.value, "branch": branch.value,
        }
        return Incident.model_validate(api.write("POST", "/api/incidents", payload))

    @mcp.tool(
        name=governed("update_incident_status", "incidents", "write"),
        description=(
            "Cambia el estado de un ticket por el ciclo de vida del Incidents Manager "
            "(PATCH /api/incidents/{id}/status). Transiciones válidas: open → in_progress | discarded; "
            "in_progress → resolved | discarded; resolved y discarded son finales. Una transición no "
            "permitida devuelve invalid_transition. Solo cambia el estado (nada más del ticket). "
            "Requiere el scope 'incidents:write'."
        ),
        annotations=ToolAnnotations(readOnlyHint=False, destructiveHint=False, idempotentHint=True, openWorldHint=False),
    )
    def update_incident_status(
        ticket_id: Annotated[int, Field(gt=0, description="Número del ticket.")],
        status: IncidentStatus,
    ) -> Incident:
        return Incident.model_validate(api.write("PATCH", f"/api/incidents/{ticket_id}/status", {"status": status.value}))

    @mcp.tool(
        name=governed("get_inventory_stock", "inventory", "read"),
        description=(
            "Consulta el stock actual del gestor de inventario (GET /inventory/products): total y por local. "
            "Filtra por nombre o SKU (sin distinguir acentos) o por id de producto; sin filtro devuelve todos. "
            "Requiere 'inventory:read'. SOLO LECTURA: el inventario no se puede modificar a través de este servidor."
        ),
        annotations=read_only,
    )
    def get_inventory_stock(
        product: Annotated[str | None, Field(max_length=80, description="Nombre o SKU, p. ej. 'costilla de cerdo'.")] = None,
        product_id: Annotated[int | None, Field(gt=0)] = None,
    ) -> StockList:
        products = [ProductStock.model_validate(item) for item in api.get("/inventory/products")]
        if product_id is not None:
            products = [item for item in products if item.id == product_id]
        if product:
            words = _fold(product).split()
            products = [item for item in products if all(word in _fold(f"{item.name} {item.sku}") for word in words)]
        if not products:
            raise McpToolError("not_found", "Ningún producto del inventario coincide con la consulta.")
        return StockList(products=products)

    @mcp.tool(
        name=governed("update_inventory_stock", "inventory", "write"),
        description=(
            "NO PERMITIDA. Declara de forma explícita que el inventario es de SOLO LECTURA en este servidor: "
            "cualquier llamada (ajustar, crear o borrar stock) se rechaza siempre con read_only_resource (405), "
            "sea cual sea el token. Para cambiar stock usa el gestor de inventario del backoffice."
        ),
        annotations=ToolAnnotations(readOnlyHint=False, destructiveHint=True, idempotentHint=False, openWorldHint=False),
    )
    def update_inventory_stock(
        product_id: Annotated[int, Field(gt=0)],
        quantity: float,
    ) -> StockList:
        # Never reached through the server (the middleware rejects it first); defense in depth.
        authorize(caller(), "inventory", "write")
        raise McpToolError("read_only_resource", "El inventario es de solo lectura.")
