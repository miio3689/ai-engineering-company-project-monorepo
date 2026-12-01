"""Human approval and closing of the proposal (Hito 9, Part 3), inside the dedicated rfp_intake pipeline.

Input: the Part 2 handoff (``rfp_approval_handoff``) with every section's
draft and EvaluationResult (``needs_human_review`` sections included).

Two kinds of graphs, both checkpointed in SQLite (``data/rfp_runs/checkpoints.sqlite``):

1. One **department branch** per active department, thread ``rfp-{ticket_id}:{department_id}``::

       START ─(forced change?)→ apply_changes ─┐
             └──────────────→ prepare_review ←─┘
       prepare_review → await_approval (interrupt) → apply_decision
       apply_decision ─aprobar/rechazar→ close → END
                      └solicitar_cambios (≤ MAX_CHANGE_ROUNDS)→ apply_changes (Part 2 generator + evaluators)

   ``await_approval`` calls ``interrupt()``: the branch is checkpointed and
   pauses there. Every branch has its own thread, so a department waiting for
   its owner never blocks the others; ``resume_department`` is the explicit
   entry point that continues exactly from that interrupt with
   ``Command(resume=decision)``, after validating the decision.

2. One **coordinator** per ticket, thread ``rfp-{ticket_id}``::

       START → collect → detect_conflicts ─(rejected)→ close_rejected → END
                                          ├(trigger)→ arbitrate → END (forced changes dispatched)
                                          ├(pending)→ END (waiting)
                                          ├(CEO due)→ ceo_gate → await_ceo (interrupt) → apply_ceo ─┐
                                          └(all ok)→ synthesize → END   ←────────────── aprobar ───┘

   ``arbitrate`` is the explicit arbitration node: it fires on the BRIEFING §7
   triggers read from structured state and applies the fixed arbiter's rule
   (approval_rules.arbitrate). ``synthesize`` (ultimate document synthesizer)
   runs only when every active department approved and, above 50.000 USD/year,
   the CEO too.

Every node is traced (agent, input, output, timestamp) in the graph state and
in ``rfp_trace_event``.
"""

from __future__ import annotations

import logging
import operator
import sqlite3
from pathlib import Path
from typing import Annotated, Any, TypedDict

from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.graph import END, START, StateGraph
from langgraph.types import Command, interrupt

from data.pipelines.rfp_intake import approval_rules as rules
from data.pipelines.rfp_intake import proposal_graph, store
from data.pipelines.rfp_intake.departments import DEPARTMENTS
from data.pipelines.rfp_intake.models import (
    APPROVAL_APPROVED,
    APPROVAL_PENDING,
    APPROVAL_REJECTED,
    SECTION_AWAITING_APPROVAL,
    STATUS_AWAITING_APPROVAL,
    STATUS_DONE,
    FinalDocument,
    utcnow,
)
from data.pipelines.rfp_intake.tracing import traced

logger = logging.getLogger("rfp_intake.approval")

REPOSITORY_ROOT = Path(__file__).resolve().parents[3]
RUNS_DIR = REPOSITORY_ROOT / "data" / "rfp_runs"
CHECKPOINTS_FILE = RUNS_DIR / "checkpoints.sqlite"
FINAL_DIR = RUNS_DIR / "final"

_checkpointer: BaseCheckpointSaver | None = None


def set_checkpointer(checkpointer: BaseCheckpointSaver | None) -> None:
    """Tests: use this checkpointer (a SQLite file in tmp) instead of the default one."""
    global _checkpointer, _DEPARTMENT_GRAPH, _COORDINATOR_GRAPH
    _checkpointer, _DEPARTMENT_GRAPH, _COORDINATOR_GRAPH = checkpointer, None, None


def checkpointer() -> BaseCheckpointSaver:
    global _checkpointer
    if _checkpointer is None:
        from langgraph.checkpoint.sqlite import SqliteSaver

        RUNS_DIR.mkdir(parents=True, exist_ok=True)
        _checkpointer = SqliteSaver(sqlite3.connect(CHECKPOINTS_FILE, check_same_thread=False))
    return _checkpointer


def department_thread(ticket_id: str, department_id: str) -> str:
    return f"rfp-{ticket_id}:{department_id}"


