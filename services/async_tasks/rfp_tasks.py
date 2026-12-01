"""RFP flow as Celery tasks (Hito 9, Parts 1 and 2).

* ``rfp_intake.process_ticket`` (Part 1): ``POST /rfp/tickets`` stores the PDF,
  creates the ticket (``analizando``) and enqueues it with the ticket id only;
  the worker runs the ``rfp_intake`` graph. When the ticket ends
  ``analisis_completo``, Part 2 is enqueued automatically.
* ``rfp_intake.generate_proposal`` (Part 2): consumes the Part 1 routing
  handoff (``rfp_handoff``) and runs the generator-evaluator graph
  (data/pipelines/rfp_intake/proposal_graph.py). It can also be enqueued by
  ``POST /rfp/tickets/{id}/proposal`` or ``scripts/rfp_intake.py generate``.

Model calls and PDF conversion never run inside the API process. A failed run
records the error on the ticket and is retried with backoff (10 s, 20 s, 40 s);
every retry starts clean. After the last attempt the task goes to the DLQ and
the ticket keeps its error. Each ticket is its own task: a failure never
affects another ticket.
"""

from __future__ import annotations

from typing import Any

from services.async_tasks.base import TrackedTask, logger
from services.celery_app import celery_app

TASK_NAME = "rfp_intake.process_ticket"
PROPOSAL_TASK_NAME = "rfp_intake.generate_proposal"


@celery_app.task(bind=True, base=TrackedTask, name=TASK_NAME)
def process_rfp_ticket(self: TrackedTask, ticket_id: str) -> dict[str, Any]:
    from data.pipelines.rfp_intake.graph import run_ticket
    from data.pipelines.rfp_intake.models import STATUS_COMPLETE

    try:
        status = run_ticket(ticket_id)
    except LookupError:
        logger.error("task_id=%s ticket %s does not exist: not retried", self.request.id, ticket_id)
        return {"ticket_id": ticket_id, "status": "missing"}
    except Exception as exc:
        self.retry_with_backoff(exc)
    if status == STATUS_COMPLETE:
        # Routing to Part 2: the handoff row is the contract, this message only wakes the drafting.
        generate_rfp_proposal.delay(ticket_id)
    return {"ticket_id": ticket_id, "status": status}


@celery_app.task(bind=True, base=TrackedTask, name=PROPOSAL_TASK_NAME)
def generate_rfp_proposal(self: TrackedTask, ticket_id: str) -> dict[str, Any]:
    from data.pipelines.rfp_intake.proposal_graph import NothingToDraft, run_proposal

    try:
        status = run_proposal(ticket_id)
    except NothingToDraft as exc:
        logger.info("task_id=%s %s: not retried", self.request.id, exc)
        return {"ticket_id": ticket_id, "status": "sin_handoff"}
    except Exception as exc:
        self.retry_with_backoff(exc)
    return {"ticket_id": ticket_id, "status": status}
