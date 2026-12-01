"""Real-time events of the backoffice (Sistemas en Tiempo Real, Parte 1): a Redis Stream.

Producers (the Celery worker running the RFP intake graph) append named events
with ``publish``; the SSE endpoint of the API (``services/api/routes/events.py``)
reads them. A Redis Stream instead of plain pub/sub because:

* every entry has an ordered id (``1732...-0``) that travels as the SSE ``id:``,
  so a client that reconnects with ``Last-Event-ID`` gets a short **replay** of
  what it missed (``read_after``);
* the stream is capped (``MAXLEN``, ~1000 events): when a client was away
  longer than that, ``is_trimmed`` tells the endpoint to send ``resync`` and
  the client refetches the ticket list instead of losing events silently.

Event names are explicit (``rfp_ticket_created``), never a generic "message".
No model or agent is called here: this is a communication layer only.
"""

from __future__ import annotations

import json
import logging
import os
import time
from typing import Any

logger = logging.getLogger("realtime_events")

STREAM = os.getenv("REALTIME_EVENTS_STREAM", "brasaland:realtime_events")
MAXLEN = int(os.getenv("REALTIME_EVENTS_MAXLEN", "1000"))
# How long a "this ticket was already announced" marker lives (retries never announce twice).
ONCE_TTL_SECONDS = 7 * 24 * 3600

RFP_TICKET_CREATED = "rfp_ticket_created"
EVENT_NAMES = (RFP_TICKET_CREATED,)

_client = None
# After a Redis failure producers skip publishing for a while instead of waiting
# for a connection timeout on every ticket.
RETRY_AFTER_SECONDS = 30
_down_until = 0.0


def redis_url() -> str:
    return os.getenv("REALTIME_REDIS_URL") or os.getenv("REDIS_URL", "redis://localhost:6379/0")


def client():
    """Synchronous client for producers (the worker)."""
    global _client
    if _client is None:
        import redis

        _client = redis.Redis.from_url(redis_url(), socket_connect_timeout=3, socket_timeout=5)
    return _client


def set_client(redis_client) -> None:
    """Tests: use a fakeredis client."""
    global _client, _down_until
    _client, _down_until = redis_client, 0.0


def publish(event: str, payload: dict[str, Any], *, once_key: str | None = None) -> str | None:
    """Append a named event; returns its stream id (None if skipped or Redis is down).

    ``once_key`` makes it idempotent: a retried or re-processed ticket is
    announced only once. Publishing never breaks the producer: a Redis failure
    is logged and the flow goes on (the ticket list is still the source of truth).
    """
    global _down_until
    if event not in EVENT_NAMES:
        raise ValueError(f"evento desconocido: {event}")
    if time.monotonic() < _down_until:
        logger.warning("realtime event %s skipped: Redis unavailable", event)
        return None
    try:
        redis_client = client()
        if once_key and not redis_client.set(f"{STREAM}:once:{once_key}", "1", nx=True, ex=ONCE_TTL_SECONDS):
            return None
        entry_id = redis_client.xadd(
            STREAM,
            {"event": event, "data": json.dumps(payload, ensure_ascii=False, default=str)},
            maxlen=MAXLEN,
            approximate=True,
        )
        return entry_id.decode() if isinstance(entry_id, bytes) else entry_id
    except Exception as exc:
        _down_until = time.monotonic() + RETRY_AFTER_SECONDS
        logger.warning("realtime event %s not published (%s: %s)", event, type(exc).__name__, exc)
        return None


def decode_entry(entry_id: Any, fields: dict) -> dict[str, Any]:
    """Redis stream entry -> {"id", "event", "data"} (data stays a JSON string)."""

    def text(value: Any) -> str:
        return value.decode() if isinstance(value, bytes) else str(value)

    values = {text(k): text(v) for k, v in fields.items()}
    return {"id": text(entry_id), "event": values.get("event", ""), "data": values.get("data", "{}")}


def rfp_ticket_created_payload(ticket: Any, metadata: dict[str, Any]) -> dict[str, Any]:
    """Payload of ``rfp_ticket_created``: the ticket fields of the RFP system, nothing else.

    Same names and values as the RFP tickets (rfp_ticket / rfp_metadata):
    ``status`` is the ticket's own status at that moment (``analizando``).
    """
    created_at = ticket.created_at
    if hasattr(created_at, "tzinfo") and created_at.tzinfo is None:
        from datetime import timezone

        created_at = created_at.replace(tzinfo=timezone.utc)  # stored in UTC (models.utcnow)
    return {
        "ticket_id": ticket.ticket_id,
        "rfp_id": ticket.rfp_id,
        "client_name": metadata.get("client_name"),
        "location": metadata.get("location"),
        "service_type": metadata.get("service_type"),
        "status": ticket.status,
        "created_at": created_at.isoformat() if hasattr(created_at, "isoformat") else str(created_at),
    }