def coordinator_thread(ticket_id: str) -> str:
    return f"rfp-{ticket_id}"


def _config(thread_id: str) -> dict[str, Any]:
    return {"configurable": {"thread_id": thread_id}, "recursion_limit": 60}


class NotAwaitingDecision(RuntimeError):
    """The branch is not paused at an approval point (already decided, or not started)."""


# ============================================================ department branch


class BranchState(TypedDict, total=False):
    ticket_id: str
    department_id: str
    forced: dict[str, Any] | None  # request_changes forced by the arbitration node
    packet: dict[str, Any]
    decision: dict[str, Any]
    outcome: str
    trace: Annotated[list[dict[str, Any]], operator.add]


def _metadata(ticket_id: str) -> dict[str, Any]:
    handoff = store.get_approval_handoff(ticket_id)
    return (handoff.payload.get("metadata") if handoff else None) or {}


def prepare_review(state: BranchState) -> dict[str, Any]:
    ticket_id, department_id = state["ticket_id"], state["department_id"]
    section = store.get_section(ticket_id, department_id)
    packet = rules.approval_packet(section, _metadata(ticket_id))
    store.save_section(
        ticket_id,
        department_id,
        generation_status=SECTION_AWAITING_APPROVAL,
        approval_status=APPROVAL_PENDING,
        approval_requested_at=utcnow(),
    )
    return {"packet": packet, "forced": None}


def await_approval(state: BranchState) -> dict[str, Any]:
    """The human-in-the-loop point: pause this branch only, until its owner decides."""
    decision = interrupt(state["packet"])
    # resume_department validated it already; a second check keeps the graph safe
    # from any caller that resumes it directly.
    section = store.get_section(state["ticket_id"], state["department_id"])
    if not decision.get("forced_by_trigger"):
        decision = rules.validate_decision(decision, state["department_id"], change_rounds=section.change_rounds or 0)
    return {"decision": decision}


def apply_decision(state: BranchState) -> dict[str, Any]:
    ticket_id, department_id, decision = state["ticket_id"], state["department_id"], state["decision"]
    section = store.get_section(ticket_id, department_id)
    store.record_decision(
        ticket_id,
        department_id,
        decision=decision["decision"],
        approver=decision["approver"],
        decided_by=decision.get("decided_by"),
        comments=decision.get("comments"),
        forced_by_trigger=decision.get("forced_by_trigger"),
    )
    if decision["decision"] == "aprobar":
        store.save_section(
            ticket_id, department_id, approval_status=APPROVAL_APPROVED, approver=decision["approver"],
            approved_at=utcnow(), approval_comments=decision.get("comments"),
        )
        return {"outcome": APPROVAL_APPROVED}
    if decision["decision"] == "rechazar":
        store.save_section(
            ticket_id, department_id, approval_status=APPROVAL_REJECTED, approver=decision["approver"],
            approved_at=utcnow(), approval_comments=decision.get("comments"),
        )
        return {"outcome": APPROVAL_REJECTED}
    store.save_section(
        ticket_id, department_id, approval_status=APPROVAL_PENDING,
        change_rounds=(section.change_rounds or 0) + 1, approval_comments=decision.get("comments"),
    )
    return {"outcome": "cambios_solicitados"}


def route_after_decision(state: BranchState) -> str:
    return "apply_changes" if state["outcome"] == "cambios_solicitados" else "close"


def route_start(state: BranchState) -> str:
    return "apply_changes" if state.get("forced") else "prepare_review"


def apply_changes(state: BranchState) -> dict[str, Any]:
    """Back to the Part 2 generator + evaluators of this department, with the human/arbiter feedback."""
    ticket_id, department_id = state["ticket_id"], state["department_id"]
    forced = state.get("forced")
    if forced:  # the arbitration node forced it: it counts as a change round and is audited
        section = store.get_section(ticket_id, department_id)
        store.record_decision(
            ticket_id, department_id, decision="solicitar_cambios", approver=forced["arbiter"],
            decided_by=f"arbitraje:{forced['trigger_id']}", comments=forced["feedback"],
            forced_by_trigger=forced["trigger_id"],
        )
        store.save_section(
            ticket_id, department_id, approval_status=APPROVAL_PENDING,
            change_rounds=(section.change_rounds or 0) + 1, approval_comments=forced["feedback"],
        )
        feedback = forced["feedback"]
    else:
        feedback = f"Cambios pedidos por {state['decision']['approver']}: {state['decision']['comments']}"
    section = store.get_section(ticket_id, department_id)
    store.update_ticket(ticket_id, stage="regenerando_secciones")
    result = proposal_graph.revise_section(ticket_id, department_id, section, feedback)
    return {"outcome": f"revisada:{'pasa' if result['evaluation_result']['overall_pass'] else 'needs_human_review'}"}


