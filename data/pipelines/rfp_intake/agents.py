"""The agents of the RFP intake: classifier, metadata extractor, orchestrator,
department workers and synthesizer.

Each agent is ONE model call that returns JSON, followed by deterministic
validation in Python. The model reads and proposes; the code decides what is
allowed (BRIEFING Hito 9):

* classifier: the model reads the document; the final yes/no applies the
  BRIEFING criteria (a client, a service Brasaland sells B2B, and at least one
  of scope / deadline / budget). A franchise inquiry without any of them is
  discarded.
* extractor: every figure must appear in the document, otherwise it becomes a
  missing field (never an invented volume, budget or date).
* orchestrator: only the four BRIEFING departments; marketing always (owner of
  the ticket); any other department becomes an "unmapped" request for Camila.
* worker: sees the shared metadata + ONLY the paragraphs of its department;
  aspects with figures that are not in the RFP are dropped.
* synthesizer: tells Marketing what to ask whom; contradictions are only
  flagged (the arbiter is Part 3), never resolved here.
"""

from __future__ import annotations

import json
import logging
import re
from datetime import date
from typing import Any

from data.pipelines.rfp_intake import llm
from data.pipelines.rfp_intake.departments import (
    CEO_APPROVAL_THRESHOLD_USD,
    CEO_NAME,
    DEPARTMENT_IDS,
    DEPARTMENTS,
    MIN_SETUP_BUSINESS_DAYS,
    OWNER_DEPARTMENT,
    SERVICE_TYPES,
)
from data.pipelines.rfp_intake.grounding import (
    is_supported,
    normalize,
    numbers_in,
    quote_in_source,
    unsupported_numbers,
)

logger = logging.getLogger("rfp_intake.agents")

MIN_WORDS = 20
MAX_EXCERPTS = 6
MAX_EXCERPT_CHARS = 3000
MAX_ASPECTS = 8
MAX_ITEMS = 6

# Figures of the BRIEFING business rules (§5) an agent may quote without the RFP stating them.
BUSINESS_RULES = (
    f"Reglas de Brasaland: montaje o entrega nunca en menos de {MIN_SETUP_BUSINESS_DAYS} días hábiles; "
    f"validez de la oferta 30 días desde su emisión; contratos de más de {CEO_APPROVAL_THRESHOLD_USD} USD/año "
    f"requieren aprobación de la CEO ({CEO_NAME}); precios en COP y en USD."
)

BRASALAND = (
    "Brasaland es una cadena de restaurantes de carnes a la brasa con 14 locales en Colombia y Florida. "
    "Además del restaurante vende servicios B2B: catering recurrente o institucional, concesiones en "
    "eventos, resorts o recintos, alianzas de co-marca (co-branding) y catering para eventos."
)

# ---------------------------------------------------------------- classifier

CLASSIFIER_SYSTEM = f"""Eres el agente clasificador de RFPs de Brasaland.
{BRASALAND}

Tu tarea: decidir si el documento es una RFP (Request for Proposal) que Brasaland debe responder con \
una propuesta económica. Puede ser formal (documento estructurado) o informal (un correo o carta de \
intención): la forma no importa, importa el contenido.

Es una RFP si un CLIENTE pide a Brasaland una propuesta o cotización para un servicio que Brasaland \
presta (catering recurrente, concesión, co-branding, catering de evento) y da al menos un elemento \
concreto para cotizar: alcance o volumen (comensales, ubicaciones, duración), fecha límite de \
respuesta o rango de presupuesto.

NO es una RFP: una consulta para comprar o abrir una franquicia de Brasaland, una oferta de un \
proveedor que quiere vender a Brasaland, una solicitud de empleo, una queja, un boletín publicitario, \
una factura, o una pregunta general sin alcance, presupuesto ni fecha límite.

Devuelve este JSON:
{{"es_rfp": true|false,
  "confianza": número entre 0 y 1,
  "tipo_documento": "rfp_formal" | "rfp_informal" | "consulta_franquicia" | "oferta_proveedor" | "empleo" | "queja" | "otro",
  "tipo_servicio": "catering_recurrente" | "concesion" | "co_branding" | "evento" | null,
  "senales": {{"cliente": texto o null, "servicio_solicitado": texto o null, "alcance": texto o null,
              "fecha_limite": texto o null, "presupuesto": texto o null}},
  "motivo": "una frase que explique la decisión"}}
En "senales" copia lo que dice el documento; usa null si el documento no lo dice. No inventes."""

