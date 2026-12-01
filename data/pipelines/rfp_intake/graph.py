"""Dedicated LangGraph of the RFP intake (Hito 9, Part 1).

Separate from the CX / knowledge agent graph (services/agent): it shares no
node, state or checkpoint with it.

    START → convert_pdf → classify ─(no es RFP)→ discard → END
                                   └(RFP)→ extract_metadata → orchestrate
          orchestrate ─Send×N→ department_worker (one per department, in parallel)
          department_worker → synthesize → handoff → END

* convert_pdf      PDF → Markdown (MarkItDown) + readability metrics, before any agent reads it.
* classify         agent: is it an RFP for Brasaland? If not, the ticket ends ``descartado``.
* extract_metadata agent: client, location, service, scope, deadline, budget... (figures checked).
* orchestrate      agent: which departments (only the BRIEFING ones) and which paragraphs each reads.
* department_worker agent, one instance per department, with metadata + its excerpts only.
* synthesize       agent: what Marketing must ask whom; flags contradictions, never resolves them.
* handoff          ``analisis_completo`` + the Part 2 contract (``rfp_handoff`` row).

Every node writes its result to PostgreSQL, so the ticket always tells the
truth about how far the run got (``stage``) even if the job dies mid-way.
"""

from __future__ import annotations

import logging
import operator
from pathlib import Path
from typing import Annotated, Any, TypedDict

from langgraph.graph import END, START, StateGraph
from langgraph.types import Send

from data.pipelines import realtime_events
from data.pipelines.rfp_intake import agents, conversion, store
from data.pipelines.rfp_intake.tracing import traced
from data.pipelines.rfp_intake.departments import DEPARTMENTS, OWNER_DEPARTMENT, SERVICE_TYPES
from data.pipelines.rfp_intake.models import STATUS_COMPLETE, STATUS_DISCARDED

logger = logging.getLogger("rfp_intake.graph")

REPOSITORY_ROOT = Path(__file__).resolve().parents[3]
HANDOFF_VERSION = 1


class IntakeState(TypedDict, total=False):
    ticket_id: str
    pdf_path: str
    markdown: str
    readability: dict[str, Any]
    classification: dict[str, Any]
    metadata: dict[str, Any]
    assignments: list[dict[str, Any]]
    unmapped_departments: list[str]
    # Each parallel worker appends its section: the reducer merges them.
    sections: Annotated[list[dict[str, Any]], operator.add]
    synthesis: dict[str, Any]
    outcome: str


class WorkerInput(TypedDict):
    ticket_id: str
    metadata: dict[str, Any]
    assignment: dict[str, Any]
    unmapped_departments: list[str]


def _stage(ticket_id: str, stage: str) -> None:
    store.update_ticket(ticket_id, stage=stage)


# ------------------------------------------------------------------- nodes


def convert_pdf(state: IntakeState) -> dict[str, Any]:
    ticket_id = state["ticket_id"]
    _stage(ticket_id, "convirtiendo_pdf")
    pdf_path = REPOSITORY_ROOT / state["pdf_path"]
    markdown = conversion.pdf_to_markdown(pdf_path)
    markdown_path = pdf_path.with_suffix(".md")
    markdown_path.write_text(markdown, encoding="utf-8")
    metrics = conversion.readability_metrics(markdown)
    store.save_metadata(
        ticket_id,
        markdown=markdown,
        markdown_path=markdown_path.relative_to(REPOSITORY_ROOT).as_posix(),
        readability=metrics,
        language=metrics["language"],
    )
    return {"markdown": markdown, "readability": metrics}


def classify(state: IntakeState) -> dict[str, Any]:
    _stage(state["ticket_id"], "clasificando")
    decision = agents.classify(state["markdown"])
    store.update_ticket(state["ticket_id"], classification=decision)
    return {"classification": decision}


def route_after_classify(state: IntakeState) -> str:
    return "extract_metadata" if state["classification"]["is_rfp"] else "discard"


def discard(state: IntakeState) -> dict[str, Any]:
    reason = state["classification"]["reason"]
    store.update_ticket(state["ticket_id"], status=STATUS_DISCARDED, stage="descartado", discard_reason=reason)
    logger.info("ticket %s discarded: %s", state["ticket_id"], reason)
    return {"outcome": STATUS_DISCARDED}


