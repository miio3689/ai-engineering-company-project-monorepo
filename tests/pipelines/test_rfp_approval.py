"""RFP Part 3 (Hito 9): human approval per department, arbitration and the final document.

The LangGraph checkpointer is the real SqliteSaver on a temporary file; human
decisions are simulated through the explicit resume entry points.
"""

from __future__ import annotations

from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from data.pipelines.rfp_intake import approval_graph, approval_rules, store
from rfp_support import OWNERS, approve, draft, install_reviser, open_all, seed_part2, setup_db, teardown_db


@pytest.fixture()
def db(tmp_path, monkeypatch):
    setup_db(tmp_path, monkeypatch)
    yield
    teardown_db()


def interrupted(ticket_id: str, department_id: str) -> bool:
    return approval_graph.pending_interrupt(approval_graph.department_thread(ticket_id, department_id)) is not None


def node_runs(ticket_id: str, thread_suffix: str, node: str) -> int:
    thread = f"rfp-{ticket_id}:{thread_suffix}"
    return sum(1 for e in store.get_trace(ticket_id) if e.thread_id == thread and e.node == node and not e.error)


# --------------------------------------------------- interrupt and resume


def test_each_department_pauses_at_its_own_approval_point_with_a_checkpoint(db):
    ticket_id = seed_part2()
    started = open_all(ticket_id)

    assert started["departments"] == ["marketing", "operaciones", "procurement"]
    ticket = store.get_ticket(ticket_id)
    assert ticket.status == "esperando_aprobación" and ticket.stage == "esperando_aprobacion"
    for department_id in started["departments"]:
        assert interrupted(ticket_id, department_id)
        packet = approval_graph.pending_interrupt(approval_graph.department_thread(ticket_id, department_id))
        assert packet["approver"] == OWNERS[department_id] and packet["evaluation"]["overall_pass"] is True
        assert packet["allowed_decisions"] == ["aprobar", "solicitar_cambios", "rechazar"]
        section = store.get_section(ticket_id, department_id)
        assert section.generation_status == "esperando_aprobacion" and section.approval_requested_at is not None
    assert store.get_final_document(ticket_id) is None


def test_resume_continues_from_the_interrupt_without_restarting_the_branch(db):
    ticket_id = seed_part2()
    open_all(ticket_id)

    assert approve(ticket_id, "marketing") == "aprobado"

    section = store.get_section(ticket_id, "marketing")
    assert section.approval_status == "aprobado" and section.approver == "Camila Ospina" and section.approved_at
    # prepare_review ran once: the resume did not start the branch again.
    assert node_runs(ticket_id, "marketing", "prepare_review") == 1
    assert node_runs(ticket_id, "marketing", "apply_decision") == 1
    decision = store.get_decisions(ticket_id)[-1]
    assert (decision.department_id, decision.decision, decision.decided_by) == ("marketing", "aprobar", "test@brasaland")
    # The checkpointed state carries the per-node trace (agent, input, output, timestamp).
    state = approval_graph.department_graph().get_state({"configurable": {"thread_id": f"rfp-{ticket_id}:marketing"}})
    nodes = [entry["node"] for entry in state.values["trace"]]
    assert nodes == ["prepare_review", "await_approval", "apply_decision", "close"]
    assert all({"agent", "input", "output", "timestamp"} <= set(e) for e in state.values["trace"])


