"""Evaluators of the proposal sections (Hito 9, Part 2) and the EvaluationResult.

Three independent evaluators run in parallel on each generated section; each
one receives ONLY what it needs:

* readability  the section text. Deterministic: ``py-readability-metrics``
               (Flesch-Kincaid grade) + words and sentence length.
* relevance    the section + the department's workstream from the Part 1
               handoff (key aspects, asks) + the RFP metadata. One model call
               says which key aspects are covered; code decides pass/fail.
* compliance   the section + the BRIEFING §5 rules. The rules are code, not
               the model's opinion: prices in COP and USD, brand pillars,
               no setup/delivery under 10 business days, no competitors,
               30-day validity, CEO approval above 50.000 USD/year. A model
               call only helps to spot restaurant brand names; a name counts
               as a violation only if it is literally in the text.

``build_evaluation_result`` merges the three into the EvaluationResult schema
and writes ``feedback_for_generator``: one concrete, actionable instruction per
failure (which rule, which sentence, what to change).
"""

from __future__ import annotations

import json
import os
import re
import unicodedata
from datetime import datetime, timezone
from typing import Any

from data.pipelines.rfp_intake import conversion, llm
from data.pipelines.rfp_intake.departments import (
    CEO_APPROVAL_THRESHOLD_USD,
    CEO_NAME,
    DEPARTMENTS,
    MIN_SETUP_BUSINESS_DAYS,
    OWNER_DEPARTMENT,
)
from data.pipelines.rfp_intake.grounding import normalize, numbers_in

# Reference exchange rate Marketing sets for proposals (COP per 1 USD).
COP_PER_USD = float(os.getenv("RFP_COP_PER_USD", "4000"))
EXCHANGE_TOLERANCE = 0.10  # a COP/USD pair may differ up to 10 % from the reference rate
OFFER_VALIDITY_DAYS = 30

# ------------------------------------------------------------ readability

MIN_WORDS = 120
MAX_WORDS = 700
MAX_AVG_SENTENCE_WORDS = 28
# Flesch-Kincaid is calibrated for English; Spanish words have more syllables,
# so a clear Spanish business text scores ~4 grades higher. 18 ≈ English 14.
MAX_FK_GRADE = 18.0


def _prose(draft: str) -> str:
    """Text without Markdown tables, headings marks or bullets (what a reader reads as sentences)."""
    lines = [line for line in (draft or "").splitlines() if not line.strip().startswith("|")]
    text = "\n".join(lines)
    text = re.sub(r"^#+\s*", "", text, flags=re.M)
    text = re.sub(r"^\s*[-*]\s+", "", text, flags=re.M)
    return re.sub(r"[*_`]", "", text)


def evaluate_readability(draft: str) -> dict[str, Any]:
    prose = _prose(draft)
    metrics = conversion.readability_metrics(prose)
    words, sentences = metrics["words"], max(metrics["sentences"], 1)
    avg_sentence = round(words / sentences, 1)
    grade = metrics["flesch_kincaid_grade"]
    problems = []
    if words < MIN_WORDS:
        problems.append(f"La sección tiene {words} palabras: desarrolla cada punto hasta al menos {MIN_WORDS}.")
    if words > MAX_WORDS:
        problems.append(f"La sección tiene {words} palabras: resume hasta un máximo de {MAX_WORDS}.")
    if avg_sentence > MAX_AVG_SENTENCE_WORDS:
        problems.append(
            f"Las frases tienen {avg_sentence} palabras de media: divídelas para quedar por debajo de {MAX_AVG_SENTENCE_WORDS}."
        )
    if grade is not None and grade > MAX_FK_GRADE:
        problems.append(
            f"Flesch-Kincaid {grade} (máximo {MAX_FK_GRADE}): usa frases más cortas y palabras más simples."
        )
    return {
        "pass": not problems,
        "score": grade,
        "details": {
            "words": words,
            "sentences": metrics["sentences"],
            "avg_words_per_sentence": avg_sentence,
            "flesch_kincaid_grade": grade,
            "flesch_reading_ease": metrics["flesch_reading_ease"],
            "gunning_fog": metrics["gunning_fog"],
            "thresholds": {
                "min_words": MIN_WORDS,
                "max_words": MAX_WORDS,
                "max_avg_sentence_words": MAX_AVG_SENTENCE_WORDS,
                "max_flesch_kincaid_grade": MAX_FK_GRADE,
            },
            "problems": problems,
        },
    }