def extract_metadata(state: IntakeState) -> dict[str, Any]:
    _stage(state["ticket_id"], "extrayendo_metadatos")
    metadata = agents.extract_metadata(state["markdown"], state["classification"])
    store.save_metadata(
        state["ticket_id"],
        client_name=metadata["client_name"],
        location=metadata["location"],
        service_type=metadata["service_type"],
        scope=metadata["scope"],
        deadline=metadata["deadline"],
        deadline_iso=metadata["deadline_iso"],
        budget_range=metadata["budget_range"],
        estimated_annual_value_usd=metadata["estimated_annual_value_usd"],
        requires_ceo_approval=metadata["requires_ceo_approval"],
        contact=metadata["contact"],
        volume={**metadata["volume"], "requisitos_especiales": metadata["special_requirements"]},
        missing_fields=metadata["missing_fields"],
    )
    announce_new_ticket(state["ticket_id"], metadata)
    return {"metadata": metadata}


def announce_new_ticket(ticket_id: str, metadata: dict[str, Any]) -> None:
    """Real-time notification (SSE): a valid RFP ticket entered the flow with status analizando.

    Published once per ticket (retries and re-processing never announce it
    again) and never blocking: if Redis is down the flow goes on.
    """
    ticket = store.get_ticket(ticket_id)
    if ticket is None:
        return
    realtime_events.publish(
        realtime_events.RFP_TICKET_CREATED,
        realtime_events.rfp_ticket_created_payload(ticket, metadata),
        once_key=f"{realtime_events.RFP_TICKET_CREATED}:{ticket_id}",
    )


def orchestrate(state: IntakeState) -> dict[str, Any]:
    _stage(state["ticket_id"], "orquestando")
    plan = agents.orchestrate(state["markdown"], state["metadata"])
    departments = [a["department_id"] for a in plan["assignments"]]
    store.save_metadata(
        state["ticket_id"], departments_needed=departments, unmapped_departments=plan["unmapped_departments"]
    )
    for assignment in plan["assignments"]:
        store.save_section(
            state["ticket_id"],
            assignment["department_id"],
            owner=assignment["owner"],
            reason=assignment["reason"],
            excerpts=assignment["excerpts"],
        )
    return {"assignments": plan["assignments"], "unmapped_departments": plan["unmapped_departments"]}


def fan_out(state: IntakeState) -> list[Send]:
    """One worker per department, in parallel; each sees only its own slice."""
    _stage(state["ticket_id"], "analizando_departamentos")
    return [
        Send(
            "department_worker",
            WorkerInput(
                ticket_id=state["ticket_id"],
                metadata=state["metadata"],
                assignment=assignment,
                unmapped_departments=state.get("unmapped_departments", []),
            ),
        )
        for assignment in state["assignments"]
    ]


def department_worker(task: WorkerInput) -> dict[str, Any]:
    assignment = task["assignment"]
    department_id = assignment["department_id"]
    extra = []
    if department_id == OWNER_DEPARTMENT and task["unmapped_departments"]:
        extra.append(
            "La RFP menciona áreas que no son departamentos del flujo ("
            + ", ".join(task["unmapped_departments"])
            + "): decidir a quién derivarlas."
        )
    section = agents.analyze_department(department_id, task["metadata"], assignment["excerpts"], extra)
    store.save_section(
        task["ticket_id"],
        department_id,
        owner=section["owner"],
        key_aspects=section["key_aspects"],
        open_questions=section["open_questions"],
        missing_data=section["missing_data"],
        risks=section["risks"],
    )
    return {"sections": [section]}


def synthesize(state: IntakeState) -> dict[str, Any]:
    _stage(state["ticket_id"], "sintetizando")
    order = {d: i for i, d in enumerate(DEPARTMENTS)}
    sections = sorted(state["sections"], key=lambda s: order[s["department_id"]])
    synthesis = agents.synthesize(state["metadata"], sections, state.get("unmapped_departments", []))
    return {"synthesis": synthesis}