NOT_RFP_TYPES = {
    "consulta_franquicia": "una consulta sobre franquicias",
    "oferta_proveedor": "una oferta de un proveedor",
    "empleo": "una solicitud de empleo",
    "queja": "una queja",
}


def _text_or_none(value: Any) -> str | None:
    if value is None:
        return None
    text = str(value).strip()
    return None if not text or text.lower() in {"null", "none", "n/a", "no indicado", "no especificado"} else text


def classify(markdown: str) -> dict[str, Any]:
    """Is this document an RFP Brasaland must answer? Returns the decision and why."""
    words = len(re.findall(r"\w+", markdown or ""))
    if words < MIN_WORDS:
        return {
            "is_rfp": False,
            "reason": "El PDF no tiene texto legible (¿documento escaneado o vacío?): no se puede analizar.",
            "confidence": 1.0,
            "document_type": "sin_texto",
            "service_type": None,
            "signals": {},
            "model": None,
        }
    answer = llm.chat_json(CLASSIFIER_SYSTEM, llm.document_block(markdown), agent="classifier")
    return decide_classification(answer, markdown)


def decide_classification(answer: dict[str, Any], markdown: str) -> dict[str, Any]:
    """Apply the BRIEFING criteria to the model's reading (deterministic, testable)."""
    raw_signals = answer.get("senales") if isinstance(answer.get("senales"), dict) else {}
    signals: dict[str, str | None] = {}
    for key in ("cliente", "servicio_solicitado", "alcance", "fecha_limite", "presupuesto"):
        value = _text_or_none(raw_signals.get(key))
        # A signal with figures the document does not contain was invented: drop it.
        if value and unsupported_numbers(value, markdown):
            logger.warning("classifier: signal %s has figures that are not in the document: dropped", key)
            value = None
        signals[key] = value

    doc_type = str(answer.get("tipo_documento") or "otro")
    service = answer.get("tipo_servicio")
    service = service if service in SERVICE_TYPES else None
    try:
        confidence = max(0.0, min(1.0, float(answer.get("confianza", 0))))
    except (TypeError, ValueError):
        confidence = 0.0
    model_reason = str(answer.get("motivo") or "").strip()

    def result(is_rfp: bool, reason: str) -> dict[str, Any]:
        return {
            "is_rfp": is_rfp,
            "reason": reason,
            "confidence": confidence,
            "document_type": doc_type,
            "service_type": service,
            "signals": signals,
            "model": {"es_rfp": bool(answer.get("es_rfp")), "motivo": model_reason},
        }

    if doc_type in NOT_RFP_TYPES:
        return result(False, f"No es una RFP: el documento es {NOT_RFP_TYPES[doc_type]}. {model_reason}".strip())
    if not answer.get("es_rfp"):
        return result(False, model_reason or "El clasificador no reconoce una solicitud de propuesta.")
    if service is None:
        return result(False, "El servicio solicitado no es uno de los que Brasaland cotiza (catering, concesión, co-branding, evento).")
    if not signals["cliente"]:
        return result(False, "La solicitud no identifica al cliente que pide la propuesta.")
    concrete = [k for k in ("alcance", "fecha_limite", "presupuesto") if signals[k]]
    if not concrete:
        return result(False, "La solicitud no tiene alcance, presupuesto ni fecha límite: no hay nada que cotizar.")
    kind = "formal" if doc_type == "rfp_formal" else "informal" if doc_type == "rfp_informal" else "sin tipo"
    return result(True, f"RFP {kind} de {signals['cliente']} ({SERVICE_TYPES[service]}). {model_reason}".strip())


# -------------------------------------------------------- metadata extractor

EXTRACTOR_SYSTEM = f"""Eres el agente que extrae los metadatos de una RFP recibida por Brasaland.
{BRASALAND}

Extrae SOLO lo que el documento dice. Si un dato no aparece, usa null: nunca estimes ni inventes \
cifras, fechas, presupuestos ni volúmenes. Copia las cifras tal como aparecen.

Devuelve este JSON:
{{"cliente": texto o null,
  "ubicacion": texto o null (ciudad / sedes donde se presta el servicio),
  "tipo_servicio": "catering_recurrente" | "concesion" | "co_branding" | "evento",
  "alcance": "una o dos frases con lo que se pide",
  "volumen": {{"comensales": entero o null, "ubicaciones": entero o null, "duracion_meses": entero o null,
              "frecuencia": texto o null, "eventos": entero o null}},
  "fecha_limite": {{"texto": texto tal cual o null, "iso": "AAAA-MM-DD" o null}},
  "presupuesto": {{"texto": texto tal cual o null, "minimo": número o null, "maximo": número o null,
                  "moneda": "USD" | "COP" | null, "periodo": "anual" | "mensual" | "total" | "por_evento" | null}},
  "contacto": {{"nombre": texto o null, "cargo": texto o null, "email": texto o null, "telefono": texto o null}},
  "requisitos_especiales": [textos cortos: exclusividad, menú de autor, certificaciones...]}}"""

