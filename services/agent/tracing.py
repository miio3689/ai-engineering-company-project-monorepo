"""Structured trace of every agent run (no LangSmith account: our own log).

One JSON file per run in data/agent_runs/traces/<run_id>.json with: the
question, every node executed in order, what each produced, its duration, the
route taken after it, and the final answer or error. Built from LangGraph's
``debug`` stream, so it records exactly what the graph executed. Readable
after the run with ``load_trace`` or ``uv run python scripts/agent_trace.py <run_id>``.

The trace may contain chunk sources and similarity scores: it stays on the
server, the API never returns it.
"""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from services.agent.graph import RUNS_DIR

TRACES_DIR = RUNS_DIR / "traces"
# Node -> source label shown in the trace (the knowledge base or a live tool).
SOURCE_OF_NODE = {"retrieve": "rag", "lookup_incidents": "incidents_tool", "lookup_stock": "inventory_tool",
                  "recall_memory": "agent_memory"}


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def summarize_update(update: dict[str, Any] | None) -> dict[str, Any]:
    """What a node produced: chunks keep their full text (needed to audit the answer)."""
    if not update:
        return {}
    summary = dict(update)
    if "context" in summary:
        summary["context"] = [
            {
                "source_document": chunk.get("source_document"),
                "chunk_index": chunk.get("chunk_index"),
                "section": chunk.get("section"),
                "score": round(float(chunk.get("score", 0.0)), 4),
                "text": chunk.get("text") or "",
            }
            for chunk in summary["context"]
        ]
    return summary


@dataclass
class NodeStep:
    step: int
    node: str
    started_at: str
    duration_ms: float | None = None
    output: dict[str, Any] = field(default_factory=dict)
    next: list[str] = field(default_factory=list)  # route taken after this node
    error: str | None = None


@dataclass
class AgentTrace:
    run_id: str
    question: str
    started_at: str = field(default_factory=_now)
    finished_at: str | None = None
    status: str = "running"  # completed | rejected | failed
    nodes: list[NodeStep] = field(default_factory=list)
    answer: str | None = None
    error: str | None = None
    checkpoints: int = 0
    # Which sources answered, in order: [{"source": "incidents_tool", "node": ..., "status": ...}, ...]
    sources_used: list[dict[str, Any]] = field(default_factory=list)

    # ---------------------------------------------------------- recording
    def record(self, event: dict[str, Any]) -> None:
        """Feed one event of ``graph.stream(..., stream_mode="debug")``."""
        kind, payload = event.get("type"), event.get("payload", {})
        if kind == "task":
            self.nodes.append(NodeStep(step=event.get("step", len(self.nodes)), node=payload["name"], started_at=event.get("timestamp", _now())))
        elif kind == "task_result" and self.nodes:
            current = self.nodes[-1]
            current.duration_ms = _elapsed_ms(current.started_at, event.get("timestamp"))
            if payload.get("error"):
                current.error = str(payload["error"])
            else:
                current.output = summarize_update(_as_dict(payload.get("result")))
        elif kind == "checkpoint":
            self.checkpoints += 1
            if self.nodes:
                self.nodes[-1].next = [name for name in payload.get("next", ())]

    def finish(self, state: dict[str, Any]) -> None:
        self.finished_at = _now()
        self.error = state.get("error")
        self.answer = state.get("answer")
        self.status = "rejected" if self.error else "completed"
        self.sources_used = self.summarize_sources()

    def fail(self, exc: BaseException) -> None:
        self.finished_at = _now()
        self.status = "failed"
        self.sources_used = self.summarize_sources()
        failed = next((step.node for step in reversed(self.nodes) if step.error), None)
        if failed is None and self.nodes:
            failed = self.nodes[-1].node
        self.error = f"{type(exc).__name__} en el nodo {failed}: {exc}"

    def summarize_sources(self) -> list[dict[str, Any]]:
        """RAG and/or tools used by the run, in execution order, with their outcome."""
        used = []
        for step in self.nodes:
            source = SOURCE_OF_NODE.get(step.node)
            if source is None:
                continue
            if step.error:
                outcome = "error"
            elif source == "rag":
                outcome = f"{len(step.output.get('context', []))} chunks"
            elif source == "agent_memory":
                outcome = f"{len(step.output.get('memories', []))} bloques de memoria"
            else:
                result = step.output.get("incident_result") or step.output.get("stock_result") or {}
                outcome = result.get("status", "?")
            used.append({"source": source, "node": step.node, "outcome": outcome})
        return used

    @property
    def sources(self) -> list[str]:
        return [item["source"] for item in self.sources_used]

    # ----------------------------------------------------------- queries
    @property
    def node_order(self) -> list[str]:
        return [step.node for step in self.nodes]

    def step(self, node: str) -> NodeStep | None:
        return next((step for step in self.nodes if step.node == node), None)

    # ------------------------------------------------------------- files
    def save(self, directory: Path = TRACES_DIR) -> Path:
        directory.mkdir(parents=True, exist_ok=True)
        path = directory / f"{self.run_id}.json"
        path.write_text(json.dumps(asdict(self), indent=2, ensure_ascii=False), encoding="utf-8")
        return path


def load_trace(path_or_run_id: str | Path, directory: Path = TRACES_DIR) -> AgentTrace:
    path = Path(path_or_run_id)
    if not path.suffix:
        path = directory / f"{path_or_run_id}.json"
    data = json.loads(path.read_text(encoding="utf-8"))
    data["nodes"] = [NodeStep(**step) for step in data["nodes"]]
    return AgentTrace(**data)


def _as_dict(value: Any) -> dict[str, Any]:
    # LangGraph reports a node result as a dict or as a list of (key, value) writes.
    if isinstance(value, dict):
        return value
    if isinstance(value, (list, tuple)):
        return {key: item for key, item in value}
    return {}


def _elapsed_ms(started: str, finished: str | None) -> float | None:
    try:
        start = datetime.fromisoformat(started)
        end = datetime.fromisoformat(finished) if finished else datetime.now(timezone.utc)
        return round((end - start).total_seconds() * 1000, 1)
    except (TypeError, ValueError):
        return None
