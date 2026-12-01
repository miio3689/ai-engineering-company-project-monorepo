"""Rules of Part 3 (Hito 9): human decisions, conflict triggers, arbitration and the final document.

Everything here is deterministic code, never a model:

* ``validate_decision``  the human answer at the approval point (aprobar,
  solicitar_cambios, rechazar) is checked BEFORE it enters the graph: a known
  decision, the approver named in the BRIEFING for that department, comments
  when it is not an approval, and the request_changes limit.
* ``detect_conflicts``  the BRIEFING §7 triggers read from structured state:
  ``setup-sla-breach`` (sentences promising setup under 10 business days,
  the same detector as the Part 2 compliance rule), ``cost-vs-feasibility``
  (procurement ``costo_interno`` vs operaciones ``precio_cliente`` for the same
  unit) and ``ceo-threshold`` (``requires_ceo_approval`` with the CEO still
  pending).
* ``arbitrate``  the fixed arbiter and resolution rule of each trigger. Agents
  can only *signal* a conflict; the resolution is the BRIEFING rule.
* ``build_final_document``  the agreed proposal, only from approved sections.
"""

from __future__ import annotations

import os
import re
from datetime import date, datetime, timedelta, timezone
from typing import Any

from data.pipelines.rfp_intake.departments import (
    CEO_NAME,
    DEPARTMENTS,
    MIN_SETUP_BUSINESS_DAYS,
    OWNER_DEPARTMENT,
    SERVICE_TYPES,
)
from data.pipelines.rfp_intake.evaluation import (
    COP_PER_USD,
    OFFER_VALIDITY_DAYS,
    competitors_in,
    has_pillars,
    has_validity,
    setup_promises_under_minimum,
)
from data.pipelines.rfp_intake.grounding import normalize

CEO = "ceo"
DECISIONS = ("aprobar", "solicitar_cambios", "rechazar")
# Limits of the remaining cycles of Part 3 (verifiable in code and tests).
MAX_CHANGE_ROUNDS = int(os.getenv("RFP_MAX_CHANGE_ROUNDS", "2"))  # per section: human + arbiter-forced
MAX_ARBITRATION_ROUNDS = int(os.getenv("RFP_MAX_ARBITRATION_ROUNDS", "2"))  # per ticket
MIN_COMMENT_CHARS = 10

TRIGGER_ARBITERS = {
    "cost-vs-feasibility": DEPARTMENTS[OWNER_DEPARTMENT].owner,  # Camila Ospina
    "setup-sla-breach": DEPARTMENTS["operaciones"].owner,  # Felipe Guerrero
    "ceo-threshold": CEO_NAME,  # Mariana Restrepo
}
ESCALATION_ARBITER = DEPARTMENTS[OWNER_DEPARTMENT].owner  # Camila escalates what keeps failing


class InvalidDecision(ValueError):
    """The human answer cannot enter the graph (422 for the API)."""


def approver_for(department_id: str) -> str:
    if department_id == CEO:
        return CEO_NAME
    if department_id not in DEPARTMENTS:
        raise InvalidDecision(f"«{department_id}» no es un departamento del BRIEFING.")
    return DEPARTMENTS[department_id].owner


def validate_decision(raw: dict[str, Any], department_id: str, *, change_rounds: int = 0) -> dict[str, Any]:
    """Normalise and validate a human decision; raise InvalidDecision with a clear reason."""
    if not isinstance(raw, dict):
        raise InvalidDecision("La respuesta debe ser un objeto con decision, approver y comments.")
    decision = str(raw.get("decision") or "").strip().lower()
    if decision not in DECISIONS:
        raise InvalidDecision("La decisión debe ser aprobar, solicitar_cambios o rechazar.")
    expected = approver_for(department_id)
    approver = str(raw.get("approver") or "").strip()
    if normalize(approver) != normalize(expected):
        raise InvalidDecision(f"Esta aprobación corresponde a {expected}, no a «{approver or 'sin nombre'}».")
    comments = str(raw.get("comments") or "").strip()
    if decision != "aprobar" and len(comments) < MIN_COMMENT_CHARS:
        raise InvalidDecision("Explica en los comentarios qué hay que cambiar o por qué se rechaza.")
    if decision == "solicitar_cambios":
        if department_id == CEO:
            raise InvalidDecision("La CEO aprueba o rechaza la propuesta completa; los cambios los piden los departamentos.")
        if change_rounds >= MAX_CHANGE_ROUNDS:
            raise InvalidDecision(
                f"Esta sección ya agotó sus {MAX_CHANGE_ROUNDS} rondas de cambios: solo puede aprobarse o rechazarse."
            )
    return {
        "decision": decision,
        "approver": expected,
        "comments": comments or None,
        "decided_by": str(raw.get("decided_by") or "").strip() or None,
        "forced_by_trigger": raw.get("forced_by_trigger"),
    }


