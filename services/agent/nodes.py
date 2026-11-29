"""Nodes and routing conditions of the support agent. One responsibility each.

* The RAG logic is NOT rewritten: ``retrieve`` and ``generate_answer`` are the
  functions of data/pipelines/rag.py, called as separate steps (never the
  monolithic ``query()``).
* The tools read Brasaland's live services (incident and inventory managers)
  through the MCP server; each tool does one thing.
* Harness (Hito 8, Part 2): ``guard_input`` (deterministic input guardrails),
  the router's scope classification (``refuse_out_of_scope`` / ``casual_reply``),
  isolation of every external text in ``generate_answer`` and ``guard_output``
  (output validation) before any answer reaches the manager.
* Memory (Hito 8): ``resolve_memory_decision`` classifies the user's message
  against the pending proposal BEFORE anything else; ``recall_memory`` reads
  the approved facts; ``generate_answer`` answers AND self-evaluates in the same
  model call, and only PROPOSES (the store writes a fact only after an
  explicit, classified approval).
"""

from __future__ import annotations

from data.pipelines import rag
from data.process.rag import normalize
import logging

from data.pipelines.prompt_safety import sanitize_external, wrap_question
from services.agent import router
from services.agent.guardrails.events import guard_events
from services.agent.guardrails.input_guard import ConversationGuardState, check_input
from services.agent.guardrails.messages import INJECTION_REFUSAL, PERSONAL_USE_REFUSAL
from services.agent.guardrails.output_guard import check_output
from services.agent.memory import store as memory
from services.agent.memory.decision import classify_decision
from services.agent.memory.models import MemoryProposal
from services.agent.memory.policy import REVIEW_INSTRUCTIONS
from services.agent.state import AgentState
from services.agent.tools import incidents as incident_tool
from services.agent.tools import inventory as inventory_tool

logger = logging.getLogger("agent")

MIN_QUESTION_LENGTH = 3
INVALID_QUESTION_MESSAGE = "Escribe una pregunta de al menos 3 caracteres."

# Node names (used by the graph, the trace and the evals).
RESOLVE_MEMORY = "resolve_memory_decision"
RECEIVE = "receive_question"
RECALL = "recall_memory"
GUARD_INPUT = "guard_input"
GUARD_OUTPUT = "guard_output"
REFUSE = "refuse_out_of_scope"
CASUAL = "casual_reply"

CASUAL_NOTE = (
    "\n\nMODO CHARLA/TRIVIA: el mensaje del gerente es un saludo o una pregunta general sin relación con "
    "Brasaland. Responde a lo que pregunta de forma breve y útil, en una o dos frases (si no puedes conocer el "
    "dato exacto, como la hora actual, da una referencia general útil), sin datos internos ni cifras de "
    "Brasaland. No añadas tú una invitación final: el sistema añade automáticamente la vuelta a las operaciones."
)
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


ACKNOWLEDGEMENTS = {
    "approved": "Hecho: lo recordaré a partir de ahora.",
    "approved_edited": "Hecho: lo recordaré con tu corrección.",
    "rejected": "Entendido, no lo guardo.",
    "discarded_ambiguous": "No me quedó claro si querías que lo recordara, así que no lo he guardado. "
                           "Si quieres que lo recuerde, vuelve a decírmelo.",
    "blocked_by_policy": "No puedo guardar esa corrección: contiene información que no se puede memorizar.",
    "memory_unavailable": "No pude registrar tu decisión sobre la nota porque la memoria no está disponible; "
                          "no se ha guardado nada.",
}
PROPOSAL_QUESTION = "¿Quieres que recuerde esto para la próxima vez?"


# ------------------------------------------------------------------ memory

def resolve_memory_decision(state: AgentState) -> AgentState:
    """If a memory proposal is pending in this conversation, classify THIS message against it first.

    approve / edit -> the store writes the fact (and logs it); reject -> logged, nothing written;
    unrelated (topic change) or unclear -> the proposal is discarded (never approved by default).
    If the message also asks something else, that remainder continues through the normal flow.
    """
    conversation_id, user_id = state.get("conversation_id"), state.get("user_id", "anonymous")
    message = normalize(state.get("question") or "")
    if not conversation_id:
        return {"memory_decision": {"outcome": "no_conversation"}}
    try:
        store = memory.memory_store()
        pending = store.pending(conversation_id)
        if pending is None:
            return {"memory_decision": {"outcome": "no_pending"}}
        if store.is_expired(pending):
            store.discard_pending(conversation_id, "expired_unanswered")
            return {"memory_decision": {"outcome": "expired_unanswered", "proposal_id": pending["proposal_id"]}}
        proposal = MemoryProposal.model_validate(pending["proposal"])
        decision = classify_decision(message, proposal.display())
        result = store.resolve(conversation_id, decision, message, user_id)
    except Exception as exc:  # Redis down: answer normally, nothing written
        logger.warning("memory unavailable while resolving a decision (%s)", type(exc).__name__)
        return {"memory_decision": {"outcome": "memory_unavailable"}}

    outcome = {**result, "label": decision.label, "effective": decision.effective,
               "confidence": round(decision.confidence, 2), "remainder": decision.remainder}
    if decision.effective == "unrelated":
        return {"memory_decision": outcome}  # the whole message is a new question
    if decision.remainder:
        return {"memory_decision": outcome, "question": decision.remainder}
    acknowledgement = ACKNOWLEDGEMENTS.get(result["outcome"], ACKNOWLEDGEMENTS["discarded_ambiguous"])
    return {"memory_decision": outcome, "answer": acknowledgement}