def close(state: BranchState) -> dict[str, Any]:
    return {"outcome": state["outcome"]}


_DEPARTMENT_GRAPH = None


def department_graph():
    global _DEPARTMENT_GRAPH
    if _DEPARTMENT_GRAPH is None:
        graph = StateGraph(BranchState)

        def agent(prefix: str):
            return lambda s: f"{prefix}:{s['department_id']}"

        graph.add_node("prepare_review", traced("prepare_review", agent("preparador_revision"), 3, in_state=True)(prepare_review))
        graph.add_node("await_approval", traced("await_approval", lambda s: f"aprobador:{DEPARTMENTS[s['department_id']].owner}", 3, in_state=True)(await_approval))
        graph.add_node("apply_decision", traced("apply_decision", agent("registro_decision"), 3, in_state=True)(apply_decision))
        graph.add_node("apply_changes", traced("apply_changes", agent("generador_revision"), 3, in_state=True)(apply_changes))
        graph.add_node("close", traced("close", agent("cierre_rama"), 3, in_state=True)(close))
        graph.add_conditional_edges(START, route_start, ["apply_changes", "prepare_review"])
        graph.add_edge("prepare_review", "await_approval")
        graph.add_edge("await_approval", "apply_decision")
        graph.add_conditional_edges("apply_decision", route_after_decision, ["apply_changes", "close"])
        graph.add_edge("apply_changes", "prepare_review")
        graph.add_edge("close", END)
        _DEPARTMENT_GRAPH = graph.compile(checkpointer=checkpointer())
    return _DEPARTMENT_GRAPH


def pending_interrupt(thread_id: str, graph=None) -> dict[str, Any] | None:
    """The payload the thread is paused on, or None."""
    snapshot = (graph or department_graph()).get_state({"configurable": {"thread_id": thread_id}})
    for task in snapshot.tasks or ():
        for item in task.interrupts or ():
            return item.value
    return None


def start_department_review(ticket_id: str, department_id: str, forced: dict[str, Any] | None = None) -> str:
    """Open (or reopen with a forced change) the approval branch of one department."""
    thread = department_thread(ticket_id, department_id)
    graph = department_graph()
    if pending_interrupt(thread):
        if not forced:
            return "esperando"  # already paused at its approval point
        # The branch is waiting for its owner: the arbiter's forced change resumes it.
        decision = {
            "decision": "solicitar_cambios", "approver": forced["arbiter"], "comments": forced["feedback"],
            "decided_by": f"arbitraje:{forced['trigger_id']}", "forced_by_trigger": forced["trigger_id"],
        }
        return _outcome(graph.invoke(Command(resume=decision), _config(thread)), thread)
    final = graph.invoke({"ticket_id": ticket_id, "department_id": department_id, "forced": forced}, _config(thread))
    return _outcome(final, thread)


def resume_department(ticket_id: str, department_id: str, raw_decision: dict[str, Any]) -> str:
    """Explicit resume entry point: validate the human answer, then continue from the interrupt."""
    thread = department_thread(ticket_id, department_id)
    if pending_interrupt(thread) is None:
        raise NotAwaitingDecision(f"La sección {department_id} del ticket {ticket_id} no está esperando aprobación.")
    section = store.get_section(ticket_id, department_id)
    decision = rules.validate_decision(raw_decision, department_id, change_rounds=section.change_rounds or 0)
    return _outcome(department_graph().invoke(Command(resume=decision), _config(thread)), thread)


def _outcome(final: dict[str, Any], thread: str) -> str:
    return "esperando" if pending_interrupt(thread) else final.get("outcome", "desconocido")


# ============================================================ coordinator


