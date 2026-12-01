"""End-to-end RFP flow (Hito 9, Parts 1 -> 2 -> 3) with simulated human approvals.

Reproducible: a fixture RFP (the Sunset Bay request of the BRIEFING), a fake
model for every agent, SQLite for the tables and the real SqliteSaver
checkpointer. The upload goes through the same reception code as the API, and
every human decision goes through the explicit resume entry points.

The same path runs against the real stack (Docker + Supabase + 4Geeks model)
with ``scripts/rfp_e2e.py``.
"""

from __future__ import annotations

import pytest

from data.pipelines.rfp_intake import approval_graph, conversion, graph, intake, llm, proposal_graph, store
from rfp_support import OWNERS, PROSE, setup_db, teardown_db
from test_rfp_intake import FORMAL_RFP, model_answer


class FakeAgents:
    """One stand-in for every agent of the three parts, keyed by agent name."""

    def __call__(self, system, user, *, agent):
        kind, _, department = agent.partition(":")
        if agent == "classifier":
            return model_answer()
        if agent == "extractor":
            return {"cliente": "Sunset Bay Resorts", "ubicacion": "Florida", "tipo_servicio": "concesion",
                    "alcance": "Concession in 3 resorts", "volumen": {"ubicaciones": 3, "duracion_meses": 24},
                    "fecha_limite": {"texto": "March 15, 2027", "iso": "2027-03-15"},
                    "presupuesto": {"minimo": 60000, "maximo": 75000, "moneda": "USD", "periodo": "anual"}}
        if agent == "orchestrator":
            return {"departamentos": [{"department_id": "training", "motivo": "menú de autor", "parrafos": [4]}]}
        if kind == "worker":
            return {"aspectos_clave": [{"aspecto": f"Aspecto de {department}", "detalle": "3 resorts",
                                        "evidencia": "3 of our Florida resorts"}],
                    "preguntas_abiertas": [], "datos_faltantes": [], "riesgos": []}
        if agent == "synthesizer":
            return {"resumen": "Sunset Bay Resorts pide una concesión en 3 resorts.", "peticiones": [], "contradicciones": []}
        if kind == "generator":
            return {"contenido": f"### Propuesta\n\n{PROSE}",
                    "precios": [{"concepto": f"Servicio {department}", "tipo": "precio_cliente", "unidad": "anual",
                                 "cop": 60_000_000, "usd": 15_000, "base": "rango del cliente"}],
                    "supuestos": [], "pendientes": []}
        if kind == "relevance":
            return {"aspectos": [{"aspecto": f"Aspecto de {department}", "cubierto": True}], "contradicciones": []}
        if agent == "compliance:brands":
            return {"marcas": []}
        raise AssertionError(agent)


@pytest.fixture()
def stack(tmp_path, monkeypatch):
    setup_db(tmp_path, monkeypatch)
    monkeypatch.setattr(intake, "RAW_DIR", tmp_path / "data" / "raw" / "rfp")
    monkeypatch.setattr(intake, "REPOSITORY_ROOT", tmp_path)
    monkeypatch.setattr(graph, "REPOSITORY_ROOT", tmp_path)
    monkeypatch.setattr(conversion, "pdf_to_markdown", lambda path: FORMAL_RFP)
    monkeypatch.setattr(llm, "chat_json", FakeAgents())
    statuses: list[str] = []
    original_update, original_transition = store.update_ticket, store.transition_status

    def spy_update(ticket_id, **fields):
        if fields.get("status") and (not statuses or statuses[-1] != fields["status"]):
            statuses.append(fields["status"])
        return original_update(ticket_id, **fields)

    def spy_transition(ticket_id, from_status, to_status, **kwargs):
        moved = original_transition(ticket_id, from_status, to_status, **kwargs)
        if moved and statuses[-1] != to_status:
            statuses.append(to_status)
        return moved

    monkeypatch.setattr(store, "update_ticket", spy_update)
    monkeypatch.setattr(store, "transition_status", spy_transition)
    yield statuses
    teardown_db()


