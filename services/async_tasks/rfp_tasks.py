"""RFP flow as Celery tasks (Hito 9, Parts 1, 2 and 3).

* ``rfp_intake.process_ticket`` (Part 1): ``POST /rfp/tickets`` stores the PDF,
  creates the ticket (``analizando``) and enqueues it with the ticket id only;
  the worker runs the ``rfp_intake`` graph. When the ticket ends
  ``analisis_completo``, Part 2 is enqueued automatically.
* ``rfp_intake.generate_proposal`` (Part 2): consumes the Part 1 routing
  handoff (``rfp_handoff``) and runs the generator-evaluator graph
  (data/pipelines/rfp_intake/proposal_graph.py). It can also be enqueued by
  ``POST /rfp/tickets/{id}/proposal`` or ``scripts/rfp_intake.py generate``.
  When it ends, Part 3 starts automatically.
* Part 3 (approval graph, data/pipelines/rfp_intake/approval_graph.py):
  ``rfp_intake.start_approvals`` takes the Part 2 handoff and opens one task per
  department (``rfp_intake.open_department_review``), so every branch pauses at
  its own approval point in parallel. ``rfp_intake.resume_department`` and
  ``rfp_intake.resume_ceo`` are the explicit resume entry points (enqueued by
  ``POST /rfp/tickets/{id}/approvals/{department}``); ``rfp_intake.coordinate``
  runs the coordinator (arbitration, CEO gate, final document) after a branch
  finishes. A Redis lock per LangGraph thread keeps two workers from resuming
  the same checkpoint at once.

Model calls and PDF conversion never run inside the API process. A failed run
records the error on the ticket and is retried with backoff (10 s, 20 s, 40 s);
every retry starts clean. After the last attempt the task goes to the DLQ and
the ticket keeps its error. Each ticket is its own task: a failure never
affects another ticket.
"""

from __future__ import annotations

import os
from contextlib import contextmanager
from typing import Any

from services.async_tasks.base import TrackedTask, logger
from services.celery_app import celery_app

TASK_NAME = "rfp_intake.process_ticket"
PROPOSAL_TASK_NAME = "rfp_intake.generate_proposal"
LOCK_SECONDS = 900


@contextmanager
def thread_lock(name: str):
    """One worker at a time per LangGraph thread (rfp-{ticket} / rfp-{ticket}:{department})."""
    import redis

    client = redis.Redis.from_url(os.environ.get("REDIS_URL", "redis://localhost:6379/0"))
    lock = client.lock(f"rfp-lock:{name}", timeout=LOCK_SECONDS, blocking_timeout=LOCK_SECONDS)
    if not lock.acquire():
        raise TimeoutError(f"lock {name} not acquired")
    try:
        yield
    finally:
        try:
            lock.release()
        except redis.exceptions.LockError:
            logger.warning("lock %s expired before release", name)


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
    # Routing to Part 3: the approval handoff row is the contract (needs_human_review included).
    start_rfp_approvals.delay(ticket_id)
    return {"ticket_id": ticket_id, "status": status}


# ------------------------------------------------------------------ Part 3


@celery_app.task(bind=True, base=TrackedTask, name="rfp_intake.start_approvals")
def start_rfp_approvals(self: TrackedTask, ticket_id: str) -> dict[str, Any]:
    from data.pipelines.rfp_intake import approval_graph

    try:
        with thread_lock(approval_graph.coordinator_thread(ticket_id)):
            result = approval_graph.start_approvals(ticket_id)
    except approval_graph.NotAwaitingDecision as exc:
        logger.info("task_id=%s %s: not retried", self.request.id, exc)
        return {"ticket_id": ticket_id, "status": "sin_handoff"}
    except Exception as exc:
        self.retry_with_backoff(exc)
    # One task per department: the branches run (and pause) in parallel.
    for department_id in result["departments"]:
        open_department_review.delay(ticket_id, department_id, result["forced_changes"].get(department_id))
    return {"ticket_id": ticket_id, **result}


@celery_app.task(bind=True, base=TrackedTask, name="rfp_intake.open_department_review")
def open_department_review(self: TrackedTask, ticket_id: str, department_id: str, forced: dict | None = None) -> dict[str, Any]:
    from data.pipelines.rfp_intake import approval_graph

    try:
        with thread_lock(approval_graph.department_thread(ticket_id, department_id)):
            outcome = approval_graph.start_department_review(ticket_id, department_id, forced)
    except Exception as exc:
        self.retry_with_backoff(exc)
    if outcome != "esperando":
        coordinate_rfp.delay(ticket_id)
    return {"ticket_id": ticket_id, "department_id": department_id, "outcome": outcome}


@celery_app.task(bind=True, base=TrackedTask, name="rfp_intake.resume_department")
def resume_rfp_department(self: TrackedTask, ticket_id: str, department_id: str, decision: dict) -> dict[str, Any]:
    from data.pipelines.rfp_intake import approval_graph
    from data.pipelines.rfp_intake.approval_rules import InvalidDecision

    try:
        with thread_lock(approval_graph.department_thread(ticket_id, department_id)):
            outcome = approval_graph.resume_department(ticket_id, department_id, decision)
    except (approval_graph.NotAwaitingDecision, InvalidDecision) as exc:
        logger.warning("task_id=%s decision not applied: %s", self.request.id, exc)
        return {"ticket_id": ticket_id, "department_id": department_id, "outcome": "no_aplicada", "reason": str(exc)}
    except Exception as exc:
        self.retry_with_backoff(exc)
    if outcome != "esperando":
        coordinate_rfp.delay(ticket_id)
    return {"ticket_id": ticket_id, "department_id": department_id, "outcome": outcome}


@celery_app.task(bind=True, base=TrackedTask, name="rfp_intake.coordinate")
def coordinate_rfp(self: TrackedTask, ticket_id: str) -> dict[str, Any]:
    from data.pipelines.rfp_intake import approval_graph

    try:
        with thread_lock(approval_graph.coordinator_thread(ticket_id)):
            result = approval_graph.after_branch(ticket_id)
    except Exception as exc:
        self.retry_with_backoff(exc)
    for department_id, forced in result["forced_changes"].items():
        open_department_review.delay(ticket_id, department_id, forced)
    return {"ticket_id": ticket_id, **result}


@celery_app.task(bind=True, base=TrackedTask, name="rfp_intake.resume_ceo")
def resume_rfp_ceo(self: TrackedTask, ticket_id: str, decision: dict) -> dict[str, Any]:
    from data.pipelines.rfp_intake import approval_graph
    from data.pipelines.rfp_intake.approval_rules import InvalidDecision

    try:
        with thread_lock(approval_graph.coordinator_thread(ticket_id)):
            result = approval_graph.resume_ceo(ticket_id, decision)
    except (approval_graph.NotAwaitingDecision, InvalidDecision) as exc:
        logger.warning("task_id=%s CEO decision not applied: %s", self.request.id, exc)
        return {"ticket_id": ticket_id, "outcome": "no_aplicada", "reason": str(exc)}
    except Exception as exc:
        self.retry_with_backoff(exc)
    return {"ticket_id": ticket_id, **result}
