"""Inspect and maintain the agent memory (Redis agent_memory:*).

    uv run python scripts/agent_memory.py list                 # approved facts, grouped by location
    uv run python scripts/agent_memory.py audit [--limit 30]   # audit trail (proposals and outcomes)
    uv run python scripts/agent_memory.py pending              # unresolved proposals
    uv run python scripts/agent_memory.py consolidate          # sweep expired facts/proposals, enforce limits
    uv run python scripts/agent_memory.py forget <fact_id> --by <who> --reason "<why>"

``consolidate`` also runs automatically after every approval; run it from a
scheduler (e.g. the nightly cron of DEV-53) to expire unanswered proposals
even when nobody writes to memory.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

REPOSITORY_ROOT = Path(__file__).resolve().parents[1]
if str(REPOSITORY_ROOT) not in sys.path:
    sys.path.insert(0, str(REPOSITORY_ROOT))

from services.agent.memory.policy import CATEGORIES  # noqa: E402
from services.agent.memory.store import memory_store  # noqa: E402


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Memoria del agente de Brasaland.")
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("list")
    audit = sub.add_parser("audit")
    audit.add_argument("--limit", type=int, default=30)
    audit.add_argument("--conversation")
    sub.add_parser("pending")
    sub.add_parser("consolidate")
    forget = sub.add_parser("forget")
    forget.add_argument("fact_id")
    forget.add_argument("--by", required=True)
    forget.add_argument("--reason", required=True)
    args = parser.parse_args(argv)
    store = memory_store()

    if args.command == "list":
        facts = sorted(store.facts(), key=lambda f: (f.scope, f.category, f.subject))
        print(f"{len(facts)} notas aprobadas")
        for fact in facts:
            ttl_days = store.r.ttl(store._fact_key(fact.fact_id)) // 86400
            print(f"- [{fact.scope} · {CATEGORIES[fact.category].label}] {fact.subject}: {fact.fact}")
            print(f"    id {fact.fact_id} · aprobada por {fact.approved_by} el {fact.approved_at[:19]} · "
                  f"confirmada {fact.times_confirmed}x · expira en {ttl_days} días")
    elif args.command == "audit":
        for entry in store.audit(limit=args.limit, conversation_id=args.conversation):
            proposal = json.loads(entry["proposal"]) if entry.get("proposal") else {}
            print(f"{entry['ts'][:19]}  {entry['event']:24s} conv={entry.get('conversation_id', '-')}  "
                  f"decisión={entry.get('decision', '-')}({entry.get('confidence', '-')})  "
                  f"{proposal.get('scope', '')} {proposal.get('subject', '')}")
    elif args.command == "pending":
        for conversation_id in store.r.smembers(store.PENDING_INDEX):
            pending = store.pending(conversation_id)
            if pending:
                print(f"{conversation_id}: {pending['proposal']['fact']} (expira {pending['expires_at'][:19]})")
    elif args.command == "consolidate":
        print(store.consolidate())
    elif args.command == "forget":
        print("olvidada" if store.forget(args.fact_id, args.by, args.reason) else "no existe")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
