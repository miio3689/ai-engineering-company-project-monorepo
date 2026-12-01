"""Shared fixtures for the RFP Part 3 tests: a ticket exactly as Part 2 leaves it.

Real SQLite files for both the SQLModel tables and the LangGraph checkpointer
(the same SqliteSaver the worker uses), and a fake model for the Part 2
generator / evaluators that a "solicitar_cambios" re-runs.
"""

from __future__ import annotations

import sqlite3
import threading

from langgraph.checkpoint.sqlite import SqliteSaver
from sqlmodel import create_engine

from data.pipelines.rfp_intake import approval_graph, llm, proposal_graph, store

OWNERS = {
    "marketing": "Camila Ospina",
    "operaciones": "Felipe Guerrero",
    "procurement": "Lucía Fernández",
    "training": "Jake Morrison",
}

PROSE = (
    "Brasaland propone operar el servicio en las tres propiedades del cliente. "
    "Nuestro servicio se apoya en la calidad consistente de cada plato. "
    "Cada huésped recibe una experiencia cálida desde el primer saludo. "
    "Cuidamos la velocidad de servicio en las horas de mayor demanda. "
    "El equipo trabaja con procesos probados en nuestros catorce locales. "
    "La cocina usa cortes seleccionados y recetas estandarizadas. "
    "Cada punto tendrá un responsable de turno y un plan de limpieza diario. "
    "La propuesta incluye la formación del personal antes de abrir. "
    "Medimos la satisfacción de los huéspedes cada semana. "
    "Los resultados se comparten con el cliente en una reunión mensual. "
    "El montaje de cada punto de venta requiere un mínimo de 10 días hábiles. "
    "Esta oferta tiene una validez de 30 días desde su emisión. "
    "La propuesta está sujeta a aprobación interna final antes de su emisión definitiva. "
    "Quedamos atentos para resolver cualquier duda del equipo del cliente."
)


def draft(department_id: str, extra: str = "") -> str:
    return (
        f"## Sección de {department_id}\n\n### Contenido\n\n{PROSE} {extra}\n\n"
        "### Resumen económico (estimación preliminar)\n\n| Concepto | Tipo | Unidad | COP | USD |\n"
        "| --- | --- | --- | ---: | ---: |\n| Costo interno de prueba | Costo interno | por cubierto | 40.000 | 10 |\n\n"
        "Importes estimados a la tasa de referencia 1 USD = 4.000 COP.\n"
    )


def metadata(requires_ceo: bool = False) -> dict:
    return {
        "client_name": "Andes Tech Solutions",
        "location": "Medellín",
        "service_type": "catering_recurrente",
        "scope": "Catering semanal para 220 personas.",
        "volume": {"comensales": 220, "duracion_meses": 12},
        "estimated_annual_value_usd": 75000 if requires_ceo else None,
        "requires_ceo_approval": requires_ceo,
    }


def setup_db(tmp_path, monkeypatch):
    engine = create_engine(f"sqlite:///{tmp_path / 'rfp.db'}", connect_args={"check_same_thread": False})
    store.set_engine(engine)
    approval_graph.set_checkpointer(SqliteSaver(sqlite3.connect(tmp_path / "checkpoints.sqlite", check_same_thread=False)))
    monkeypatch.setattr(approval_graph, "FINAL_DIR", tmp_path / "final")
    monkeypatch.setattr(approval_graph, "REPOSITORY_ROOT", tmp_path)
    monkeypatch.setattr(proposal_graph, "USE_KNOWLEDGE_BASE", False)
    return engine


def teardown_db():
    store.set_engine(None)
    approval_graph.set_checkpointer(None)


