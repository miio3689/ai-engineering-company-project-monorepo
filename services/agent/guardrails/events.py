"""Observability of the harness: one event every time a guardrail blocks, redirects or sanitises.

Each event records which guard acted, the TYPE of failure it caught and what it
did:

    failure_type  structural | content | security
    action        blocked | redirected | sanitized | redacted

Stored in a Redis Stream (``agent_guard:events``, same Redis as the memory,
its own namespace) and also written to the ``agent.guardrails`` logger.
``summary()`` counts activations per guard / type / action for a test session
(``since`` a timestamp, or one conversation) and backs both
``GET /agent/guardrails/summary`` and ``scripts/guardrail_summary.py``.
"""

from __future__ import annotations

import json
import logging
from collections import Counter
from datetime import datetime, timezone
from typing import Any

logger = logging.getLogger("agent.guardrails")

STREAM = "agent_guard:events"
MAXLEN = 100_000
FAILURE_TYPES = ("structural", "content", "security")


class GuardEvents:
    def __init__(self, client=None):
        if client is None:
            from services.agent.memory.store import redis_client

            client = redis_client()
        self.r = client

    def record(self, guard: str, failure_type: str, action: str, *, reason: str = "", conversation_id: str | None = None,
               user_id: str | None = None, excerpt: str = "", details: dict[str, Any] | None = None) -> None:
        assert failure_type in FAILURE_TYPES, failure_type
        event = {
            "ts": datetime.now(timezone.utc).isoformat(), "guard": guard, "failure_type": failure_type,
            "action": action, "reason": reason, "conversation_id": conversation_id or "", "user_id": user_id or "",
            "excerpt": (excerpt or "")[:160], "details": json.dumps(details or {}, ensure_ascii=False),
        }
        logger.warning("guardrail %s %s (%s): %s", guard, action, failure_type, reason)
        try:
            self.r.xadd(STREAM, event, maxlen=MAXLEN, approximate=True)
        except Exception as exc:  # observability must never break an answer
            logger.error("could not store guardrail event (%s)", type(exc).__name__)

    def events(self, since: str | None = None, conversation_id: str | None = None, limit: int = 5000) -> list[dict]:
        entries = [data for _, data in self.r.xrevrange(STREAM, count=limit)]
        if since:
            entries = [entry for entry in entries if entry["ts"] >= since]
        if conversation_id:
            entries = [entry for entry in entries if entry["conversation_id"] == conversation_id]
        return list(reversed(entries))

    def summary(self, since: str | None = None, conversation_id: str | None = None) -> dict[str, Any]:
        events = self.events(since=since, conversation_id=conversation_id)
        by_guard: dict[str, Counter] = {}
        for event in events:
            by_guard.setdefault(event["guard"], Counter())[event["action"]] += 1
        return {
            "since": since,
            "conversation_id": conversation_id,
            "total": len(events),
            "by_failure_type": {kind: sum(1 for e in events if e["failure_type"] == kind) for kind in FAILURE_TYPES},
            "by_guard": {guard: {"total": sum(counts.values()), **dict(counts)} for guard, counts in sorted(by_guard.items())},
            "by_action": dict(Counter(event["action"] for event in events)),
        }


_events: GuardEvents | None = None


def guard_events() -> GuardEvents:
    global _events
    if _events is None:
        _events = GuardEvents()
    return _events
