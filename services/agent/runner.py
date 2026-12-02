"""Run the compiled agent graph once: answer + trace + checkpoints."""

from __future__ import annotations

import logging
import threading
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable

from data.pipelines.rag import GenerationCancelled
from services.agent import nodes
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


# Nodes whose model call is the answer the manager reads: only their tokens are streamed.
# The router, the memory classifier and a faithfulness retry are never shown live.
STREAMED_NODES = (nodes.GENERATE, nodes.CASUAL)


def stream_agent_turn(
    question: str,
    *,
    session_id: str,
    message_id: str,
    user_id: str,
    cancel_event: threading.Event,
    on_event: Callable[[dict[str, Any]], None],
    graph: Any = None,
    traces_dir: Path = TRACES_DIR,
) -> AgentRun:
    """One turn of the live chat (WebSocket): the same graph as ``run_agent``, streamed.

    * ``stream_mode=["debug", "custom"]``: ``debug`` feeds the trace exactly as in
      ``run_agent``; ``custom`` carries the model deltas that ``rag._chat`` writes
      for the answer nodes (``STREAMED_NODES``) -> ``on_event`` (called from this
      worker thread).
    * Abort: ``cancel_event`` is checked by ``rag._chat`` between deltas (it closes
      the model stream) and here between graph events, so no further node runs.
      Raises ``GenerationCancelled``; the trace is saved with status ``interrupted``.
    * The chat session is the agent's ``conversation_id`` (pending memory proposal)
      and the prefix of the LangGraph thread. Each turn is its own thread,
      ``<session_id>:<message_id>``: the agent state is per question by design
      (``next_step`` reads which results are present), so a shared thread would
      carry the previous turn's results into the next one.
    """
    graph = graph or agent_graph()
    config = {
        "configurable": {
            "thread_id": f"{session_id}:{message_id}",
            "cancel_event": cancel_event,
            "stream_tokens_from": STREAMED_NODES,
        }
    }
    trace = AgentTrace(run_id=message_id, question=question)
    initial = {"question": question, "conversation_id": session_id, "user_id": user_id}
    try:
        for mode, chunk in graph.stream(initial, config, stream_mode=["debug", "custom"]):
            if mode == "debug":
                trace.record(chunk)
            else:
                on_event(chunk)
            if cancel_event.is_set():
                raise GenerationCancelled("Generación interrumpida por el usuario.")
        state = graph.get_state(config).values
    except GenerationCancelled as exc:
        trace.fail(exc)
        trace.status = "interrupted"
        trace.save(traces_dir)
        logger.info("agent chat turn %s interrupted after %s", message_id, " -> ".join(trace.node_order))
        raise
    except Exception as exc:
        trace.fail(exc)
        trace.save(traces_dir)
        logger.error("agent chat turn %s failed: %s", message_id, trace.error)
        raise AgentRunError(message_id, trace.error or str(exc)) from exc

    trace.finish(state)
    trace.save(traces_dir)
    proposal = state.get("memory_proposal") or {}
    return AgentRun(run_id=message_id, answer=state.get("answer"), error=state.get("error"), trace=trace,
                    conversation_id=session_id, memory_pending=proposal.get("status") == "pending")
