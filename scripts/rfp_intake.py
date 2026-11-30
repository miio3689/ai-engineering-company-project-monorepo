"""CLI of the RFP intake (Hito 9, Part 1): list, inspect and re-process tickets.

The upload itself happens in the backoffice UI (/rfp); this script never starts
a second HTTP API. It reads and writes the same PostgreSQL tables.

    python scripts/rfp_intake.py list
    python scripts/rfp_intake.py show TCK-xxxxxxxxxxxx          # ticket + handoff payload (JSON)
    python scripts/rfp_intake.py reprocess TCK-xxxxxxxxxxxx     # enqueue it again in Celery
    python scripts/rfp_intake.py reprocess TCK-xxxxxxxxxxxx --inline   # run the graph here
    python scripts/rfp_intake.py handoffs                       # pending Part 2 handoffs
"""

from __future__ import annotations

import argparse
import json
import logging
import sys
from pathlib import Path

REPOSITORY_ROOT = Path(__file__).resolve().parents[1]
if str(REPOSITORY_ROOT) not in sys.path:
    sys.path.insert(0, str(REPOSITORY_ROOT))

from data.pipelines.rfp_intake import store  # noqa: E402


def cmd_list(_: argparse.Namespace) -> int:
    for ticket in store.list_tickets(limit=100):
        metadata = store.get_metadata(ticket.ticket_id)
        departments = ",".join(metadata.departments_needed) if metadata else ""
        flag = f"  ERROR: {ticket.error}" if ticket.error else ""
        print(f"{ticket.ticket_id}  {ticket.status:<18} {ticket.stage:<26} {ticket.original_filename}  [{departments}]{flag}")
    return 0


def cmd_show(args: argparse.Namespace) -> int:
    ticket = store.get_ticket(args.ticket_id)
    if ticket is None:
        print(f"Ticket {args.ticket_id} no existe.", file=sys.stderr)
        return 1
    metadata = store.get_metadata(args.ticket_id)
    handoff = store.get_handoff(args.ticket_id)
    print(
        json.dumps(
            {
                "ticket": ticket.model_dump(),
                "metadata": metadata.model_dump(exclude={"markdown"}) if metadata else None,
                "sections": [s.model_dump() for s in store.get_sections(args.ticket_id)],
                "handoff": handoff.model_dump() if handoff else None,
            },
            ensure_ascii=False,
            indent=2,
            default=str,
        )
    )
    return 0


def cmd_reprocess(args: argparse.Namespace) -> int:
    if store.get_ticket(args.ticket_id) is None:
        print(f"Ticket {args.ticket_id} no existe.", file=sys.stderr)
        return 1
    if args.inline:
        from data.pipelines.rfp_intake.graph import run_ticket

        logging.basicConfig(level=logging.INFO)
        print(run_ticket(args.ticket_id))
        return 0
    from services.async_tasks.rfp_tasks import process_rfp_ticket

    store.update_ticket(args.ticket_id, error=None)
    print(f"Encolado de nuevo: task_id={process_rfp_ticket.delay(args.ticket_id).id}")
    return 0


def cmd_handoffs(_: argparse.Namespace) -> int:
    for handoff in store.pending_handoffs():
        payload = handoff.payload
        print(f"{handoff.ticket_id} -> {handoff.target_stage}  {payload.get('metadata', {}).get('client_name')}  {payload.get('departments_needed')}")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("list").set_defaults(func=cmd_list)
    show = commands.add_parser("show")
    show.add_argument("ticket_id")
    show.set_defaults(func=cmd_show)
    reprocess = commands.add_parser("reprocess")
    reprocess.add_argument("ticket_id")
    reprocess.add_argument("--inline", action="store_true", help="run the graph in this process instead of Celery")
    reprocess.set_defaults(func=cmd_reprocess)
    commands.add_parser("handoffs").set_defaults(func=cmd_handoffs)
    args = parser.parse_args()
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