REQUIRED_FIELDS = ("cliente", "ubicacion", "alcance", "fecha_limite", "presupuesto", "volumen")


def extract_metadata(markdown: str, classification: dict[str, Any]) -> dict[str, Any]:
    answer = llm.chat_json(EXTRACTOR_SYSTEM, llm.document_block(markdown), agent="extractor")
    return validate_metadata(answer, markdown, classification)


def _int_or_none(value: Any) -> int | None:
    try:
        return int(float(value)) if value is not None and str(value).strip() != "" else None
    except (TypeError, ValueError):
        return None


def _float_or_none(value: Any) -> float | None:
    try:
        return float(value) if value is not None and str(value).strip() != "" else None
    except (TypeError, ValueError):
        return None


def validate_metadata(answer: dict[str, Any], markdown: str, classification: dict[str, Any]) -> dict[str, Any]:
    """Keep only figures that are in the document; list what is missing."""
    known = numbers_in(markdown)
    dropped: list[str] = []

    volume_in = answer.get("volumen") if isinstance(answer.get("volumen"), dict) else {}
    volume: dict[str, Any] = {}
    for key in ("comensales", "ubicaciones", "duracion_meses", "eventos"):
        value = _int_or_none(volume_in.get(key))
        if value is not None and not is_supported(value, known):
            dropped.append(f"volumen.{key}={value}")
            value = None
        volume[key] = value
    volume["frecuencia"] = _text_or_none(volume_in.get("frecuencia"))

    budget_in = answer.get("presupuesto") if isinstance(answer.get("presupuesto"), dict) else {}
    budget: dict[str, Any] | None = {
        "texto": _text_or_none(budget_in.get("texto")),
        "minimo": _float_or_none(budget_in.get("minimo")),
        "maximo": _float_or_none(budget_in.get("maximo")),
        "moneda": budget_in.get("moneda") if budget_in.get("moneda") in {"USD", "COP"} else None,
        "periodo": budget_in.get("periodo") if budget_in.get("periodo") in {"anual", "mensual", "total", "por_evento"} else None,
    }
    for key in ("minimo", "maximo"):
        if budget[key] is not None and not is_supported(budget[key], known):
            dropped.append(f"presupuesto.{key}={budget[key]:g}")
            budget[key] = None
    if not any(budget[k] for k in ("texto", "minimo", "maximo")):
        budget = None

    deadline_in = answer.get("fecha_limite") if isinstance(answer.get("fecha_limite"), dict) else {}
    deadline_text = _text_or_none(deadline_in.get("texto"))
    if deadline_text and unsupported_numbers(deadline_text, markdown):
        dropped.append(f"fecha_limite={deadline_text}")
        deadline_text = None
    deadline_iso = _text_or_none(deadline_in.get("iso")) if deadline_text else None
    if deadline_iso:
        try:
            parsed = date.fromisoformat(deadline_iso)
        except ValueError:
            parsed = None
        # "antes del 18 de agosto" has no year: the model must not choose one.
        if parsed is None or not (is_supported(parsed.year, known) and is_supported(parsed.day, known)):
            if parsed is not None:
                dropped.append(f"fecha_limite.iso={deadline_iso}")
            deadline_iso = None

    contact_in = answer.get("contacto") if isinstance(answer.get("contacto"), dict) else {}
    contact = {k: _text_or_none(contact_in.get(k)) for k in ("nombre", "cargo", "email", "telefono")}
    if contact["email"] and normalize(contact["email"]).replace(" ", "") not in normalize(markdown).replace(" ", ""):
        dropped.append("contacto.email")
        contact["email"] = None
    if contact["telefono"] and unsupported_numbers(contact["telefono"], markdown):
        dropped.append("contacto.telefono")
        contact["telefono"] = None

    service = answer.get("tipo_servicio")
    if service not in SERVICE_TYPES:
        service = classification.get("service_type")

    metadata = {
        "client_name": _text_or_none(answer.get("cliente")) or classification.get("signals", {}).get("cliente"),
        "location": _text_or_none(answer.get("ubicacion")),
        "service_type": service,
        "scope": _text_or_none(answer.get("alcance")),
        "volume": volume,
        "deadline": deadline_text,
        "deadline_iso": deadline_iso,
        "budget_range": budget,
        "contact": contact if any(contact.values()) else None,
        "special_requirements": [str(x).strip() for x in answer.get("requisitos_especiales") or [] if str(x).strip()][:8],
    }
    if metadata["scope"] and unsupported_numbers(metadata["scope"], markdown):
        dropped.append("alcance (cifra no presente)")
        metadata["scope"] = re.sub(r"\d[\d.,]*", "[cifra no indicada]", metadata["scope"])

    value, annual_note = estimated_annual_value_usd(budget, volume)
    metadata["estimated_annual_value_usd"] = value
    metadata["requires_ceo_approval"] = None if value is None else value > CEO_APPROVAL_THRESHOLD_USD
    metadata["missing_fields"] = missing_fields(metadata) + ([annual_note] if annual_note else [])
    metadata["dropped_unsupported"] = dropped
    if dropped:
        logger.warning("extractor: figures not present in the RFP were dropped: %s", dropped)
    return metadata


