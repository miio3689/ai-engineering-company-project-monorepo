"""Traceability of every node execution of the RFP graphs (Parts 1, 2 and 3).

``traced(node, agent, part)`` wraps a node function. Each execution records the
agent, a compact input, a compact output, the timestamp, the LangGraph
``thread_id`` and the error, if any, in ``rfp_trace_event`` (PostgreSQL), so
``GET /rfp/tickets/{id}/trace`` shows what each agent did and in which order,
from the upload to the final document.

With ``in_state=True`` (Part 3 graphs) the same entry is also appended to the
graph state (``trace`` key with an add reducer), so it travels with the
checkpoints too.

Writing the trace never breaks the flow: a failed write is logged and ignored.
"""

from __future__ import annotations

import functools
import logging
from datetime import datetime, timezone
from typing import Any, Callable

from langchain_core.runnables import RunnableConfig

logger = logging.getLogger("rfp_intake.tracing")

# Big fields that are never copied into the trace (they are in their own tables).
SKIP_KEYS = {"trace", "markdown", "knowledge"}
MAX_TEXT = 300
MAX_ITEMS = 6


def compact(value: Any, depth: int = 0) -> Any:
    """A small, JSON-safe copy of a state value for the trace."""
    if isinstance(value, str):
        return value if len(value) <= MAX_TEXT else value[:MAX_TEXT] + f"… ({len(value)} caracteres)"
    if isinstance(value, (int, float, bool)) or value is None:
        return value
    if isinstance(value, dict):
        if depth >= 2:
            return f"{{{len(value)} campos}}"
        return {str(k): compact(v, depth + 1) for k, v in value.items() if k not in SKIP_KEYS}
    if isinstance(value, (list, tuple)):
        if depth >= 2:
            return f"[{len(value)} elementos]"
        items = [compact(v, depth + 1) for v in list(value)[:MAX_ITEMS]]
        if len(value) > MAX_ITEMS:
            items.append(f"… +{len(value) - MAX_ITEMS}")
        return items
    if isinstance(value, datetime):
        return value.isoformat()
    return str(value)[:MAX_TEXT]


def _ticket_of(state: Any) -> str | None:
    return state.get("ticket_id") if isinstance(state, dict) else None


def traced(
    node: str,
    agent: str | Callable[[dict[str, Any]], str],
    part: int,
    *,
    in_state: bool = False,
) -> Callable:
    """Decorator for a LangGraph node: record agent / input / output / timestamp."""

    def decorate(fn: Callable) -> Callable:
        @functools.wraps(fn)
        def wrapper(state: dict[str, Any], config: RunnableConfig | None = None) -> Any:
            started = datetime.now(timezone.utc)
            name = agent(state) if callable(agent) else agent
            thread_id = ((config or {}).get("configurable") or {}).get("thread_id")
            entry: dict[str, Any] = {
                "part": part,
                "node": node,
                "agent": name,
                "thread_id": thread_id,
                "input": compact(dict(state)) if isinstance(state, dict) else {},
                "timestamp": started.isoformat(),
            }
            try:
                output = fn(state)
            except Exception as exc:
                # LangGraph's interrupt() is an exception too: it is a pause, not an error.
                if type(exc).__name__ == "GraphInterrupt":
                    _record(state, {**entry, "output": {"interrupt": "esperando decisión humana"}})
                else:
                    _record(state, {**entry, "output": {}, "error": f"{type(exc).__name__}: {str(exc)[:300]}"})
                raise
            entry["output"] = compact(output) if isinstance(output, dict) else {"result": compact(output)}
            _record(state, entry)
            if in_state and isinstance(output, dict):
                return {**output, "trace": [entry]}
            return output

        # LangGraph passes ``config`` only if the signature it inspects has it:
        # do not let it follow __wrapped__ to the original (state)-only signature.
        del wrapper.__wrapped__
        return wrapper

    return decorate


def _record(state: Any, entry: dict[str, Any]) -> None:
    ticket_id = _ticket_of(state)
    if not ticket_id:
        return
    try:
        from data.pipelines.rfp_intake import store

        store.add_trace_event(
            ticket_id=ticket_id,
            part=entry["part"],
            thread_id=entry.get("thread_id"),
            node=entry["node"],
            agent=entry["agent"],
            input=entry.get("input") or {},
            output=entry.get("output") or {},
            error=entry.get("error"),
        )
    except Exception:
        logger.exception("could not write the trace of %s/%s", ticket_id, entry.get("node"))
