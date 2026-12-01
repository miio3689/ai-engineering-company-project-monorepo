"""Proposal generation and evaluation graph (Hito 9, Part 2), inside the dedicated rfp_intake pipeline.

Input: the Part 1 routing handoff (``rfp_handoff``: ``ticket_id`` + synthesizer
payload with the workstreams). The PDF is never parsed again.

    run_proposal(ticket_id): claim rfp_handoff (pendiente -> tomado), ticket -> generando_borrador
    START → assign ─Send×N→ department_cycle (one per active department, in parallel) → assemble → END

Each ``department_cycle`` runs its own section subgraph, so departments never
wait for each other:

    START → generate → ┬→ eval_readability ─┐
                       ├→ eval_relevance ───┼→ judge ─(fails, iteration < MAX)→ generate (with feedback)
                       └→ eval_compliance ──┘        └(passes, or MAX reached)→ finalize → END

The three evaluators run in parallel and write to three different state keys
(``readability``, ``relevance``, ``compliance``): no evaluator can overwrite
another's result. ``judge`` waits for the three, builds the EvaluationResult
and stores the draft + evaluation of that iteration in PostgreSQL.

A section that is still failing after ``MAX_ITERATIONS`` keeps its last draft
and EvaluationResult and ends ``needs_human_review``; it still goes to Part 3.

Ticket status (same row as Part 1): ``generando_borrador`` while the first
drafts are written, ``en_evaluación`` from the first evaluation on, and at the
end ``needs_human_review`` if any section ran out of iterations; otherwise it
stays ``en_evaluación`` with ``stage = listo_para_aprobacion`` and the Part 3
handoff written (Part 2 never writes Part 3 statuses).
"""

from __future__ import annotations

import logging
import operator
import os
from typing import Annotated, Any, TypedDict

from langgraph.graph import END, START, StateGraph
from langgraph.types import Send

from data.pipelines.rfp_intake import evaluation, generation, store
from data.pipelines.rfp_intake.departments import DEPARTMENTS
from data.pipelines.rfp_intake.tracing import traced
from data.pipelines.rfp_intake.models import (
    SECTION_DRAFTING,
    SECTION_EVALUATING,
    SECTION_HUMAN_REVIEW,
    SECTION_PASSED,
    STATUS_DRAFTING,
    STATUS_EVALUATING,
    STATUS_HUMAN_REVIEW,
)

logger = logging.getLogger("rfp_intake.proposal")

MAX_ITERATIONS = int(os.getenv("RFP_MAX_ITERATIONS", "3"))
HANDOFF_VERSION = 1
USE_KNOWLEDGE_BASE = os.getenv("RFP_USE_KNOWLEDGE_BASE", "1") != "0"


class NothingToDraft(RuntimeError):
    """The ticket has no pending Part 1 handoff (not analysed, or already being drafted)."""


# ------------------------------------------------------------ section subgraph


class SectionState(TypedDict, total=False):
    ticket_id: str
    department_id: str
    payload: dict[str, Any]
    workstream: dict[str, Any]
    knowledge: list[dict[str, Any]]
    iteration: int
    draft: str
    prices: list[dict[str, Any]]
    feedback: str
    # One key per evaluator: parallel writes never collide.
    readability: dict[str, Any]
    relevance: dict[str, Any]
    compliance: dict[str, Any]
    evaluation: dict[str, Any]
    result: dict[str, Any]
    max_iteration: int


def generate(state: SectionState) -> dict[str, Any]:
    ticket_id, department_id = state["ticket_id"], state["department_id"]
    iteration = state.get("iteration", 0) + 1
    store.save_section(ticket_id, department_id, generation_status=SECTION_DRAFTING, iterations=iteration)
    section = generation.generate_section(
        department_id,
        state["payload"],
        state["workstream"],
        previous_draft=state.get("draft"),
        feedback=state.get("feedback"),
        knowledge=state.get("knowledge"),
    )
    store.save_section(
        ticket_id,
        department_id,
        draft_content=section["draft_content"],
        price_items=section["price_items"],
        generation_status=SECTION_EVALUATING,
    )
    _ticket_evaluating(ticket_id)
    return {"iteration": iteration, "draft": section["draft_content"], "prices": section["price_items"]}


def _ticket_evaluating(ticket_id: str) -> None:
    # Several departments reach this point at the same time: the conditional
    # UPDATE lets exactly one of them move the ticket (no read-then-write race).
    store.transition_status(ticket_id, STATUS_DRAFTING, STATUS_EVALUATING, stage="evaluando")


def eval_readability(state: SectionState) -> dict[str, Any]:
    return {"readability": evaluation.evaluate_readability(state["draft"])}


def eval_relevance(state: SectionState) -> dict[str, Any]:
    metadata = state["payload"].get("metadata") or {}
    return {"relevance": evaluation.evaluate_relevance(state["draft"], state["workstream"], metadata)}