def test_approving_b_while_a_is_still_interrupted(db):
    """Parallel branches: operaciones (B) is approved and closed while marketing (A) is still paused."""
    ticket_id = seed_part2()
    open_all(ticket_id)

    assert approve(ticket_id, "operaciones") == "aprobado"

    assert interrupted(ticket_id, "marketing")  # A untouched, still waiting for Camila
    assert not interrupted(ticket_id, "operaciones")
    assert store.get_section(ticket_id, "operaciones").approval_status == "aprobado"
    assert store.get_section(ticket_id, "marketing").approval_status == "pendiente"
    assert approval_graph.after_branch(ticket_id)["outcome"] == "esperando"  # no document with A pending
    trace = [(e.thread_id, e.node) for e in store.get_trace(ticket_id) if e.part == 3]
    a_paused = trace.index((f"rfp-{ticket_id}:marketing", "await_approval"))
    b_closed = trace.index((f"rfp-{ticket_id}:operaciones", "close"))
    assert a_paused < b_closed  # B finished after A paused, and A is still paused

    assert approve(ticket_id, "marketing") == "aprobado"  # A resumes later, from its own checkpoint


def test_tickets_and_departments_never_share_a_checkpoint(db):
    first, second = seed_part2("TCK-aaaaaaaaaaaa"), seed_part2("TCK-bbbbbbbbbbbb")
    open_all(first)
    open_all(second)
    approve(first, "marketing")
    assert approval_graph.department_thread(first, "marketing") == "rfp-TCK-aaaaaaaaaaaa:marketing"
    assert approval_graph.coordinator_thread(second) == "rfp-TCK-bbbbbbbbbbbb"
    assert not interrupted(first, "marketing") and interrupted(second, "marketing")


# ---------------------------------------------------------- validation


@pytest.mark.parametrize(
    ("raw", "message"),
    [
        ({"decision": "aprobar", "approver": "Felipe Guerrero"}, "corresponde a Camila Ospina"),
        ({"decision": "ok", "approver": "Camila Ospina"}, "aprobar, solicitar_cambios o rechazar"),
        ({"decision": "rechazar", "approver": "Camila Ospina", "comments": "no"}, "comentarios"),
    ],
)
def test_the_human_answer_is_validated_before_entering_the_graph(db, raw, message):
    ticket_id = seed_part2()
    open_all(ticket_id)
    with pytest.raises(approval_rules.InvalidDecision, match=message):
        approval_graph.resume_department(ticket_id, "marketing", raw)
    assert interrupted(ticket_id, "marketing")  # nothing entered the graph
    assert store.get_decisions(ticket_id) == []


def test_a_branch_that_is_not_waiting_cannot_be_resumed(db):
    ticket_id = seed_part2()
    open_all(ticket_id)
    approve(ticket_id, "marketing")
    with pytest.raises(approval_graph.NotAwaitingDecision):
        approve(ticket_id, "marketing")


# ------------------------------------------------- request changes + limit


def test_request_changes_goes_back_to_the_part2_generator_and_pauses_again(db, monkeypatch):
    fake = install_reviser(monkeypatch)
    ticket_id = seed_part2()
    open_all(ticket_id)

    outcome = approve(ticket_id, "operaciones", "solicitar_cambios", "Sube el precio mensual a 8.000.000 COP.")

    assert outcome == "esperando"  # revised, evaluated and paused again for Felipe
    generator_inputs = [user for agent, user in fake.calls if agent == "generator:operaciones"]
    assert "Cambios pedidos por Felipe Guerrero" in generator_inputs[0] and "8.000.000 COP" in generator_inputs[0]
    section = store.get_section(ticket_id, "operaciones")
    assert section.change_rounds == 1 and section.iterations == 2  # numbering continues after Part 2
    assert "Contenido revisado" in section.draft_content
    assert [i.iteration for i in store.get_iterations(ticket_id) if i.department_id == "operaciones"] == [2]
    assert interrupted(ticket_id, "operaciones")


def test_the_change_rounds_limit_is_enforced(db, monkeypatch):
    install_reviser(monkeypatch)
    ticket_id = seed_part2()
    open_all(ticket_id)
    for _ in range(approval_rules.MAX_CHANGE_ROUNDS):
        assert approve(ticket_id, "procurement", "solicitar_cambios", "Detalla mejor los proveedores.") == "esperando"

    packet = approval_graph.pending_interrupt(approval_graph.department_thread(ticket_id, "procurement"))
    assert packet["allowed_decisions"] == ["aprobar", "rechazar"]
    with pytest.raises(approval_rules.InvalidDecision, match="agotó"):
        approve(ticket_id, "procurement", "solicitar_cambios", "Otra ronda más, por favor.")
    assert approve(ticket_id, "procurement") == "aprobado"