def test_an_rfp_goes_from_upload_to_final_document_with_simulated_approvals(stack):
    statuses = stack
    # Part 1: reception (same code as POST /rfp/tickets) + intake graph.
    ticket = intake.receive_pdf(b"%PDF-1.4 brasaland-request-1", "brasaland-request-1.pdf", uploaded_by="camila")
    statuses.append(ticket.status)
    assert graph.run_ticket(ticket.ticket_id) == "analisis_completo"
    departments = store.get_metadata(ticket.ticket_id).departments_needed
    assert departments == ["marketing", "operaciones", "procurement", "training"]

    # Part 2: drafts + parallel evaluators from the Part 1 handoff.
    assert proposal_graph.run_proposal(ticket.ticket_id) == "en_evaluación"

    # Part 3: one paused branch per department.
    started = approval_graph.start_approvals(ticket.ticket_id)
    assert started["departments"] == departments
    for department_id in departments:
        assert approval_graph.start_department_review(ticket.ticket_id, department_id) == "esperando"

    # Simulated human decisions, in a different order than the branches opened.
    decisions = [
        ("training", {"decision": "aprobar"}),
        ("operaciones", {"decision": "aprobar"}),
        ("marketing", {"decision": "solicitar_cambios", "comments": "Refuerza la exclusividad de marca en los 3 resorts."}),
        ("procurement", {"decision": "aprobar"}),
        ("marketing", {"decision": "aprobar", "comments": "Ahora sí."}),
    ]
    for department_id, decision in decisions:
        outcome = approval_graph.resume_department(
            ticket.ticket_id, department_id, {**decision, "approver": OWNERS[department_id], "decided_by": "e2e"}
        )
        if outcome != "esperando":
            approval_graph.after_branch(ticket.ticket_id)
    assert store.get_final_document(ticket.ticket_id) is None  # 75.000 USD/año: the CEO has not approved yet
    assert store.get_ticket(ticket.ticket_id).stage == "aprobacion_ceo"

    result = approval_graph.resume_ceo(ticket.ticket_id, {"decision": "aprobar", "approver": "Mariana Restrepo"})
    assert result["outcome"] == "terminado"

    # One process: the same ticket row walked the BRIEFING states in order, no orphan state.
    assert statuses == [
        "analizando", "analisis_completo", "generando_borrador", "en_evaluación", "esperando_aprobación", "terminado",
    ]
    final = store.get_ticket(ticket.ticket_id)
    assert final.status == "terminado" and final.error is None

    # The final document carries the data of every part, consistently.
    document = store.get_final_document(ticket.ticket_id)
    assert document.content.startswith("# Propuesta económica de Brasaland para Sunset Bay Resorts")
    assert [s["department_id"] for s in document.sections] == departments
    assert {s["approver"] for s in document.sections} == set(OWNERS.values())
    assert document.total_estimated_value["usd"] == 60000  # 4 approved annual prices of 15.000 USD
    assert "Servicio marketing" in document.content and "Concesión en evento, resort o recinto" in document.content

    # Traceability: every agent of the three parts, in order, with input/output/timestamp.
    trace = store.get_trace(ticket.ticket_id)
    parts = [e.part for e in trace]
    # Part 1 ends before Part 2 starts, and Part 2 before Part 3. (A "solicitar_cambios" in
    # Part 3 re-runs the Part 2 generator, so part-2 events can appear again after that.)
    assert max(i for i, p in enumerate(parts) if p == 1) < parts.index(2) < parts.index(3)
    revision = [e for e in trace if e.part == 2 and trace.index(e) > parts.index(3)]
    assert revision and {e.agent for e in revision} >= {"generador:marketing"}
    agents = [e.agent for e in trace]
    for expected in ("agente_clasificador", "orquestador", "worker:training", "synthesizer", "generador:marketing",
                     "evaluador_cumplimiento:procurement", "aprobador:Felipe Guerrero", "detector_conflictos",
                     "aprobador:Mariana Restrepo", "ultimate_document_synthesizer"):
        assert expected in agents, expected
    assert agents.index("aprobador:Mariana Restrepo") < agents.index("ultimate_document_synthesizer")
    assert all(e.created_at and e.agent and isinstance(e.input, dict) and isinstance(e.output, dict) for e in trace)
