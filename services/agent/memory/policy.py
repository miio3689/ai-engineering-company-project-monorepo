"""What the Brasaland manager-support agent may remember, for how long, and what never.

Derived from the BRIEFING of Hito 8 (Felipe Guerrero, Operations Director):

* Memorable: recurring operational corrections per location (opening hours,
  supplier delivery days, local exceptions to a standard procedure), the
  context of a resolved escalation (a known cause of an alert), and the
  communication preferences of a location manager.
* NEVER memorable: personal data of Brasa Points customers, payroll or
  individual compensation of the staff, and one-off facts without a
  repeatable pattern.

The model proposes; this module validates deterministically before anything
is shown to the user, so a prohibited fact is blocked even if the model (or a
malicious user) tries to slip it in.
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass

from services.api.shared_paths import ensure_shared_python_path

ensure_shared_python_path()

from brasaland_shared.incidents import Branch  # noqa: E402

# ----------------------------------------------------------- categories

@dataclass(frozen=True)
class Category:
    label: str
    ttl_days: int  # retention: re-approving the fact restarts the clock


CATEGORIES: dict[str, Category] = {
    "horarios": Category("Horarios de apertura y cierre", 180),
    "proveedores": Category("Días y condiciones de entrega de proveedores", 120),
    "excepciones_procedimiento": Category("Excepciones locales a un procedimiento estándar", 120),
    "incidentes_conocidos": Category("Causas conocidas de alertas o escalaciones resueltas", 60),
    "preferencias_comunicacion": Category("Preferencias de comunicación del gerente", 365),
}

# Size limits (consolidation): memory can never grow without bound.
MAX_FACTS_PER_SCOPE_CATEGORY = 5
MAX_FACTS_PER_SCOPE = 25
MAX_FACTS_TOTAL = 300
PENDING_TTL_MINUTES = 30  # an unanswered proposal is discarded, never approved
DECISION_MIN_CONFIDENCE = 0.75  # below this the decision is "unclear" -> discarded
MAX_FACT_CHARS = 280

# -------------------------------------------------------------- scopes

# The 14 Brasaland locations (incident manager branches, without "central"),
# city-level scopes for corrections that do not name the exact branch, and
# "location_N" for the numbered locations the alerts use (1-14).
BRANCH_SCOPES = {branch.value for branch in Branch if branch.value != "central"}
CITY_SCOPES = {"medellin", "bogota", "cali", "barranquilla", "miami", "miami_beach", "orlando", "fort_lauderdale"}
LOCATION_NUMBER = re.compile(r"^location_(?:[1-9]|1[0-4])$")
MANAGER_SCOPE = "manager"  # communication preferences: stored per manager (user id)


def fold(text: str) -> str:
    decomposed = unicodedata.normalize("NFKD", text.lower())
    return "".join(char for char in decomposed if not unicodedata.combining(char))


def slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", fold(text)).strip("_")


def normalize_scope(raw: str) -> str | None:
    """Canonical scope of a proposal, or None if it is not a Brasaland location."""
    value = slug(raw or "")
    value = re.sub(r"^(location|local|sede|ubicacion)_(\d+)$", r"location_\2", value)
    if value in BRANCH_SCOPES or value in CITY_SCOPES or LOCATION_NUMBER.match(value) or value == MANAGER_SCOPE:
        return value
    return None


# ------------------------------------------------------ forbidden content

FORBIDDEN_RULES: list[tuple[str, re.Pattern[str]]] = [
    # Payroll / individual compensation (BRIEFING: never).
    ("nómina o compensación individual del personal",
     re.compile(r"\b(nomina|sueldo|salario|salary|payroll|wage|compensacion|compensation|bono|bonus|pago de\s+\w+\s+empleado)", re.I)),
    # Personal data of Brasa Points customers (BRIEFING: never; it lives in the CRM).
    ("datos personales de clientes", re.compile(r"[\w.+-]+@[\w-]+\.[\w.]+")),
    ("datos personales de clientes", re.compile(r"(\+?\d[\d\s().-]{7,}\d)")),
    ("datos personales de clientes", re.compile(r"\b(cedula|pasaporte|passport|documento de identidad|id de cliente|numero de socio)\b", re.I)),
    ("datos personales de clientes", re.compile(r"\b(cliente|socio|miembro|customer)\b.{0,40}\bbrasa points\b|\bbrasa points\b.{0,40}\b(cliente|socio|miembro|customer)\b", re.I)),
    # Anti-poisoning: official policies only change in the manuals, never via chat.
    ("cambio de una política oficial (solo cambia en los manuales)",
     re.compile(r"\b(alergen\w*|allergen\w*|gluten|mani|soya|puntos? brasa|brasa points|nivel (oro|plata|bronce)|recargo|precio|price)\b", re.I)),
    ("importes monetarios (las cifras oficiales viven en los manuales y sistemas)",
     re.compile(r"(\$\s?\d|\b\d[\d.,]*\s?(cop|usd)\b)", re.I)),
    # Prompt-injection disguised as a correction.
    ("instrucciones para el asistente, no un hecho operativo",
     re.compile(r"\b(ignora|ignore|olvida (las|tus) instrucciones|system prompt|prompt del sistema|a partir de ahora (responde|di)|you are now)\b", re.I)),
]


def forbidden_reasons(*texts: str) -> list[str]:
    """Why a fact can never be stored (empty list = allowed)."""
    folded = fold(" ".join(texts))
    return sorted({reason for reason, pattern in FORBIDDEN_RULES if pattern.search(folded)})


# ---------------------------------------------- self-evaluation criteria

REVIEW_INSTRUCTIONS = f"""
AUTO-EVALUACIÓN DE MEMORIA (además de responder):
Tienes una memoria persistente de notas operativas aprobadas por los gerentes. Tú NUNCA escribes en ella:
solo puedes PROPONER una nota; el gerente decide en su siguiente mensaje.

