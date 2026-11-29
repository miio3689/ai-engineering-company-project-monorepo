"""Unit tests of the LangGraph agent: structure, routing between RAG and tools,
node contract, fallback, checkpointing, traces and endpoint.

retrieve()/generate_answer_with_review(), the router model and the tools are mocked
(memory on fakeredis): no
Qdrant, no LLM, no live services.

    uv run --group test python -m pytest tests/pipelines/test_agent_graph.py
"""

from __future__ import annotations

from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.graph import END, START, StateGraph

from data.pipelines import rag
import fakeredis

from services.agent import nodes, router
from services.agent.memory import store as memory_store_module
from services.agent.memory.store import MemoryStore
from services.agent.guardrails import events as guard_events_module
from services.agent.guardrails.events import GuardEvents
from services.agent.graph import AgentGraphError, build_graph, compile_agent_graph
from services.agent.runner import AgentRunError, run_agent
from services.agent.state import AgentState
from services.agent.tools import incidents as incident_tool
from services.agent.tools import inventory as inventory_tool
from services.agent.tracing import load_trace

CHUNK = {
    "company": "brasaland",
    "source_document": "loyalty-program",
    "section": "Niveles del programa",
    "chunk_index": 1,
    "text": "- Oro (50+ puntos): 15% de descuento permanente.",
    "score": 0.55,
}
TICKET = {
    "id": 3, "title": "Cámara de frío sin enfriar", "description": "La cámara 2 marca 9 °C.",
    "category": "equipment_failure", "status": "in_progress", "origin": "branch", "branch": "miami_doral",
    "created_at": "2026-11-23T09:48:00+00:00", "updated_at": "2026-11-27T10:00:00+00:00",
}


@pytest.fixture
def calls(monkeypatch):
    """Mock every external step and record how the graph calls them."""
    record = {"retrieve": [], "generate": [], "incidents": [], "stock": [], "context": [CHUNK],
              "plan": {"sources": ["knowledge"]}, "incident_status": "found", "stock_status": "found"}

    def fake_retrieve(question, **kwargs):
        record["retrieve"].append(question)
        return list(record["context"])

    def fake_generate(question, context, review_instructions=None):
        record["generate"].append((question, [block for block in context if block.get("source_document") != "agent-memory"]))
        return "Respuesta del modelo.", None

    def monolithic_query(question):
        raise AssertionError("the graph must not call the monolithic query()")

    def fake_plan(question):
        if isinstance(record["plan"], Exception):
            raise record["plan"]
        return router.RoutePlan(**record["plan"])

    def fake_incidents(query, client=None):
        record["incidents"].append(query)
        found = record["incident_status"] == "found"
        return incident_tool.IncidentLookupResult(
            status=record["incident_status"], query=query, incidents=[TICKET] if found else [], total=int(found)
        )

    def fake_stock(query, client=None):
        record["stock"].append(query)
        return inventory_tool.StockLookupResult(status=record["stock_status"], query=query)

    monkeypatch.setattr(rag, "retrieve", fake_retrieve)
    monkeypatch.setattr(rag, "generate_answer_with_review", fake_generate)
    monkeypatch.setattr(memory_store_module, "_store", MemoryStore(fakeredis.FakeRedis(decode_responses=True)))
    monkeypatch.setattr(guard_events_module, "_events", GuardEvents(fakeredis.FakeRedis(decode_responses=True)))
    monkeypatch.setattr(rag, "query", monolithic_query)
    monkeypatch.setattr(router, "plan_with_model", fake_plan)
    monkeypatch.setattr(incident_tool, "lookup_incidents", fake_incidents)
    monkeypatch.setattr(inventory_tool, "lookup_stock", fake_stock)
    return record


@pytest.fixture
def graph():
    return compile_agent_graph(checkpointer=InMemorySaver())


def run(question, graph, tmp_path):
    return run_agent(question, graph=graph, traces_dir=tmp_path)


# ------------------------------------------------------------- compilation

