"""State of the Brasaland support agent graph.

Minimal on purpose: only what a node needs to decide the next step. There is
no conversation history: every question is answered on its own (the manuals
and a ticket's status do not depend on what was asked before), so carrying
the history would only add tokens and noise to the trace.

Which sources are still pending is derived from the state itself (a source is
done when its result field is set), so no extra bookkeeping field is needed.
"""

from __future__ import annotations

from typing import Any, TypedDict


class AgentState(TypedDict, total=False):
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
    # Final answer.
    answer: str