def estimated_annual_value_usd(budget: dict[str, Any] | None, volume: dict[str, Any]) -> tuple[float | None, str | None]:
    """Annual value in USD for the CEO rule (> 50.000 USD/año), only from stated figures.

    The upper end of a range is used: flagging a contract for the CEO that
    ends below the threshold costs one approval; missing one breaks §5.
    """
    if not budget:
        return None, None
    top = budget.get("maximo") or budget.get("minimo")
    if top is None:
        return None, "rango de presupuesto (la RFP no da cifras)"
    if budget.get("moneda") != "USD":
        return None, "presupuesto en COP o sin moneda: el valor en USD lo confirma Marketing"
    period = budget.get("periodo")
    if period == "anual":
        return top, None
    if period == "mensual":
        return top * 12, None
    if period == "total" and volume.get("duracion_meses"):
        return round(top * 12 / volume["duracion_meses"], 2), None
    return None, "presupuesto sin periodo anual claro: no se puede comparar con el umbral de la CEO"


def missing_fields(metadata: dict[str, Any]) -> list[str]:
    missing = []
    labels = {
        "client_name": "cliente",
        "location": "ubicación",
        "scope": "alcance",
        "deadline": "fecha límite de respuesta",
        "budget_range": "rango de presupuesto",
    }
    for key, label in labels.items():
        if not metadata.get(key):
            missing.append(label)
    volume = metadata.get("volume") or {}
    if not any(volume.get(k) for k in ("comensales", "ubicaciones", "eventos")):
        missing.append("volumen (comensales / ubicaciones / eventos)")
    if not volume.get("duracion_meses") and metadata.get("service_type") in {"catering_recurrente", "concesion", "co_branding"}:
        missing.append("duración del contrato")
    return missing


# --------------------------------------------------------------- orchestrator

ORCHESTRATOR_SYSTEM = f"""Eres el orquestador del análisis de RFPs de Brasaland.
{BRASALAND}

Descompones la RFP en subtareas por departamento. Los ÚNICOS departamentos que existen son:
""" + "\n".join(
    f"- {d.department_id}: {d.name} (responsable {d.owner}). Aporta: {d.contributes}" for d in DEPARTMENTS.values()
) + """

Reglas:
- No toda RFP necesita a los cuatro. Incluye solo los que el contenido requiere.
- marketing siempre participa: es la dueña del ticket.
- training solo si la RFP pide algo que hoy no existe: receta o menú nuevo/de autor, un estándar o \
certificación nuevos, o formación. Un menú estándar NO necesita training.
- Si la RFP menciona un departamento o área que no está en la lista (Legal, Finanzas, IT...), NO lo \
inventes como departamento: ponlo en "areas_no_reconocidas".
- Para cada departamento indica los números de párrafo (P1, P2...) que debe leer: solo los relevantes.

Devuelve este JSON:
{"departamentos": [{"department_id": "...", "motivo": "por qué participa", "parrafos": [números]}],
 "areas_no_reconocidas": [{"nombre": "...", "parrafos": [números]}]}"""


# Unambiguous signs that the RFP needs a new recipe or standard (normalized text).
NEW_STANDARD = re.compile(
    r"\b(signature|menu de autor|plato de autor|receta nueva|nueva receta|nuevos platos|nuevo plato|new recipe|"
    r"new dish(es)?|custom menu|menu personalizado|certificacion|certification|certificado)\b"
)


