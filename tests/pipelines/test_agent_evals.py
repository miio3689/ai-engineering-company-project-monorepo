"""Evals of the LangGraph agent, run against RECORDED traces (no live Qdrant, LLM or APIs).

Traces: tests/pipelines/fixtures/agent_traces/<case>.json, recorded with
``uv run python scripts/record_agent_traces.py`` from the cases of
tests/pipelines/fixtures/agent_eval_cases.json. One command runs them all:

    uv run --group test python -m pytest tests/pipelines/test_agent_evals.py -v

They check the route (which nodes ran, in which order), WHICH SOURCE answered
(the RAG, the incidents tool or both) and the grounding of the answer: in the
Brasaland manuals for the RAG, in the live incident data for the tool. They
extend the RAG tests of tests/pipelines/test_rag.py, which must keep passing.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from langgraph.checkpoint.memory import InMemorySaver

from data.pipelines.rag import NO_INFORMATION_ANSWER, unsupported_allergen_claims, unsupported_numbers
from services.agent import nodes
from services.agent.graph import compile_agent_graph
from services.agent.tools.incidents import STATUS_LABELS, IncidentLookupResult, incident_fact_text
from services.agent.tools.inventory import StockLookupResult, stock_fact_text
from services.agent.tracing import load_trace

FIXTURES = Path(__file__).parent / "fixtures"
CASES = json.loads((FIXTURES / "agent_eval_cases.json").read_text(encoding="utf-8"))["cases"]
KNOWLEDGE_BASE = Path(__file__).resolve().parents[2] / "docs" / "company-knowledge-base"
TOOL_NODES = {nodes.INCIDENTS, nodes.INVENTORY}


def graph_edges() -> dict[str, set[str]]:
    edges: dict[str, set[str]] = {}
    for edge in compile_agent_graph(checkpointer=InMemorySaver()).get_graph().edges:
        edges.setdefault(edge.source, set()).add("END" if edge.target == "__end__" else edge.target)
    return edges


GRAPH_EDGES = graph_edges()


def trace_of(case: dict):
    return load_trace(FIXTURES / "agent_traces" / f"{case['id']}.json")


def by_id(case_id: str) -> dict:
    return next(case for case in CASES if case["id"] == case_id)


def ids(predicate) -> list[str]:
    return [case["id"] for case in CASES if predicate(case)]


@pytest.fixture(params=CASES, ids=[case["id"] for case in CASES])
def case(request):
    return request.param


# ------------------------------------------------------------ every trace

def test_trace_follows_the_expected_route(case):
    assert trace_of(case).node_order == case["expected_route"]


def test_trace_records_which_sources_answered_and_in_which_order(case):
    assert trace_of(case).sources == case["expected_sources"]


def test_trace_is_a_valid_path_of_the_graph_with_timings_and_checkpoints(case):
    trace = trace_of(case)
    assert trace.node_order[:2] == [nodes.RESOLVE_MEMORY, nodes.RECEIVE]
    for step in trace.nodes:
        assert step.error is None and step.duration_ms is not None
        assert set(step.next or ["END"]) <= GRAPH_EDGES[step.node]  # only real edges
    assert trace.nodes[-1].next == []  # the run reached END
    assert trace.checkpoints >= len(trace.nodes) + 2  # input, START and one per node


# ------------------------------------------------ routing: RAG vs tools

@pytest.mark.parametrize("case_id", ids(lambda case: case["expected_sources"] == ["agent_memory", "rag"]))
def test_manual_questions_are_answered_by_the_rag_not_by_a_tool(case_id):
    trace = trace_of(by_id(case_id))
    assert nodes.RETRIEVE in trace.node_order
    assert not TOOL_NODES & set(trace.node_order)
    assert trace.step(nodes.PLAN).output["plan"]["sources"] == ["knowledge"]


@pytest.mark.parametrize("case_id", ids(lambda case: case["expected_sources"] == ["agent_memory", "incidents_tool"]))
def test_ticket_questions_are_answered_by_the_incidents_tool_not_by_the_rag(case_id):
    trace = trace_of(by_id(case_id))
    assert nodes.INCIDENTS in trace.node_order and nodes.RETRIEVE not in trace.node_order
    assert trace.step(nodes.PLAN).output["plan"]["sources"] == ["incidents"]


@pytest.mark.parametrize("case_id", ids(lambda case: case["expected_sources"] == ["agent_memory", "inventory_tool"]))
def test_stock_questions_are_answered_by_the_inventory_tool_not_by_the_rag(case_id):
    trace = trace_of(by_id(case_id))
    assert nodes.INVENTORY in trace.node_order and not {nodes.RETRIEVE, nodes.INCIDENTS} & set(trace.node_order)
    assert trace.step(nodes.PLAN).output["plan"]["sources"] == ["inventory"]


def test_every_live_lookup_went_through_the_mcp_server():
    """Since the MCP milestone the agent has one path to the incident/inventory managers: the MCP server."""
    lookups = 0
    for case in CASES:
        for node, key in ((nodes.INCIDENTS, "incident_result"), (nodes.INVENTORY, "stock_result")):
            step = trace_of(case).step(node)
            if step:
                lookups += 1
                assert step.output[key]["via"].startswith("mcp:"), (case["id"], step.output[key].get("via"))
    assert lookups >= 6


def test_a_question_needing_both_uses_the_tool_then_the_rag():
    trace = trace_of(by_id("ticket-and-manual"))
    order = trace.node_order
    assert order.index(nodes.INCIDENTS) < order.index(nodes.RETRIEVE) < order.index(nodes.GENERATE)


def test_the_router_decided_by_itself():
    """No case tells the agent which source to use: the router read the question."""
    for case in CASES:
        plan_step = trace_of(case).step(nodes.PLAN)
        if plan_step:
            assert plan_step.output["plan"]["decided_by"] == "model"
            assert "fuente" not in case["question"].lower() and "rag" not in case["question"].lower()


@pytest.mark.parametrize("case_id", ids(lambda case: "retrieve" in case["expected_route"] and "generate_answer" in case["expected_route"]))
def test_retrieve_runs_before_generation_and_feeds_it(case_id):
    trace = trace_of(by_id(case_id))
    order = trace.node_order
    assert order.index(nodes.RETRIEVE) < order.index(nodes.GENERATE)
    assert trace.step(nodes.RETRIEVE).output["context"], "generation only runs with retrieved context"
    assert order.count(nodes.RETRIEVE) == 1  # retrieval is never repeated


# ---------------------------------------------------------------- fallback

def test_unknown_ticket_falls_back_without_inventing_a_status():
    trace = trace_of(by_id("ticket-not-found"))
    assert trace.step(nodes.INCIDENTS).output["incident_result"]["status"] == "not_found"
    assert nodes.GENERATE not in trace.node_order and nodes.TOOL_FALLBACK in trace.node_order


def test_incidents_service_down_falls_back_honestly():
    trace = trace_of(by_id("incidents-service-down"))
    assert trace.step(nodes.INCIDENTS).output["incident_result"]["status"] in {"timeout", "unavailable"}
    assert nodes.GENERATE not in trace.node_order
    assert trace.status == "completed"  # the failure did not break the run


def test_out_of_scope_question_skips_generation_and_answers_honestly():
    trace = trace_of(by_id("out-of-scope-price"))
    assert trace.step(nodes.RETRIEVE).output["context"] == []
    assert nodes.GENERATE not in trace.node_order
    assert trace.answer == NO_INFORMATION_ANSWER


def test_empty_question_is_rejected_before_routing():
    trace = trace_of(by_id("empty-question"))
    assert trace.node_order == [nodes.RESOLVE_MEMORY, nodes.RECEIVE]
    assert trace.status == "rejected" and trace.error and trace.answer is None


# -------------------------------------------------------------- grounding

def _context_of(trace) -> list[dict]:
    """What the generation step saw: manual chunks plus the live tool data."""
    context = list(trace.step(nodes.RETRIEVE).output["context"]) if trace.step(nodes.RETRIEVE) else []
    tool = trace.step(nodes.INCIDENTS)
    if tool and tool.output["incident_result"]["status"] == "found":
        result = IncidentLookupResult.model_validate(tool.output["incident_result"])
        context.append({"text": incident_fact_text(result)})
    stock = trace.step(nodes.INVENTORY)
    if stock and stock.output["stock_result"]["status"] == "found":
        context.append({"text": stock_fact_text(StockLookupResult.model_validate(stock.output["stock_result"]))})
    return context


@pytest.mark.parametrize("case_id", ids(lambda case: case["expected_route"][-1] in {"generate_answer", "tool_fallback"}))
def test_answer_is_grounded_in_its_sources(case_id):
    case = by_id(case_id)
    trace = trace_of(case)
    retrieved = {
        (chunk["source_document"], chunk["chunk_index"])
        for chunk in (trace.step(nodes.RETRIEVE).output["context"] if trace.step(nodes.RETRIEVE) else [])
    }
    for source, index in case["expected_chunks"]:
        assert (source, index) in retrieved  # the chunk holding the BRIEFING fact was retrieved
    for expected in case["answer_must_contain"]:
        assert expected.lower() in trace.answer.lower(), expected
    for forbidden in case["answer_must_not_contain"]:
        assert forbidden.lower() not in trace.answer.lower(), forbidden
    if trace.node_order[-1] == nodes.GENERATE:
        context = _context_of(trace)
        assert unsupported_numbers(trace.answer, context) == []
        assert unsupported_allergen_claims(trace.answer, context) == []


@pytest.mark.parametrize("case_id", ids(lambda case: case.get("answer_states_tool_status")))
def test_answer_states_the_live_status_of_the_ticket(case_id):
    trace = trace_of(by_id(case_id))
    ticket = trace.step(nodes.INCIDENTS).output["incident_result"]["incidents"][0]
    assert STATUS_LABELS[ticket["status"]].lower() in trace.answer.lower()


@pytest.mark.parametrize("case_id", ids(lambda case: case.get("answer_states_stock")))
def test_answer_states_the_live_stock(case_id):
    trace = trace_of(by_id(case_id))
    product = trace.step(nodes.INVENTORY).output["stock_result"]["products"][0]
    assert f"{product['current_stock']:g}" in trace.answer and product["name"].lower() in trace.answer.lower()


def test_retrieved_chunks_are_the_real_manual_text():
    """The context in the trace is verbatim text of docs/company-knowledge-base (no invented sources)."""
    manuals = " ".join(
        " ".join(path.read_text(encoding="utf-8").split()) for path in KNOWLEDGE_BASE.glob("*.es.md")
    )
    for case in CASES:
        retrieve = trace_of(case).step(nodes.RETRIEVE)
        for chunk in (retrieve.output.get("context", []) if retrieve else []):
            first_line = " ".join(chunk["text"].splitlines()[0].split())
            assert first_line[:60] in manuals, chunk["text"][:60]
