"""CLI of the RFP intake (Hito 9, Part 1): list, inspect and re-process tickets.

The upload itself happens in the backoffice UI (/rfp); this script never starts
a second HTTP API. It reads and writes the same PostgreSQL tables.

    python scripts/rfp_intake.py list
    python scripts/rfp_intake.py show TCK-xxxxxxxxxxxx          # ticket + handoff payload (JSON)
    python scripts/rfp_intake.py reprocess TCK-xxxxxxxxxxxx     # enqueue it again in Celery
    python scripts/rfp_intake.py reprocess TCK-xxxxxxxxxxxx --inline   # run the graph here
    python scripts/rfp_intake.py handoffs                       # pending Part 2 handoffs
    python scripts/rfp_intake.py generate TCK-xxxxxxxxxxxx      # Part 2: enqueue the drafting
    python scripts/rfp_intake.py generate TCK-xxxxxxxxxxxx --inline   # Part 2 in this process
    python scripts/rfp_intake.py generate --pending             # Part 2 for every pending handoff
    python scripts/rfp_intake.py generate TCK-xxxxxxxxxxxx --again    # draft it again
    python scripts/rfp_intake.py evaluations TCK-xxxxxxxxxxxx   # drafts and EvaluationResults
    python scripts/rfp_intake.py trace TCK-xxxxxxxxxxxx         # every agent, in order (Parts 1-3)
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


def cmd_generate(args: argparse.Namespace) -> int:
    ticket_ids = [h.ticket_id for h in store.pending_handoffs()] if args.pending else [args.ticket_id]
    if not ticket_ids or ticket_ids == [None]:
        print("Nada que redactar.")
        return 0
    for ticket_id in ticket_ids:
        if args.again:
            store.release_handoff(ticket_id)  # draft again from the same Part 1 handoff
        if args.inline:
            from data.pipelines.rfp_intake.proposal_graph import run_proposal

            logging.basicConfig(level=logging.INFO)
            print(ticket_id, run_proposal(ticket_id))
        else:
            from services.async_tasks.rfp_tasks import generate_rfp_proposal

            print(f"{ticket_id}: encolado task_id={generate_rfp_proposal.delay(ticket_id).id}")
    return 0


def cmd_evaluations(args: argparse.Namespace) -> int:
    for item in store.get_iterations(args.ticket_id):
        result = item.evaluation or {}
        print(f"=== {item.department_id} · iteración {item.iteration} · overall_pass={result.get('overall_pass')}")
        print(f"  legibilidad={result.get('readability', {}).get('pass')} (FK {result.get('readability', {}).get('score')})"
              f"  pertinencia={result.get('relevance', {}).get('pass')} faltan={result.get('relevance', {}).get('missing_aspects')}"
              f"  compliance={result.get('compliance', {}).get('pass')}")
        for violation in result.get("compliance", {}).get("violations", []):
            print(f"  ✗ {violation['rule_id']}: {violation['detail']}")
        if args.drafts:
            print(item.draft_content)
    return 0


def cmd_trace(args: argparse.Namespace) -> int:
    for event in store.get_trace(args.ticket_id):
        flag = f"  ERROR {event.error}" if event.error else ""
        print(f"P{event.part} {event.created_at:%H:%M:%S} {event.agent:<45} {event.node:<20} {event.thread_id or ''}{flag}")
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
    generate = commands.add_parser("generate")
    generate.add_argument("ticket_id", nargs="?")
    generate.add_argument("--pending", action="store_true", help="every ticket with a pending Part 1 handoff")
    generate.add_argument("--inline", action="store_true", help="run the graph in this process instead of Celery")
    generate.add_argument("--again", action="store_true", help="draft an already drafted ticket again")
    generate.set_defaults(func=cmd_generate)
    evaluations = commands.add_parser("evaluations")
    evaluations.add_argument("ticket_id")
    evaluations.add_argument("--drafts", action="store_true", help="print every draft too")
    evaluations.set_defaults(func=cmd_evaluations)
    trace = commands.add_parser("trace")
    trace.add_argument("ticket_id")
    trace.set_defaults(func=cmd_trace)
    args = parser.parse_args()
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
