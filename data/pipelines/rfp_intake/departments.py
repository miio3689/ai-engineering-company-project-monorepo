"""Departments that take part in a Brasaland proposal (BRIEFING Hito 9, §2.1).

The ids are the exact ``department_id`` values of the BRIEFING: the graph state,
the database rows and the Part 2 handoff all use them. Any other department a
document mentions (Legal, Finanzas, IT...) is NOT invented as a new workstream:
it is recorded as an unmapped request and routed to ``marketing``, the ticket
owner, as an open question.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Department:
    department_id: str
    name: str
    owner: str
    contributes: str
    # What the worker must look for in its excerpts.
    focus: tuple[str, ...]
    # Words that make a paragraph relevant to this department (excerpt fallback).
    keywords: tuple[str, ...]


DEPARTMENTS: dict[str, Department] = {
    "marketing": Department(
        department_id="marketing",
        name="Marketing y Experiencia Digital",
        owner="Camila Ospina",
        contributes="Términos de marca, exclusividad, co-branding, validez de la oferta. Dueña del ticket.",
        focus=(
            "uso de marca, co-branding y exclusividad",
            "posicionamiento y experiencia del cliente final",
            "validez de la oferta y condiciones comerciales",
            "fecha límite de respuesta y presupuesto declarado",
        ),
        keywords=(
            "marca", "brand", "co-brand", "cobrand", "exclusiv", "logo", "publicidad", "marketing",
            "imagen", "presupuesto", "budget", "fecha", "deadline", "plazo", "propuesta", "proposal",
            "contrato", "contract", "validez", "oferta",
        ),
    ),
    "operaciones": Department(
        department_id="operaciones",
        name="Operaciones de Restaurante",
        owner="Felipe Guerrero",
        contributes="Viabilidad operativa: capacidad de cocina/personal, tiempos de montaje, costo operativo/evento.",
        focus=(
            "capacidad de cocina y personal necesaria",
            "ubicaciones, horarios y frecuencia del servicio",
            "tiempos de montaje o arranque (nunca menos de 10 días hábiles)",
            "logística de entrega y servicio en sitio",
        ),
        keywords=(
            "comensales", "empleados", "personas", "cubiertos", "guests", "employees", "diners",
            "ubicacion", "location", "resort", "sede", "horario", "semanal", "weekly", "diario",
            "daily", "montaje", "setup", "instalacion", "cocina", "kitchen", "personal", "staff",
            "entrega", "delivery", "servicio", "service", "concesion", "concession", "catering",
            "evento", "event", "duracion", "meses", "months",
        ),
    ),
    "procurement": Department(
        department_id="procurement",
        name="Procurement y Proveedores",
        owner="Lucía Fernández",
        contributes="Costo estimado de insumos según volumen, tiempos de entrega de proveedores.",
        focus=(
            "volumen de insumos que implica el pedido",
            "proveedores y tiempos de entrega",
            "ingredientes o productos especiales solicitados",
            "presupuesto disponible frente al costo de insumos",
        ),
        keywords=(
            "insumo", "ingrediente", "ingredient", "proveedor", "supplier", "volumen", "volume",
            "cantidad", "quantity", "comensales", "empleados", "personas", "guests", "employees",
            "semanal", "weekly", "menu", "carne", "meat", "organic", "organico", "local",
            "presupuesto", "budget", "costo", "cost", "precio", "price",
        ),
    ),
    "training": Department(
        department_id="training",
        name="Training y Estándares de Calidad",
        owner="Jake Morrison",
        contributes="Si el pedido requiere receta o estándar nuevo: tiempo de desarrollo y certificación necesarios.",
        focus=(
            "recetas, menús de autor o platos que no existen hoy",
            "estándares de calidad, certificaciones o normas sanitarias exigidas",
            "formación del personal propio o del cliente",
        ),
        keywords=(
            "receta", "recipe", "menu de autor", "signature", "autor", "nuevo plato", "new dish",
            "personalizado", "custom", "certific", "capacitacion", "training", "formacion",
            "haccp", "sanitari",
            # Not "estándar" / "standard": "menú estándar" is precisely the case without training.
        ),
    ),
}

DEPARTMENT_IDS: tuple[str, ...] = tuple(DEPARTMENTS)

# The owner of every ticket: always present, receives what nobody else owns.
OWNER_DEPARTMENT = "marketing"

# Business constants of the BRIEFING (§5) that Part 1 already exposes to Part 2.
CEO_NAME = "Mariana Restrepo"
CEO_APPROVAL_THRESHOLD_USD = 50_000
MIN_SETUP_BUSINESS_DAYS = 10

# Service types Brasaland answers with a proposal (BRIEFING §1 and §2.2).
SERVICE_TYPES: dict[str, str] = {
    "catering_recurrente": "Catering recurrente / institucional",
    "concesion": "Concesión en evento, resort o recinto",
    "co_branding": "Alianza de co-marca",
    "evento": "Catering para evento puntual",
}