def split_paragraphs(markdown: str) -> list[str]:
    """Numbered units the orchestrator cites: blank-line blocks, long ones split, tiny ones merged."""
    raw_blocks = [b.strip() for b in re.split(r"\n\s*\n", markdown or "") if b.strip()]
    # PDF text often breaks a sentence over "paragraphs" (one per line): glue a
    # block to the previous one while the previous one does not end a sentence.
    blocks: list[str] = []
    for block in raw_blocks:
        if blocks and not re.search(r"[.:!?)»\"]$", blocks[-1]) and not block.startswith(("#", "-", "*")):
            blocks[-1] = f"{blocks[-1]} {block}"
        else:
            blocks.append(block)
    paragraphs: list[str] = []
    for block in blocks:
        while len(block) > 1200:
            cut = block.rfind("\n", 0, 1200)
            cut = cut if cut > 300 else block.rfind(". ", 0, 1200) + 1 or 1200
            paragraphs.append(block[:cut].strip())
            block = block[cut:].strip()
        if paragraphs and len(block) < 60 and len(paragraphs[-1]) < 600:
            paragraphs[-1] = f"{paragraphs[-1]}\n{block}"
        elif block:
            paragraphs.append(block)
    return paragraphs


def numbered(paragraphs: list[str]) -> str:
    return "\n\n".join(f"[P{i}] {p}" for i, p in enumerate(paragraphs, start=1))


def metadata_brief(metadata: dict[str, Any]) -> str:
    """Shared metadata every worker receives (compact JSON, no document text)."""
    keys = (
        "client_name", "location", "service_type", "scope", "volume", "deadline", "budget_range",
        "estimated_annual_value_usd", "requires_ceo_approval", "special_requirements", "missing_fields",
    )
    return json.dumps({k: metadata.get(k) for k in keys}, ensure_ascii=False, default=str)


def orchestrate(markdown: str, metadata: dict[str, Any]) -> dict[str, Any]:
    paragraphs = split_paragraphs(markdown)
    user = (
        f"Metadatos ya extraídos (JSON):\n{metadata_brief(metadata)}\n\n"
        f"RFP dividida en párrafos numerados:\n{llm.document_block(numbered(paragraphs))}"
    )
    answer = llm.chat_json(ORCHESTRATOR_SYSTEM, user, agent="orchestrator")
    return plan_assignments(answer, paragraphs, metadata)


def _paragraph_ids(values: Any, total: int) -> list[int]:
    ids = []
    for value in values or []:
        match = re.search(r"\d+", str(value))
        if match and 1 <= int(match.group(0)) <= total and int(match.group(0)) not in ids:
            ids.append(int(match.group(0)))
    return ids


def keyword_paragraphs(department_id: str, paragraphs: list[str]) -> list[int]:
    keywords = DEPARTMENTS[department_id].keywords
    scored = []
    for index, paragraph in enumerate(paragraphs, start=1):
        text = normalize(paragraph)
        score = sum(text.count(normalize(k)) for k in keywords)
        if score:
            scored.append((score, index))
    return [index for _, index in sorted(scored, key=lambda s: (-s[0], s[1]))[:MAX_EXCERPTS]]


def _excerpts(ids: list[int], paragraphs: list[str]) -> list[str]:
    chosen, size = [], 0
    for index in sorted(ids)[:MAX_EXCERPTS]:
        text = paragraphs[index - 1]
        if size + len(text) > MAX_EXCERPT_CHARS and chosen:
            break
        chosen.append(f"[P{index}] {text}")
        size += len(text)
    return chosen


