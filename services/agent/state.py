"""State of the Brasaland support agent graph.

Minimal on purpose: only what a node needs to decide the next step. There is
no conversation history: every question to the knowledge base is answered on
its own (the manuals do not depend on what was asked before), so carrying the
history would only add tokens and noise to the trace. If Part 2 adds a
follow-up question flow, a history field will be added then, with its reason.
"""

from __future__ import annotations

from typing import Any, TypedDict


class AgentState(TypedDict, total=False):
    # Question as received and normalized by receive_question.
    question: str
    # Payloads returned by retrieve() (only chunks over min_score; may be empty).
    context: list[dict[str, Any]]
    # Final answer: generated from the context, or the honest "no information".
    answer: str
    # Why the question was rejected (empty, too short...): the graph ends without retrieving.
    error: str | None
