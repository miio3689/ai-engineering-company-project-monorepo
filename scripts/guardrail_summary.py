"""How many times each guardrail of the manager_support agent fired (per test session).

    uv run python scripts/guardrail_summary.py                         # all events
    uv run python scripts/guardrail_summary.py --since 2026-11-30T10:00 # one test session
    uv run python scripts/guardrail_summary.py --conversation <id>     # one conversation
    uv run python scripts/guardrail_summary.py --events 20             # also the last 20 events

Same data as GET /agent/guardrails/summary (Redis stream agent_guard:events).
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

REPOSITORY_ROOT = Path(__file__).resolve().parents[1]
if str(REPOSITORY_ROOT) not in sys.path:
    sys.path.insert(0, str(REPOSITORY_ROOT))

from services.agent.guardrails.events import guard_events  # noqa: E402


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Resumen de activaciones de los guardrails.")
    parser.add_argument("--since")
    parser.add_argument("--conversation")
    parser.add_argument("--events", type=int, default=0)
    args = parser.parse_args(argv)

    summary = guard_events().summary(since=args.since, conversation_id=args.conversation)
    print(json.dumps(summary, indent=2, ensure_ascii=False))
    if args.events:
        for event in guard_events().events(since=args.since, conversation_id=args.conversation)[-args.events:]:
            print(f"{event['ts'][:19]}  {event['guard']:28s} {event['failure_type']:10s} {event['action']:10s} "
                  f"{event['reason'][:60]}  «{event['excerpt'][:50]}»")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