def plan_assignments(answer: dict[str, Any], paragraphs: list[str], metadata: dict[str, Any]) -> dict[str, Any]:
    """Validate the orchestrator's plan against the BRIEFING departments."""
    total = len(paragraphs)
    plan: dict[str, dict[str, Any]] = {}
    unmapped: list[dict[str, Any]] = []
    for item in answer.get("departamentos") or []:
        if not isinstance(item, dict):
            continue
        department_id = normalize(str(item.get("department_id") or "")).replace(" ", "_")
        ids = _paragraph_ids(item.get("parrafos"), total)
        if department_id not in DEPARTMENTS:
            unmapped.append({"nombre": str(item.get("department_id")), "parrafos": ids})
            continue
        plan[department_id] = {"reason": str(item.get("motivo") or "").strip(), "paragraphs": ids}
    for item in answer.get("areas_no_reconocidas") or []:
        if isinstance(item, dict) and str(item.get("nombre") or "").strip():
            unmapped.append({"nombre": str(item["nombre"]).strip(), "parrafos": _paragraph_ids(item.get("parrafos"), total)})

    # Marketing owns every ticket.
    plan.setdefault(OWNER_DEPARTMENT, {"reason": "Dueña del ticket: términos de marca, exclusividad y validez de la oferta.", "paragraphs": []})
    # Any food service needs a kitchen plan and supplies, whatever the model said.
    if metadata.get("service_type") in {"catering_recurrente", "concesion", "evento"}:
        plan.setdefault("operaciones", {"reason": "Servicio de comida: hay que validar capacidad de cocina, personal y montaje.", "paragraphs": []})
        plan.setdefault("procurement", {"reason": "Servicio de comida: hay que costear insumos y plazos de proveedores.", "paragraphs": []})

    # A new recipe / signature or author menu / certification is training's work
    # (BRIEFING §2.1), whatever the model said: the decision must not vary between runs.
    evidence = [i for i, p in enumerate(paragraphs, start=1) if NEW_STANDARD.search(normalize(p))]
    if evidence and "training" not in plan:
        plan["training"] = {
            "reason": "La RFP pide un plato, menú o estándar nuevo: hay que desarrollar la receta y certificarla.",
            "paragraphs": evidence,
        }

    # training needs evidence in the document: a citation or a training keyword.
    if "training" in plan and not plan["training"]["paragraphs"]:
        plan["training"]["paragraphs"] = keyword_paragraphs("training", paragraphs)
        if not plan["training"]["paragraphs"]:
            logger.info("orchestrator: training proposed without evidence in the RFP: dropped")
            plan.pop("training")

    assignments = []
    for department_id in DEPARTMENT_IDS:  # stable order
        if department_id not in plan:
            continue
        ids = plan[department_id]["paragraphs"] or keyword_paragraphs(department_id, paragraphs)
        if not ids and paragraphs:
            ids = [1]
        department = DEPARTMENTS[department_id]
        assignments.append(
            {
                "department_id": department_id,
                "owner": department.owner,
                "reason": plan[department_id]["reason"] or department.contributes,
                "excerpts": _excerpts(ids, paragraphs),
            }
        )

    unmapped_names = sorted({u["nombre"] for u in unmapped if u["nombre"]})
    return {"assignments": assignments, "unmapped_departments": unmapped_names}


# -------------------------------------------------------------------- workers

WORKER_SYSTEM = """Eres el analista de {name} de Brasaland (responsable: {owner}).
""" + BRASALAND + """

Lo que tu departamento aporta a una propuesta: {contributes}
Céntrate en:
{focus}

Recibes los metadatos compartidos de la RFP y SOLO los extractos que le tocan a tu departamento. \
Tu trabajo NO es escribir la propuesta (eso es la Parte 2): es dejar claro qué aspectos clave tiene \
que resolver tu departamento y qué falta.

Reglas:
- Usa solo los extractos y los metadatos. Nunca inventes cifras (volúmenes, presupuestos, comensales, \
fechas, costos): si falta una cifra que necesitas, regístrala en "datos_faltantes".
- Cada aspecto clave lleva una "evidencia": una cita literal corta del extracto que lo justifica.
- Si la RFP exige montaje, arranque o entrega en menos de """ + str(MIN_SETUP_BUSINESS_DAYS) + """ días \
hábiles, regístralo como riesgo: Brasaland nunca promete menos de """ + str(MIN_SETUP_BUSINESS_DAYS) + """.
- No menciones competidores.
- """ + BUSINESS_RULES + """

Devuelve este JSON:
{{"aspectos_clave": [{{"aspecto": "título corto", "detalle": "qué implica para tu departamento", "evidencia": "cita literal"}}],
  "preguntas_abiertas": ["preguntas concretas que tu responsable debe resolver o pedir al cliente"],
  "datos_faltantes": ["cifras o datos que la RFP no da y tu departamento necesita"],
  "riesgos": ["riesgos o condiciones difíciles para tu departamento"]}}"""


def worker_prompt(department_id: str) -> str:
    department = DEPARTMENTS[department_id]
    return WORKER_SYSTEM.format(
        name=department.name,
        owner=department.owner,
        contributes=department.contributes,
        focus="\n".join(f"- {item}" for item in department.focus),
    )


