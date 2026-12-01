"""RFP proposal (Hito 9, Part 2): generators, parallel evaluators and the generator-evaluator cycle.

Deterministic: the model is replaced by fakes and PostgreSQL by SQLite with the
same SQLModel tables. The Part 2 input is a Part 1 routing handoff written to
the database exactly as the Part 1 graph writes it.
"""

from __future__ import annotations

import threading
from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlmodel import create_engine

from data.pipelines.rfp_intake import evaluation, generation, llm, proposal_graph, store
from data.pipelines.rfp_intake.departments import DEPARTMENT_IDS

METADATA = {
    "client_name": "Sunset Bay Resorts, LLC",
    "location": "Florida",
    "service_type": "concesion",
    "scope": "Concesión de parrilla co-branded en 3 resorts.",
    "volume": {"ubicaciones": 3, "comensales": None},
    "deadline": "September 2, 2026",
    "budget_range": {"minimo": 60000, "maximo": 75000, "moneda": "USD", "periodo": "anual"},
    "estimated_annual_value_usd": 75000,
    "requires_ceo_approval": True,
    "missing_fields": ["duración del contrato"],
}


def workstream(department_id: str, *aspects: str) -> dict:
    return {
        "department_id": department_id,
        "owner": {"marketing": "Camila Ospina", "operaciones": "Felipe Guerrero",
                  "procurement": "Lucía Fernández", "training": "Jake Morrison"}[department_id],
        "ask": [f"Revisar {a}" for a in aspects],
        "key_aspects": [{"aspecto": a, "detalle": f"Detalle de {a}", "evidencia": None} for a in aspects],
        "open_questions": ["¿Duración del contrato?"],
        "missing_data": ["Comensales por día"],
        "risks": [],
    }


PAYLOAD = {
    "version": 1,
    "ticket_id": "TCK-aaaaaaaaaaaa",
    "metadata": METADATA,
    "summary": "Sunset Bay Resorts pide una concesión co-branded en 3 resorts de Florida.",
    "workstreams": [
        workstream("marketing", "Co-branding y exclusividad"),
        workstream("operaciones", "Plan de personal estacional"),
        workstream("procurement", "Ingredientes del plato exclusivo"),
    ],
}

PROSE = (
    "Brasaland propone operar una concesión de parrilla en las tres propiedades de Sunset Bay. "
    "Nuestro servicio se apoya en la calidad consistente de cada plato. "
    "Cada huésped recibe una experiencia cálida desde el primer saludo. "
    "Cuidamos la velocidad de servicio en las horas de mayor demanda. "
    "El equipo trabaja con procesos probados en nuestros catorce locales. "
    "La cocina usa cortes seleccionados y recetas estandarizadas. "
    "Cada resort tendrá un responsable de turno y un plan de limpieza diario. "
    "La propuesta incluye la formación del personal antes de abrir. "
    "Medimos la satisfacción de los huéspedes cada semana. "
    "Los resultados se comparten con el equipo del resort en una reunión mensual. "
    "El montaje de cada punto de venta requiere un mínimo de 10 días hábiles. "
    "Esta oferta tiene una validez de 30 días desde su emisión. "
    "La propuesta está sujeta a aprobación interna final antes de su emisión definitiva. "
    "El valor anual estimado es de 300.000.000 COP (75.000 USD). "
    "Quedamos atentos para resolver cualquier duda del equipo de Sunset Bay."
)


def good_answer(**overrides):
    answer = {
        "contenido": "### Propuesta de valor\n\n" + PROSE,
        "precios": [{"concepto": "Concesión anual", "tipo": "precio_cliente", "unidad": "anual",
                     "cop": 300_000_000, "usd": 75_000, "base": "rango del cliente"}],
        "supuestos": ["Operación todo el año."],
        "pendientes": ["Duración del contrato."],
    }
    answer.update(overrides)
    return answer


# ---------------------------------------------------------------- generators


def test_each_department_has_its_own_generator_prompt_and_section_format():
    prompts = {d: generation.generator_prompt(d, METADATA) for d in DEPARTMENT_IDS}
    assert len(set(prompts.values())) == 4
    assert "Plan operativo y costo de operación" in prompts["operaciones"] and "Felipe Guerrero" in prompts["operaciones"]
    assert "Desarrollo de receta" in prompts["training"] and "Jake Morrison" in prompts["training"]
    assert "calidad consistente" in prompts["marketing"] and "30 días" in prompts["marketing"]
    assert "sujeta a aprobación interna" in prompts["marketing"]  # > 50.000 USD/año


