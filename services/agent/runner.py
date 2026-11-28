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


def run_agent(question: str, *, graph: Any = None, traces_dir: Path = TRACES_DIR) -> AgentRun:
    """Invoke the graph for one question. Each run is its own checkpoint thread (run_id)."""
    graph = graph or agent_graph()
    run_id = str(uuid.uuid4())
    config = {"configurable": {"thread_id": run_id}}
    trace = AgentTrace(run_id=run_id, question=question)

    try:
        for event in graph.stream({"question": question}, config, stream_mode="debug"):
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
    return AgentRun(run_id=run_id, answer=state.get("answer"), error=state.get("error"), trace=trace)