# -------------------------------------------------------------- relevance

RELEVANCE_SYSTEM = """Eres el evaluador de PERTINENCIA de las secciones de propuestas de Brasaland.
Recibes la sección redactada por un departamento, los aspectos clave que el análisis de la RFP le \
asignó a ese departamento y los metadatos de la RFP. Tu única tarea es comprobar si la sección \
responde a lo que pide la RFP. No evalúes estilo ni reglas de empresa.

Para CADA aspecto clave de la lista indica si la sección lo trata de forma concreta (no basta con \
nombrarlo). Si un dato falta en la RFP y la sección lo deja «pendiente de confirmar con el cliente», \
el aspecto cuenta como cubierto.

Contradicciones: SOLO cuando la sección afirma un dato del cliente distinto del que dan los metadatos \
(otro cliente, otra ciudad, otro número de ubicaciones, comensales o meses, otra fecha). Un supuesto \
marcado como tal, un precio de Brasaland, una política interna o algo que la RFP no menciona NO son \
contradicciones. Si no hay ninguna, devuelve una lista vacía.

Devuelve este JSON:
{"aspectos": [{"aspecto": "título exacto de la lista", "cubierto": true|false, "comentario": "qué falta"}],
 "contradicciones": [{"frase_seccion": "cita literal", "dato_rfp": "lo que dicen los metadatos"}]}"""

# The model sometimes lists "non-contradictions" with a disclaimer: those do not count.
_NOT_A_CONTRADICTION = re.compile(
    r"no (hay|existe|es una|constituye) (una )?contradicci|no contradice|sin contradicci|es consistente|"
    r"es coherente|supuesto razonable|no se identifican"
)
# Client figures the section may only take from the RFP (BRIEFING §2.3: never invent them).
_CLIENT_FIGURE = re.compile(
    r"(\d[\d.,]*)\s+(comensales|cubiertos|personas|empleados|huespedes|colaboradores|ubicaciones|sedes|"
    r"resorts|propiedades|meses)\b"
)


def evaluate_relevance(draft: str, workstream: dict[str, Any], metadata: dict[str, Any]) -> dict[str, Any]:
    aspects = client_facing_aspects([a for a in workstream.get("key_aspects") or [] if a.get("aspecto")])
    rfp = {
        k: metadata.get(k)
        for k in ("client_name", "location", "service_type", "scope", "volume", "deadline", "budget_range")
    }
    user = (
        "Aspectos clave asignados al departamento (JSON):\n"
        + json.dumps([{"aspecto": a["aspecto"], "detalle": a.get("detalle")} for a in aspects], ensure_ascii=False)
        + "\n\nMetadatos de la RFP (JSON):\n"
        + json.dumps(rfp, ensure_ascii=False, default=str)
        + "\n\nSección a evaluar:\n"
        + llm.document_block(draft, source="seccion")
    )
    answer = llm.chat_json(RELEVANCE_SYSTEM, user, agent=f"relevance:{workstream.get('department_id')}")
    return judge_relevance(answer, aspects, draft, metadata)


CALENDAR_FACTORS = (2, 3, 4, 5, 7, 12, 52)  # days per week, weeks per month, months, weeks per year...


def _lower_plain(text: str) -> str:
    """Lowercase without accents, keeping punctuation ("1.000" must stay one number)."""
    return "".join(c for c in unicodedata.normalize("NFKD", text.lower()) if not unicodedata.combining(c))


def invented_client_figures(draft: str, metadata: dict[str, Any]) -> list[str]:
    """"200 cubiertos por día" when the RFP gives no volume: a client figure the section made up.

    A figure derived from the RFP by a calendar factor counts as known
    ("220 personas, martes y jueves" -> "440 cubiertos por semana").
    """
    known = numbers_in(json.dumps(metadata, ensure_ascii=False, default=str))
    derived = known | {a * f * g for a in known for f in (1, *CALENDAR_FACTORS) for g in (1, *CALENDAR_FACTORS)}
    found = []
    for match in _CLIENT_FIGURE.finditer(_lower_plain(_prose(draft))):
        values = numbers_in(match.group(1))
        if values and not values & derived:
            found.append(match.group(0))
    return list(dict.fromkeys(found))


