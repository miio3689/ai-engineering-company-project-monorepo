"""Decide, from the question alone, which sources the agent needs.

* ``knowledge``  the official manuals (RAG): policies and procedures.
* ``incidents``  the incident manager: live status of support tickets.
* ``inventory``  the inventory manager: live stock of ingredients.

The generation model reads the question and returns a JSON plan, validated
with ``RoutePlan``. If the model is unavailable or answers something invalid,
deterministic rules decide instead, so routing never breaks a run. The plan
records who decided (``decided_by``) for the trace.
"""

from __future__ import annotations

import json
import logging
import re
from typing import Literal

from pydantic import BaseModel, Field, ValidationError, field_validator

from data.process import rag as knowledge
from services.agent.tools.incidents import IncidentStatus

logger = logging.getLogger("agent.router")

Source = Literal["knowledge", "incidents", "inventory"]
SOURCE_ORDER = ("incidents", "inventory", "knowledge")  # live data first, then the manuals

ROUTER_PROMPT = """Eres el enrutador del asistente de soporte de Brasaland (restaurantes en Colombia y Florida).
Decide qué fuentes hacen falta para responder la pregunta. Fuentes disponibles:
- "knowledge": manuales oficiales (programa Brasa Points, alérgenos del menú, protocolo de desperdicio, pedidos a proveedores). Políticas y procedimientos.
- "incidents": gestor de incidencias en vivo. Estado, categoría, sede o fechas de un ticket/incidencia concreta, o listados de incidencias (p. ej. las abiertas).
- "inventory": gestor de inventario en vivo. Stock actual de un ingrediente o producto.

Usa varias fuentes solo si la pregunta pide varias cosas. Si no encaja en ninguna, usa "knowledge".
Responde SOLO con un objeto JSON, sin texto adicional:
{"sources": [...], "ticket_id": número o null, "incident_status": "open" | "in_progress" | "resolved" | "discarded" | null, "product": "nombre del producto" o null, "aporta_dato": true o false}
- ticket_id: el número del ticket/incidencia si la pregunta lo menciona.
- incident_status: solo si pide incidencias en un estado concreto.
- product: el producto del que se pregunta el stock, tal como lo escribe el usuario.
- aporta_dato: true si el gerente CORRIGE o APORTA un dato operativo (horario, día de entrega, causa de una
  alerta, una preferencia suya) en vez de solo preguntar; false si solo pregunta o pide algo."""


class RoutePlan(BaseModel):
    # May be empty (a pure statement needs no source); consistent() then falls back to the manuals.
    sources: list[Source] = Field(default_factory=list)
    ticket_id: int | None = Field(default=None, gt=0)
    incident_status: IncidentStatus | None = None
    product: str | None = Field(default=None, max_length=80)
    # The manager is giving or correcting an operational fact (not only asking):
    # the answer must reach the model so it can acknowledge it and evaluate memory.
    aporta_dato: bool = False
    decided_by: Literal["model", "rules"] = "model"

    @field_validator("sources")
    @classmethod
    def ordered_unique(cls, sources: list[str]) -> list[str]:
        return [source for source in SOURCE_ORDER if source in sources]

    @field_validator("product")
    @classmethod
    def clean_product(cls, product: str | None) -> str | None:
        product = (product or "").strip(" ¿?¡!.,\"'")
        return product if len(product) >= 2 else None

    def consistent(self) -> "RoutePlan":
        """Inventory without a product cannot be queried; never leave the plan empty."""
        sources = [source for source in self.sources if not (source == "inventory" and not self.product)]
        return self.model_copy(update={"sources": sources or ["knowledge"]})


# ---------------------------------------------------------------- model

def _parse(raw: str) -> RoutePlan:
    match = re.search(r"\{.*\}", raw, re.DOTALL)
    if not match:
        raise ValueError("el enrutador no devolvió JSON")
    return RoutePlan.model_validate({**json.loads(match.group(0)), "decided_by": "model"})


def plan_with_model(question: str) -> RoutePlan:
    response = knowledge.llm_client().chat.completions.create(
        model=knowledge.llm_settings().generation_model,
        messages=[{"role": "system", "content": ROUTER_PROMPT}, {"role": "user", "content": question}],
        temperature=0,
    )
    return _parse(response.choices[0].message.content or "")


# ---------------------------------------------------------------- rules

TICKET = re.compile(r"\b(?:ticket|incidencia|incidente|caso)s?\s*(?:n[º°o.]*\s*|número\s*|#\s*)?(\d+)", re.IGNORECASE)
INCIDENT_WORDS = re.compile(r"\b(ticket|incidencia|incidente)s?\b", re.IGNORECASE)
STATUS_WORDS = {
    IncidentStatus.open: r"abiert[oa]s?|pendientes?",
    IncidentStatus.in_progress: r"en (?:curso|progreso)",
    IncidentStatus.resolved: r"resuelt[oa]s?|cerrad[oa]s?",
    IncidentStatus.discarded: r"descartad[oa]s?",
}
STOCK = re.compile(r"\b(?:stock|existencias|inventario|disponibilidad)\s+(?:de|del)\s+(.+?)(?:[?¿.,]|$)", re.IGNORECASE)
STOCK_ALT = re.compile(r"\b(?:tenemos|hay|queda[n]?)\s+(?:stock\s+de\s+)?(.+?)\s+(?:en (?:stock|inventario))", re.IGNORECASE)


def plan_with_rules(question: str) -> RoutePlan:
    """Deterministic fallback when the model cannot decide."""
    sources: list[str] = []
    ticket = TICKET.search(question)
    status = next(
        (value for value, pattern in STATUS_WORDS.items() if re.search(pattern, question, re.IGNORECASE)), None
    )
    if ticket or INCIDENT_WORDS.search(question):
        sources.append("incidents")
    stock = STOCK.search(question) or STOCK_ALT.search(question)
    if stock:
        sources.append("inventory")
    if not sources:
        sources.append("knowledge")
    return RoutePlan(
        sources=sources,
        ticket_id=int(ticket.group(1)) if ticket else None,
        incident_status=status if "incidents" in sources and not ticket else None,
        product=stock.group(1) if stock else None,
        decided_by="rules",
    )


def plan_route(question: str) -> RoutePlan:
    try:
        plan = plan_with_model(question)
    except (ValidationError, ValueError, json.JSONDecodeError) as exc:
        logger.warning("router model answered an invalid plan (%s): using rules", type(exc).__name__)
        plan = plan_with_rules(question)
    except Exception as exc:  # gateway down, settings missing...
        logger.warning("router model unavailable (%s): using rules", type(exc).__name__)
        plan = plan_with_rules(question)
    return plan.consistent()
