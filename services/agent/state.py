"""State of the Brasaland support agent graph.

Minimal on purpose: only what a node needs to decide the next step. There is
no conversation history: every question is answered on its own (the manuals
and a ticket's status do not depend on what was asked before), so carrying
the history would only add tokens and noise to the trace. What must survive
between turns (the pending memory proposal, the approved facts) lives in the
memory store, keyed by conversation_id, not in this state.

Which sources are still pending is derived from the state itself (a source is
done when its result field is set), so no extra bookkeeping field is needed.
"""

from __future__ import annotations

from typing import Any, TypedDict


class AgentState(TypedDict, total=False):
    # Conversation the message belongs to (the pending memory proposal lives per conversation)
    # and who sends it (approver in the memory audit; owner of communication preferences).
    conversation_id: str
    user_id: str
    # Outcome of the user's decision on the pending memory proposal, if there was one.
    memory_decision: dict[str, Any]
    # Question as received and normalized by receive_question.
    question: str
    # Rejection reason (empty or too short question): the graph ends without routing.
    error: str | None
    # RoutePlan of plan_sources: which sources, ticket id / status filter, product.
    plan: dict[str, Any]
    # Payloads returned by retrieve() (RAG, only chunks over min_score; may be empty).
    context: list[dict[str, Any]]
    # IncidentLookupResult of the incidents tool (live data, read-only).
    incident_result: dict[str, Any]
    # StockLookupResult of the inventory tool (live data, read-only).
    stock_result: dict[str, Any]
    # Approved memory facts relevant to the question, as context blocks (read-only here).
    memories: list[dict[str, Any]]
    # Memory proposal made this turn (pending user approval), if any.
    memory_proposal: dict[str, Any] | None
    # Harness: verdict of the input guard and findings of the output guard.
    guard: dict[str, Any]
    output_findings: list[dict[str, Any]]
    # Final answer.
    answer: str
