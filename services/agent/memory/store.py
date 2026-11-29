"""Persistent memory of the agent in Redis (NOT in the RAG / Qdrant knowledge base).

Why Redis (see docs/agent-memory/agent-memory-design.md):
* Brasaland's memorable facts are few and KEYED (location + category + subject):
  exact lookup, not semantic search, so a vector DB adds nothing and would risk
  mixing approved notes with the curated manuals of ``brasaland_knowledge``.
* Native per-key expiry (TTL per category), atomic "only one pending proposal"
  (SET NX) and an append-only audit log (Redis Stream).
* Redis is already in the stack (Celery broker, AOF persistence); the memory
  uses its own logical DB (``/1``) and the ``agent_memory:`` namespace.

Explicit interface (the agent never accumulates memory in its system prompt):

    propose(...)      store ONE pending proposal for a conversation (never a fact)
    pending(...)      the pending proposal of a conversation, if any
    resolve(...)      apply the user's classified decision; only approvals write
    relevant(...)     read the approved facts relevant to a question
    consolidate()     sweep expired facts/proposals and enforce the size limits
    audit(...)        the audit trail (every proposal and its outcome)
"""

from __future__ import annotations

import json
import os
import re
from datetime import datetime, timedelta, timezone
from typing import Any

from data.process import rag as _env  # noqa: F401  loads .env and services/api/.env
from services.agent.memory.models import MemoryFact, MemoryProposal, UserDecision, new_proposal_id
from services.agent.memory.policy import (
    CATEGORIES,
    MANAGER_SCOPE,
    MAX_FACTS_PER_SCOPE,
    MAX_FACTS_PER_SCOPE_CATEGORY,
    MAX_FACTS_TOTAL,
    PENDING_TTL_MINUTES,
    fold,
    forbidden_reasons,
)

PREFIX = "agent_memory"
AUDIT_MAXLEN = 100_000  # the audit trail is kept, but bounded
STOPWORDS = {"el", "la", "los", "las", "de", "del", "en", "y", "a", "que", "es", "un", "una", "por", "para",
             "con", "se", "al", "lo", "the", "of", "on", "in", "is", "at", "to", "and", "cuando", "como",
             # generic place words: "location 7" must match on "7", not on "location"
             "location", "local", "sede", "ubicacion", "tienda"}


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _tokens(text: str) -> set[str]:
    words = re.findall(r"[a-z0-9]+", fold(text).replace("_", " "))
    return {word for word in words if word not in STOPWORDS and (len(word) > 2 or word.isdigit())}


def redis_client():
    import redis

    url = os.getenv("AGENT_MEMORY_REDIS_URL", "redis://localhost:6379/1")
    return redis.Redis.from_url(url, decode_responses=True, socket_timeout=3, socket_connect_timeout=3)