def build_handoff(ticket_id: str, metadata: dict[str, Any], synthesis: dict[str, Any], readability: dict[str, Any]) -> dict[str, Any]:
    """Contract read by Part 2: everything it needs without re-parsing the PDF."""
    return {
        "version": HANDOFF_VERSION,
        "ticket_id": ticket_id,
        "next_stage": "generando_borrador",
        "metadata": {
            "client_name": metadata.get("client_name"),
            "location": metadata.get("location"),
            "service_type": metadata.get("service_type"),
            "service_label": SERVICE_TYPES.get(metadata.get("service_type") or ""),
            "scope": metadata.get("scope"),
            "volume": metadata.get("volume"),
            "deadline": metadata.get("deadline"),
            "deadline_iso": metadata.get("deadline_iso"),
            "budget_range": metadata.get("budget_range"),
            "estimated_annual_value_usd": metadata.get("estimated_annual_value_usd"),
            "requires_ceo_approval": metadata.get("requires_ceo_approval"),
            "special_requirements": metadata.get("special_requirements"),
            "missing_fields": metadata.get("missing_fields"),
        },
        "departments_needed": [w["department_id"] for w in synthesis["workstreams"]],
        "workstreams": synthesis["workstreams"],
        "summary": synthesis["summary"],
        "contradictions": synthesis["contradictions"],
        "client_questions": synthesis["client_questions"],
        "flags": synthesis["flags"],
        "readability": readability,
        "markdown_source": "rfp_metadata.markdown",
    }


def handoff(state: IntakeState) -> dict[str, Any]:
    ticket_id = state["ticket_id"]
    payload = build_handoff(ticket_id, state["metadata"], state["synthesis"], state.get("readability", {}))
    store.save_handoff(ticket_id, payload)
    store.update_ticket(ticket_id, synthesis=state["synthesis"], status=STATUS_COMPLETE, stage="analisis_completo")
    logger.info("ticket %s analysed: %s", ticket_id, payload["departments_needed"])
    return {"outcome": STATUS_COMPLETE}


# ------------------------------------------------------------------- graph


def build_graph():
    graph = StateGraph(IntakeState)
    # Every node is traced (agent, input, output, timestamp) in rfp_trace_event.
    graph.add_node("convert_pdf", traced("convert_pdf", "conversor_pdf_markitdown", 1)(convert_pdf))
    graph.add_node("classify", traced("classify", "agente_clasificador", 1)(classify))
    graph.add_node("discard", traced("discard", "descarte", 1)(discard))
    graph.add_node("extract_metadata", traced("extract_metadata", "agente_extractor_metadatos", 1)(extract_metadata))
    graph.add_node("orchestrate", traced("orchestrate", "orquestador", 1)(orchestrate))
    graph.add_node(
        "department_worker",
        traced("department_worker", lambda s: f"worker:{s['assignment']['department_id']}", 1)(department_worker),
    )
    graph.add_node("synthesize", traced("synthesize", "synthesizer", 1)(synthesize))
    graph.add_node("handoff", traced("handoff", "enrutador_a_parte_2", 1)(handoff))

    graph.add_edge(START, "convert_pdf")
    graph.add_edge("convert_pdf", "classify")
    graph.add_conditional_edges("classify", route_after_classify, ["extract_metadata", "discard"])
    graph.add_edge("discard", END)
    graph.add_edge("extract_metadata", "orchestrate")
    graph.add_conditional_edges("orchestrate", fan_out, ["department_worker"])
    graph.add_edge("department_worker", "synthesize")
    graph.add_edge("synthesize", "handoff")
    graph.add_edge("handoff", END)
    return graph.compile()


def run_ticket(ticket_id: str) -> str:
    """Run (or re-run) the whole intake of a ticket. Returns the final status.

    On any exception the ticket keeps ``analizando`` with ``error`` and the
    failing ``stage`` recorded, and the exception is raised again for the
    caller (the Celery task retries it with backoff).
    """
    ticket = store.get_ticket(ticket_id)
    if ticket is None:
        raise LookupError(f"ticket {ticket_id} no existe")
    store.reset_for_run(ticket_id)
    try:
        final = build_graph().invoke({"ticket_id": ticket_id, "pdf_path": ticket.raw_pdf_path, "sections": []})
    except Exception as exc:
        current = store.get_ticket(ticket_id)
        stage = current.stage if current else "desconocido"
        store.update_ticket(ticket_id, error=f"Fallo en '{stage}': {type(exc).__name__}: {str(exc)[:300]}")
        logger.exception("ticket %s failed at %s", ticket_id, stage)
        raise
    return final["outcome"]
