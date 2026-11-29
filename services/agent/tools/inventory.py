"""Agent tool: look up ingredient stock THROUGH THE BRASALAND MCP SERVER.

Uses the MCP server's read-only ``get_inventory_stock`` tool (it filters by
name/SKU itself). The agent has no direct path to the inventory API any more.
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

from services.agent.mcp_client import AgentMcpClient, McpCallError, mcp_client

MAX_LISTED = 10
ToolStatus = Literal["found", "not_found", "timeout", "unavailable"]
ERROR_STATUS: dict[str, ToolStatus] = {"not_found": "not_found", "upstream_timeout": "timeout", "mcp_timeout": "timeout"}


class StockQuery(BaseModel):
    """Input: the product to look for (name or SKU, as the user wrote it)."""

    product: str = Field(min_length=2, max_length=80)


class LocationStock(BaseModel):
    location_id: int
    quantity: float


class ProductStock(BaseModel):
    """Output: the fields GET /inventory/products (and the MCP tool) exposes."""

    id: int
    name: str
    sku: str
    unit: str
    category: str
    country: str
    current_stock: float
    stock_by_location: list[LocationStock] = Field(default_factory=list)


class StockLookupResult(BaseModel):
    tool: Literal["inventory"] = "inventory"
    via: str = "mcp:get_inventory_stock"
    status: ToolStatus
    query: StockQuery
    products: list[ProductStock] = Field(default_factory=list)
    detail: str | None = None


def lookup_stock(query: StockQuery, client: AgentMcpClient | None = None) -> StockLookupResult:
    """Call the MCP server. Never raises: failures come back as a status."""
    client = client or mcp_client()
    try:
        data = client.call("get_inventory_stock", {"product": query.product})
        products = [ProductStock.model_validate(item) for item in data["products"]]
    except McpCallError as exc:
        return StockLookupResult(status=ERROR_STATUS.get(exc.code, "unavailable"), query=query, detail=f"{exc.code}: {exc.message}")
    except (ValueError, KeyError, TypeError) as exc:
        return StockLookupResult(status="unavailable", query=query, detail=f"respuesta inesperada: {exc}")
    if not products:
        return StockLookupResult(status="not_found", query=query)
    return StockLookupResult(status="found", query=query, products=products[:MAX_LISTED])


def stock_fact_text(result: StockLookupResult) -> str:
    def number(value: float) -> str:
        return f"{value:g}"

    lines = []
    for product in result.products:
        by_location = ", ".join(
            f"local {item.location_id}: {number(item.quantity)}" for item in product.stock_by_location
        ) or "sin desglose por local"
        lines.append(
            f"- {product.name} (SKU {product.sku}, {product.country}): stock total {number(product.current_stock)} "
            f"{product.unit}; por local: {by_location}."
        )
    return "\n".join(lines)


def stock_fallback_text(result: StockLookupResult) -> str:
    if result.status == "not_found":
        return (
            f"No encontré «{result.query.product}» en el inventario. "
            "Revisa el nombre del producto o consúltalo en el gestor de inventario."
        )
    return (
        "No pude confirmar el stock ahora mismo: el gestor de inventario no respondió. "
        "Inténtalo de nuevo en unos minutos o consúltalo directamente en el gestor."
    )