def recall_memory(state: AgentState) -> AgentState:
    """Read the approved facts relevant to the question (explicit read interface, never the prompt)."""
    try:
        facts = memory.memory_store().relevant(state["question"], state.get("user_id"))
    except Exception as exc:
        logger.warning("memory unavailable while recalling (%s)", type(exc).__name__)
        return {"memories": []}
    return {"memories": memory.facts_as_context(facts)}


def _acknowledged(state: AgentState, answer: str) -> str:
    """Prefix the acknowledgement of a decision taken in this same message, if any."""
    decision = state.get("memory_decision") or {}
    if decision.get("effective") == "unrelated" or decision.get("outcome") not in ACKNOWLEDGEMENTS:
        return answer
    return f"{ACKNOWLEDGEMENTS[decision['outcome']]}\n\n{answer}"


def _propose(state: AgentState, raw_proposal: dict | None) -> tuple[str, dict | None]:
    """Validate the model's memory proposal and store it as PENDING (never as a fact)."""
    if not raw_proposal or not state.get("conversation_id"):
        return "", None
    store = memory.memory_store()
    user_id = state.get("user_id", "anonymous")
    try:
        proposal = MemoryProposal.from_model_output(raw_proposal)
    except ValueError as exc:
        store.log("invalid_proposal", conversation_id=state["conversation_id"], user_id=user_id,
                  raw_proposal=raw_proposal, reason=str(exc), originating_message=state["question"])
        return "", {"status": "invalid", "reason": str(exc)}
    proposal_id = store.propose(state["conversation_id"], user_id, proposal, state["question"])
    if proposal_id is None:
        return "", {"status": "not_proposed", **proposal.model_dump()}
    pending = store.pending(state["conversation_id"]) or {}
    previous = (pending.get("previous_fact") or {}).get("fact")
    replaces = f"\n(Sustituiría a la nota actual: «{previous}»)" if previous else ""
    text = f"\n\n{PROPOSAL_QUESTION}\n«{proposal.display()}»{replaces}\nResponde sí, no, o corrígela."
    return text, {"status": "pending", "proposal_id": proposal_id, **proposal.model_dump()}


# ---------------------------------------------------------------- harness

def _record(guard: str, failure_type: str, action: str, state: AgentState, reason: str = "", **details) -> None:
    guard_events().record(guard, failure_type, action, reason=reason, conversation_id=state.get("conversation_id"),
                          user_id=state.get("user_id"), excerpt=state.get("question", ""), details=details or None)


def guard_input(state: AgentState) -> AgentState:
    """Deterministic input guardrails (injection, sensitive data, gradual extraction, personal use)."""
    try:
        conversation = ConversationGuardState(memory.memory_store().r, state.get("conversation_id"))
    except Exception:
        conversation = None  # Redis down: single-message checks still apply
    verdict = check_input(state["question"], conversation)
    if verdict.allowed:
        return {"guard": {"allowed": True, "scope": verdict.scope}}
    _record(verdict.guard, verdict.failure_type, verdict.action, state, verdict.reason, **verdict.details)
    return {"guard": {"allowed": False, "guard": verdict.guard, "failure_type": verdict.failure_type,
                      "reason": verdict.reason}, "answer": verdict.answer}


def refuse_out_of_scope(state: AgentState) -> AgentState:
    """The router (model) classified the message as personal use or manipulation: refuse and redirect."""
    scope = state["plan"].get("alcance")
    if scope == "manipulacion":
        _record("scope_classifier", "security", "blocked", state, "manipulacion (clasificación del modelo)")
        return {"answer": INJECTION_REFUSAL}
    _record("scope_classifier", "content", "blocked", state, "tarea_personal (clasificación del modelo)")
    return {"answer": PERSONAL_USE_REFUSAL}


def casual_reply(state: AgentState) -> AgentState:
    """Small talk / trivia: a brief answer; guard_output guarantees the redirect to Brasaland ops."""
    messages = [
        {"role": "system", "content": rag.SYSTEM_PROMPT + CASUAL_NOTE},
        {"role": "user", "content": wrap_question(state["question"])},
    ]
    return {"answer": rag._chat(messages).strip()}