def eval_compliance(state: SectionState) -> dict[str, Any]:
    metadata = state["payload"].get("metadata") or {}
    brands = evaluation.detect_brand_names(state["draft"], metadata.get("client_name"))
    return {
        "compliance": evaluation.evaluate_compliance(
            state["draft"], state["prices"], state["department_id"], metadata, brand_names=brands
        )
    }


def judge(state: SectionState) -> dict[str, Any]:
    result = evaluation.build_evaluation_result(
        state["ticket_id"],
        state["department_id"],
        state["iteration"],
        state["readability"],
        state["relevance"],
        state["compliance"],
    )
    store.save_iteration(
        state["ticket_id"], state["department_id"], state["iteration"], state["draft"], state["prices"], result
    )
    store.save_section(state["ticket_id"], state["department_id"], evaluation_results=result)
    logger.info(
        "ticket %s %s iteration %d: pass=%s", state["ticket_id"], state["department_id"], state["iteration"], result["overall_pass"]
    )
    return {"evaluation": result, "feedback": result["feedback_for_generator"]}


def after_judge(state: SectionState) -> str:
    # Part 3 revisions continue the numbering, so their limit is relative to where they start.
    if state["evaluation"]["overall_pass"] or state["iteration"] >= state.get("max_iteration", MAX_ITERATIONS):
        return "finalize"
    return "generate"


def finalize(state: SectionState) -> dict[str, Any]:
    passed = state["evaluation"]["overall_pass"]
    status = SECTION_PASSED if passed else SECTION_HUMAN_REVIEW
    store.save_section(state["ticket_id"], state["department_id"], generation_status=status)
    department = DEPARTMENTS[state["department_id"]]
    return {
        "result": {
            "department_id": state["department_id"],
            "department_name": department.name,
            "owner": department.owner,
            "status": status,
            "provisional": not passed,
            "iterations": state["iteration"],
            "draft_content": state["draft"],
            "price_items": state["prices"],
            "evaluation_result": state["evaluation"],
            "approval_status": "pendiente",
        }
    }


def build_section_graph():
    graph = StateGraph(SectionState)
    def dept(prefix: str):
        return lambda state: f"{prefix}:{state['department_id']}"

    graph.add_node("generate", traced("generate", dept("generador"), 2)(generate))
    graph.add_node("eval_readability", traced("eval_readability", dept("evaluador_legibilidad"), 2)(eval_readability))
    graph.add_node("eval_relevance", traced("eval_relevance", dept("evaluador_pertinencia"), 2)(eval_relevance))
    graph.add_node("eval_compliance", traced("eval_compliance", dept("evaluador_cumplimiento"), 2)(eval_compliance))
    graph.add_node("judge", traced("judge", dept("juez_evaluacion"), 2)(judge))
    graph.add_node("finalize", traced("finalize", dept("cierre_seccion"), 2)(finalize))
    graph.add_edge(START, "generate")
    for evaluator in ("eval_readability", "eval_relevance", "eval_compliance"):
        graph.add_edge("generate", evaluator)  # fan-out: the three run in parallel
    graph.add_edge(["eval_readability", "eval_relevance", "eval_compliance"], "judge")  # join: waits for all
    graph.add_conditional_edges("judge", after_judge, ["generate", "finalize"])
    graph.add_edge("finalize", END)
    return graph.compile()


# ------------------------------------------------------------ proposal graph


class ProposalState(TypedDict, total=False):
    ticket_id: str
    payload: dict[str, Any]
    sections: Annotated[list[dict[str, Any]], operator.add]
    outcome: str


class CycleInput(TypedDict):
    ticket_id: str
    payload: dict[str, Any]
    workstream: dict[str, Any]


def assign(state: ProposalState) -> list[Send]:
    """Assignment orchestrator: one generator-evaluator cycle per workstream of Part 1."""
    return [
        Send("department_cycle", CycleInput(ticket_id=state["ticket_id"], payload=state["payload"], workstream=workstream))
        for workstream in state["payload"].get("workstreams") or []
        if workstream.get("department_id") in DEPARTMENTS
    ]


_SECTION_GRAPH = None


def department_cycle(task: CycleInput) -> dict[str, Any]:
    global _SECTION_GRAPH
    if _SECTION_GRAPH is None:
        _SECTION_GRAPH = build_section_graph()
    department_id = task["workstream"]["department_id"]
    metadata = task["payload"].get("metadata") or {}
    knowledge = generation.knowledge_context(department_id, metadata) if USE_KNOWLEDGE_BASE else []
    final = _SECTION_GRAPH.invoke(
        {
            "ticket_id": task["ticket_id"],
            "department_id": department_id,
            "payload": task["payload"],
            "workstream": task["workstream"],
            "knowledge": knowledge,
            "iteration": 0,
        },
        # Each loop is generate + 3 evaluators + judge: room for MAX_ITERATIONS rounds.
        {"recursion_limit": 6 * MAX_ITERATIONS + 10},
    )
    return {"sections": [final["result"]]}