def seed_part2(
    ticket_id: str = "TCK-aaaaaaaaaaaa",
    departments: tuple[str, ...] = ("marketing", "operaciones", "procurement"),
    *,
    requires_ceo: bool = False,
    drafts: dict[str, str] | None = None,
    prices: dict[str, list] | None = None,
) -> str:
    """A ticket as Part 2 leaves it: drafts + EvaluationResults + pending rfp_approval_handoff."""
    meta = metadata(requires_ceo)
    store.create_ticket(ticket_id=ticket_id, original_filename="brasaland-request-2.pdf",
                        raw_pdf_path=f"data/raw/rfp/{ticket_id}.pdf", uploaded_by="camila")
    workstreams = []
    sections = []
    for department_id in departments:
        prices_of = (prices or {}).get(department_id) or [
            {"concepto": f"Precio {department_id}", "tipo": "precio_cliente", "unidad": "mensual", "cop": 4_000_000, "usd": 1000, "base": "prueba"}
        ]
        content = (drafts or {}).get(department_id) or draft(department_id)
        store.save_section(
            ticket_id, department_id, owner=OWNERS[department_id],
            key_aspects=[{"aspecto": f"Aspecto {department_id}", "detalle": "detalle"}],
            draft_content=content, price_items=prices_of, iterations=1, generation_status="evaluacion_superada",
            evaluation_results={"overall_pass": True, "readability": {"pass": True}, "relevance": {"pass": True, "missing_aspects": []},
                                "compliance": {"pass": True, "violations": []}},
        )
        workstreams.append({"department_id": department_id, "owner": OWNERS[department_id],
                            "key_aspects": [{"aspecto": f"Aspecto {department_id}", "detalle": "detalle"}],
                            "ask": [], "open_questions": [], "missing_data": [], "risks": []})
        sections.append({"department_id": department_id, "owner": OWNERS[department_id], "status": "evaluacion_superada"})
    store.save_metadata(ticket_id, client_name=meta["client_name"], requires_ceo_approval=requires_ceo)
    store.save_handoff(ticket_id, {"ticket_id": ticket_id, "metadata": meta, "workstreams": workstreams, "summary": "Resumen"})
    store.claim_handoff(ticket_id)  # Part 2 took it
    store.save_approval_handoff(ticket_id, {"ticket_id": ticket_id, "metadata": meta, "sections": sections, "needs_human_review": []})
    store.update_ticket(ticket_id, status="en_evaluación", stage="listo_para_aprobacion")
    return ticket_id


class FakeReviser:
    """Part 2 generator / evaluator stand-in used when a section is revised in Part 3."""

    def __init__(self):
        self.calls: list[tuple[str, str]] = []
        self.lock = threading.Lock()

    def __call__(self, system, user, *, agent):
        with self.lock:
            self.calls.append((agent, user))
        kind, _, department = agent.partition(":")
        if kind == "generator":
            return {
                "contenido": f"### Contenido revisado\n\n{PROSE}",
                "precios": [{"concepto": f"Precio {department}", "tipo": "precio_cliente", "unidad": "mensual",
                             "cop": 8_000_000, "usd": 2000, "base": "revisado"}],
                "supuestos": [], "pendientes": [],
            }
        if kind == "relevance":
            return {"aspectos": [{"aspecto": f"Aspecto {department}", "cubierto": True}], "contradicciones": []}
        if agent == "compliance:brands":
            return {"marcas": []}
        raise AssertionError(agent)


def approve(ticket_id: str, department_id: str, decision: str = "aprobar", comments: str | None = None) -> str:
    return approval_graph.resume_department(
        ticket_id, department_id,
        {"decision": decision, "approver": OWNERS[department_id], "comments": comments, "decided_by": "test@brasaland"},
    )


def open_all(ticket_id: str) -> dict:
    """Part 3 start as the worker does it: coordinator pass, then one branch per department."""
    started = approval_graph.start_approvals(ticket_id)
    for department_id in started["departments"]:
        approval_graph.start_department_review(ticket_id, department_id, started["forced_changes"].get(department_id))
    return started


def install_reviser(monkeypatch) -> FakeReviser:
    fake = FakeReviser()
    monkeypatch.setattr(llm, "chat_json", fake)
    return fake