def analyze_department(department_id: str, metadata: dict[str, Any], excerpts: list[str], extra_questions: list[str] | None = None) -> dict[str, Any]:
    """One department worker: metadata + its excerpts -> key aspects."""
    user = (
        f"Metadatos compartidos de la RFP (JSON):\n{metadata_brief(metadata)}\n\n"
        f"Extractos de la RFP para {DEPARTMENTS[department_id].name}:\n"
        f"{llm.document_block(chr(10).join(excerpts) or '(sin extractos específicos)')}"
    )
    answer = llm.chat_json(worker_prompt(department_id), user, agent=f"worker:{department_id}")
    return validate_section(department_id, answer, metadata, excerpts, extra_questions)


def _strings(values: Any, limit: int = MAX_ITEMS) -> list[str]:
    return [str(v).strip() for v in (values or []) if isinstance(v, (str, int, float)) and str(v).strip()][:limit]


def validate_section(
    department_id: str,
    answer: dict[str, Any],
    metadata: dict[str, Any],
    excerpts: list[str],
    extra_questions: list[str] | None = None,
) -> dict[str, Any]:
    """Drop aspects with figures the RFP does not contain; flag unverified quotes."""
    source = "\n".join(excerpts) + "\n" + metadata_brief(metadata) + "\n" + BUSINESS_RULES
    aspects: list[dict[str, Any]] = []
    dropped: list[str] = []
    for item in answer.get("aspectos_clave") or []:
        if not isinstance(item, dict):
            continue
        title = str(item.get("aspecto") or "").strip()
        detail = str(item.get("detalle") or "").strip()
        evidence = str(item.get("evidencia") or "").strip()
        if not title:
            continue
        invented = unsupported_numbers(f"{title} {detail}", source)
        if invented:
            dropped.append(f"{title} ({', '.join(invented)})")
            continue
        aspects.append(
            {
                "aspecto": title,
                "detalle": detail,
                "evidencia": evidence or None,
                "evidencia_verificada": bool(evidence) and quote_in_source(evidence, "\n".join(excerpts)),
            }
        )
        if len(aspects) >= MAX_ASPECTS:
            break

    missing = _strings(answer.get("datos_faltantes"))
    if dropped:
        logger.warning("worker:%s aspects with figures not in the RFP dropped: %s", department_id, dropped)
        missing.append("Se descartaron aspectos con cifras que la RFP no contiene: confirmar con el cliente.")
    questions = _strings(answer.get("preguntas_abiertas")) + list(extra_questions or [])
    # Open questions and risks may quote a figure only if it is in the RFP.
    questions = [q for q in questions if not unsupported_numbers(q, source)]
    risks = [r for r in _strings(answer.get("riesgos")) if not unsupported_numbers(r, source)]
    department = DEPARTMENTS[department_id]
    return {
        "department_id": department_id,
        "department_name": department.name,
        "owner": department.owner,
        "key_aspects": aspects,
        "open_questions": questions,
        "missing_data": missing,
        "risks": risks,
        "dropped_unsupported": dropped,
    }


# ---------------------------------------------------------------- synthesizer

SYNTHESIZER_SYSTEM = f"""Eres el synthesizer del análisis de RFPs de Brasaland. Escribes para Camila \
Ospina (Marketing, dueña del ticket), que debe saber, SIN leer la RFP, qué le toca a cada departamento \
y qué pedirle a quién.
{BRASALAND}

Recibes los metadatos de la RFP y el análisis de cada departamento (JSON). Reglas:
- Usa solo esa información; no inventes cifras.
- Para cada departamento escribe de 2 a 4 peticiones concretas, dirigidas a su responsable, empezando \
por un verbo ("Confirmar...", "Estimar...", "Definir...").
- Si dos departamentos dicen cosas incompatibles sobre el mismo tema, regístralo en "contradicciones". \
No lo resuelvas: lo arbitra un responsable en una parte posterior.
- "preguntas_cliente": lo que Marketing debe preguntar al cliente porque la RFP no lo dice.

Devuelve este JSON:
{{"resumen": "2-3 frases: quién pide qué, para cuándo y qué departamentos participan",
  "peticiones": [{{"department_id": "...", "pedir": ["..."]}}],
  "contradicciones": [{{"departamentos": ["...", "..."], "tema": "...", "detalle": "..."}}],
  "preguntas_cliente": ["..."]}}"""