def assemble(state: ProposalState) -> dict[str, Any]:
    """Synthesizer: per-department assignment tickets for Part 3 + ticket status."""
    ticket_id = state["ticket_id"]
    order = {d: i for i, d in enumerate(DEPARTMENTS)}
    sections = sorted(state["sections"], key=lambda s: order[s["department_id"]])
    metadata = state["payload"].get("metadata") or {}
    needs_review = [s["department_id"] for s in sections if s["status"] == SECTION_HUMAN_REVIEW]
    iterations = [s["iterations"] for s in sections]
    payload = {
        "version": HANDOFF_VERSION,
        "ticket_id": ticket_id,
        "next_stage": "esperando_aprobación",
        "metadata": metadata,
        "summary": state["payload"].get("summary"),
        "sections": sections,
        "needs_human_review": needs_review,
        "proposal_checks": evaluation.proposal_level_checks(sections, metadata),
        "kpis": {
            "max_iterations": MAX_ITERATIONS,
            "average_iterations": round(sum(iterations) / len(iterations), 2) if iterations else 0,
            "sections_passed_first_try": sum(1 for s in sections if s["iterations"] == 1 and not s["provisional"]),
        },
    }
    store.save_approval_handoff(ticket_id, payload)
    if needs_review:
        store.update_ticket(ticket_id, status=STATUS_HUMAN_REVIEW, stage="revision_humana")
        outcome = STATUS_HUMAN_REVIEW
    else:
        store.update_ticket(ticket_id, status=STATUS_EVALUATING, stage="listo_para_aprobacion")
        outcome = STATUS_EVALUATING
    logger.info("ticket %s proposal ready: needs_human_review=%s", ticket_id, needs_review)
    return {"outcome": outcome}


def build_proposal_graph():
    graph = StateGraph(ProposalState)
    graph.add_node(
        "department_cycle",
        traced("department_cycle", lambda s: f"ciclo_generador_evaluador:{s['workstream']['department_id']}", 2)(department_cycle),
    )
    graph.add_node("assemble", traced("assemble", "synthesizer_parte_2", 2)(assemble))
    graph.add_conditional_edges(START, assign, ["department_cycle"])
    graph.add_edge("department_cycle", "assemble")
    graph.add_edge("assemble", END)
    return graph.compile()


def revise_section(ticket_id: str, department_id: str, section: Any, feedback: str) -> dict[str, Any]:
    """Part 3 'solicitar_cambios': the same generator + parallel evaluators, from the current draft.

    The human (or arbiter) comments become the generator feedback; the cycle
    runs at most MAX_ITERATIONS more drafts and keeps the iteration numbering.
    """
    global _SECTION_GRAPH
    if _SECTION_GRAPH is None:
        _SECTION_GRAPH = build_section_graph()
    payload = store.get_handoff(ticket_id).payload  # the Part 1 routing contract, never the PDF
    workstream = next(w for w in payload.get("workstreams") or [] if w.get("department_id") == department_id)
    metadata = payload.get("metadata") or {}
    knowledge = generation.knowledge_context(department_id, metadata) if USE_KNOWLEDGE_BASE else []
    start = section.iterations or 0
    final = _SECTION_GRAPH.invoke(
        {
            "ticket_id": ticket_id,
            "department_id": department_id,
            "payload": payload,
            "workstream": workstream,
            "knowledge": knowledge,
            "iteration": start,
            "max_iteration": start + MAX_ITERATIONS,
            "draft": section.draft_content,
            "prices": section.price_items or [],
            "feedback": feedback,
        },
        # The thread id only labels the trace: this cycle is not checkpointed itself,
        # the Part 3 branch that called it is.
        {"recursion_limit": 6 * MAX_ITERATIONS + 10, "configurable": {"thread_id": f"rfp-{ticket_id}:{department_id}:revision"}},
    )
    return final["result"]


def run_proposal(ticket_id: str) -> str:
    """Draft and evaluate the proposal of an analysed ticket. Returns the final status.

    Takes the Part 1 handoff atomically, so two workers never draft the same
    ticket. On failure the handoff is released (a retry can take it again) and
    the ticket keeps its status with ``error`` set.
    """
    handoff = store.claim_handoff(ticket_id)
    if handoff is None:
        raise NothingToDraft(f"El ticket {ticket_id} no tiene un análisis pendiente de redactar.")
    try:
        store.reset_proposal(ticket_id)
        store.update_ticket(ticket_id, status=STATUS_DRAFTING, stage="generando_borradores", error=None)
        final = build_proposal_graph().invoke({"ticket_id": ticket_id, "payload": handoff.payload, "sections": []})
    except Exception as exc:
        store.release_handoff(ticket_id)
        store.update_ticket(ticket_id, error=f"Fallo al generar la propuesta: {type(exc).__name__}: {str(exc)[:300]}")
        logger.exception("ticket %s proposal failed", ticket_id)
        raise
    return final["outcome"]