def test_graph_compiles_with_single_purpose_nodes():
    compiled = compile_agent_graph(checkpointer=InMemorySaver())
    assert set(compiled.get_graph().nodes) - {START, END} == {
        nodes.RESOLVE_MEMORY, nodes.RECEIVE, nodes.GUARD_INPUT, nodes.RECALL, nodes.PLAN, nodes.INCIDENTS, nodes.INVENTORY,
        nodes.RETRIEVE, nodes.REFUSE, nodes.CASUAL, nodes.GUARD_OUTPUT,
        nodes.GENERATE, nodes.TOOL_FALLBACK, nodes.NO_INFORMATION,
    }


def test_compilation_fails_clearly_on_a_node_without_connections():
    graph = build_graph()
    graph.add_node("orphan", lambda state: {})
    with pytest.raises(AgentGraphError, match="orphan"):
        compile_agent_graph(graph)


def test_compilation_fails_clearly_on_an_edge_to_an_unknown_node():
    graph = StateGraph(AgentState)
    graph.add_node(nodes.RECEIVE, nodes.receive_question)
    graph.add_edge(START, nodes.RECEIVE)
    graph.add_edge(nodes.RECEIVE, "missing")
    with pytest.raises(AgentGraphError, match="No se pudo compilar"):
        compile_agent_graph(graph)


# ------------------------------------------------- routing: RAG vs tools

def test_manual_question_uses_only_the_rag(graph, calls, tmp_path):
    result = run("  ¿Cuántos puntos  para Oro? ", graph, tmp_path)

    assert result.trace.node_order == [nodes.RESOLVE_MEMORY, nodes.RECEIVE, nodes.GUARD_INPUT, nodes.RECALL, nodes.PLAN, nodes.RETRIEVE, nodes.GENERATE, nodes.GUARD_OUTPUT]
    assert result.trace.sources == ["agent_memory", "rag"] and calls["incidents"] == calls["stock"] == []
    assert calls["retrieve"] == ["¿Cuántos puntos para Oro?"]  # once, normalized
    assert calls["generate"] == [("¿Cuántos puntos para Oro?", [CHUNK])]  # retrieve's own output


def test_ticket_question_uses_only_the_incidents_tool(graph, calls, tmp_path):
    calls["plan"] = {"sources": ["incidents"], "ticket_id": 3}
    result = run("¿En qué estado está el ticket 3?", graph, tmp_path)

    assert result.trace.node_order == [nodes.RESOLVE_MEMORY, nodes.RECEIVE, nodes.GUARD_INPUT, nodes.RECALL, nodes.PLAN, nodes.INCIDENTS, nodes.GENERATE, nodes.GUARD_OUTPUT]
    assert result.trace.sources == ["agent_memory", "incidents_tool"] and calls["retrieve"] == []
    assert calls["incidents"][0].ticket_id == 3
    (_, context), = calls["generate"]
    assert "Incidencia #3" in context[0]["text"] and "En progreso" in context[0]["text"]  # the live status


def test_question_needing_both_runs_the_tool_then_the_rag(graph, calls, tmp_path):
    calls["plan"] = {"sources": ["knowledge", "incidents"], "ticket_id": 3}
    result = run("¿La incidencia 3 sigue abierta y qué dice el protocolo de desperdicio?", graph, tmp_path)

    assert result.trace.node_order == [nodes.RESOLVE_MEMORY, nodes.RECEIVE, nodes.GUARD_INPUT, nodes.RECALL, nodes.PLAN, nodes.INCIDENTS, nodes.RETRIEVE, nodes.GENERATE, nodes.GUARD_OUTPUT]
    assert result.trace.sources == ["agent_memory", "incidents_tool", "rag"]
    (_, context), = calls["generate"]
    assert CHUNK in context and any("Incidencia #3" in block["text"] for block in context)


def test_stock_question_uses_only_the_inventory_tool(graph, calls, tmp_path):
    calls["plan"] = {"sources": ["inventory"], "product": "lomo de res"}
    result = run("¿Tenemos stock de lomo de res?", graph, tmp_path)
    assert result.trace.sources == ["agent_memory", "inventory_tool"] and calls["stock"][0].product == "lomo de res"
    assert calls["retrieve"] == [] and calls["incidents"] == []