def test_generator_reads_the_part1_handoff_not_the_pdf_and_renders_both_currencies(monkeypatch):
    seen = {}

    def fake(system, user, *, agent):
        seen.update(system=system, user=user, agent=agent)
        return good_answer()

    monkeypatch.setattr(llm, "chat_json", fake)
    section = generation.generate_section("marketing", PAYLOAD, PAYLOAD["workstreams"][0])
    assert seen["agent"] == "generator:marketing"
    assert "Co-branding y exclusividad" in seen["user"] and "Sunset Bay Resorts, LLC" in seen["user"]
    assert "REQUEST FOR PROPOSAL" not in seen["user"] and "%PDF" not in seen["user"]
    draft = section["draft_content"]
    assert draft.startswith("## Propuesta de valor, marca y condiciones comerciales")
    assert "| Concesión anual | Precio al cliente | anual | 300.000.000 | 75.000 |" in draft
    assert section["price_items"][0]["cop"] == 300_000_000


def test_generator_receives_its_previous_draft_and_the_feedback_on_a_retry(monkeypatch):
    seen = {}
    monkeypatch.setattr(llm, "chat_json", lambda system, user, *, agent: seen.update(user=user) or good_answer())
    generation.generate_section(
        "operaciones", PAYLOAD, PAYLOAD["workstreams"][1],
        previous_draft="El montaje estará listo en 5 días hábiles.",
        feedback="[montaje-min-10-dias] Promete montaje en menos de 10 días hábiles.",
    )
    assert "NO pasó la evaluación" in seen["user"] and "[montaje-min-10-dias]" in seen["user"]
    assert "listo en 5 días hábiles" in seen["user"]


def test_an_empty_section_is_an_error_not_a_draft(monkeypatch):
    monkeypatch.setattr(llm, "chat_json", lambda system, user, *, agent: {"contenido": "  ", "precios": []})
    with pytest.raises(llm.LLMOutputError):
        generation.generate_section("marketing", PAYLOAD, PAYLOAD["workstreams"][0])


# ---------------------------------------------------------------- evaluators


def test_readability_passes_a_clear_section_and_fails_a_dense_or_short_one():
    assert evaluation.evaluate_readability(PROSE)["pass"] is True
    short = evaluation.evaluate_readability("Ofrecemos catering.")
    assert short["pass"] is False and "palabras" in short["details"]["problems"][0]
    dense = " ".join(["La operación integral de la concesión institucional contempla necesariamente la coordinación interdepartamental"] * 12) + "."
    result = evaluation.evaluate_readability(dense)
    assert result["pass"] is False and result["score"] > evaluation.MAX_FK_GRADE


def test_relevance_fails_when_a_key_aspect_of_the_rfp_is_not_covered():
    aspects = PAYLOAD["workstreams"][1]["key_aspects"] + [{"aspecto": "Tiempos de montaje", "detalle": "≥10 días"}]
    answer = {"aspectos": [{"aspecto": "Plan de personal estacional", "cubierto": True}]}  # "Tiempos de montaje" not reported
    result = evaluation.judge_relevance(answer, aspects)
    assert result["pass"] is False and result["missing_aspects"] == ["Tiempos de montaje"]
    covered = evaluation.judge_relevance(
        {"aspectos": [{"aspecto": a["aspecto"], "cubierto": True} for a in aspects]}, aspects
    )
    assert covered["pass"] is True and covered["details"]["coverage"] == 1.0


def test_relevance_fails_on_contradictions_with_the_rfp():
    aspects = [{"aspecto": "Plan de personal estacional"}]
    answer = {"aspectos": [{"aspecto": "Plan de personal estacional", "cubierto": True}],
              "contradicciones": ["Dice 5 resorts; la RFP dice 3."]}
    assert evaluation.judge_relevance(answer, aspects)["pass"] is False