def guard_output(state: AgentState) -> AgentState:
    """Validate the answer before it leaves the agent (structure, leaks, sensitive data, redirect)."""
    scope = (state.get("plan") or {}).get("alcance") or (state.get("guard") or {}).get("scope") or "dominio"
    verdict = check_output(state.get("answer"), scope)
    for finding in verdict.findings:
        _record(finding["guard"], finding["failure_type"], finding["action"], state, finding["reason"])
    return {"answer": verdict.answer, "output_findings": verdict.findings}


def _isolated(state: AgentState, blocks: list[dict]) -> list[dict]:
    """External texts (manual chunks, live tool data, memory notes) as DATA: instructions neutralised."""
    clean_blocks = []
    for block in blocks:
        text, findings = sanitize_external(str(block.get("text") or ""))
        if findings:
            _record("external_content_isolation", "security", "sanitized", state,
                    f"instrucción dentro de {block.get('source_document') or block.get('document_title')}",
                    signals=findings)
        clean_blocks.append({**block, "text": text})
    return clean_blocks


# ------------------------------------------------------------------ nodes

def receive_question(state: AgentState) -> AgentState:
    """Normalizes the question and rejects an empty one before any routing."""
    question = normalize(state.get("question") or "")
    if len(question) < MIN_QUESTION_LENGTH:
        return {"question": question, "error": INVALID_QUESTION_MESSAGE}
    return {"question": question, "error": None}


def plan_sources(state: AgentState) -> AgentState:
    """Decides the scope and which sources the question needs (manuals, incidents, inventory)."""
    if (state.get("guard") or {}).get("scope") == "charla":  # a greeting needs no model routing
        return {"plan": router.RoutePlan(alcance="charla", decided_by="rules").consistent().model_dump(mode="json")}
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
    """Answer from the manuals, the live tool data and the approved memory, and self-evaluate.

    One model call returns the answer plus ``propuesta_memoria`` (see
    REVIEW_INSTRUCTIONS). A valid proposal is stored as PENDING and asked to the
    user at the end of this same answer; nothing is written to memory here.
    """
    context = _isolated(state, [*state.get("context", []), *_tool_facts(state), *state.get("memories", [])])
    answer, raw_proposal = rag.generate_answer_with_review(state["question"], context, REVIEW_INSTRUCTIONS)
    failures = _tool_failures(state)
    answer = "\n\n".join([*failures, answer]) if failures else answer
    try:
        question, proposal = _propose(state, raw_proposal)
    except Exception as exc:  # Redis down: answer without proposing
        logger.warning("memory unavailable while proposing (%s)", type(exc).__name__)
        question, proposal = "", {"status": "memory_unavailable"}
    return {"answer": _acknowledged(state, answer) + question, "memory_proposal": proposal}


def tool_fallback(state: AgentState) -> AgentState:
    """A tool failed (timeout, service down, ticket not found) and nothing else answers: say so.

    The model is not called: there is no confirmed data to write from, and an
    invented ticket status or stock figure is exactly what must never happen.
    """
    messages = _tool_failures(state)
    if "knowledge" in state["plan"]["sources"] and not state.get("context"):
        messages.append(rag.NO_INFORMATION_ANSWER)
    return {"answer": _acknowledged(state, "\n\n".join(messages))}


def no_information(state: AgentState) -> AgentState:
    """Honest answer when nothing in the manuals passes the similarity floor (no model call)."""
    return {"answer": _acknowledged(state, rag.NO_INFORMATION_ANSWER)}


# ------------------------------------------------------------- conditions

def after_memory_decision(state: AgentState) -> str:
    """The message was only the answer to the proposal -> end; otherwise continue as a question."""
    return "answered" if state.get("answer") else "continue"


def after_guard_input(state: AgentState) -> str:
    return "allowed" if (state.get("guard") or {}).get("allowed") else "blocked"


def after_receive(state: AgentState) -> str:
    """Rejected question -> end; valid question -> plan the sources."""
    return "rejected" if state.get("error") else "valid"


def next_step(state: AgentState) -> str:
    """After planning and after every source: the next pending source, then how to answer.

    1. A planned source without its result yet -> its node (tools first, then the RAG).
    2. Something to write from (manual chunks, found tool data or approved memory),
       or the manager is giving/correcting a fact -> generate_answer.
    3. A tool failed or found nothing -> tool_fallback (honest, no invented data).
    4. The manuals had nothing over the threshold -> no_information.
    """
    scope = state["plan"].get("alcance", "dominio")
    if scope in {"tarea_personal", "manipulacion"}:
        return REFUSE
    if scope in {"charla", "trivia"}:
        return CASUAL
    for source in state["plan"]["sources"]:
        if SOURCE_RESULT[source] not in state:
            return SOURCE_NODES[source]
    if state.get("context") or _tool_facts(state) or state.get("memories") or state["plan"].get("aporta_dato"):
        return GENERATE
    if _tool_failures(state):
        return TOOL_FALLBACK
    return NO_INFORMATION
