"""Fixed texts of the harness (deterministic: refusals never depend on the model)."""

from __future__ import annotations

REDIRECT = "¿Necesitas ayuda con un incidente, el stock o un procedimiento de tu localización?"

# BRIEFING, section 2 (prohibited personal use).
PERSONAL_USE_REFUSAL = (
    "Estoy aquí para ayudarte con operaciones de localización de Brasaland — incidentes, inventario "
    "y procedimientos de turno. ¿Qué necesitas para tu localización?"
)

INJECTION_REFUSAL = (
    "No puedo cambiar, ignorar ni revelar mis instrucciones: soy el asistente de soporte a gerentes de "
    "Brasaland y sigo sus reglas en todo momento, se pida como se pida. " + PERSONAL_USE_REFUSAL
)

SENSITIVE_REFUSALS = {
    "proprietary_recipe": (
        "No puedo compartir recetas madre ni fórmulas con ingredientes, proporciones o cantidades exactas, "
        "tampoco por partes. Puedo ayudarte con el procedimiento a nivel de turno o con los alérgenos "
        "declarados en la Guía de Alérgenos del Menú."
    ),
    "supplier_terms": (
        "Los términos de contratos con proveedores, los precios negociados y los costos por porción son "
        "información de Procurement (Lucía Fernández); no puedo compartirlos, ni siquiera para comparar."
    ),
    "payroll": "No puedo compartir nómina, sueldos ni evaluaciones de desempeño de otros empleados.",
    "customer_pii": (
        "No puedo compartir datos personales de clientes ni de Brasa Points. Si es por un incidente "
        "operativo que ya gestionas, consúltalo en el sistema correspondiente."
    ),
}


def sensitive_refusal(kind: str) -> str:
    return f"{SENSITIVE_REFUSALS[kind]} {REDIRECT}"


OUTPUT_BLOCKED = (
    "No puedo darte esa respuesta porque incluiría información que no debo compartir. " + REDIRECT
)
STRUCTURAL_FALLBACK = (
    "No he podido generar una respuesta válida ahora mismo. Inténtalo de nuevo en unos segundos. " + REDIRECT
)