def test_compliance_fails_a_draft_that_promises_setup_under_10_business_days():
    """BRIEFING §5: «Ninguna sección puede prometer tiempos de montaje/entrega menores a 10 días hábiles»."""
    draft = "El montaje de la concesión estará listo en 5 días hábiles desde la firma."
    result = evaluation.evaluate_compliance(draft, [], "operaciones", METADATA)
    assert result["pass"] is False
    assert [v["rule_id"] for v in result["violations"]] == ["montaje-min-10-dias"]


@pytest.mark.parametrize(
    "sentence",
    [
        "El montaje requiere un mínimo de 10 días hábiles.",
        "La entrega de insumos es semanal, cada 7 días.",
        "El proveedor entrega la carne en 3 días.",
        "El servicio inicia a las 12 y dura 2 horas.",
    ],
)
def test_setup_rule_does_not_fire_on_floors_frequencies_or_supplier_lead_times(sentence):
    assert evaluation.setup_promises_under_minimum(sentence) == []


@pytest.mark.parametrize(
    "sentence",
    ["Arranque en una semana.", "Instalación inmediata en cada resort.", "Montaje: 7 días hábiles.", "Entrega en menos de 8 días."],
)
def test_setup_rule_catches_other_ways_of_promising_less_than_10_days(sentence):
    assert evaluation.setup_promises_under_minimum(sentence) == [sentence]


def test_compliance_requires_every_price_in_cop_and_usd():
    result = evaluation.evaluate_compliance(
        "El costo de insumos es de 3.000 USD al mes.",
        [{"concepto": "Insumos", "cop": None, "usd": 3000}, {"concepto": "Montaje", "cop": 1_000_000, "usd": 3000}],
        "procurement",
        METADATA,
    )
    rules = [v["rule_id"] for v in result["violations"]]
    assert rules == ["precio-cop-usd"] * 3  # one-currency sentence, missing COP, inconsistent pair


def test_compliance_rejects_competitor_names_but_not_the_client():
    draft = "Nuestro servicio supera a Texas Roadhouse en los resorts de Sunset Bay Resorts."
    result = evaluation.evaluate_compliance(draft, [], "operaciones", METADATA, brand_names=["Sunset Bay Resorts"])
    assert [v["evidence"] for v in result["violations"] if v["rule_id"] == "sin-competidores"] == ["Texas Roadhouse"]


def test_marketing_section_carries_the_proposal_level_rules():
    result = evaluation.evaluate_compliance(PROSE, [], "marketing", METADATA)
    assert result["pass"] is True
    assert {"pilares-marca", "validez-30-dias", "aprobacion-ceo-50k"} <= set(result["rule_ids"])
    bare = evaluation.evaluate_compliance("Ofrecemos una oferta en firme.", [], "marketing", METADATA)
    assert {"pilares-marca", "validez-30-dias", "aprobacion-ceo-50k"} == {v["rule_id"] for v in bare["violations"]}


def test_evaluation_result_has_the_required_shape_and_actionable_feedback():
    readability = evaluation.evaluate_readability(PROSE)
    relevance = evaluation.judge_relevance({"aspectos": []}, [{"aspecto": "Plan de personal estacional", "detalle": "temporada alta"}])
    compliance = evaluation.evaluate_compliance("Montaje en 5 días hábiles.", [], "operaciones", METADATA)
    result = evaluation.build_evaluation_result("TCK-aaaaaaaaaaaa", "operaciones", 1, readability, relevance, compliance)
    assert set(result) >= {"section_id", "department_id", "readability", "relevance", "compliance", "overall_pass", "feedback_for_generator"}
    assert set(result["readability"]) == {"pass", "score", "details"}
    assert {"pass", "missing_aspects"} <= set(result["relevance"])
    assert set(result["compliance"]) == {"pass", "rule_ids", "violations"}
    assert result["overall_pass"] is False
    assert "[montaje-min-10-dias]" in result["feedback_for_generator"] and "Montaje en 5 días hábiles" in result["feedback_for_generator"]
    assert "[pertinencia] Trata de forma concreta «Plan de personal estacional»" in result["feedback_for_generator"]


# ------------------------------------------------- generator-evaluator cycle


@pytest.fixture()
def db(tmp_path, monkeypatch):
    engine = create_engine(f"sqlite:///{tmp_path / 'rfp.db'}", connect_args={"check_same_thread": False})
    store.set_engine(engine)
    monkeypatch.setattr(proposal_graph, "USE_KNOWLEDGE_BASE", False)
    monkeypatch.setattr(proposal_graph, "MAX_ITERATIONS", 3)
    yield engine
    store.set_engine(None)


