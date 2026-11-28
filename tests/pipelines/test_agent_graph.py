"""Unit tests of the LangGraph agent: structure, routing, node contract,
checkpointing, traces and endpoint. retrieve()/generate_answer() are mocked:
no Qdrant, no LLM.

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
from services.agent import nodes
from services.agent.graph import AgentGraphError, build_graph, compile_agent_graph
from services.agent.runner import AgentRunError, run_agent
from services.agent.state import AgentState
from services.agent.tracing import load_trace

CHUNK = {
    "company": "brasaland",
    "source_document": "loyalty-program",
    "section": "Niveles del programa",
    "chunk_index": 1,
    "text": "- Oro (50+ puntos): 15% de descuento permanente.",
    "score": 0.55,
}


@pytest.fixture
def calls(monkeypatch):
    """Mock the RAG steps and record how the graph calls them."""
    record = {"retrieve": [], "generate": [], "context": [CHUNK]}

    def fake_retrieve(question, **kwargs):
        record["retrieve"].append(question)
        return list(record["context"])

    def fake_generate(question, context):
        record["generate"].append((question, context))
        return "Con 50 puntos ya eres nivel Oro."

    def monolithic_query(question):
        raise AssertionError("the graph must not call the monolithic query()")

    monkeypatch.setattr(rag, "retrieve", fake_retrieve)
    monkeypatch.setattr(rag, "generate_answer", fake_generate)
    monkeypatch.setattr(rag, "query", monolithic_query)
    return record


@pytest.fixture
def graph():
    return compile_agent_graph(checkpointer=InMemorySaver())


# ------------------------------------------------------------- compilation

def test_graph_compiles_with_the_four_single_purpose_nodes():
    compiled = compile_agent_graph(checkpointer=InMemorySaver())
    assert set(compiled.get_graph().nodes) - {START, END} == {
        nodes.RECEIVE, nodes.RETRIEVE, nodes.GENERATE, nodes.NO_INFORMATION,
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


# ------------------------------------------------------- routing / contract

def test_valid_question_runs_retrieve_then_generation_with_the_same_context(graph, calls, tmp_path):
    run = run_agent("  ¿Cuántos puntos  para Oro? ", graph=graph, traces_dir=tmp_path)

    assert run.answer == "Con 50 puntos ya eres nivel Oro."
    assert run.trace.node_order == [nodes.RECEIVE, nodes.RETRIEVE, nodes.GENERATE]
    assert calls["retrieve"] == ["¿Cuántos puntos para Oro?"]  # once, normalized
    assert calls["generate"] == [("¿Cuántos puntos para Oro?", [CHUNK])]  # retrieve's own output


def test_no_context_routes_to_the_honest_answer_without_calling_the_model(graph, calls, tmp_path):
    calls["context"] = []
    run = run_agent("¿Cuánto cuesta el Lomo?", graph=graph, traces_dir=tmp_path)
    assert run.trace.node_order == [nodes.RECEIVE, nodes.RETRIEVE, nodes.NO_INFORMATION]
    assert run.answer == rag.NO_INFORMATION_ANSWER and calls["generate"] == []


@pytest.mark.parametrize("question", ["", "   ", "ok"])
def test_empty_question_ends_before_retrieval(graph, calls, tmp_path, question):
    run = run_agent(question, graph=graph, traces_dir=tmp_path)
    assert run.trace.node_order == [nodes.RECEIVE]
    assert run.error == nodes.INVALID_QUESTION_MESSAGE and calls["retrieve"] == []


# ------------------------------------------------------------ checkpointing

def test_every_transition_is_checkpointed(graph, calls, tmp_path):
    run = run_agent("¿Nivel Oro?", graph=graph, traces_dir=tmp_path)
    history = list(graph.get_state_history({"configurable": {"thread_id": run.run_id}}))
    after_retrieve = next(snapshot for snapshot in history if snapshot.next == (nodes.GENERATE,))
    assert after_retrieve.values["context"] == [CHUNK]  # inspectable state between nodes
    assert len(history) == 5


def test_a_run_can_be_paused_and_resumed_from_its_checkpoint(calls):
    graph = build_graph().compile(checkpointer=InMemorySaver(), interrupt_before=[nodes.GENERATE])
    config = {"configurable": {"thread_id": "resume-test"}}

    graph.invoke({"question": "¿Nivel Oro?"}, config)
    paused = graph.get_state(config)
    assert paused.next == (nodes.GENERATE,) and "answer" not in paused.values

    final = graph.invoke(None, config)  # resume from the checkpoint, no new retrieval
    assert final["answer"] == "Con 50 puntos ya eres nivel Oro." and len(calls["retrieve"]) == 1


# ------------------------------------------------------------------ traces

def test_each_run_saves_a_queryable_trace(graph, calls, tmp_path):
    run = run_agent("¿Nivel Oro?", graph=graph, traces_dir=tmp_path)
    saved = load_trace(run.run_id, directory=tmp_path)

    assert saved.status == "completed" and saved.answer == run.answer
    assert saved.node_order == [nodes.RECEIVE, nodes.RETRIEVE, nodes.GENERATE]
    assert saved.step(nodes.RETRIEVE).output["context"][0]["source_document"] == "loyalty-program"
    assert saved.step(nodes.RECEIVE).next == [nodes.RETRIEVE]


def test_a_failing_node_is_traced_and_raised_as_an_agent_error(graph, calls, monkeypatch, tmp_path):
    def broken(question, context):
        raise ConnectionError("gateway down")

    monkeypatch.setattr(rag, "generate_answer", broken)
    with pytest.raises(AgentRunError) as error:
        run_agent("¿Nivel Oro?", graph=graph, traces_dir=tmp_path)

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
    app.dependency_overrides[get_current_user] = lambda: SimpleNamespace(id=1)
    return TestClient(app), route, monkeypatch


def _run(answer=None, error=None):
    return SimpleNamespace(run_id="run-1", answer=answer, error=error)


def test_endpoint_returns_the_graph_answer_and_its_run_id(api):
    client, route, monkeypatch = api
    monkeypatch.setattr(route, "run_agent", lambda question: _run(answer="Con 50 puntos."))
    response = client.post("/agent/query", json={"question": "¿Nivel Oro?"})
    assert response.status_code == 200
    assert response.json() == {"answer": "Con 50 puntos.", "run_id": "run-1"}


def test_endpoint_maps_a_rejected_question_to_422(api):
    client, route, monkeypatch = api
    monkeypatch.setattr(route, "run_agent", lambda question: _run(error=nodes.INVALID_QUESTION_MESSAGE))
    response = client.post("/agent/query", json={"question": " "})
    assert response.status_code == 422 and response.json()["detail"] == nodes.INVALID_QUESTION_MESSAGE


def test_endpoint_hides_internal_errors(api):
    client, route, monkeypatch = api

    def failing(question):
        raise AgentRunError("run-9", "ConnectionError en el nodo generate_answer: gateway down")

    monkeypatch.setattr(route, "run_agent", failing)
    response = client.post("/agent/query", json={"question": "¿Nivel Oro?"})
    body = response.json()
    assert response.status_code == 503 and "run-9" in body["detail"]
    assert "ConnectionError" not in body["detail"] and "Traceback" not in response.text