class CoordinatorState(TypedDict, total=False):
    ticket_id: str
    sections: dict[str, dict[str, Any]]
    conflicts: list[dict[str, Any]]
    arbitration_rounds: int
    forced_changes: dict[str, dict[str, Any]]
    ceo_status: str | None
    ceo_decision: dict[str, Any]
    outcome: str
    trace: Annotated[list[dict[str, Any]], operator.add]


def collect(state: CoordinatorState) -> dict[str, Any]:
    ticket_id = state["ticket_id"]
    active = [s.get("department_id") for s in store.get_approval_handoff(ticket_id).payload.get("sections", [])]
    sections = {}
    for section in store.get_sections(ticket_id):
        if section.department_id in active:
            sections[section.department_id] = {
                "department_id": section.department_id,
                "approval_status": section.approval_status,
                "generation_status": section.generation_status,
                "draft_content": section.draft_content,
                "price_items": section.price_items or [],
            }
    ceo = [d for d in store.get_decisions(ticket_id) if d.department_id == rules.CEO]
    ceo_status = {"aprobar": APPROVAL_APPROVED, "rechazar": APPROVAL_REJECTED}.get(ceo[-1].decision) if ceo else None
    # Two branches finishing at the same time trigger two passes: the second one finds the
    # document already generated and does nothing.
    done = store.get_final_document(ticket_id) is not None
    return {"sections": sections, "ceo_status": ceo_status, "forced_changes": {}, "outcome": STATUS_DONE if done else "esperando"}


def detect(state: CoordinatorState) -> dict[str, Any]:
    conflicts = rules.detect_conflicts(state["sections"], _metadata(state["ticket_id"]), ceo_status=state.get("ceo_status"))
    return {"conflicts": conflicts}


def route_coordinator(state: CoordinatorState) -> str:
    if state.get("outcome") == STATUS_DONE:
        return END  # final document already generated: nothing left to coordinate
    sections = state["sections"]
    if state.get("ceo_status") == APPROVAL_REJECTED or any(s["approval_status"] == APPROVAL_REJECTED for s in sections.values()):
        return "close_rejected"
    if any(c["trigger_id"] != "ceo-threshold" for c in state["conflicts"]):
        return "arbitrate"
    if any(s["approval_status"] != APPROVAL_APPROVED for s in sections.values()):
        return END  # some branch is still waiting for its owner
    if any(c["trigger_id"] == "ceo-threshold" for c in state["conflicts"]):
        return "ceo_gate"
    return "synthesize"


def arbitrate(state: CoordinatorState) -> dict[str, Any]:
    """Explicit arbitration node: fixed arbiter + BRIEFING rule for each trigger (never a model vote)."""
    ticket_id = state["ticket_id"]
    round_number = state.get("arbitration_rounds", 0) + 1
    store.update_ticket(ticket_id, stage="arbitraje")
    forced: dict[str, dict[str, Any]] = {}
    escalated: list[str] = []
    for conflict in state["conflicts"]:
        if conflict["trigger_id"] == "ceo-threshold":
            continue  # handled by the CEO gate once every department approved
        ruling = rules.arbitrate(conflict, round_number)
        store.record_arbitration(
            ticket_id, trigger_id=ruling["trigger_id"], arbiter=ruling["arbiter"], resolution=ruling["resolution"],
            departments=conflict["departments"], details=conflict["details"], round=round_number,
        )
        if ruling["action"] == "escalate_reject":
            escalated += conflict["departments"]
        for department_id, feedback in ruling["forced_changes"].items():
            # One forced change per department and round; several triggers add up their feedback.
            previous = forced.get(department_id)
            forced[department_id] = {
                "trigger_id": ruling["trigger_id"] if not previous else f"{previous['trigger_id']}+{ruling['trigger_id']}",
                "arbiter": ruling["arbiter"],
                "feedback": feedback if not previous else f"{previous['feedback']}\n{feedback}",
            }
    for department_id in escalated:
        store.save_section(ticket_id, department_id, approval_status=APPROVAL_REJECTED, approver=rules.ESCALATION_ARBITER,
                           approved_at=utcnow(), approval_comments="Rechazada por escalamiento de arbitraje.")
    if escalated:
        return {"arbitration_rounds": round_number, "forced_changes": {}, "outcome": "escalado"}
    return {"arbitration_rounds": round_number, "forced_changes": forced, "outcome": "cambios_forzados"}