# ------------------------------------------------------------- arbitration


def test_setup_sla_breach_is_arbitrated_by_felipe_before_anyone_reviews_it(db, monkeypatch):
    install_reviser(monkeypatch)
    ticket_id = seed_part2(drafts={"procurement": draft("procurement", "El montaje estará listo en 5 días hábiles.")})

    started = open_all(ticket_id)

    assert list(started["forced_changes"]) == ["procurement"]
    forced = started["forced_changes"]["procurement"]
    assert forced["trigger_id"] == "setup-sla-breach" and forced["arbiter"] == "Felipe Guerrero"
    record = store.get_arbitrations(ticket_id)[0]
    assert (record.trigger_id, record.arbiter, record.departments) == ("setup-sla-breach", "Felipe Guerrero", ["procurement"])
    decision = [d for d in store.get_decisions(ticket_id) if d.department_id == "procurement"][0]
    assert decision.forced_by_trigger == "setup-sla-breach" and decision.decided_by == "arbitraje:setup-sla-breach"
    section = store.get_section(ticket_id, "procurement")
    assert "5 días hábiles" not in section.draft_content and section.change_rounds == 1
    assert interrupted(ticket_id, "procurement")  # revised, now waiting for Lucía


def test_cost_vs_feasibility_forces_changes_on_operaciones_with_camila_as_arbiter(db, monkeypatch):
    install_reviser(monkeypatch)
    ticket_id = seed_part2(prices={
        "procurement": [{"concepto": "Insumos", "tipo": "costo_interno", "unidad": "por_cubierto", "cop": 40000, "usd": 10}],
        "operaciones": [{"concepto": "Almuerzo", "tipo": "precio_cliente", "unidad": "por_cubierto", "cop": 32000, "usd": 8}],
    })

    started = open_all(ticket_id)

    forced = started["forced_changes"]["operaciones"]
    assert forced["trigger_id"] == "cost-vs-feasibility" and forced["arbiter"] == "Camila Ospina"
    assert "no cubre el costo de insumos" in forced["feedback"]
    assert store.get_arbitrations(ticket_id)[0].details == {"unit": "por_cubierto", "procurement_cost_usd": 10.0, "operaciones_price_usd": 8.0}
    assert "procurement" not in started["forced_changes"]


def test_arbitration_rounds_are_limited_and_then_escalated_to_camila(db):
    ticket_id = seed_part2(drafts={"operaciones": draft("operaciones", "Arranque en una semana.")})
    approval_graph.start_approvals(ticket_id)  # round 1
    for _ in range(approval_rules.MAX_ARBITRATION_ROUNDS - 1):
        approval_graph.run_coordinator(ticket_id)  # the promise is still there: another round
    result = approval_graph.run_coordinator(ticket_id)  # over the limit

    assert result["outcome"] == "propuesta_rechazada"
    records = store.get_arbitrations(ticket_id)
    assert [r.round for r in records] == list(range(1, approval_rules.MAX_ARBITRATION_ROUNDS + 2))
    assert records[-1].arbiter == "Camila Ospina" and "escala" in records[-1].resolution
    assert store.get_section(ticket_id, "operaciones").approval_status == "rechazado"
    ticket = store.get_ticket(ticket_id)
    assert ticket.status == "esperando_aprobación" and ticket.stage == "propuesta_rechazada"
    assert store.get_final_document(ticket_id) is None


