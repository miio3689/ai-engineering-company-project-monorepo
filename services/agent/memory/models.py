"""Typed objects of the agent memory: proposals, approved facts, user decisions."""

from __future__ import annotations

import hashlib
from typing import Literal

from pydantic import BaseModel, Field

from services.agent.memory.policy import CATEGORIES, MAX_FACT_CHARS, normalize_scope, slug


class MemoryProposal(BaseModel):
    """What the agent proposes to remember (never written until the user approves)."""

    scope: str  # canonical location slug, or "manager" for preferences
    category: str
    subject: str = Field(max_length=80)
    fact: str = Field(max_length=MAX_FACT_CHARS)
    reason: str = Field(default="", max_length=300)

    @property
    def fact_id(self) -> str:
        """Stable id: the same location + category + subject always maps to one fact (dedup)."""
        return f"{self.scope}:{self.category}:{slug(self.subject)}"

    def display(self) -> str:
        return f"{self.scope} · {self.category} · {self.subject}: {self.fact}"

    @classmethod
    def from_model_output(cls, raw: dict) -> "MemoryProposal":
        """From the model's `propuesta_memoria` (Spanish keys). Raises ValueError if invalid."""
        scope = normalize_scope(str(raw.get("ubicacion", "")))
        if scope is None:
            raise ValueError(f"ubicación desconocida: {raw.get('ubicacion')!r}")
        category = slug(str(raw.get("categoria", "")))
        if category not in CATEGORIES:
            raise ValueError(f"categoría no memorizable: {raw.get('categoria')!r}")
        subject = str(raw.get("tema", "")).strip()
        fact = str(raw.get("hecho", "")).strip()
        if not subject or len(fact) < 8:
            raise ValueError("propuesta incompleta (falta tema o hecho)")
        return cls(scope=scope, category=category, subject=subject[:80], fact=fact[:MAX_FACT_CHARS],
                   reason=str(raw.get("motivo", "")).strip()[:300])


class MemoryFact(BaseModel):
    """An approved, consolidated fact in the persistent store."""

    fact_id: str
    scope: str
    owner: str | None = None  # user id for manager preferences (scope "manager")
    category: str
    subject: str
    fact: str
    approved_by: str
    approved_at: str  # ISO; also "last confirmed" for eviction
    proposal_id: str
    times_confirmed: int = 1


DecisionLabel = Literal["approve", "reject", "edit", "unrelated", "unclear"]


class UserDecision(BaseModel):
    """Explicit classification of the user's message against the pending proposal."""

    label: DecisionLabel
    confidence: float = Field(ge=0, le=1)
    edited_fact: str | None = None
    remainder: str | None = None  # the rest of the message (a new question), if any
    classified_by: Literal["model", "fallback"] = "model"

    @property
    def effective(self) -> DecisionLabel:
        """Low confidence is never approval: it becomes "unclear" (discarded)."""
        from services.agent.memory.policy import DECISION_MIN_CONFIDENCE

        if self.label in {"approve", "edit"} and self.confidence < DECISION_MIN_CONFIDENCE:
            return "unclear"
        return self.label


def new_proposal_id(conversation_id: str, proposal: MemoryProposal, created_at: str) -> str:
    digest = hashlib.sha256(f"{conversation_id}|{proposal.fact_id}|{created_at}".encode()).hexdigest()[:12]
    return f"mem-{digest}"
