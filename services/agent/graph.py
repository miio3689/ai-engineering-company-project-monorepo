"""The support agent as a LangGraph state machine.

    START -> resolve_memory_decision --answered--> END   (the message only answered the proposal)
                    |continue
                    v
             receive_question --rejected--> END
                    |valid
                    v
              recall_memory -> plan_sources --next_step--> lookup_incidents / lookup_stock / retrieve
                                                              |  (each one -> next_step again)
                                                              v
                                     generate_answer | tool_fallback | no_information -> END

``resolve_memory_decision`` runs first: a pending memory proposal is resolved
against the user's message before anything else (a bare "sí" must not be
rejected as a too-short question). ``next_step`` is the single exit condition
after planning and after every source. ``compile_agent_graph`` compiles it
before any run and fails with ``AgentGraphError`` on a structural problem.
"""

from __future__ import annotations

import sqlite3
from functools import lru_cache
from pathlib import Path
from typing import Any

from langgraph.checkpoint.sqlite import SqliteSaver
from langgraph.graph import END, START, StateGraph

from services.agent import nodes
from services.agent.state import AgentState

REPOSITORY_ROOT = Path(__file__).resolve().parents[2]
RUNS_DIR = REPOSITORY_ROOT / "data" / "agent_runs"
CHECKPOINTS_FILE = RUNS_DIR / "checkpoints.sqlite"


class AgentGraphError(RuntimeError):
    """The graph is structurally wrong (raised at build time, never during a run)."""


def build_graph() -> StateGraph:
    graph = StateGraph(AgentState)
    graph.add_node(nodes.RESOLVE_MEMORY, nodes.resolve_memory_decision)
    graph.add_node(nodes.RECEIVE, nodes.receive_question)
    graph.add_node(nodes.GUARD_INPUT, nodes.guard_input)
    graph.add_node(nodes.RECALL, nodes.recall_memory)
    graph.add_node(nodes.PLAN, nodes.plan_sources)
    graph.add_node(nodes.INCIDENTS, nodes.lookup_incidents)
    graph.add_node(nodes.INVENTORY, nodes.lookup_stock)
    graph.add_node(nodes.RETRIEVE, nodes.retrieve_context)
    graph.add_node(nodes.GENERATE, nodes.generate)
    graph.add_node(nodes.TOOL_FALLBACK, nodes.tool_fallback)
    graph.add_node(nodes.NO_INFORMATION, nodes.no_information)
    graph.add_node(nodes.REFUSE, nodes.refuse_out_of_scope)
    graph.add_node(nodes.CASUAL, nodes.casual_reply)
    graph.add_node(nodes.GUARD_OUTPUT, nodes.guard_output)

    graph.add_edge(START, nodes.RESOLVE_MEMORY)
    graph.add_conditional_edges(
        nodes.RESOLVE_MEMORY, nodes.after_memory_decision, {"continue": nodes.RECEIVE, "answered": END}
    )
    graph.add_conditional_edges(nodes.RECEIVE, nodes.after_receive, {"valid": nodes.GUARD_INPUT, "rejected": END})
    graph.add_conditional_edges(
        nodes.GUARD_INPUT, nodes.after_guard_input, {"allowed": nodes.RECALL, "blocked": nodes.GUARD_OUTPUT}
    )
    graph.add_edge(nodes.RECALL, nodes.PLAN)

    # After planning and after each source, next_step decides where to go. Sources
    # run in a fixed order (incidents, inventory, manuals), so each node only
    # declares the destinations that can really follow it.
    answers = [nodes.GENERATE, nodes.TOOL_FALLBACK, nodes.NO_INFORMATION]
    # The plan always has at least one source, so plan_sources never goes straight to an answer.
    following = {
        nodes.PLAN: [nodes.INCIDENTS, nodes.INVENTORY, nodes.RETRIEVE, nodes.REFUSE, nodes.CASUAL],
        nodes.INCIDENTS: [nodes.INVENTORY, nodes.RETRIEVE, *answers],
        nodes.INVENTORY: [nodes.RETRIEVE, *answers],
        nodes.RETRIEVE: answers,
    }
    for node, destinations in following.items():
        graph.add_conditional_edges(node, nodes.next_step, destinations)
    # Every answer is validated by the output guard before leaving the agent.
    for node in [*answers, nodes.REFUSE, nodes.CASUAL]:
        graph.add_edge(node, nodes.GUARD_OUTPUT)
    graph.add_edge(nodes.GUARD_OUTPUT, END)
    return graph


def _check_structure(compiled: Any) -> None:
    """Every node reachable from START and able to reach END (LangGraph does not check this)."""
    drawable = compiled.get_graph()
    edges: dict[str, set[str]] = {}
    for edge in drawable.edges:
        edges.setdefault(edge.source, set()).add(edge.target)

    def reachable(start: str, links: dict[str, set[str]]) -> set[str]:
        seen, pending = {start}, [start]
        while pending:
            for target in links.get(pending.pop(), ()):
                if target not in seen:
                    seen.add(target)
                    pending.append(target)
        return seen

    reverse: dict[str, set[str]] = {}
    for source, targets in edges.items():
        for target in targets:
            reverse.setdefault(target, set()).add(source)

    node_names = set(drawable.nodes) - {START, END}
    unreachable = node_names - reachable(START, edges)
    dead_ends = node_names - reachable(END, reverse)
    if unreachable or dead_ends:
        raise AgentGraphError(
            f"Grafo del agente mal formado: nodos sin conexión desde START {sorted(unreachable)}, "
            f"nodos que no llegan a END {sorted(dead_ends)}."
        )


def compile_agent_graph(graph: StateGraph | None = None, checkpointer: Any = None):
    """Compile (and validate) the graph. Call it before any run."""
    graph = graph or build_graph()
    try:
        compiled = graph.compile(checkpointer=checkpointer)
    except Exception as exc:  # LangGraph's own structural checks
        raise AgentGraphError(f"No se pudo compilar el grafo del agente: {exc}") from exc
    _check_structure(compiled)
    return compiled


def sqlite_checkpointer(path: Path = CHECKPOINTS_FILE) -> SqliteSaver:
    """Checkpoints of every transition, persisted so a run can be inspected or resumed later."""
    path.parent.mkdir(parents=True, exist_ok=True)
    return SqliteSaver(sqlite3.connect(path, check_same_thread=False))


@lru_cache(maxsize=1)
def agent_graph():
    """The compiled graph used by the API: compiled once, at first use."""
    return compile_agent_graph(checkpointer=sqlite_checkpointer())
