"""Evals of the LangGraph agent, run against RECORDED traces (no live Qdrant or LLM).

Traces: tests/pipelines/fixtures/agent_traces/<case>.json, recorded with
``uv run python scripts/record_agent_traces.py`` from the cases of
tests/pipelines/fixtures/agent_eval_cases.json. One command runs them all:

    uv run --group test python -m pytest tests/pipelines/test_agent_evals.py -v

They check the route (which nodes ran, in which order) AND the grounding of
the answer in the Brasaland knowledge base (BRIEFING manuals). They extend
the RAG tests of tests/pipelines/test_rag.py, which must keep passing.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from data.pipelines.rag import NO_INFORMATION_ANSWER, unsupported_allergen_claims, unsupported_numbers
from services.agent import nodes
from services.agent.tracing import load_trace

FIXTURES = Path(__file__).parent / "fixtures"
CASES = json.loads((FIXTURES / "agent_eval_cases.json").read_text(encoding="utf-8"))["cases"]
KNOWLEDGE_BASE = Path(__file__).resolve().parents[2] / "docs" / "company-knowledge-base"
GRAPH_EDGES = {
    nodes.RECEIVE: {nodes.RETRIEVE, "END"},
    nodes.RETRIEVE: {nodes.GENERATE, nodes.NO_INFORMATION},
    nodes.GENERATE: {"END"},
    nodes.NO_INFORMATION: {"END"},
}


def trace_of(case: dict):
    return load_trace(FIXTURES / "agent_traces" / f"{case['id']}.json")


def by_id(case_id: str) -> dict:
    return next(case for case in CASES if case["id"] == case_id)


@pytest.fixture(params=CASES, ids=[case["id"] for case in CASES])
def case(request):
    return request.param


# ------------------------------------------------------------ every trace

def test_trace_follows_the_expected_route(case):
    assert trace_of(case).node_order == case["expected_route"]


def test_trace_is_a_valid_path_of_the_graph_with_timings_and_checkpoints(case):
    trace = trace_of(case)
    assert trace.node_order[0] == nodes.RECEIVE
    for step in trace.nodes:
        assert step.error is None and step.duration_ms is not None
        assert set(step.next or ["END"]) <= GRAPH_EDGES[step.node]  # only real edges
    assert trace.nodes[-1].next == []  # the run reached END
    assert trace.checkpoints >= len(trace.nodes) + 2  # input, START and one per node


# ------------------------------------------------------------- routing

@pytest.mark.parametrize("case_id", ["gold-points", "bbq-allergens", "emergency-approval", "waste-escalation"])
def test_retrieve_runs_before_generation_and_feeds_it(case_id):
    trace = trace_of(by_id(case_id))
    order = trace.node_order
    assert order.index(nodes.RETRIEVE) < order.index(nodes.GENERATE)
    assert trace.step(nodes.RETRIEVE).output["context"], "generation only runs with retrieved context"
    assert order.count(nodes.RETRIEVE) == 1  # retrieval is never repeated


def test_out_of_scope_question_skips_generation_and_answers_honestly():
    trace = trace_of(by_id("out-of-scope-price"))
    assert trace.step(nodes.RETRIEVE).output["context"] == []
    assert nodes.GENERATE not in trace.node_order
    assert trace.answer == NO_INFORMATION_ANSWER


def test_empty_question_is_rejected_before_retrieval():
    trace = trace_of(by_id("empty-question"))
    assert trace.node_order == [nodes.RECEIVE]
    assert trace.status == "rejected" and trace.error and trace.answer is None


# ------------------------------------------- grounding in the knowledge base

@pytest.mark.parametrize("case_id", ["gold-points", "bbq-allergens", "emergency-approval", "waste-escalation"])
def test_answer_is_grounded_in_the_brasaland_manuals(case_id):
    case = by_id(case_id)
    trace = trace_of(case)
    context = trace.step(nodes.RETRIEVE).output["context"]
    retrieved = {(chunk["source_document"], chunk["chunk_index"]) for chunk in context}

    # The chunk that holds the BRIEFING fact was retrieved...
    for source, index in case["expected_chunks"]:
        assert (source, index) in retrieved
    # ...the answer states that fact...
    for expected in case["answer_must_contain"]:
        assert expected.lower() in trace.answer.lower(), expected
    for forbidden in case["answer_must_not_contain"]:
        assert forbidden.lower() not in trace.answer.lower(), forbidden
    # ...and adds no figure nor allergen the retrieved chunks do not support.
    assert unsupported_numbers(trace.answer, context) == []
    assert unsupported_allergen_claims(trace.answer, context) == []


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