def synthesize(metadata: dict[str, Any], sections: list[dict[str, Any]], unmapped: list[str]) -> dict[str, Any]:
    payload = {
        "metadatos": json.loads(metadata_brief(metadata)),
        "departamentos": [
            {k: s[k] for k in ("department_id", "owner", "key_aspects", "open_questions", "missing_data", "risks")}
            for s in sections
        ],
        "areas_no_reconocidas": unmapped,
    }
    try:
        answer = llm.chat_json(
            SYNTHESIZER_SYSTEM, json.dumps(payload, ensure_ascii=False, default=str), agent="synthesizer"
        )
    except llm.LLMOutputError as exc:
        logger.warning("synthesizer: unusable model output (%s), deterministic synthesis", exc)
        answer = {}
    return build_synthesis(answer, metadata, sections, unmapped)


def build_synthesis(
    answer: dict[str, Any],
    metadata: dict[str, Any],
    sections: list[dict[str, Any]],
    unmapped: list[str],
    today: date | None = None,
) -> dict[str, Any]:
    """Final structure for Marketing; falls back to the sections when the model fails."""
    source = json.dumps({"m": metadata, "s": sections}, ensure_ascii=False, default=str) + BUSINESS_RULES
    asks = {}
    for item in answer.get("peticiones") or []:
        if isinstance(item, dict) and item.get("department_id") in DEPARTMENTS:
            asks[item["department_id"]] = [a for a in _strings(item.get("pedir"), 4) if not unsupported_numbers(a, source)]

    workstreams = []
    for section in sections:
        department_id = section["department_id"]
        department = DEPARTMENTS[department_id]
        pedir = asks.get(department_id) or [
            f"Revisar: {a['aspecto']}" for a in section["key_aspects"][:3]
        ] or section["open_questions"][:3]
        workstreams.append(
            {
                "department_id": department_id,
                "department_name": department.name,
                "owner": department.owner,
                "ask": pedir,
                "key_aspects": section["key_aspects"],
                "open_questions": section["open_questions"],
                "missing_data": section["missing_data"],
                "risks": section["risks"],
            }
        )

    active = {w["department_id"] for w in workstreams}
    contradictions = []
    for item in answer.get("contradicciones") or []:
        if not isinstance(item, dict):
            continue
        departments = [d for d in item.get("departamentos") or [] if d in active]
        if len(departments) >= 2:
            contradictions.append(
                {"departments": departments, "topic": str(item.get("tema") or ""), "detail": str(item.get("detalle") or "")}
            )

    client_questions = [q for q in _strings(answer.get("preguntas_cliente"), 10) if not unsupported_numbers(q, source)]
    for field in metadata.get("missing_fields") or []:
        question = f"Pedir al cliente: {field}."
        if not any(normalize(field) in normalize(q) for q in client_questions):
            client_questions.append(question)

    summary = str(answer.get("resumen") or "").strip()
    if not summary or unsupported_numbers(summary, source):
        summary = (
            f"{metadata.get('client_name') or 'Cliente sin identificar'} solicita "
            f"{SERVICE_TYPES.get(metadata.get('service_type') or '', 'un servicio').lower()}"
            f"{' en ' + metadata['location'] if metadata.get('location') else ''}. "
            f"Participan: {', '.join(w['department_name'] for w in workstreams)}."
        )

    flags = []
    if metadata.get("requires_ceo_approval"):
        flags.append(
            f"Valor anual estimado superior a {CEO_APPROVAL_THRESHOLD_USD:,} USD: requiere aprobación de la CEO "
            f"({CEO_NAME}) antes del documento final (Parte 3)."
        )
    elif metadata.get("requires_ceo_approval") is None:
        flags.append("Valor anual en USD no determinable con la RFP: Marketing confirma si aplica la aprobación de la CEO.")
    flags.append(f"Ningún compromiso de montaje o entrega por debajo de {MIN_SETUP_BUSINESS_DAYS} días hábiles.")
    if metadata.get("deadline_iso"):
        try:
            if date.fromisoformat(metadata["deadline_iso"]) < (today or date.today()):
                flags.append(
                    f"La fecha límite de respuesta ({metadata.get('deadline') or metadata['deadline_iso']}) ya pasó: "
                    "confirmar con el cliente si la solicitud sigue abierta antes de preparar la propuesta."
                )
        except ValueError:
            pass
    if unmapped:
        flags.append(
            "La RFP menciona áreas que no son departamentos del flujo ("
            + ", ".join(unmapped)
            + "): Camila Ospina decide a quién derivarlas."
        )

    return {
        "summary": summary,
        "workstreams": workstreams,
        "contradictions": contradictions,
        "client_questions": client_questions,
        "flags": flags,
        "unmapped_departments": unmapped,
    }
