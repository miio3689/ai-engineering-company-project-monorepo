"""End-to-end RFP run on the real stack (Hito 9, Parts 1 -> 2 -> 3) with simulated approvals.

Runs the same code the API and the Celery worker run (reception, intake graph,
proposal graph, approval graphs with the SQLite checkpointer), in this process,
against Supabase and the 4Geeks model. Every human decision goes through the
explicit resume entry points, so the run is reproducible without clicking.

Inside the API container (it has the environment and the network):

    docker compose exec api python scripts/rfp_e2e.py /app/data/raw/rfp/_briefing/brasaland-request-1.pdf
    docker compose exec api python scripts/rfp_e2e.py <pdf> --request-changes marketing

Decisions: every department is approved by its owner of the BRIEFING; with
``--request-changes <department>`` that owner first asks for a change (the
section goes back to the Part 2 generator and evaluators) and approves the
revised draft. Above 50.000 USD/year the CEO (Mariana Restrepo) approves too.
"""

from __future__ import annotations

import argparse
import json
import logging
import sys
import time
from pathlib import Path

REPOSITORY_ROOT = Path(__file__).resolve().parents[1]
if str(REPOSITORY_ROOT) not in sys.path:
    sys.path.insert(0, str(REPOSITORY_ROOT))

from data.pipelines.rfp_intake import approval_graph, graph, intake, proposal_graph, store  # noqa: E402
from data.pipelines.rfp_intake.approval_rules import approver_for  # noqa: E402


def step(title: str) -> None:
    print(f"\n=== {title}", flush=True)


def status(ticket_id: str) -> str:
    ticket = store.get_ticket(ticket_id)
    return f"{ticket.status} / {ticket.stage}"


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("pdf", type=Path)
    parser.add_argument("--request-changes", default=None, help="department that first asks for changes")
    args = parser.parse_args()
    logging.basicConfig(level=logging.WARNING)
    started = time.monotonic()

    step("Parte 1: recepción y análisis")
    ticket = intake.receive_pdf(args.pdf.read_bytes(), args.pdf.name, uploaded_by="scripts/rfp_e2e.py")
    print(ticket.ticket_id, status(ticket.ticket_id))
    outcome = graph.run_ticket(ticket.ticket_id)
    print(outcome, status(ticket.ticket_id))
    if outcome != "analisis_completo":
        print("El documento no es una RFP: el flujo termina en la Parte 1.")
        return 0
    metadata = store.get_metadata(ticket.ticket_id)
    print("departamentos:", metadata.departments_needed, "· aprobación CEO:", metadata.requires_ceo_approval)

    step("Parte 2: borradores y evaluación")
    print(proposal_graph.run_proposal(ticket.ticket_id), "·", status(ticket.ticket_id))
    for section in store.get_sections(ticket.ticket_id):
        print(f"  {section.department_id}: {section.generation_status} ({section.iterations} iteraciones)")

    step("Parte 3: aprobación humana (simulada) por departamento")
    opened = approval_graph.start_approvals(ticket.ticket_id)
    for department_id in opened["departments"]:
        result = approval_graph.start_department_review(ticket.ticket_id, department_id, opened["forced_changes"].get(department_id))
        print(f"  rama rfp-{ticket.ticket_id}:{department_id} -> {result}")
    print(status(ticket.ticket_id))
    for record in store.get_arbitrations(ticket.ticket_id):
        print(f"  arbitraje {record.trigger_id} · {record.arbiter}: {record.resolution}")

    for department_id in opened["departments"]:
        owner = approver_for(department_id)
        if department_id == args.request_changes:
            outcome = approval_graph.resume_department(ticket.ticket_id, department_id, {
                "decision": "solicitar_cambios", "approver": owner, "decided_by": "scripts/rfp_e2e.py",
                "comments": "Concreta mejor los compromisos de esta sección y los pendientes con el cliente.",
            })
            print(f"  {owner} solicita cambios en {department_id} -> {outcome}")
        outcome = approval_graph.resume_department(ticket.ticket_id, department_id, {
            "decision": "aprobar", "approver": owner, "decided_by": "scripts/rfp_e2e.py",
        })
        print(f"  {owner} aprueba {department_id} -> {outcome}")
        coordinator = approval_graph.after_branch(ticket.ticket_id)
        for forced_department, forced in coordinator["forced_changes"].items():
            print(f"  arbitraje {forced['trigger_id']} reabre {forced_department}")
            approval_graph.start_department_review(ticket.ticket_id, forced_department, forced)
            approval_graph.resume_department(ticket.ticket_id, forced_department, {
                "decision": "aprobar", "approver": approver_for(forced_department), "decided_by": "scripts/rfp_e2e.py",
            })
            approval_graph.after_branch(ticket.ticket_id)
    print(status(ticket.ticket_id))

    if store.get_ticket(ticket.ticket_id).stage == "aprobacion_ceo":
        result = approval_graph.resume_ceo(ticket.ticket_id, {"decision": "aprobar", "approver": approver_for("ceo"), "decided_by": "scripts/rfp_e2e.py"})
        print(f"  {approver_for('ceo')} (CEO) aprueba -> {result['outcome']}")

    step("Cierre")
    print(status(ticket.ticket_id))
    document = store.get_final_document(ticket.ticket_id)
    if document:
        print("documento final:", document.file_path, "·", json.dumps(document.total_estimated_value, ensure_ascii=False))
        print("\n" + document.content)
    trace = store.get_trace(ticket.ticket_id)
    print(f"traza: {len(trace)} ejecuciones de nodo · partes {sorted({e.part for e in trace})}")
    print(f"duración: {time.monotonic() - started:.0f} s")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
