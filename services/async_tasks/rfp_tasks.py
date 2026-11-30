"""RFP intake as a Celery task (Hito 9, Part 1).

``POST /rfp/tickets`` stores the PDF, creates the ticket (``analizando``) and
enqueues this task with the ticket id only; the worker process runs the
dedicated ``rfp_intake`` graph (data/pipelines/rfp_intake). PDF conversion and
the agents never run inside the API process.

If the run fails (the model gateway or the database unreachable), the graph
records the error and the failing stage on the ticket and the task is retried
with backoff (10 s, 20 s, 40 s); every retry starts the run clean. After the
last attempt the task goes to the DLQ and the ticket keeps its error, so the
UI shows it and ``scripts/rfp_intake.py reprocess <ticket_id>`` can run it again.
A ticket of another upload is never affected: each ticket is its own task.
"""

from __future__ import annotations

from typing import Any

from services.async_tasks.base import TrackedTask, logger
from services.celery_app import celery_app

TASK_NAME = "rfp_intake.process_ticket"


@celery_app.task(bind=True, base=TrackedTask, name=TASK_NAME)
def process_rfp_ticket(self: TrackedTask, ticket_id: str) -> dict[str, Any]:
    from data.pipelines.rfp_intake.graph import run_ticket

    try:
        status = run_ticket(ticket_id)
    except LookupError:
        logger.error("task_id=%s ticket %s does not exist: not retried", self.request.id, ticket_id)
        return {"ticket_id": ticket_id, "status": "missing"}
    except Exception as exc:
        self.retry_with_backoff(exc)
    return {"ticket_id": ticket_id, "status": status}
