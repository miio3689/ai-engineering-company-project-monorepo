"""Inspect an agent run after the fact: its trace and its checkpoints.

    uv run python scripts/agent_trace.py                 # list the last runs
    uv run python scripts/agent_trace.py <run_id>        # trace + checkpoint history
    uv run python scripts/agent_trace.py <run_id> --json # raw trace JSON (export for the PR)
"""

from __future__ import annotations

import argparse
import json
import sys
from dataclasses import asdict
from pathlib import Path

REPOSITORY_ROOT = Path(__file__).resolve().parents[1]
if str(REPOSITORY_ROOT) not in sys.path:
    sys.path.insert(0, str(REPOSITORY_ROOT))

from services.agent.graph import CHECKPOINTS_FILE, compile_agent_graph, sqlite_checkpointer  # noqa: E402
from services.agent.tracing import TRACES_DIR, load_trace  # noqa: E402


def list_runs(limit: int = 10) -> None:
    files = sorted(TRACES_DIR.glob("*.json"), key=lambda path: path.stat().st_mtime, reverse=True)[:limit]
    if not files:
        print(f"No hay corridas en {TRACES_DIR}")
    for path in files:
        trace = load_trace(path)
        print(f"{trace.run_id}  {trace.started_at[:19]}  {trace.status:9s}  {' -> '.join(trace.node_order):55s}  {trace.question[:60]}")


def show_run(run_id: str, as_json: bool) -> None:
    trace = load_trace(run_id)
    if as_json:
        print(json.dumps(asdict(trace), indent=2, ensure_ascii=False))
        return
    print(f"Corrida {trace.run_id} · {trace.status} · {trace.started_at} -> {trace.finished_at}")
    print(f"Pregunta: {trace.question!r}")
    if trace.sources_used:
        print("Fuentes usadas (en orden): " + " -> ".join(f"{item['source']} ({item['outcome']})" for item in trace.sources_used))
    for step in trace.nodes:
        print(f"  [{step.step}] {step.node:18s} {step.duration_ms} ms  -> {step.next or ['END']}")
        for key, value in step.output.items():
            if key in ("incident_result", "stock_result"):
                items = value.get("incidents") or value.get("products") or []
                print(f"        {value['tool']} vía {value.get('via') or 'API directa (antes del hito MCP)'}: {value['status']} · consulta {value['query']} · {len(items)} resultados")
                for item in items:
                    print(f"          {item}")
            elif key == "context":
                for chunk in value:
                    print(f"        {chunk['source_document']}#{chunk['chunk_index']} score={chunk['score']}  {chunk['section']}")
            else:
                print(f"        {key}: {value}")
        if step.error:
            print(f"        ERROR: {step.error}")
    print(f"Respuesta: {trace.answer}" if trace.answer else f"Error: {trace.error}")

    if CHECKPOINTS_FILE.exists():
        graph = compile_agent_graph(checkpointer=sqlite_checkpointer())
        history = list(graph.get_state_history({"configurable": {"thread_id": run_id}}))
        print(f"Checkpoints en {CHECKPOINTS_FILE.name}: {len(history)}")
        for snapshot in reversed(history):
            print(f"  paso {snapshot.metadata.get('step'):>2}  siguiente={list(snapshot.next) or ['END']}  claves={sorted(snapshot.values)}")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Trace y checkpoints de una corrida del agente.")
    parser.add_argument("run_id", nargs="?")
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)
    if args.run_id:
        show_run(args.run_id, args.json)
    else:
        list_runs()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