# ------------------------------------------------------------ conflicts


def _unit_amounts(prices: list[dict[str, Any]], kind: str) -> dict[str, float]:
    """USD amount per unit of the price items of one kind (max when there are several)."""
    amounts: dict[str, float] = {}
    for item in prices or []:
        usd = item.get("usd")
        if item.get("tipo") == kind and isinstance(usd, (int, float)) and usd > 0:
            unit = item.get("unidad") or "unico"
            amounts[unit] = max(amounts.get(unit, 0.0), float(usd))
    return amounts


def cost_vs_feasibility(sections: dict[str, dict[str, Any]]) -> dict[str, Any] | None:
    """Procurement's supply cost does not support operaciones' client price for the same unit."""
    procurement, operations = sections.get("procurement"), sections.get("operaciones")
    if not procurement or not operations:
        return None
    costs = _unit_amounts(procurement.get("price_items"), "costo_interno")
    prices = _unit_amounts(operations.get("price_items"), "precio_cliente")
    for unit in ("por_cubierto", "por_servicio", "por_evento", "mensual", "anual"):
        if unit in costs and unit in prices and costs[unit] >= prices[unit]:
            return {"unit": unit, "procurement_cost_usd": costs[unit], "operaciones_price_usd": prices[unit]}
    return None


def detect_conflicts(
    sections: dict[str, dict[str, Any]], metadata: dict[str, Any], *, ceo_status: str | None
) -> list[dict[str, Any]]:
    """BRIEFING §7 triggers found in the structured state (drafts, price items, metadata)."""
    conflicts = []
    active = {d: s for d, s in sections.items() if s.get("approval_status") != "rechazado"}
    breaches = {
        d: promises
        for d, s in active.items()
        if (promises := setup_promises_under_minimum(s.get("draft_content") or ""))
    }
    if breaches:
        conflicts.append(
            {"trigger_id": "setup-sla-breach", "departments": sorted(breaches), "details": {"frases": breaches}}
        )
    cost = cost_vs_feasibility(active)
    if cost:
        conflicts.append({"trigger_id": "cost-vs-feasibility", "departments": ["operaciones", "procurement"], "details": cost})
    if metadata.get("requires_ceo_approval") and ceo_status != "aprobado":
        conflicts.append(
            {
                "trigger_id": "ceo-threshold",
                "departments": [CEO],
                "details": {"estimated_annual_value_usd": metadata.get("estimated_annual_value_usd")},
            }
        )
    return conflicts


def arbitrate(conflict: dict[str, Any], round_number: int) -> dict[str, Any]:
    """Resolution of a trigger by its fixed arbiter (BRIEFING §7). Never a model vote."""
    trigger = conflict["trigger_id"]
    arbiter = TRIGGER_ARBITERS[trigger]
    if trigger == "ceo-threshold":
        return {
            "trigger_id": trigger,
            "arbiter": arbiter,
            "action": "await_ceo",
            "resolution": "Se bloquea el documento final hasta que la CEO apruebe; si rechaza, la propuesta se cierra sin documento.",
            "forced_changes": {},
        }
    if round_number > MAX_ARBITRATION_ROUNDS:
        return {
            "trigger_id": trigger,
            "arbiter": ESCALATION_ARBITER,
            "action": "escalate_reject",
            "resolution": (
                f"El conflicto sigue tras {MAX_ARBITRATION_ROUNDS} rondas de arbitraje: {ESCALATION_ARBITER} escala y "
                "las secciones afectadas quedan rechazadas; no se genera documento final."
            ),
            "forced_changes": {},
        }
    if trigger == "setup-sla-breach":
        forced = {
            department: (
                f"[setup-sla-breach] Arbitraje de {arbiter}: la sección promete montaje/entrega en menos de "
                f"{MIN_SETUP_BUSINESS_DAYS} días hábiles («{sentences[0][:160]}»). Cámbialo a {MIN_SETUP_BUSINESS_DAYS} "
                "días hábiles o más en todo el texto."
            )
            for department, sentences in conflict["details"]["frases"].items()
        }
        return {
            "trigger_id": trigger,
            "arbiter": arbiter,
            "action": "request_changes",
            "resolution": f"{arbiter} rechaza la promesa: request_changes hasta ≥{MIN_SETUP_BUSINESS_DAYS} días hábiles en todas las secciones.",
            "forced_changes": forced,
        }
    # cost-vs-feasibility: raise the price or reduce scope in the misaligned section (operaciones).
    details = conflict["details"]
    unit = details["unit"].replace("_", " ")
    return {
        "trigger_id": trigger,
        "arbiter": arbiter,
        "action": "request_changes",
        "resolution": f"{arbiter}: subir precio o reducir alcance; request_changes en operaciones.",
        "forced_changes": {
            "operaciones": (
                f"[cost-vs-feasibility] Arbitraje de {arbiter}: el precio al cliente {unit} "
                f"({details['operaciones_price_usd']:,.2f} USD) no cubre el costo de insumos estimado por procurement "
                f"({details['procurement_cost_usd']:,.2f} USD). Sube el precio por encima de ese costo (en COP y USD) "
                "o reduce el alcance del servicio."
            )
        },
    }