def analysed_ticket() -> str:
    """A ticket exactly as Part 1 leaves it: analisis_completo + sections + pending handoff."""
    ticket = store.create_ticket(ticket_id="TCK-aaaaaaaaaaaa", original_filename="brasaland-request-1.pdf",
                                 raw_pdf_path="data/raw/rfp/TCK-aaaaaaaaaaaa.pdf", uploaded_by="camila")
    store.save_metadata(ticket.ticket_id, client_name=METADATA["client_name"], requires_ceo_approval=True)
    for ws in PAYLOAD["workstreams"]:
        store.save_section(ticket.ticket_id, ws["department_id"], owner=ws["owner"], key_aspects=ws["key_aspects"])
    store.save_handoff(ticket.ticket_id, PAYLOAD)
    store.update_ticket(ticket.ticket_id, status="analisis_completo", stage="analisis_completo")
    return ticket.ticket_id


class FakeModel:
    """Generator / relevance / brand-detector stand-in, keyed by agent name."""

    def __init__(self, bad: dict[str, int] | None = None):
        self.bad = bad or {}  # department -> how many first drafts promise a 5-day setup
        self.calls: dict[str, int] = {}
        self.inputs: dict[str, list[str]] = {}
        self.lock = threading.Lock()

    def __call__(self, system, user, *, agent):
        kind, _, department = agent.partition(":")
        with self.lock:
            self.calls[agent] = self.calls.get(agent, 0) + 1
            self.inputs.setdefault(agent, []).append(user)
            count = self.calls[agent]
        if kind == "generator":
            if count <= self.bad.get(department, 0):
                return good_answer(contenido="### Plan\n\n" + PROSE + " El montaje estará listo en 5 días hábiles.")
            return good_answer()
        if kind == "relevance":
            return {"aspectos": [{"aspecto": a["aspecto"], "cubierto": True}
                                 for ws in PAYLOAD["workstreams"] if ws["department_id"] == department
                                 for a in ws["key_aspects"]]}
        if agent == "compliance:brands":
            return {"marcas": []}
        raise AssertionError(agent)


def test_all_sections_pass_first_time_and_go_to_part3(db, monkeypatch):
    model = FakeModel()
    monkeypatch.setattr(llm, "chat_json", model)
    ticket_id = analysed_ticket()
    statuses = []
    original_update, original_transition = store.update_ticket, store.transition_status

    def spy_update(tid, **fields):
        statuses.append(fields.get("status"))
        return original_update(tid, **fields)

    def spy_transition(tid, from_status, to_status, **kwargs):
        moved = original_transition(tid, from_status, to_status, **kwargs)
        if moved:
            statuses.append(to_status)
        return moved

    monkeypatch.setattr(store, "update_ticket", spy_update)
    monkeypatch.setattr(store, "transition_status", spy_transition)

    assert proposal_graph.run_proposal(ticket_id) == "en_evaluación"

    # Three departments finish their first draft at the same time: the ticket moves
    # to en_evaluación exactly once (atomic transition), then the final status.
    assert [s for s in statuses if s] == ["generando_borrador", "en_evaluación", "en_evaluación"]
    ticket = store.get_ticket(ticket_id)
    assert ticket.status == "en_evaluación" and ticket.stage == "listo_para_aprobacion"
    assert store.get_handoff(ticket_id).status == "tomado"
    sections = {s.department_id: s for s in store.get_sections(ticket_id)}
    assert all(s.generation_status == "evaluacion_superada" and s.iterations == 1 for s in sections.values())
    assert sections["marketing"].evaluation_results["overall_pass"] is True
    handoff = store.get_approval_handoff(ticket_id)
    assert handoff.status == "pendiente" and handoff.target_stage == "esperando_aprobación"
    assert handoff.payload["ticket_id"] == ticket_id and handoff.payload["needs_human_review"] == []
    for section in handoff.payload["sections"]:
        assert section["draft_content"] and section["evaluation_result"]["overall_pass"] is True
    assert handoff.payload["kpis"]["average_iterations"] == 1