def test_conflicts_are_detected_from_structured_state():
    sections = {
        "operaciones": {"draft_content": "Montaje: 7 días hábiles.", "price_items": [
            {"tipo": "precio_cliente", "unidad": "por_evento", "usd": 500}]},
        "procurement": {"draft_content": "Plan de compras.", "price_items": [
            {"tipo": "costo_interno", "unidad": "por_evento", "usd": 650}]},
    }
    found = {c["trigger_id"]: c for c in approval_rules.detect_conflicts(sections, {"requires_ceo_approval": True}, ceo_status=None)}
    assert set(found) == {"setup-sla-breach", "cost-vs-feasibility", "ceo-threshold"}
    assert found["setup-sla-breach"]["departments"] == ["operaciones"]
    assert approval_rules.detect_conflicts(sections, {"requires_ceo_approval": True}, ceo_status="aprobado")[-1]["trigger_id"] != "ceo-threshold"


# ------------------------------------------------- CEO gate and final document


def test_final_document_is_generated_only_when_every_department_approved(db):
    ticket_id = seed_part2()
    open_all(ticket_id)
    approve(ticket_id, "marketing")
    approve(ticket_id, "operaciones")
    assert approval_graph.after_branch(ticket_id)["outcome"] == "esperando"
    assert store.get_final_document(ticket_id) is None

    approve(ticket_id, "procurement")
    assert approval_graph.after_branch(ticket_id)["outcome"] == "terminado"

    ticket = store.get_ticket(ticket_id)
    assert ticket.status == "terminado" and ticket.stage == "documento_final"
    document = store.get_final_document(ticket_id)
    assert [s["department_id"] for s in document.sections] == ["marketing", "operaciones", "procurement"]
    assert all(s["approver"] == OWNERS[s["department_id"]] for s in document.sections)
    assert "Costo interno de prueba" not in document.content  # internal costs never reach the client
    assert "calidad consistente, experiencia cálida y velocidad de servicio" in document.content
    assert "validez de 30 días" in document.content and "| Precio marketing | mensual | 4.000.000 | 1.000 |" in document.content
    assert document.total_estimated_value["usd"] == 36000  # 3 × 1.000 USD/mes × 12
    # A second coordinator pass (two branches finished at once) does not synthesize again.
    assert approval_graph.after_branch(ticket_id)["outcome"] == "terminado"
    synthesized = [e for e in store.get_trace(ticket_id) if e.node == "synthesize"]
    assert len(synthesized) == 1


def test_ceo_threshold_blocks_the_synthesizer_until_the_ceo_approves(db):
    ticket_id = seed_part2(requires_ceo=True)
    open_all(ticket_id)
    for department_id in ("marketing", "operaciones", "procurement"):
        approve(ticket_id, department_id)

    assert approval_graph.after_branch(ticket_id)["outcome"] == "esperando_ceo"
    assert store.get_final_document(ticket_id) is None
    assert store.get_ticket(ticket_id).stage == "aprobacion_ceo"
    assert store.get_arbitrations(ticket_id)[-1].arbiter == "Mariana Restrepo"
    with pytest.raises(approval_rules.InvalidDecision):
        approval_graph.resume_ceo(ticket_id, {"decision": "aprobar", "approver": "Camila Ospina"})

    result = approval_graph.resume_ceo(ticket_id, {"decision": "aprobar", "approver": "Mariana Restrepo"})

    assert result["outcome"] == "terminado" and store.get_ticket(ticket_id).status == "terminado"
    assert store.get_decisions(ticket_id)[-1].department_id == "ceo"


def test_a_ceo_rejection_closes_the_proposal_without_document(db):
    ticket_id = seed_part2(requires_ceo=True)
    open_all(ticket_id)
    for department_id in ("marketing", "operaciones", "procurement"):
        approve(ticket_id, department_id)
    approval_graph.after_branch(ticket_id)
    approval_graph.resume_ceo(ticket_id, {"decision": "rechazar", "approver": "Mariana Restrepo", "comments": "El margen no compensa el riesgo."})
    assert store.get_ticket(ticket_id).stage == "propuesta_rechazada"
    assert store.get_final_document(ticket_id) is None