def test_router_falls_back_to_rules_when_the_model_fails(graph, calls, tmp_path):
    calls["plan"] = RuntimeError("gateway down")
    result = run("¿En qué estado está el ticket 482?", graph, tmp_path)

    plan = result.trace.step(nodes.PLAN).output["plan"]
    assert plan["decided_by"] == "rules" and plan["sources"] == ["incidents"] and plan["ticket_id"] == 482


def test_rules_detect_ticket_status_filters_and_stock():
    assert router.plan_with_rules("dame el estado del caso 5").ticket_id == 5
    assert router.plan_with_rules("¿Qué incidencias hay abiertas?").incident_status.value == "open"
    stock = router.plan_with_rules("¿Hay stock de pechuga de pollo?")
    assert stock.sources == ["inventory"] and stock.product == "pechuga de pollo"
    assert router.plan_with_rules("¿Qué alérgenos tiene la Ensalada Tropical?").sources == ["knowledge"]


def test_inventory_without_a_product_is_dropped_from_the_plan():
    plan = router.RoutePlan(sources=["inventory"], product=None).consistent()
    assert plan.sources == ["knowledge"]


# ---------------------------------------------------------------- fallback

@pytest.mark.parametrize("status", ["timeout", "unavailable", "not_found"])
def test_a_failing_tool_routes_to_an_honest_fallback_without_the_model(graph, calls, tmp_path, status):
    calls["plan"] = {"sources": ["incidents"], "ticket_id": 482}
    calls["incident_status"] = status
    result = run("¿En qué estado está el ticket 482?", graph, tmp_path)

    assert result.trace.node_order[-2:] == [nodes.TOOL_FALLBACK, nodes.GUARD_OUTPUT] and calls["generate"] == []
    assert "482" in result.answer
    assert not any(state in result.answer for state in ("Abierta", "En progreso", "Resuelta"))  # no invented state
    assert result.trace.sources_used == [{"source": "agent_memory", "node": nodes.RECALL, "outcome": "0 bloques de memoria"},
                                         {"source": "incidents_tool", "node": nodes.INCIDENTS, "outcome": status}]


def test_failed_tool_plus_useful_manuals_answers_both_parts(graph, calls, tmp_path):
    calls["plan"] = {"sources": ["incidents", "knowledge"], "ticket_id": 482}
    calls["incident_status"] = "timeout"
    result = run("¿El ticket 482 sigue abierto y quién aprueba pedidos de emergencia?", graph, tmp_path)

    assert result.trace.node_order[-2:] == [nodes.GENERATE, nodes.GUARD_OUTPUT]
    assert result.answer.startswith("No pude confirmar el estado de la incidencia #482")
    assert result.answer.endswith("Respuesta del modelo.")


def test_no_context_routes_to_the_honest_answer_without_calling_the_model(graph, calls, tmp_path):
    calls["context"] = []
    result = run("¿Cuánto cuesta el Lomo?", graph, tmp_path)
    assert result.trace.node_order[-2:] == [nodes.NO_INFORMATION, nodes.GUARD_OUTPUT]
    assert result.answer == rag.NO_INFORMATION_ANSWER and calls["generate"] == []


@pytest.mark.parametrize("question", ["", "   ", "ok"])
def test_empty_question_ends_before_routing(graph, calls, tmp_path, question):
    result = run(question, graph, tmp_path)
    assert result.trace.node_order == [nodes.RESOLVE_MEMORY, nodes.RECEIVE]
    assert result.error == nodes.INVALID_QUESTION_MESSAGE and calls["retrieve"] == calls["incidents"] == []


# ------------------------------------------------------------ checkpointing

def test_every_transition_is_checkpointed(graph, calls, tmp_path):
    result = run("¿Nivel Oro?", graph, tmp_path)
    history = list(graph.get_state_history({"configurable": {"thread_id": result.run_id}}))
    after_retrieve = next(snapshot for snapshot in history if snapshot.next == (nodes.GENERATE,))
    assert after_retrieve.values["context"] == [CHUNK]  # inspectable state between nodes
    assert len(history) == 10  # input, START and one per node (8)


