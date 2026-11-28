"""Nodes and routing conditions of the support agent. One responsibility each.

The RAG logic is NOT rewritten here: ``retrieve`` and ``generate_answer`` are
the functions of data/pipelines/rag.py, called as two separate steps. The
monolithic ``query()`` (retrieve + generation) is never used by the graph.
"""

from __future__ import annotations

from data.pipelines import rag
from data.process.rag import normalize
from services.agent.state import AgentState

MIN_QUESTION_LENGTH = 3
INVALID_QUESTION_MESSAGE = "Escribe una pregunta de al menos 3 caracteres."

# Node names (used by the graph, the trace and the evals).
RECEIVE = "receive_question"
RETRIEVE = "retrieve"
GENERATE = "generate_answer"
NO_INFORMATION = "no_information"


def receive_question(state: AgentState) -> AgentState:
    """Normalizes the question and rejects an empty one before any retrieval."""
    question = normalize(state.get("question") or "")
    if len(question) < MIN_QUESTION_LENGTH:
        return {"question": question, "error": INVALID_QUESTION_MESSAGE}
    return {"question": question, "error": None}


def retrieve_context(state: AgentState) -> AgentState:
    """Runs retrieve() of the RAG: chunks over min_score, possibly none."""
    return {"context": rag.retrieve(state["question"])}


def generate(state: AgentState) -> AgentState:
    """Writes the answer with generate_answer() from the context retrieve already produced."""
    return {"answer": rag.generate_answer(state["question"], state["context"])}


def no_information(state: AgentState) -> AgentState:
    """Honest answer when nothing in the manuals passes the similarity floor.

    The model is not called: generating over an empty context is exactly what
    the ticket asks to avoid.
    """
    return {"answer": rag.NO_INFORMATION_ANSWER}


# ------------------------------------------------------------- conditions

def after_receive(state: AgentState) -> str:
    """Rejected question -> end; valid question -> retrieve."""
    return "rejected" if state.get("error") else "valid"


def after_retrieve(state: AgentState) -> str:
    """Context over the threshold -> generate; nothing -> honest answer."""
    return "has_context" if state.get("context") else "no_context"