def test_a_department_rejection_closes_the_proposal(db):
    ticket_id = seed_part2()
    open_all(ticket_id)
    approve(ticket_id, "procurement", "rechazar", "No hay proveedor que cumpla el volumen.")
    assert approval_graph.after_branch(ticket_id)["outcome"] == "propuesta_rechazada"
    assert store.get_final_document(ticket_id) is None


# -------------------------------------------------------------------- API


@pytest.fixture()
def client(db, monkeypatch):
    import services.api.tests  # noqa: F401  sets the fake JWT_SECRET_KEY the API needs to import
    from services.api.auth_security import get_current_user
    from services.api.routes import rfp as rfp_routes
    from services.async_tasks import rfp_tasks

    enqueued = []
    monkeypatch.setattr(rfp_tasks.resume_rfp_department, "delay", lambda *args: enqueued.append(args))
    monkeypatch.setattr(rfp_tasks.resume_rfp_ceo, "delay", lambda *args: enqueued.append(args))
    app = FastAPI()
    app.include_router(rfp_routes.router)
    # admin: department and CEO decisions are role-restricted since the OWASP audit (A01).
    app.dependency_overrides[get_current_user] = lambda: SimpleNamespace(email="felipe@brasaland.test", role="admin")
    test_client = TestClient(app)
    test_client.enqueued = enqueued
    return test_client


def test_approval_endpoint_validates_then_enqueues_the_resume(client):
    ticket_id = seed_part2()
    open_all(ticket_id)
    url = f"/rfp/tickets/{ticket_id}/approvals/operaciones"

    wrong = client.post(url, json={"decision": "aprobar", "approver": "Camila Ospina"})
    assert wrong.status_code == 422 and "Felipe Guerrero" in wrong.json()["detail"]
    assert client.post(f"/rfp/tickets/{ticket_id}/approvals/ceo", json={"decision": "aprobar", "approver": "Mariana Restrepo"}).status_code == 409

    ok = client.post(url, json={"decision": "aprobar", "approver": "Felipe Guerrero"})
    assert ok.status_code == 202
    (args,) = client.enqueued
    assert args[0:2] == (ticket_id, "operaciones") and args[2]["decided_by"] == "felipe@brasaland.test"

    detail = client.get(f"/rfp/tickets/{ticket_id}").json()
    departments = {d["department_id"]: d for d in detail["approval"]["departments"]}
    assert departments["operaciones"]["awaiting"] is True and departments["operaciones"]["packet"]["approver"] == "Felipe Guerrero"
    trace = client.get(f"/rfp/tickets/{ticket_id}/trace").json()
    assert trace and all({"agent", "input", "output", "timestamp", "part"} <= set(e) for e in trace)


def test_final_document_endpoint(client):
    ticket_id = seed_part2()
    open_all(ticket_id)
    assert client.get(f"/rfp/tickets/{ticket_id}/final-document").status_code == 404
    for department_id in ("marketing", "operaciones", "procurement"):
        approve(ticket_id, department_id)
    approval_graph.after_branch(ticket_id)
    response = client.get(f"/rfp/tickets/{ticket_id}/final-document")
    assert response.status_code == 200 and response.text.startswith("# Propuesta económica de Brasaland para Andes Tech Solutions")


def test_part2_routes_the_ticket_to_part3(monkeypatch):
    from data.pipelines.rfp_intake import proposal_graph as part2
    from services.async_tasks import rfp_tasks

    routed = []
    monkeypatch.setattr(part2, "run_proposal", lambda ticket_id: "en_evaluación")
    monkeypatch.setattr(rfp_tasks.start_rfp_approvals, "delay", lambda ticket_id: routed.append(ticket_id))
    rfp_tasks.generate_rfp_proposal.run("TCK-aaaaaaaaaaaa")
    assert routed == ["TCK-aaaaaaaaaaaa"]