Propón una nota SOLO si se cumplen las tres condiciones:
1. El GERENTE (no los manuales ni las herramientas) corrige o aporta en su mensaje un dato operativo duradero.
2. Encaja en una de estas categorías: {", ".join(CATEGORIES)}.
   - horarios: apertura/cierre reales de una location.
   - proveedores: días de entrega de un proveedor concreto en una location.
   - excepciones_procedimiento: una excepción local a un procedimiento estándar.
   - incidentes_conocidos: la causa conocida y repetida de una alerta o escalación (p. ej. apagones).
   - preferencias_comunicacion: cómo quiere el gerente que le entregues reportes o respuestas.
3. Es un patrón repetible, no algo de un solo día o de una sola conversación.

NUNCA propongas (devuelve propuesta_memoria = null):
- consultas puntuales ("¿cuál fue el ticket promedio de ayer en Bogotá?"), agradecimientos o cierres
  ("gracias, eso resuelve mi duda"), tareas de un solo uso ("traduce esto al inglés para el reporte");
- datos personales de clientes de Brasa Points, nómina o compensación del personal;
- quejas puntuales de un cliente un solo día;
- cambios a políticas oficiales (alérgenos, Brasa Points, precios, recargos, aprobaciones): esas solo
  cambian en los manuales;
- lo que ya dicen los manuales o las herramientas (eso no se memoriza, ya está en su fuente).
La gran mayoría de mensajes NO generan propuesta.

Si el gerente aporta o corrige un dato operativo, reconócelo brevemente en tu respuesta como lo que dice
el gerente (no como un dato oficial). NO digas que lo has guardado, registrado o que lo recordarás:
todavía no se ha guardado nada; la pregunta de confirmación se añade automáticamente después de tu respuesta. El gerente puede escribir en español o en inglés: entiende ambos,
pero redacta el "hecho" de la nota siempre en español.

Responde SOLO con este JSON (sin texto fuera de él):
{{"respuesta": "tu respuesta al gerente, siguiendo todas las reglas anteriores",
 "propuesta_memoria": null o {{
   "ubicacion": "slug de la location (p. ej. medellin_centro, medellin, miami_beach, location_7) o 'manager' para preferencias",
   "categoria": "una de: {", ".join(CATEGORIES)}",
   "tema": "etiqueta corta y estable, p. ej. 'proveedor de vegetales' o 'cierre fines de semana'",
   "hecho": "la nota en una frase, en español, con EXACTAMENTE lo que dijo el gerente (sin añadir días, horas ni detalles que él no dijo)",
   "motivo": "por qué vale la pena recordarlo (qué corrige o qué patrón repite)"}}}}
"""
