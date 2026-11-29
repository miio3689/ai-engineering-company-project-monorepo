"""Nodes and routing conditions of the support agent. One responsibility each.

* The RAG logic is NOT rewritten: ``retrieve`` and ``generate_answer`` are the
  functions of data/pipelines/rag.py, called as separate steps (never the
  monolithic ``query()``).
* The tools read Brasaland's live services (incident and inventory managers)
  through a GET-only client; each tool does one thing.
"""

from __future__ import annotations

from data.pipelines import rag
from data.process.rag import normalize
from services.agent import router
from services.agent.state import AgentState
from services.agent.tools import incidents as incident_tool
from services.agent.tools import inventory as inventory_tool

MIN_QUESTION_LENGTH = 3
INVALID_QUESTION_MESSAGE = "Escribe una pregunta de al menos 3 caracteres."

# Node names (used by the graph, the trace and the evals).
RECEIVE = "receive_question"
PLAN = "plan_sources"
INCIDENTS = "lookup_incidents"
INVENTORY = "lookup_stock"
RETRIEVE = "retrieve"
GENERATE = "generate_answer"
TOOL_FALLBACK = "tool_fallback"
NO_INFORMATION = "no_information"

# Source of the plan -> node that serves it.
SOURCE_NODES = {"incidents": INCIDENTS, "inventory": INVENTORY, "knowledge": RETRIEVE}
SOURCE_RESULT = {"incidents": "incident_result", "inventory": "stock_result", "knowledge": "context"}


# ------------------------------------------------------------------ nodes

def receive_question(state: AgentState) -> AgentState:
    """Normalizes the question and rejects an empty one before any routing."""
    question = normalize(state.get("question") or "")
    if len(question) < MIN_QUESTION_LENGTH:
        return {"question": question, "error": INVALID_QUESTION_MESSAGE}
    return {"question": question, "error": None}


def plan_sources(state: AgentState) -> AgentState:
    """Decides which sources the question needs (manuals, incidents, inventory)."""
    return {"plan": router.plan_route(state["question"]).model_dump(mode="json")}


def lookup_incidents(state: AgentState) -> AgentState:
    """Tool: live, read-only query of the incident manager."""
    plan = state["plan"]
    query = incident_tool.IncidentQuery(ticket_id=plan.get("ticket_id"), status=plan.get("incident_status"))
    return {"incident_result": incident_tool.lookup_incidents(query).model_dump(mode="json")}


def lookup_stock(state: AgentState) -> AgentState:
    """Tool (extra): live, read-only query of the inventory manager."""
    query = inventory_tool.StockQuery(product=state["plan"]["product"])
    return {"stock_result": inventory_tool.lookup_stock(query).model_dump(mode="json")}


def retrieve_context(state: AgentState) -> AgentState:
    """Runs retrieve() of the RAG: chunks over min_score, possibly none."""
    return {"context": rag.retrieve(state["question"])}


def _tool_facts(state: AgentState) -> list[dict]:
    """Found tool results as context blocks, labelled as live data."""
    blocks = []
    incident = state.get("incident_result")
    if incident and incident["status"] == "found":
        result = incident_tool.IncidentLookupResult.model_validate(incident)
        blocks.append({"document_title": "Gestor de incidencias (dato en vivo)", "section": "Consulta de incidencias",
                       "source_document": "incidents-api", "text": incident_tool.incident_fact_text(result)})
    stock = state.get("stock_result")
    if stock and stock["status"] == "found":
        result = inventory_tool.StockLookupResult.model_validate(stock)
        blocks.append({"document_title": "Gestor de inventario (dato en vivo)", "section": "Consulta de stock",
                       "source_document": "inventory-api", "text": inventory_tool.stock_fact_text(result)})
    return blocks


def _tool_failures(state: AgentState) -> list[str]:
    """Honest messages for every tool that could not confirm its data."""
    messages = []
    incident = state.get("incident_result")
    if incident and incident["status"] != "found":
        messages.append(incident_tool.incident_fallback_text(incident_tool.IncidentLookupResult.model_validate(incident)))
    stock = state.get("stock_result")
    if stock and stock["status"] != "found":
        messages.append(inventory_tool.stock_fallback_text(inventory_tool.StockLookupResult.model_validate(stock)))
    return messages


def generate(state: AgentState) -> AgentState:
    """Writes the answer with generate_answer() from the manuals' chunks and the live tool data."""
    answer = rag.generate_answer(state["question"], [*state.get("context", []), *_tool_facts(state)])
    failures = _tool_failures(state)
    return {"answer": "\n\n".join([*failures, answer]) if failures else answer}


def tool_fallback(state: AgentState) -> AgentState:
    """A tool failed (timeout, service down, ticket not found) and nothing else answers: say so.

    The model is not called: there is no confirmed data to write from, and an
    invented ticket status or stock figure is exactly what must never happen.
    """
    messages = _tool_failures(state)
    if "knowledge" in state["plan"]["sources"] and not state.get("context"):
        messages.append(rag.NO_INFORMATION_ANSWER)
    return {"answer": "\n\n".join(messages)}


def no_information(state: AgentState) -> AgentState:
    """Honest answer when nothing in the manuals passes the similarity floor (no model call)."""
    return {"answer": rag.NO_INFORMATION_ANSWER}


# ------------------------------------------------------------- conditions

def after_receive(state: AgentState) -> str:
    """Rejected question -> end; valid question -> plan the sources."""
    return "rejected" if state.get("error") else "valid"


def next_step(state: AgentState) -> str:
    """After planning and after every source: the next pending source, then how to answer.

    1. A planned source without its result yet -> its node (tools first, then the RAG).
    2. Something to write from (manual chunks or found tool data) -> generate_answer.
    3. A tool failed or found nothing -> tool_fallback (honest, no invented data).
    4. The manuals had nothing over the threshold -> no_information.
    """
    for source in state["plan"]["sources"]:
        if SOURCE_RESULT[source] not in state:
            return SOURCE_NODES[source]
    if state.get("context") or _tool_facts(state):
        return GENERATE
    if _tool_failures(state):
        return TOOL_FALLBACK
    return NO_INFORMATION