class MemoryStore:
    def __init__(self, client=None):
        self.r = client or redis_client()

    # ----------------------------------------------------------- keys
    def _fact_key(self, fact_id: str) -> str:
        return f"{PREFIX}:fact:{fact_id}"

    def _scope_key(self, scope: str) -> str:
        return f"{PREFIX}:scope:{scope}"

    def _pending_key(self, conversation_id: str) -> str:
        return f"{PREFIX}:pending:{conversation_id}"

    INDEX = f"{PREFIX}:index"
    PENDING_INDEX = f"{PREFIX}:pending_index"
    AUDIT = f"{PREFIX}:audit"

    # ---------------------------------------------------------- audit
    def log(self, event: str, **fields: Any) -> None:
        """Append one record to the audit stream (never edited, bounded length)."""
        record = {"event": event, "ts": _now().isoformat()}
        record.update({key: json.dumps(value, ensure_ascii=False) if isinstance(value, (dict, list)) else str(value)
                       for key, value in fields.items() if value is not None})
        self.r.xadd(self.AUDIT, record, maxlen=AUDIT_MAXLEN, approximate=True)

    def audit(self, limit: int = 50, conversation_id: str | None = None) -> list[dict]:
        entries = [{"id": entry_id, **data} for entry_id, data in self.r.xrevrange(self.AUDIT, count=limit * 10)]
        if conversation_id:
            entries = [entry for entry in entries if entry.get("conversation_id") == conversation_id]
        return list(reversed(entries[:limit]))

    # -------------------------------------------------------- pending
    def pending(self, conversation_id: str) -> dict | None:
        raw = self.r.get(self._pending_key(conversation_id))
        return json.loads(raw) if raw else None

    def propose(self, conversation_id: str, user_id: str, proposal: MemoryProposal, originating_message: str,
                run_id: str | None = None) -> str | None:
        """Store the proposal as PENDING (one per conversation). Returns its id, or None if refused."""
        reasons = forbidden_reasons(proposal.subject, proposal.fact, proposal.reason)
        if reasons:
            self.log("blocked_by_policy", conversation_id=conversation_id, user_id=user_id, run_id=run_id,
                     proposal=proposal.model_dump(), originating_message=originating_message, reasons=reasons)
            return None
        created = _now()
        proposal_id = new_proposal_id(conversation_id, proposal, created.isoformat())
        record = {
            "proposal_id": proposal_id, "conversation_id": conversation_id, "user_id": user_id,
            "proposal": proposal.model_dump(), "originating_message": originating_message,
            "created_at": created.isoformat(),
            "expires_at": (created + timedelta(minutes=PENDING_TTL_MINUTES)).isoformat(),
            "previous_fact": self._get_fact(self._owned_id(proposal, user_id)),
        }
        # NX: never a second pending proposal while one is unresolved.
        if not self.r.set(self._pending_key(conversation_id), json.dumps(record, ensure_ascii=False), nx=True):
            self.log("skipped_pending_exists", conversation_id=conversation_id, user_id=user_id, run_id=run_id,
                     proposal=proposal.model_dump())
            return None
        self.r.sadd(self.PENDING_INDEX, conversation_id)
        self.log("proposed", proposal_id=proposal_id, conversation_id=conversation_id, user_id=user_id, run_id=run_id,
                 proposal=proposal.model_dump(), originating_message=originating_message,
                 previous_fact=record["previous_fact"])
        return proposal_id

    def is_expired(self, pending: dict) -> bool:
        return datetime.fromisoformat(pending["expires_at"]) <= _now()

    def discard_pending(self, conversation_id: str, event: str, **fields: Any) -> dict | None:
        pending = self.pending(conversation_id)
        if pending is None:
            return None
        self.r.delete(self._pending_key(conversation_id))
        self.r.srem(self.PENDING_INDEX, conversation_id)
        self.log(event, proposal_id=pending["proposal_id"], conversation_id=conversation_id,
                 user_id=pending["user_id"], proposal=pending["proposal"],
                 originating_message=pending["originating_message"], **fields)
        return pending

    # -------------------------------------------------------- resolve
    def resolve(self, conversation_id: str, decision: UserDecision, decision_message: str, user_id: str,
                run_id: str | None = None) -> dict:
        """Apply the user's decision to the pending proposal. Only approve/edit write a fact."""
        pending = self.pending(conversation_id)
        if pending is None:
            return {"outcome": "no_pending"}
        common = {"decision": decision.label, "effective_decision": decision.effective,
                  "confidence": f"{decision.confidence:.2f}", "classified_by": decision.classified_by,
                  "decision_message": decision_message, "run_id": run_id, "decided_by": user_id}

        effective = decision.effective
        if effective not in {"approve", "edit"}:
            event = {"reject": "rejected", "unrelated": "discarded_topic_change", "unclear": "discarded_ambiguous"}[effective]
            self.discard_pending(conversation_id, event, **common)
            return {"outcome": event, "proposal_id": pending["proposal_id"]}

        proposal = MemoryProposal.model_validate(pending["proposal"])
        if effective == "edit":
            if not decision.edited_fact:
                self.discard_pending(conversation_id, "discarded_ambiguous", **common)
                return {"outcome": "discarded_ambiguous", "proposal_id": pending["proposal_id"]}
            proposal = proposal.model_copy(update={"fact": decision.edited_fact.strip()[:280]})
            reasons = forbidden_reasons(proposal.subject, proposal.fact)
            if reasons:  # an edit cannot smuggle prohibited content
                self.discard_pending(conversation_id, "blocked_by_policy", reasons=reasons, **common)
                return {"outcome": "blocked_by_policy", "proposal_id": pending["proposal_id"]}

        fact = self._write_fact(proposal, approved_by=user_id, proposal_id=pending["proposal_id"])
        self.r.delete(self._pending_key(conversation_id))
        self.r.srem(self.PENDING_INDEX, conversation_id)
        event = "approved_edited" if effective == "edit" else "approved"
        self.log(event, proposal_id=pending["proposal_id"], conversation_id=conversation_id, user_id=pending["user_id"],
                 proposal=pending["proposal"], stored_fact=fact.model_dump(),
                 originating_message=pending["originating_message"], previous_fact=pending.get("previous_fact"), **common)
        self.consolidate()
        return {"outcome": event, "proposal_id": pending["proposal_id"], "fact": fact.model_dump()}

    # ---------------------------------------------------------- facts
    def _owned_id(self, proposal: MemoryProposal, user_id: str) -> str:
        """Manager preferences are per manager; location facts are shared by everybody."""
        return f"{proposal.fact_id}:{user_id}" if proposal.scope == MANAGER_SCOPE else proposal.fact_id

    def _get_fact(self, fact_id: str) -> dict | None:
        raw = self.r.get(self._fact_key(fact_id))
        return json.loads(raw) if raw else None

    def _write_fact(self, proposal: MemoryProposal, approved_by: str, proposal_id: str) -> MemoryFact:
        """Upsert (dedup by location + category + subject) with the category TTL."""
        fact_id = self._owned_id(proposal, approved_by)
        previous = self._get_fact(fact_id)
        now = _now()
        fact = MemoryFact(
            fact_id=fact_id, scope=proposal.scope, category=proposal.category, subject=proposal.subject,
            owner=approved_by if proposal.scope == MANAGER_SCOPE else None, fact=proposal.fact,
            approved_by=approved_by, approved_at=now.isoformat(), proposal_id=proposal_id,
            times_confirmed=(previous or {}).get("times_confirmed", 0) + 1,
        )
        ttl = timedelta(days=CATEGORIES[proposal.category].ttl_days)
        self.r.set(self._fact_key(fact_id), fact.model_dump_json(), ex=ttl)
        self.r.zadd(self._scope_key(fact.scope), {fact_id: now.timestamp()})
        self.r.zadd(self.INDEX, {fact_id: now.timestamp()})
        return fact

    def facts(self) -> list[MemoryFact]:
        facts = []
        for fact_id in self.r.zrange(self.INDEX, 0, -1):
            raw = self.r.get(self._fact_key(fact_id))
            if raw:
                facts.append(MemoryFact.model_validate_json(raw))
        return facts

    def forget(self, fact_id: str, by: str, reason: str) -> bool:
        fact = self._get_fact(fact_id)
        if fact is None:
            return False
        self._drop(fact_id, fact["scope"])
        self.log("forgotten", fact_id=fact_id, stored_fact=fact, decided_by=by, reason=reason)
        return True

    def _drop(self, fact_id: str, scope: str) -> None:
        self.r.delete(self._fact_key(fact_id))
        self.r.zrem(self._scope_key(scope), fact_id)
        self.r.zrem(self.INDEX, fact_id)

    def relevant(self, question: str, user_id: str | None, limit: int = 6) -> list[MemoryFact]:
        """Approved facts related to the question (+ the asking manager's own preferences)."""
        wanted = _tokens(question)
        scored = []
        for fact in self.facts():
            if fact.scope == MANAGER_SCOPE:
                if fact.owner == user_id:
                    scored.append((100, fact))  # a manager's preferences always apply to them
                continue
            # Same topic is required (a Medellín vegetables note says nothing about Medellín
            # opening hours); the location then ranks it higher.
            topic = len(wanted & (_tokens(f"{fact.subject} {fact.fact}") - _tokens(fact.scope)))
            if topic == 0:
                continue
            scored.append((topic + 2 * len(wanted & _tokens(fact.scope)), fact))
        scored.sort(key=lambda item: (-item[0], item[1].approved_at))
        return [fact for _, fact in scored[:limit]]

    # ---------------------------------------------------- consolidation
    def consolidate(self) -> dict:
        """Sweep expired facts and proposals and enforce the size limits. Idempotent."""
        report = {"expired_facts": 0, "expired_proposals": 0, "evicted": 0}

        # 1. Facts whose TTL ran out (Redis dropped the value; clean the indexes and log it).
        for fact_id in self.r.zrange(self.INDEX, 0, -1):
            if not self.r.exists(self._fact_key(fact_id)):
                scope = fact_id.split(":", 1)[0]
                self.r.zrem(self.INDEX, fact_id)
                self.r.zrem(self._scope_key(scope), fact_id)
                self.log("expired_ttl", fact_id=fact_id)
                report["expired_facts"] += 1

        # 2. Proposals nobody answered in time: discarded, never approved.
        for conversation_id in self.r.smembers(self.PENDING_INDEX):
            pending = self.pending(conversation_id)
            if pending is None:
                self.r.srem(self.PENDING_INDEX, conversation_id)
            elif self.is_expired(pending):
                self.discard_pending(conversation_id, "expired_unanswered")
                report["expired_proposals"] += 1

        # 3. Size limits: per location + category, per location, and total (oldest confirmation goes first).
        facts = self.facts()
        groups: dict[tuple[str, str], list[MemoryFact]] = {}
        scopes: dict[str, list[MemoryFact]] = {}
        for fact in facts:
            groups.setdefault((fact.scope, fact.category), []).append(fact)
            scopes.setdefault(fact.scope, []).append(fact)

        def evict(candidates: list[MemoryFact], keep: int, rule: str) -> None:
            for fact in sorted(candidates, key=lambda f: f.approved_at)[: max(0, len(candidates) - keep)]:
                if self.r.exists(self._fact_key(fact.fact_id)):
                    self._drop(fact.fact_id, fact.scope)
                    self.log("evicted", fact_id=fact.fact_id, stored_fact=fact.model_dump(), rule=rule)
                    report["evicted"] += 1

        for group in groups.values():
            evict(group, MAX_FACTS_PER_SCOPE_CATEGORY, "max_per_location_category")
        for scope_facts in scopes.values():
            evict([f for f in scope_facts if self.r.exists(self._fact_key(f.fact_id))], MAX_FACTS_PER_SCOPE, "max_per_location")
        evict(self.facts(), MAX_FACTS_TOTAL, "max_total")
        return report


# ------------------------------------------------------- prompt context

def facts_as_context(facts: list[MemoryFact]) -> list[dict]:
    """Approved facts as context blocks, grouped per location + category (one block each)."""
    groups: dict[tuple[str, str], list[MemoryFact]] = {}
    for fact in facts:
        groups.setdefault((fact.scope, fact.category), []).append(fact)
    blocks = []
    for (scope, category), items in groups.items():
        lines = [f"- {item.subject}: {item.fact} (aprobado por un gerente el {item.approved_at[:10]})" for item in items]
        blocks.append({
            "document_title": "Memoria del agente (notas aprobadas por gerentes, NO son manuales oficiales)",
            "section": f"{scope} · {CATEGORIES[category].label}",
            "source_document": "agent-memory",
            "text": "\n".join(lines),
        })
    return blocks


_store: MemoryStore | None = None


def memory_store() -> MemoryStore:
    global _store
    if _store is None:
        _store = MemoryStore()
    return _store