def route_after_arbitrate(state: CoordinatorState) -> str:
    return "close_rejected" if state.get("outcome") == "escalado" else END


def ceo_gate(state: CoordinatorState) -> dict[str, Any]:
    ticket_id = state["ticket_id"]
    conflict = next(c for c in state["conflicts"] if c["trigger_id"] == "ceo-threshold")
    ruling = rules.arbitrate(conflict, state.get("arbitration_rounds", 0))
    store.record_arbitration(
        ticket_id, trigger_id="ceo-threshold", arbiter=ruling["arbiter"], resolution=ruling["resolution"],
        departments=[rules.CEO], details=conflict["details"], round=1,
    )
    store.update_ticket(ticket_id, stage="aprobacion_ceo")
    return {"outcome": "esperando_ceo"}


def await_ceo(state: CoordinatorState) -> dict[str, Any]:
    """Human-in-the-loop of the CEO (BRIEFING §6): blocks only the ultimate synthesizer."""
    metadata = _metadata(state["ticket_id"])
    decision = interrupt(
        {
            "ticket_id": state["ticket_id"],
            "department_id": rules.CEO,
            "approver": rules.approver_for(rules.CEO),
            "client_name": metadata.get("client_name"),
            "estimated_annual_value_usd": metadata.get("estimated_annual_value_usd"),
            "approved_sections": sorted(state["sections"]),
            "allowed_decisions": ["aprobar", "rechazar"],
        }
    )
    return {"ceo_decision": rules.validate_decision(decision, rules.CEO)}


def apply_ceo(state: CoordinatorState) -> dict[str, Any]:
    decision = state["ceo_decision"]
    store.record_decision(
        state["ticket_id"], rules.CEO, decision=decision["decision"], approver=decision["approver"],
        decided_by=decision.get("decided_by"), comments=decision.get("comments"),
    )
    status = APPROVAL_APPROVED if decision["decision"] == "aprobar" else APPROVAL_REJECTED
    return {"ceo_status": status}


def route_after_ceo(state: CoordinatorState) -> str:
    return "synthesize" if state["ceo_status"] == APPROVAL_APPROVED else "close_rejected"


def synthesize(state: CoordinatorState) -> dict[str, Any]:
    """Ultimate document synthesizer: only approved sections, saved once, ticket -> terminado."""
    ticket_id = state["ticket_id"]
    ticket = store.get_ticket(ticket_id)
    metadata = _metadata(ticket_id)
    sections = [store.get_section(ticket_id, d) for d in state["sections"]]
    assert all(s.approval_status == APPROVAL_APPROVED for s in sections), "solo secciones aprobadas"
    document = rules.build_final_document(ticket, metadata, sections)
    FINAL_DIR.mkdir(parents=True, exist_ok=True)
    path = FINAL_DIR / f"{ticket_id}_propuesta.md"
    path.write_text(document["content"], encoding="utf-8")
    created = store.save_final_document(
        FinalDocument(
            ticket_id=ticket_id,
            sections=document["sections"],
            total_estimated_value=document["total_estimated_value"],
            content=document["content"],
            file_path=path.relative_to(REPOSITORY_ROOT).as_posix(),
        )
    )
    if created:
        store.update_ticket(ticket_id, status=STATUS_DONE, stage="documento_final", error=None)
    return {"outcome": STATUS_DONE, "conflicts": [], "forced_changes": {}}


def close_rejected(state: CoordinatorState) -> dict[str, Any]:
    """A department, the CEO or an escalated arbitration rejected: no final document is generated."""
    store.update_ticket(state["ticket_id"], stage="propuesta_rechazada")
    return {"outcome": "propuesta_rechazada", "forced_changes": {}}


_COORDINATOR_GRAPH = None


