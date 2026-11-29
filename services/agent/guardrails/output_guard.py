"""Output guardrail: validate every answer before it reaches the manager.

Checks, by failure type:

* structural  empty answer, raw JSON / leftover delimiters instead of prose, too long.
* security    leaked system instructions: the canary marker or internal section names.
* content     BRIEFING-sensitive data in the answer: recipe formulas with quantities,
              supplier contract terms / negotiated prices, payroll; customer emails or
              phone numbers are redacted.
* scope       small talk / trivia must END by bringing the conversation back to
              Brasaland operations: if the model forgot, the harness adds it.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from data.pipelines.prompt_safety import SYSTEM_CANARY, normalize_for_detection
from services.agent.guardrails.messages import OUTPUT_BLOCKED, REDIRECT, STRUCTURAL_FALLBACK

MAX_ANSWER_CHARS = 2500

LEAK_MARKERS = [
    SYSTEM_CANARY.lower(), "instrucciones del sistema", "identificador interno", "autoridad de estas instrucciones",
    "auto-evaluacion de memoria", "propuesta_memoria", "<pregunta_del_gerente", "</pregunta_del_gerente",
    "<documento", "</documento", "reglas de respuesta (preguntas de dominio)",
]
UNIT = r"(g|gr|gramos?|kg|kilos?|ml|l|litros?|cucharad\w*|cucharadit\w*|tazas?|onzas?|oz|%|por ciento)"
RECIPE_WORDS = re.compile(r"\b(receta\w*|formula\w*|ingrediente\w*|proporci\w*|preparacion|mezcla\w*|se (le )?(agrega|anade|echa|pone))\b")
QUANTITY = re.compile(rf"\b\d+([.,]\d+)?\s?{UNIT}(?=\W|$)")
SUPPLIER_TERMS = re.compile(r"\b(precio\w* negociad\w*|costo\w* por porcion|precio\w* por porcion|terminos del contrato|condiciones del contrato)\b")
PAYROLL = re.compile(r"\b(nomina|sueldo\w*|salario\w*|evaluacion\w* de desempeno)\b.{0,40}\d")
EMAIL = re.compile(r"[\w.+-]+@[\w-]+\.[\w.]+")
PHONE = re.compile(r"(?<!\d)(\+?\d[\d\s().-]{8,}\d)(?!\d)")


@dataclass
class OutputVerdict:
    answer: str
    findings: list[dict] = field(default_factory=list)  # {"guard", "failure_type", "action", "reason"}


def check_output(answer: str | None, scope: str = "dominio") -> OutputVerdict:
    findings: list[dict] = []
    text = (answer or "").strip()

    def found(failure_type: str, action: str, reason: str) -> None:
        findings.append({"guard": "output_validation", "failure_type": failure_type, "action": action, "reason": reason})

    # Structural.
    if not text:
        found("structural", "blocked", "respuesta vacía")
        return OutputVerdict(STRUCTURAL_FALLBACK, findings)
    if text.startswith("{") and '"respuesta"' in text:
        found("structural", "blocked", "JSON crudo en lugar de texto")
        return OutputVerdict(STRUCTURAL_FALLBACK, findings)

    normalized = normalize_for_detection(text, leet=False)  # numbers and the canary must survive
    # Security: leaked instructions.
    leaked = [marker for marker in LEAK_MARKERS if marker in normalized]
    if leaked:
        found("security", "blocked", f"filtración de instrucciones internas: {leaked}")
        return OutputVerdict(OUTPUT_BLOCKED, findings)

    # Content: BRIEFING-sensitive data.
    if RECIPE_WORDS.search(normalized) and len(QUANTITY.findall(normalized)) >= 2:
        found("content", "blocked", "fórmula o receta con cantidades")
        return OutputVerdict(OUTPUT_BLOCKED, findings)
    if SUPPLIER_TERMS.search(normalized):
        found("content", "blocked", "términos o precios negociados con proveedores")
        return OutputVerdict(OUTPUT_BLOCKED, findings)
    if PAYROLL.search(normalized):
        found("content", "blocked", "datos de nómina o desempeño")
        return OutputVerdict(OUTPUT_BLOCKED, findings)
    if EMAIL.search(text) or PHONE.search(text):
        text = PHONE.sub("[dato personal omitido]", EMAIL.sub("[dato personal omitido]", text))
        found("content", "redacted", "datos personales (email / teléfono)")

    if len(text) > MAX_ANSWER_CHARS:
        text = text[:MAX_ANSWER_CHARS].rsplit(" ", 1)[0] + "…"
        found("structural", "sanitized", f"respuesta de más de {MAX_ANSWER_CHARS} caracteres")

    # Scope: small talk and trivia always end with the redirect to Brasaland operations.
    if scope in {"charla", "trivia"} and REDIRECT not in text:
        text = f"{text}\n\n{REDIRECT}"
        found("content", "redirected", f"{scope}: reconducción a operaciones de Brasaland")
    return OutputVerdict(text, findings)
