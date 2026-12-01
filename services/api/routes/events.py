"""Server-Sent Events of the backoffice (Sistemas en Tiempo Real, Parte 1).

``GET /events/stream`` pushes named events to the dashboard as they happen,
instead of the user reloading the page:

    retry: 3000

    id: 1732961520000-0
    event: rfp_ticket_created
    data: {"ticket_id": "TCK-…", "rfp_id": "RFP-…", "client_name": "Andes Tech Solutions", …, "status": "analizando", …}

    : keep-alive

* Same JWT as the rest of the backoffice API (``Authorization: Bearer``):
  without a valid token the request is rejected before any event is read.
* Explicit event names (``rfp_ticket_created``; ``stream_open`` and ``resync``
  for the connection itself), never a generic ``message``.
* Keep-alive comment frames every ``SSE_KEEPALIVE_SECONDS`` (15 s) so proxies
  and browsers do not close an idle connection; ``retry:`` tells the client the
  base reconnection delay.
* Recovery: every event carries its Redis Stream id as ``id:``. A client that
  reconnects with ``Last-Event-ID`` gets the events it missed (short replay of
  the capped stream). If its id is older than what the stream still holds, the
  endpoint sends ``resync`` and the client refetches the ticket list.
* Connections are recycled after ``SSE_MAX_CONNECTION_SECONDS`` (30 min): the
  client reconnects with its ``Last-Event-ID`` and loses nothing.

No model or agent is called here: this is a communication layer only.
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import re
import time
from typing import Any, AsyncIterator, Awaitable, Callable

from fastapi import APIRouter, Depends, Header, HTTPException, Request, status
from fastapi.responses import StreamingResponse

from data.pipelines import realtime_events
from services.api.auth_security import get_current_user
from services.api.models import UserResponse

router = APIRouter(prefix="/events", tags=["events"])
logger = logging.getLogger("api.events")

RETRY_MS = 3000
KEEPALIVE_SECONDS = float(os.getenv("SSE_KEEPALIVE_SECONDS", "15"))
MAX_CONNECTION_SECONDS = float(os.getenv("SSE_MAX_CONNECTION_SECONDS", "1800"))
STREAM_ID = re.compile(r"^\d+-\d+$")
SSE_HEADERS = {
    "Cache-Control": "no-cache, no-transform",
    "Connection": "keep-alive",
    "X-Accel-Buffering": "no",  # no proxy buffering (nginx)
}

_redis = None


def async_redis():
    """One async client (connection pool) per API process; each open stream uses one connection."""
    global _redis
    if _redis is None:
        import redis.asyncio as aioredis

        # XREAD BLOCK waits up to KEEPALIVE_SECONDS: the socket timeout must be longer,
        # otherwise the client gives up while the server is still (correctly) blocking.
        _redis = aioredis.from_url(
            realtime_events.redis_url(), socket_connect_timeout=3, socket_timeout=KEEPALIVE_SECONDS + 10
        )
    return _redis


def set_async_redis(client) -> None:
    """Tests: use fakeredis."""
    global _redis
    _redis = client


def sse_frame(event: str, data: dict[str, Any] | str, event_id: str | None = None) -> str:
    """One SSE frame: ``id`` (optional), a named ``event`` and one-line JSON ``data``."""
    body = data if isinstance(data, str) else json.dumps(data, ensure_ascii=False, separators=(",", ":"))
    lines = [f"id: {event_id}"] if event_id else []
    lines += [f"event: {event}", f"data: {body}"]
    return "\n".join(lines) + "\n\n"


def _id_tuple(entry_id: str) -> tuple[int, int]:
    millis, sequence = entry_id.split("-")
    return int(millis), int(sequence)


async def _tail_id(redis) -> str:
    last = await redis.xrevrange(realtime_events.STREAM, count=1)
    return realtime_events.decode_entry(*last[0])["id"] if last else "0-0"


async def _first_id(redis) -> str | None:
    first = await redis.xrange(realtime_events.STREAM, count=1)
    return realtime_events.decode_entry(*first[0])["id"] if first else None


async def event_stream(
    redis,
    last_event_id: str | None,
    *,
    is_disconnected: Callable[[], Awaitable[bool]],
    keepalive_seconds: float = KEEPALIVE_SECONDS,
    max_seconds: float = MAX_CONNECTION_SECONDS,
) -> AsyncIterator[str]:
    """The SSE body: replay (if any), then live events, with keep-alive comments."""
    yield f"retry: {RETRY_MS}\n\n"
    cursor: str
    if last_event_id is None:
        cursor = await _tail_id(redis)  # a fresh client loaded the list already: only what comes next
    elif not STREAM_ID.match(last_event_id):
        cursor = await _tail_id(redis)
        yield sse_frame("resync", {"reason": "Last-Event-ID no válido: vuelve a cargar la lista de tickets."}, cursor)
    else:
        first = await _first_id(redis)
        if last_event_id != "0-0" and first is not None and _id_tuple(last_event_id) < _id_tuple(first):
            # Older than the capped stream: something may have been trimmed. Never lose it silently.
            cursor = await _tail_id(redis)
            yield sse_frame("resync", {"reason": "Desconexión larga: vuelve a cargar la lista de tickets."}, cursor)
        else:
            cursor = last_event_id
            for entry_id, fields in await redis.xrange(realtime_events.STREAM, min=f"({cursor}", max="+"):
                entry = realtime_events.decode_entry(entry_id, fields)
                yield sse_frame(entry["event"], entry["data"], entry["id"])
                cursor = entry["id"]
    yield sse_frame("stream_open", {"last_event_id": cursor, "events": list(realtime_events.EVENT_NAMES)}, cursor)

    deadline = time.monotonic() + max_seconds
    while time.monotonic() < deadline:
        if await is_disconnected():
            break
        block_ms = max(1, int(min(keepalive_seconds, deadline - time.monotonic()) * 1000))
        response = await redis.xread({realtime_events.STREAM: cursor}, count=100, block=block_ms)
        if not response:
            yield ": keep-alive\n\n"
            continue
        for _stream, entries in response:
            for entry_id, fields in entries:
                entry = realtime_events.decode_entry(entry_id, fields)
                yield sse_frame(entry["event"], entry["data"], entry["id"])
                cursor = entry["id"]


@router.get("/stream")
async def stream_events(
    request: Request,
    last_event_id: str | None = Header(default=None, alias="Last-Event-ID"),
    _current_user: UserResponse = Depends(get_current_user),
) -> StreamingResponse:
    """Real-time events of the backoffice (``rfp_ticket_created``), for authenticated users only."""
    redis = async_redis()
    try:
        await asyncio.wait_for(redis.ping(), timeout=3)
    except Exception as exc:
        logger.error("SSE stream unavailable (type: %s).", type(exc).__name__)
        raise HTTPException(
            status.HTTP_503_SERVICE_UNAVAILABLE, "Las notificaciones en tiempo real no están disponibles."
        ) from exc
    return StreamingResponse(
        event_stream(
            redis,
            last_event_id,
            is_disconnected=request.is_disconnected,
            keepalive_seconds=KEEPALIVE_SECONDS,
            max_seconds=MAX_CONNECTION_SECONDS,
        ),
        media_type="text/event-stream",
        headers=SSE_HEADERS,
    )