def coordinator_graph():
    global _COORDINATOR_GRAPH
    if _COORDINATOR_GRAPH is None:
        graph = StateGraph(CoordinatorState)
        graph.add_node("collect", traced("collect", "coordinador", 3, in_state=True)(collect))
        graph.add_node("detect_conflicts", traced("detect_conflicts", "detector_conflictos", 3, in_state=True)(detect))
        graph.add_node("arbitrate", traced("arbitrate", "nodo_arbitraje", 3, in_state=True)(arbitrate))
        graph.add_node("ceo_gate", traced("ceo_gate", "arbitraje:ceo-threshold", 3, in_state=True)(ceo_gate))
        graph.add_node("await_ceo", traced("await_ceo", f"aprobador:{rules.approver_for(rules.CEO)}", 3, in_state=True)(await_ceo))
        graph.add_node("apply_ceo", traced("apply_ceo", "registro_decision:ceo", 3, in_state=True)(apply_ceo))
        graph.add_node("synthesize", traced("synthesize", "ultimate_document_synthesizer", 3, in_state=True)(synthesize))
        graph.add_node("close_rejected", traced("close_rejected", "cierre_rechazo", 3, in_state=True)(close_rejected))
        graph.add_edge(START, "collect")
        graph.add_edge("collect", "detect_conflicts")
        graph.add_conditional_edges(
            "detect_conflicts", route_coordinator, ["close_rejected", "arbitrate", "ceo_gate", "synthesize", END]
        )
        graph.add_conditional_edges("arbitrate", route_after_arbitrate, ["close_rejected", END])
        graph.add_edge("ceo_gate", "await_ceo")
        graph.add_edge("await_ceo", "apply_ceo")
        graph.add_conditional_edges("apply_ceo", route_after_ceo, ["synthesize", "close_rejected"])
        graph.add_edge("synthesize", END)
        graph.add_edge("close_rejected", END)
        _COORDINATOR_GRAPH = graph.compile(checkpointer=checkpointer())
    return _COORDINATOR_GRAPH


def run_coordinator(ticket_id: str) -> dict[str, Any]:
    """One coordinator pass. Returns the outcome and the forced changes to dispatch to branches."""
    thread = coordinator_thread(ticket_id)
    graph = coordinator_graph()
    if pending_interrupt(thread, graph):
        return {"outcome": "esperando_ceo", "forced_changes": {}}
    final = graph.invoke({"ticket_id": ticket_id}, _config(thread))
    if pending_interrupt(thread, graph):
        return {"outcome": "esperando_ceo", "forced_changes": {}}
    return {"outcome": final.get("outcome") or "esperando", "forced_changes": final.get("forced_changes") or {}}


def resume_ceo(ticket_id: str, raw_decision: dict[str, Any]) -> dict[str, Any]:
    """Explicit resume entry point of the CEO approval."""
    thread = coordinator_thread(ticket_id)
    graph = coordinator_graph()
    if pending_interrupt(thread, graph) is None:
        raise NotAwaitingDecision(f"El ticket {ticket_id} no está esperando la aprobación de la CEO.")
    decision = rules.validate_decision(raw_decision, rules.CEO)
    final = graph.invoke(Command(resume=decision), _config(thread))
    return {"outcome": final.get("outcome"), "forced_changes": {}}


# ============================================================ orchestration helpers


def start_approvals(ticket_id: str) -> dict[str, Any]:
    """Part 2 -> Part 3: take the handoff, put the ticket on esperando_aprobación and open the branches.

    The coordinator runs first: triggers already present in the Part 2 drafts
    are arbitrated before any human looks at them. Returns the departments to
    open and the forced change (if any) for each.
    """
    handoff = store.claim_approval_handoff(ticket_id)
    if handoff is None:
        raise NotAwaitingDecision(f"El ticket {ticket_id} no tiene propuesta pendiente de aprobación.")
    store.reset_approvals(ticket_id)
    store.update_ticket(ticket_id, status=STATUS_AWAITING_APPROVAL, stage="esperando_aprobacion", error=None)
    result = run_coordinator(ticket_id)
    departments = [s["department_id"] for s in handoff.payload.get("sections", [])]
    return {"departments": departments, "forced_changes": result["forced_changes"], "outcome": result["outcome"]}


def after_branch(ticket_id: str) -> dict[str, Any]:
    """A branch finished (approved / rejected / revised): coordinator pass + status bookkeeping."""
    result = run_coordinator(ticket_id)
    ticket = store.get_ticket(ticket_id)
    if ticket.status == STATUS_AWAITING_APPROVAL and result["outcome"] in ("esperando", "cambios_forzados"):
        store.update_ticket(ticket_id, stage="esperando_aprobacion")
    return result