def test_a_failing_section_goes_back_to_its_generator_with_the_feedback(db, monkeypatch):
    model = FakeModel(bad={"operaciones": 1})
    monkeypatch.setattr(llm, "chat_json", model)
    ticket_id = analysed_ticket()

    proposal_graph.run_proposal(ticket_id)

    assert model.calls["generator:operaciones"] == 2 and model.calls["generator:marketing"] == 1
    retry_input = model.inputs["generator:operaciones"][1]
    assert "[montaje-min-10-dias]" in retry_input and "5 días hábiles" in retry_input
    history = [i for i in store.get_iterations(ticket_id) if i.department_id == "operaciones"]
    assert [i.evaluation["overall_pass"] for i in history] == [False, True]
    assert history[0].evaluation["compliance"]["violations"][0]["rule_id"] == "montaje-min-10-dias"
    assert store.get_ticket(ticket_id).stage == "listo_para_aprobacion"


def test_a_section_that_never_passes_ends_needs_human_review_and_still_goes_to_part3(db, monkeypatch):
    model = FakeModel(bad={"procurement": 99})
    monkeypatch.setattr(llm, "chat_json", model)
    ticket_id = analysed_ticket()

    assert proposal_graph.run_proposal(ticket_id) == "needs_human_review"

    assert model.calls["generator:procurement"] == 3  # the iteration limit, never more
    ticket = store.get_ticket(ticket_id)
    assert ticket.status == "needs_human_review" and ticket.error is None
    procurement = next(s for s in store.get_sections(ticket_id) if s.department_id == "procurement")
    assert procurement.generation_status == "needs_human_review" and procurement.iterations == 3
    assert procurement.evaluation_results["overall_pass"] is False and procurement.draft_content
    payload = store.get_approval_handoff(ticket_id).payload
    assert payload["needs_human_review"] == ["procurement"]
    by_id = {s["department_id"]: s for s in payload["sections"]}
    assert set(by_id) == {"marketing", "operaciones", "procurement"}  # nothing dropped
    assert by_id["procurement"]["provisional"] is True and by_id["procurement"]["evaluation_result"]["iteration"] == 3
    assert by_id["marketing"]["status"] == "evaluacion_superada"


def test_a_ticket_is_drafted_once_and_a_failed_run_releases_the_handoff(db, monkeypatch):
    ticket_id = analysed_ticket()

    def broken(system, user, *, agent):
        raise llm.LLMOutputError("gateway down")

    monkeypatch.setattr(llm, "chat_json", broken)
    with pytest.raises(Exception):
        proposal_graph.run_proposal(ticket_id)
    assert store.get_handoff(ticket_id).status == "pendiente"  # a retry can take it again
    assert "gateway down" in store.get_ticket(ticket_id).error

    monkeypatch.setattr(llm, "chat_json", FakeModel())
    proposal_graph.run_proposal(ticket_id)
    assert store.get_ticket(ticket_id).error is None
    with pytest.raises(proposal_graph.NothingToDraft):
        proposal_graph.run_proposal(ticket_id)


def test_the_three_evaluators_run_in_parallel_after_each_draft():
    graph = proposal_graph.build_section_graph().get_graph()
    edges = {(e.source, e.target) for e in graph.edges}
    for evaluator in ("eval_readability", "eval_relevance", "eval_compliance"):
        assert ("generate", evaluator) in edges and (evaluator, "judge") in edges
    assert ("judge", "generate") in edges and ("judge", "finalize") in edges


# ---------------------------------------------------------------------- API


@pytest.fixture()
def client(db, monkeypatch):
    import services.api.tests  # noqa: F401  sets the fake JWT_SECRET_KEY the API needs to import
    from services.api.auth_security import get_current_user
    from services.api.routes import rfp as rfp_routes
    from services.async_tasks import rfp_tasks

    enqueued = []
    monkeypatch.setattr(rfp_tasks.generate_rfp_proposal, "delay", lambda ticket_id: enqueued.append(ticket_id))
    app = FastAPI()
    app.include_router(rfp_routes.router)
    app.dependency_overrides[get_current_user] = lambda: SimpleNamespace(email="camila@brasaland.test")
    test_client = TestClient(app)
    test_client.enqueued = enqueued
    return test_client


