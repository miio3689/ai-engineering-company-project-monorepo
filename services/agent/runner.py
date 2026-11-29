"""Run the compiled agent graph once: answer + trace + checkpoints."""

from __future__ import annotations

import logging
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from services.agent.graph import agent_graph
from services.agent.tracing import TRACES_DIR, AgentTrace

logger = logging.getLogger("agent")


class AgentRunError(RuntimeError):
    """A node failed. The trace of the run (with the failing node) is saved anyway."""

    def __init__(self, run_id: str, message: str):
        super().__init__(message)
        self.run_id = run_id


@dataclass
class AgentRun:
    run_id: str
    answer: str | None
    error: str | None  # question rejected by receive_question
    trace: AgentTrace
    conversation_id: str = ""
    memory_pending: bool = False  # this answer ends with a memory proposal to confirm


def run_agent(
    question: str,
    *,
    conversation_id: str | None = None,
    user_id: str = "anonymous",
    graph: Any = None,
    traces_dir: Path = TRACES_DIR,
) -> AgentRun:
    """Invoke the graph for one message. Each run is its own checkpoint thread (run_id);
    ``conversation_id`` ties consecutive messages together (pending memory proposal)."""
    graph = graph or agent_graph()
    run_id = str(uuid.uuid4())
    conversation_id = conversation_id or str(uuid.uuid4())
    config = {"configurable": {"thread_id": run_id}}
    trace = AgentTrace(run_id=run_id, question=question)
    initial = {"question": question, "conversation_id": conversation_id, "user_id": user_id}

    try:
        for event in graph.stream(initial, config, stream_mode="debug"):
            trace.record(event)
        state = graph.get_state(config).values
    except Exception as exc:
        trace.fail(exc)
        trace.save(traces_dir)
        logger.error("agent run %s failed: %s", run_id, trace.error)
        raise AgentRunError(run_id, trace.error or str(exc)) from exc

    trace.finish(state)
    trace.save(traces_dir)
    logger.info("agent run %s %s: %s", run_id, trace.status, " -> ".join(trace.node_order))
    proposal = state.get("memory_proposal") or {}
    return AgentRun(run_id=run_id, answer=state.get("answer"), error=state.get("error"), trace=trace,
                    conversation_id=conversation_id, memory_pending=proposal.get("status") == "pending")
