"""Tool (extra): look up ingredient stock in the inventory manager (live, read-only).

Reads GET /inventory/products of the inventory manager built in an earlier
milestone and keeps the products whose name or SKU matches the question.
Single responsibility: stock only (tickets have their own tool).
"""

from __future__ import annotations

import unicodedata
from typing import Literal

from pydantic import BaseModel, Field

from services.agent.tools.api_client import (
    ReadOnlyApiClient,
    ToolNotFound,
    ToolTimeout,
    ToolUnavailable,
    api_client,
)

MAX_LISTED = 10
ToolStatus = Literal["found", "not_found", "timeout", "unavailable"]


class StockQuery(BaseModel):
    """Input: the product to look for (name or SKU, as the user wrote it)."""

    product: str = Field(min_length=2, max_length=80)


class LocationStock(BaseModel):
    location_id: int
    quantity: float


class ProductStock(BaseModel):
    """Output: the fields GET /inventory/products exposes."""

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
    status: ToolStatus
    query: StockQuery
    products: list[ProductStock] = Field(default_factory=list)
    detail: str | None = None


def _fold(text: str) -> str:
    """Lowercase without accents: "Lomo de res" matches "lomo de rés"."""
    decomposed = unicodedata.normalize("NFKD", text.lower())
    return "".join(char for char in decomposed if not unicodedata.combining(char))


def matches(product: ProductStock, query: StockQuery) -> bool:
    wanted = _fold(query.product).split()
    haystack = _fold(f"{product.name} {product.sku}")
    return all(word in haystack for word in wanted)


def lookup_stock(query: StockQuery, client: ReadOnlyApiClient | None = None) -> StockLookupResult:
    """GET the inventory manager. Never raises: failures come back as a status."""
    client = client or api_client()
    try:
        products = [ProductStock.model_validate(item) for item in client.get("/inventory/products")]
    except ToolNotFound:
        return StockLookupResult(status="not_found", query=query)
    except ToolTimeout as exc:
        return StockLookupResult(status="timeout", query=query, detail=str(exc))
    except (ToolUnavailable, ValueError) as exc:
        return StockLookupResult(status="unavailable", query=query, detail=f"{type(exc).__name__}: {exc}")

    found = [product for product in products if matches(product, query)]
    if not found:
        return StockLookupResult(status="not_found", query=query)
    return StockLookupResult(status="found", query=query, products=found[:MAX_LISTED])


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