# Key aspects about Brasaland's internal approval process belong to Part 3 and must not
# appear in the client-facing text, so relevance does not require them.
_INTERNAL_ASPECT = re.compile(r"\bceo\b|aprobacion interna|mariana restrepo")


def client_facing_aspects(aspects: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [a for a in aspects if not _INTERNAL_ASPECT.search(normalize(f"{a.get('aspecto')} {a.get('detalle') or ''}"))]


def judge_relevance(
    answer: dict[str, Any],
    aspects: list[dict[str, Any]],
    draft: str = "",
    metadata: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Every key aspect of the workstream must be covered; contradictions fail it."""
    verdicts = {}
    for item in answer.get("aspectos") or []:
        if isinstance(item, dict) and item.get("aspecto"):
            verdicts[normalize(str(item["aspecto"]))] = item
    missing, comments = [], {}
    for aspect in aspects:
        verdict = verdicts.get(normalize(aspect["aspecto"]))
        # An aspect the evaluator did not report on is not proven covered.
        if verdict is None or not verdict.get("cubierto"):
            missing.append(aspect["aspecto"])
            comments[aspect["aspecto"]] = str((verdict or {}).get("comentario") or aspect.get("detalle") or "").strip()
    contradictions = []
    for item in answer.get("contradicciones") or []:
        if isinstance(item, dict):
            text = f"«{item.get('frase_seccion') or ''}» (la RFP dice: {item.get('dato_rfp') or 'otra cosa'})"
        else:
            text = str(item)
        if text.strip() and not _NOT_A_CONTRADICTION.search(normalize(text)):
            contradictions.append(text.strip())
    for figure in invented_client_figures(draft, metadata or {}):
        contradictions.append(
            f"«{figure}» no está en la RFP: deja la cifra como «pendiente de confirmar con el cliente» "
            "o da precios unitarios sin suponer volúmenes."
        )
    contradictions = contradictions[:5]
    covered = len(aspects) - len(missing)
    return {
        "pass": not missing and not contradictions,
        "missing_aspects": missing,
        "details": {
            "covered": covered,
            "total": len(aspects),
            "coverage": round(covered / len(aspects), 2) if aspects else 1.0,
            "comments": comments,
            "contradictions": contradictions,
        },
    }


# ------------------------------------------------------------- compliance

RULES: dict[str, str] = {
    "precio-cop-usd": "Todo precio debe expresarse en COP y en USD.",
    "pilares-marca": "La propuesta menciona los tres pilares: calidad consistente, experiencia cálida, velocidad de servicio.",
    "montaje-min-10-dias": "Ninguna sección promete montaje/entrega en menos de 10 días hábiles.",
    "sin-competidores": "Ninguna propuesta menciona nombres de competidores.",
    "validez-30-dias": "La propuesta incluye la validez de la oferta: 30 días desde su emisión.",
    "aprobacion-ceo-50k": "Contratos de más de 50.000 USD/año requieren aprobación adicional de la CEO antes del documento final.",
}

# Restaurant chains Brasaland competes with in Colombia and Florida (editable list).
KNOWN_COMPETITORS = (
    "Frisby", "El Corral", "Crepes & Waffles", "Andrés Carne de Res", "Andres Carne de Res", "Kokoriko",
    "Presto", "Texas Roadhouse", "Outback", "Fogo de Chão", "Fogo de Chao", "LongHorn", "Chili's",
    "Applebee's", "Sonny's BBQ", "Famous Dave's", "Pollo Tropical", "Chipotle", "McDonald's", "Burger King",
)

PILLARS = ("calidad consistente", "experiencia calida", "velocidad de servicio")

_WORD_NUMBERS = {
    "un": 1, "una": 1, "uno": 1, "dos": 2, "tres": 3, "cuatro": 4, "cinco": 5, "seis": 6, "siete": 7,
    "ocho": 8, "nueve": 9,
}
_SETUP_WORDS = r"(montaje|monta|entrega|entregar|arranque|arrancar|inicio|iniciar|implementaci\w*|instalaci\w*|puesta en marcha|operativ\w*|despliegue|listo|lista|apertura|habilitar|activaci\w*)"
_SUPPLY_WORDS = (
    r"\b(proveedor\w*|insumos?|pedid\w*|se piden|pedimos|se solicitan|solicitamos|abastec\w*|reposici\w*|compras?|"
    r"empaques?|ingredientes?|materia prima)\b"
)
_DURATION = re.compile(
    r"\b(\d{1,3}|un|una|uno|dos|tres|cuatro|cinco|seis|siete|ocho|nueve)\s+(dias?|semanas?|horas?)(\s+(habiles|calendario|naturales))?\b"
)
_IMMEDIATE = re.compile(r"\b(inmediat\w*|de inmediato|el mismo dia|al dia siguiente|en 24 horas|en 48 horas)\b")
_MONEY = re.compile(r"(\$|\bus\$|\busd\b|\bcop\b|\bpesos\b|\bdolares\b|\bmillones\b)", re.I)
_USD = re.compile(r"(\busd\b|\bus\$|\bdolares\b)", re.I)
_COP = re.compile(r"(\bcop\b|\bpesos\b)", re.I)
_AMOUNT = re.compile(r"\d[\d.,]*\d|\d")


def _sentences(text: str) -> list[str]:
    return [s.strip() for s in re.split(r"(?<=[.!?;])\s+|\n+", text) if s.strip()]


def _business_days(value: int, unit: str, qualifier: str | None) -> float:
    if unit.startswith("semana"):
        return value * 5
    if unit.startswith("hora"):
        return value / 24
    if qualifier in ("calendario", "naturales"):
        return value * 5 / 7
    return value


def setup_promises_under_minimum(draft: str) -> list[str]:
    """Sentences that promise setup/delivery in under 10 business days (§5)."""
    found = []
    for sentence in _sentences(_prose(draft)):
        plain = normalize(sentence)
        # Supplier lead times ("el proveedor entrega en 3 días", "las proteínas se piden con
        # entrega en 48 horas") are internal supply, not a promise to the client.
        if not re.search(_SETUP_WORDS, plain) or re.search(_SUPPLY_WORDS, plain):
            continue
        if _IMMEDIATE.search(plain):
            found.append(sentence)
            continue
        for match in _DURATION.finditer(plain):
            raw = match.group(1)
            value = int(raw) if raw.isdigit() else _WORD_NUMBERS[raw]
            days = _business_days(value, match.group(2), match.group(4))
            before = plain[max(0, match.start() - 25) : match.start()]
            # Only a deadline counts ("en 5 días", "plazo de 7 días", "montaje: 5 días"),
            # not a frequency ("cada 7 días") or a duration of service ("dura 2 horas").
            # normalize() turns "Montaje: 7 días" into "montaje 7 dias": the setup word itself counts.
            is_deadline = re.search(
                r"(\ben|menos de|dentro de|antes de|plazo de|a los|tras|despues de|maximo de|maximo|"
                r"montaje|arranque|entrega|instalacion|implementacion)\s*(unos?\s*)?$",
                before,
            )
            # "mínimo / no menos de / al menos N días" is a floor, not a promise.
            is_floor = re.search(r"(minimo|no menos de|al menos|nunca en menos de|como minimo|desde)\s*(de\s*)?$", before)
            if days < MIN_SETUP_BUSINESS_DAYS and is_deadline and not is_floor:
                found.append(sentence)
                break
    return found


def price_sentences_missing_currency(draft: str, metadata: dict[str, Any] | None = None) -> list[str]:
    """Prose sentences that state a price in only one of COP / USD.

    Amounts that are not Brasaland prices do not count: the client's own budget
    as written in the RFP and the internal 50.000 USD threshold.
    """
    budget = (metadata or {}).get("budget_range") or {}
    not_prices = {float(CEO_APPROVAL_THRESHOLD_USD)} | {
        float(v) for v in (budget.get("minimo"), budget.get("maximo")) if isinstance(v, (int, float))
    }
    missing = []
    for sentence in _sentences(_prose(draft)):
        plain = normalize(sentence)
        if not (_MONEY.search(sentence) or _MONEY.search(plain)) or not _AMOUNT.search(sentence):
            continue
        amounts = {n for n in numbers_in(sentence) if n >= 100}
        if amounts and amounts <= not_prices:
            continue
        has_usd = bool(_USD.search(plain) or "us$" in sentence.lower())
        has_cop = bool(_COP.search(plain))
        if has_usd != has_cop or (not has_usd and "$" in sentence):
            missing.append(sentence)
    return missing


def price_items_problems(prices: list[dict[str, Any]]) -> list[str]:
    problems = []
    for item in prices or []:
        concept = item.get("concepto") or "precio"
        cop, usd = item.get("cop"), item.get("usd")
        if not isinstance(cop, (int, float)) or not isinstance(usd, (int, float)) or cop <= 0 or usd <= 0:
            problems.append(f"«{concept}» no tiene importe en COP y en USD.")
            continue
        # Same amount at the reference rate, allowing 10 % or the rounding of 1 USD.
        gap = abs(cop - usd * COP_PER_USD)
        if gap > max(EXCHANGE_TOLERANCE * cop, COP_PER_USD):
            problems.append(
                f"«{concept}»: {cop:,.0f} COP y {usd:,.0f} USD no son el mismo importe "
                f"(tasa de referencia 1 USD = {COP_PER_USD:,.0f} COP)."
            )
    return problems


def competitors_in(draft: str, extra_names: list[str] | None = None, client_name: str | None = None) -> list[str]:
    plain = normalize(draft)
    client = normalize(client_name or "")
    found = []
    for name in [*KNOWN_COMPETITORS, *(extra_names or [])]:
        key = normalize(name)
        if not key or key in {"brasaland"} or (client and (key in client or client in key)):
            continue
        if re.search(rf"\b{re.escape(key)}\b", plain) and name not in found:
            found.append(name)
    return found


def has_pillars(text: str) -> list[str]:
    """Pillars that are missing from the text (accent and case insensitive)."""
    plain = normalize(text)
    return [p for p in PILLARS if p not in plain]


def has_validity(text: str) -> bool:
    plain = normalize(text)
    return bool(
        re.search(r"validez.{0,80}(30|treinta) dias|(30|treinta) dias.{0,80}(validez|vigencia|valida)|vigencia.{0,80}(30|treinta) dias", plain)
    )


def mentions_pending_approval(text: str) -> bool:
    plain = normalize(text)
    return bool(re.search(r"(sujet\w+|condicionad\w+|pendiente)\s+(a|de)\s+(la\s+)?aprobacion", plain))


def presents_as_final(text: str) -> bool:
    return bool(re.search(r"(oferta|propuesta|precio)s?\s+(en firme|definitiv\w+|aprobad\w+|cerrad\w+)", normalize(text)))


COMPETITOR_SYSTEM = """Lees una sección de una propuesta comercial de Brasaland (restaurantes de carnes a la \
brasa). Lista los nombres de marcas de restaurantes, cadenas de comida o empresas de catering que \
aparecen en el texto y que NO son Brasaland ni el cliente. Copia cada nombre tal como aparece.
Devuelve este JSON: {"marcas": ["..."]}"""


def detect_brand_names(draft: str, client_name: str | None) -> list[str]:
    """Model-assisted list of restaurant brands in the text (a helper, never the judge)."""
    try:
        answer = llm.chat_json(
            COMPETITOR_SYSTEM,
            f"Cliente: {client_name or 'desconocido'}\n\n{llm.document_block(draft, source='seccion')}",
            agent="compliance:brands",
        )
    except Exception:
        return []
    names = [str(n).strip() for n in answer.get("marcas") or [] if str(n).strip()]
    # Only names that are literally in the text count.
    return [n for n in names if normalize(n) and normalize(n) in normalize(draft)]


def evaluate_compliance(
    draft: str,
    prices: list[dict[str, Any]],
    department_id: str,
    metadata: dict[str, Any],
    *,
    brand_names: list[str] | None = None,
) -> dict[str, Any]:
    """BRIEFING §5 rules applicable to this section -> pass / rule_ids / violations."""
    rule_ids = ["precio-cop-usd", "montaje-min-10-dias", "sin-competidores"]
    violations: list[dict[str, str]] = []

    def violate(rule_id: str, detail: str, evidence: str | None = None) -> None:
        violations.append({"rule_id": rule_id, "rule": RULES[rule_id], "detail": detail, "evidence": evidence})

    for sentence in price_sentences_missing_currency(draft, metadata):
        violate("precio-cop-usd", "Precio expresado en una sola moneda: añade el importe en COP y en USD.", sentence)
    for problem in price_items_problems(prices):
        violate("precio-cop-usd", problem)
    for sentence in setup_promises_under_minimum(draft):
        violate(
            "montaje-min-10-dias",
            f"Promete montaje/entrega en menos de {MIN_SETUP_BUSINESS_DAYS} días hábiles: "
            f"cámbialo a {MIN_SETUP_BUSINESS_DAYS} días hábiles o más.",
            sentence,
        )
    for name in competitors_in(draft, brand_names, metadata.get("client_name")):
        violate("sin-competidores", f"Menciona a «{name}»: elimina cualquier referencia a otras marcas.", name)

    # Proposal-level rules live in the section of the ticket owner (always active).
    if department_id == OWNER_DEPARTMENT:
        rule_ids += ["pilares-marca", "validez-30-dias"]
        missing = has_pillars(draft)
        if missing:
            violate("pilares-marca", "Faltan los pilares de marca: " + ", ".join(missing) + ". Menciónalos literalmente.")
        if not has_validity(draft):
            violate("validez-30-dias", f"Indica la validez de la oferta: {OFFER_VALIDITY_DAYS} días desde su emisión.")
    if metadata.get("requires_ceo_approval"):
        rule_ids.append("aprobacion-ceo-50k")
        if presents_as_final(draft):
            violate(
                "aprobacion-ceo-50k",
                f"El contrato supera {CEO_APPROVAL_THRESHOLD_USD:,} USD/año: no lo presentes como oferta en firme o definitiva.",
            )
        if department_id == OWNER_DEPARTMENT and not mentions_pending_approval(draft):
            violate(
                "aprobacion-ceo-50k",
                f"El contrato supera {CEO_APPROVAL_THRESHOLD_USD:,} USD/año: indica que la propuesta está sujeta a "
                "aprobación interna final antes de su emisión definitiva.",
            )
    return {"pass": not violations, "rule_ids": rule_ids, "violations": violations}


# ------------------------------------------------------- EvaluationResult


def build_evaluation_result(
    ticket_id: str,
    department_id: str,
    iteration: int,
    readability: dict[str, Any],
    relevance: dict[str, Any],
    compliance: dict[str, Any],
) -> dict[str, Any]:
    feedback: list[str] = []
    for violation in compliance["violations"]:
        line = f"[{violation['rule_id']}] {violation['detail']}"
        if violation.get("evidence"):
            line += f" Frase: «{violation['evidence'][:160]}»"
        feedback.append(line)
    for aspect in relevance["missing_aspects"]:
        comment = relevance["details"]["comments"].get(aspect)
        feedback.append(f"[pertinencia] Trata de forma concreta «{aspect}»" + (f": {comment}" if comment else "."))
    for contradiction in relevance["details"]["contradictions"]:
        feedback.append(f"[pertinencia] Corrige lo que contradice la RFP: {contradiction}")
    for problem in readability["details"]["problems"]:
        feedback.append(f"[legibilidad] {problem}")
    overall = readability["pass"] and relevance["pass"] and compliance["pass"]
    return {
        "section_id": f"{ticket_id}:{department_id}",
        "department_id": department_id,
        "iteration": iteration,
        "readability": readability,
        "relevance": relevance,
        "compliance": compliance,
        "overall_pass": overall,
        "feedback_for_generator": "" if overall else "\n".join(feedback),
        "evaluated_at": datetime.now(timezone.utc).isoformat(),
    }


def proposal_level_checks(sections: list[dict[str, Any]], metadata: dict[str, Any]) -> dict[str, Any]:
    """Rules that apply to the whole proposal, computed for the Part 3 handoff."""
    text = "\n".join(s.get("draft_content") or "" for s in sections)
    return {
        "pilares_marca_faltantes": has_pillars(text),
        "validez_30_dias": has_validity(text),
        "promesas_montaje_bajo_minimo": [
            {"department_id": s["department_id"], "frase": f}
            for s in sections
            for f in setup_promises_under_minimum(s.get("draft_content") or "")
        ],
        "requires_ceo_approval": metadata.get("requires_ceo_approval"),
        "ceo": CEO_NAME if metadata.get("requires_ceo_approval") else None,
        "estimated_annual_value_usd": metadata.get("estimated_annual_value_usd"),
        "cop_per_usd": COP_PER_USD,
        "owners": {s["department_id"]: DEPARTMENTS[s["department_id"]].owner for s in sections},
    }