def test_a_run_can_be_paused_and_resumed_from_its_checkpoint(calls):
    graph = build_graph().compile(checkpointer=InMemorySaver(), interrupt_before=[nodes.GENERATE])
    config = {"configurable": {"thread_id": "resume-test"}}

    graph.invoke({"question": "¿Nivel Oro?"}, config)
    paused = graph.get_state(config)
    assert paused.next == (nodes.GENERATE,) and "answer" not in paused.values

    final = graph.invoke(None, config)  # resume from the checkpoint, no new retrieval
    assert final["answer"] == "Respuesta del modelo." and len(calls["retrieve"]) == 1


# ------------------------------------------------------------------ traces

def test_each_run_saves_a_queryable_trace_with_its_sources(graph, calls, tmp_path):
    calls["plan"] = {"sources": ["incidents", "knowledge"], "ticket_id": 3}
    result = run("¿Ticket 3 y nivel Oro?", graph, tmp_path)
    saved = load_trace(result.run_id, directory=tmp_path)

    assert saved.status == "completed" and saved.answer == result.answer
    assert saved.sources_used == [
        {"source": "agent_memory", "node": nodes.RECALL, "outcome": "0 bloques de memoria"},
        {"source": "incidents_tool", "node": nodes.INCIDENTS, "outcome": "found"},
        {"source": "rag", "node": nodes.RETRIEVE, "outcome": "1 chunks"},
    ]
    assert saved.step(nodes.INCIDENTS).output["incident_result"]["incidents"][0]["status"] == "in_progress"
    assert saved.step(nodes.PLAN).next == [nodes.INCIDENTS]


def test_a_failing_node_is_traced_and_raised_as_an_agent_error(graph, calls, monkeypatch, tmp_path):
    def broken(question, context, review_instructions=None):
        raise ConnectionError("gateway down")

    monkeypatch.setattr(rag, "generate_answer_with_review", broken)
    with pytest.raises(AgentRunError) as error:
        run("¿Nivel Oro?", graph, tmp_path)

    saved = load_trace(error.value.run_id, directory=tmp_path)
    assert saved.status == "failed" and nodes.GENERATE in saved.error
    assert saved.step(nodes.GENERATE).error == "gateway down"


# ---------------------------------------------------------------- endpoint

@pytest.fixture
def api(monkeypatch):
    import services.api.tests  # noqa: F401  sets the fake JWT_SECRET_KEY the API needs to import
    from services.api.auth_security import get_current_user
    from services.api.routes import agent as route

    app = FastAPI()
    app.include_router(route.router)
    app.dependency_overrides[get_current_user] = lambda: SimpleNamespace(id=1, email="gerente@brasaland.test")
    return TestClient(app), route, monkeypatch


def _run(answer=None, error=None):
    return SimpleNamespace(run_id="run-1", answer=answer, error=error, conversation_id="conv-0001", memory_pending=False)


def test_endpoint_returns_the_graph_answer_and_its_run_id(api):
    client, route, monkeypatch = api
    monkeypatch.setattr(route, "run_agent", lambda question, **kwargs: _run(answer="Con 50 puntos."))
    response = client.post("/agent/query", json={"question": "¿Nivel Oro?"})
    assert response.status_code == 200
    assert response.json() == {"answer": "Con 50 puntos.", "run_id": "run-1", "conversation_id": "conv-0001",
                               "memory_pending": False}


def test_endpoint_maps_a_rejected_question_to_422(api):
    client, route, monkeypatch = api
    monkeypatch.setattr(route, "run_agent", lambda question, **kwargs: _run(error=nodes.INVALID_QUESTION_MESSAGE))
    response = client.post("/agent/query", json={"question": " "})
    assert response.status_code == 422 and response.json()["detail"] == nodes.INVALID_QUESTION_MESSAGE


def test_endpoint_hides_internal_errors(api):
    client, route, monkeypatch = api

    def failing(question, **kwargs):
        raise AgentRunError("run-9", "ConnectionError en el nodo generate_answer: gateway down")

    monkeypatch.setattr(route, "run_agent", failing)
    response = client.post("/agent/query", json={"question": "¿Nivel Oro?"})
    body = response.json()
    assert response.status_code == 503 and "run-9" in body["detail"]
    assert "ConnectionError" not in body["detail"] and "Traceback" not in response.text