# ------------------------------------------------------------ approval packet


def approval_packet(section: Any, metadata: dict[str, Any], conflicts: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    """The minimum a reviewer needs to decide without re-reading the whole document."""
    evaluation = section.evaluation_results or {}
    department = DEPARTMENTS[section.department_id]
    return {
        "ticket_id": section.ticket_id,
        "department_id": section.department_id,
        "department_name": department.name,
        "approver": department.owner,
        "client_name": metadata.get("client_name"),
        "service_type": metadata.get("service_type"),
        "provisional": section.generation_status == "needs_human_review" or not evaluation.get("overall_pass", False),
        "iterations": section.iterations,
        "change_rounds": section.change_rounds or 0,
        "max_change_rounds": MAX_CHANGE_ROUNDS,
        "evaluation": {
            "overall_pass": evaluation.get("overall_pass"),
            "readability": (evaluation.get("readability") or {}).get("pass"),
            "relevance": (evaluation.get("relevance") or {}).get("pass"),
            "missing_aspects": (evaluation.get("relevance") or {}).get("missing_aspects", []),
            "compliance": (evaluation.get("compliance") or {}).get("pass"),
            "violations": [v.get("rule_id") for v in (evaluation.get("compliance") or {}).get("violations", [])],
        },
        "client_prices": [p for p in section.price_items or [] if p.get("tipo") == "precio_cliente"],
        "open_questions": section.open_questions or [],
        "conflicts": [c["trigger_id"] for c in conflicts or [] if section.department_id in c["departments"]],
        "allowed_decisions": [
            d for d in DECISIONS if d != "solicitar_cambios" or (section.change_rounds or 0) < MAX_CHANGE_ROUNDS
        ],
    }


# ------------------------------------------------------------ final document

_ECONOMIC_BLOCK = re.compile(r"\n### Resumen económico \(estimación preliminar\).*?(?=\n### |\Z)", re.S)
UNIT_LABELS = {
    "por_cubierto": "por cubierto", "por_servicio": "por servicio", "por_evento": "por evento",
    "mensual": "mensual", "anual": "anual", "unico": "pago único",
}


def _fmt(value: float | None, decimals: int = 0) -> str:
    if value is None:
        return "—"
    return f"{value:,.{decimals}f}".replace(",", "_").replace(".", ",").replace("_", ".")


def section_body(draft: str) -> str:
    """The approved section without its internal estimate table (internal costs never reach the client)."""
    return _ECONOMIC_BLOCK.sub("", draft or "").strip()


def annual_value(client_prices: list[dict[str, Any]], metadata: dict[str, Any]) -> dict[str, Any]:
    usd = 0.0
    for item in client_prices:
        if not isinstance(item.get("usd"), (int, float)):
            continue
        if item.get("unidad") == "anual":
            usd += item["usd"]
        elif item.get("unidad") == "mensual":
            usd += item["usd"] * 12
    source = "precios anuales y mensuales aprobados"
    if not usd and metadata.get("estimated_annual_value_usd"):
        usd, source = float(metadata["estimated_annual_value_usd"]), "rango de presupuesto de la RFP"
    if not usd:
        return {"usd": None, "cop": None, "source": "precios unitarios: depende del volumen que confirme el cliente"}
    return {"usd": round(usd, 2), "cop": round(usd * COP_PER_USD), "source": source}


def build_final_document(
    ticket: Any, metadata: dict[str, Any], sections: list[Any], *, issued: date | None = None
) -> dict[str, Any]:
    """Markdown of the agreed proposal + the FinalDocument fields of the BRIEFING."""
    issued = issued or datetime.now(timezone.utc).date()
    valid_until = issued + timedelta(days=OFFER_VALIDITY_DAYS)
    order = {d: i for i, d in enumerate(DEPARTMENTS)}
    approved = sorted(sections, key=lambda s: order[s.department_id])
    client_prices = [
        {**p, "department_id": s.department_id}
        for s in approved
        for p in s.price_items or []
        if p.get("tipo") == "precio_cliente"
    ]
    total = annual_value(client_prices, metadata)
    service = SERVICE_TYPES.get(metadata.get("service_type") or "", "Servicio B2B")
    lines = [
        f"# Propuesta económica de Brasaland para {metadata.get('client_name') or 'el cliente'}",
        "",
        f"- **Servicio:** {service}",
        f"- **Ubicación:** {metadata.get('location') or 'por confirmar con el cliente'}",
        f"- **Referencia:** {ticket.rfp_id}",
        f"- **Fecha de emisión:** {issued.isoformat()}",
        f"- **Validez de la oferta:** {OFFER_VALIDITY_DAYS} días desde su emisión (hasta {valid_until.isoformat()})",
        "",
        "En Brasaland trabajamos con tres pilares: calidad consistente, experiencia cálida y velocidad de servicio.",
        "",
    ]
    for number, section in enumerate(approved, start=1):
        body = section_body(section.draft_content)
        body = re.sub(r"^## ", f"## {number}. ", body, count=1, flags=re.M)
        lines += [body, ""]
    lines += [
        f"## {len(approved) + 1}. Resumen económico",
        "",
        "| Concepto | Unidad | COP | USD |",
        "| --- | --- | ---: | ---: |",
    ]
    for item in client_prices:
        usd = item.get("usd")
        decimals = 2 if isinstance(usd, float) and usd < 1000 and usd != int(usd) else 0
        lines.append(
            f"| {item['concepto']} | {UNIT_LABELS.get(item.get('unidad'), item.get('unidad'))} | "
            f"{_fmt(item.get('cop'))} | {_fmt(usd, decimals)} |"
        )
    if not client_prices:
        lines.append("| Precio a confirmar según volumen | — | — | — |")
    lines += [
        "",
        (
            f"**Valor anual estimado:** {_fmt(total['cop'])} COP ({_fmt(total['usd'])} USD), según {total['source']}."
            if total["usd"]
            else f"**Valor anual estimado:** {total['source']}."
        ),
        "",
        "## Condiciones",
        "",
        f"- Precios en COP y USD a la tasa de referencia 1 USD = {_fmt(COP_PER_USD)} COP.",
        f"- El montaje o arranque del servicio requiere un mínimo de {MIN_SETUP_BUSINESS_DAYS} días hábiles desde la firma.",
        f"- Esta oferta tiene una validez de {OFFER_VALIDITY_DAYS} días desde su emisión.",
    ]
    content = "\n".join(lines).strip() + "\n"
    return {
        "content": content,
        "sections": [
            {
                "department_id": s.department_id,
                "owner": s.owner,
                "approver": s.approver,
                "approved_at": s.approved_at.isoformat() if s.approved_at else None,
                "iterations": s.iterations,
                "change_rounds": s.change_rounds or 0,
            }
            for s in approved
        ],
        "total_estimated_value": total,
        "checks": final_document_checks(content, metadata),
    }


def final_document_checks(content: str, metadata: dict[str, Any]) -> dict[str, Any]:
    """Guardrail on the consolidated document: the §5 rules hold for the proposal as a whole."""
    return {
        "pilares_marca_faltantes": has_pillars(content),
        "validez_30_dias": has_validity(content),
        "promesas_montaje_bajo_minimo": setup_promises_under_minimum(content),
        "competidores": competitors_in(content, client_name=metadata.get("client_name")),
    }