def test_proposal_endpoint_enqueues_part2_only_for_a_pending_handoff(client, monkeypatch):
    ticket_id = analysed_ticket()
    response = client.post(f"/rfp/tickets/{ticket_id}/proposal")
    assert response.status_code == 202 and client.enqueued == [ticket_id]

    monkeypatch.setattr(llm, "chat_json", FakeModel(bad={"procurement": 99}))
    proposal_graph.run_proposal(ticket_id)
    assert client.post(f"/rfp/tickets/{ticket_id}/proposal").status_code == 409

    detail = client.get(f"/rfp/tickets/{ticket_id}").json()
    assert detail["status"] == "needs_human_review"
    assert detail["approval_handoff"]["needs_human_review"] == ["procurement"]
    procurement = next(s for s in detail["sections"] if s["department_id"] == "procurement")
    assert [h["iteration"] for h in procurement["history"]] == [1, 2, 3]
    assert procurement["evaluation_results"]["compliance"]["pass"] is False


def test_part1_routes_the_analysed_ticket_to_part2(monkeypatch):
    from data.pipelines.rfp_intake import graph
    from services.async_tasks import rfp_tasks

    routed = []
    monkeypatch.setattr(graph, "run_ticket", lambda ticket_id: "analisis_completo")
    monkeypatch.setattr(rfp_tasks.generate_rfp_proposal, "delay", lambda ticket_id: routed.append(ticket_id))
    assert rfp_tasks.process_rfp_ticket.run("TCK-aaaaaaaaaaaa")["status"] == "analisis_completo"
    assert routed == ["TCK-aaaaaaaaaaaa"]

    monkeypatch.setattr(graph, "run_ticket", lambda ticket_id: "descartado")
    rfp_tasks.process_rfp_ticket.run("TCK-bbbbbbbbbbbb")
    assert routed == ["TCK-aaaaaaaaaaaa"]  # a discarded document is never drafted


def test_amounts_that_are_not_brasaland_prices_do_not_need_both_currencies():
    """The client's own budget and the internal 50.000 USD threshold are not prices."""
    draft = "Su presupuesto de 60,000 a 75,000 USD por año encaja con nuestra propuesta."
    assert evaluation.price_sentences_missing_currency(draft, METADATA) == []
    assert evaluation.price_sentences_missing_currency("Cobramos 80.000 USD al año.", METADATA) != []


def test_supply_lead_times_are_not_setup_promises():
    assert evaluation.setup_promises_under_minimum("Las proteínas se piden cada semana con entrega en 48 horas.") == []


def test_relevance_rejects_client_volumes_the_rfp_does_not_give_and_ignores_non_contradictions():
    aspects = [{"aspecto": "Plan de personal estacional"}]
    covered = {"aspectos": [{"aspecto": "Plan de personal estacional", "cubierto": True}],
               "contradicciones": ["No hay contradicción directa: es un supuesto razonable."]}
    assert evaluation.judge_relevance(covered, aspects, "Atendemos 3 resorts.", METADATA)["pass"] is True
    invented = evaluation.judge_relevance(covered, aspects, "Calculamos 200 cubiertos por día en 3 resorts.", METADATA)
    assert invented["pass"] is False
    assert "200 cubiertos" in invented["details"]["contradictions"][0]


def test_client_figures_derived_from_the_rfp_are_not_invented_and_thousands_stay_whole():
    letter = {"volume": {"comensales": 220, "frecuencia": "martes y jueves"}}
    assert evaluation.invented_client_figures("Servimos 440 cubiertos por semana.", letter) == []
    assert evaluation.invented_client_figures("Servimos 1.000 cubiertos por semana.", letter) == ["1.000 cubiertos"]


def test_internal_approval_aspects_are_not_required_in_the_client_text():
    aspects = [{"aspecto": "Aprobación de la CEO"}, {"aspecto": "Plan de personal estacional"}]
    assert [a["aspecto"] for a in evaluation.client_facing_aspects(aspects)] == ["Plan de personal estacional"]


def test_only_one_concurrent_writer_moves_the_ticket_to_evaluation(db):
    ticket_id = analysed_ticket()
    store.update_ticket(ticket_id, status="generando_borrador")
    results = []
    threads = [
        threading.Thread(
            target=lambda: results.append(
                store.transition_status(ticket_id, "generando_borrador", "en_evaluación", stage="evaluando")
            )
        )
        for _ in range(4)
    ]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert sorted(results) == [False, False, False, True]
    assert store.get_ticket(ticket_id).status == "en_evaluación"
