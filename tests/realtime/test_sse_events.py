"""SSE notifications of new RFP tickets (Sistemas en Tiempo Real, Parte 1).

The endpoint is tested on the wire: real HTTP response through FastAPI, real
SSE framing (``id:`` / ``event:`` / ``data:``), a Redis Stream (fakeredis) fed
by the same ``publish`` the Celery worker uses, and the same JWT dependency as
the rest of the backoffice API.
"""

from __future__ import annotations

import json
import threading
import time
from datetime import datetime, timezone
from types import SimpleNamespace

import fakeredis
import fakeredis.aioredis
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

import services.api.tests  # noqa: F401  sets the fake JWT_SECRET_KEY the API needs to import
from data.pipelines import realtime_events
from services.api.auth_security import get_current_user
from services.api.routes import events

# Fields of the RFP ticket the BRIEFING asks for in rfp_ticket_created (same names as the RFP system).
PAYLOAD_FIELDS = {"ticket_id", "rfp_id", "client_name", "location", "service_type", "status", "created_at"}


def ticket(ticket_id: str = "TCK-0123456789ab"):
    return SimpleNamespace(
        ticket_id=ticket_id, rfp_id="RFP-0123456789ab", status="analizando",
        created_at=datetime(2026, 12, 1, 14, 32, tzinfo=timezone.utc),
    )


METADATA = {"client_name": "Andes Tech Solutions", "location": "Medellín", "service_type": "catering_recurrente"}


def parse_sse(body: str) -> list[dict]:
    """Wire format -> frames ({"id", "event", "data", "comment", "retry"})."""
    frames = []
    for block in body.replace("\r\n", "\n").split("\n\n"):
        if not block.strip():
            continue
        frame: dict = {}
        for line in block.split("\n"):
            if line.startswith(":"):
                frame["comment"] = line[1:].strip()
            elif ":" in line:
                key, _, value = line.partition(":")
                frame[key] = value[1:] if value.startswith(" ") else value
        frames.append(frame)
    return frames


SERVER: fakeredis.FakeServer | None = None


@pytest.fixture()
def redis_pair(monkeypatch):
    global SERVER
    SERVER = fakeredis.FakeServer()
    sync_client = fakeredis.FakeRedis(server=SERVER)
    realtime_events.set_client(sync_client)
    monkeypatch.setattr(events, "KEEPALIVE_SECONDS", 0.2)
    monkeypatch.setattr(events, "MAX_CONNECTION_SECONDS", 0.8)
    yield sync_client
    realtime_events.set_client(None)
    events.set_async_redis(None)


def make_client(authenticated: bool = True) -> TestClient:
    # Each TestClient runs its own event loop: give it its own async client on the shared fake server.
    if SERVER is not None:
        events.set_async_redis(fakeredis.aioredis.FakeRedis(server=SERVER))
    app = FastAPI()
    app.include_router(events.router)
    if authenticated:
        app.dependency_overrides[get_current_user] = lambda: SimpleNamespace(email="camila@brasaland.test")
    return TestClient(app)


def publish_ticket(ticket_id: str = "TCK-0123456789ab") -> str:
    return realtime_events.publish(
        realtime_events.RFP_TICKET_CREATED,
        realtime_events.rfp_ticket_created_payload(ticket(ticket_id), METADATA),
        once_key=f"rfp_ticket_created:{ticket_id}",
    )


def test_stream_requires_the_backoffice_jwt(redis_pair):
    response = make_client(authenticated=False).get("/events/stream")
    assert response.status_code == 401
    bad = make_client(authenticated=False).get("/events/stream", headers={"Authorization": "Bearer not-a-jwt"})
    assert bad.status_code == 401 and "event:" not in bad.text


def test_new_rfp_ticket_is_a_named_event_with_the_briefing_payload(redis_pair):
    """Wire-level check: text/event-stream, ``event: rfp_ticket_created`` and JSON ``data``."""
    event_id = publish_ticket()
    with make_client().stream("GET", "/events/stream", headers={"Last-Event-ID": "0-0"}) as response:
        body = "".join(response.iter_text())

    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/event-stream")
    assert response.headers["cache-control"].startswith("no-cache")
    assert body.startswith("retry: 3000\n\n")
    assert f"id: {event_id}\nevent: rfp_ticket_created\ndata: {{" in body  # named event, never "message"
    frames = parse_sse(body)
    created = [f for f in frames if f.get("event") == "rfp_ticket_created"]
    assert len(created) == 1 and created[0]["id"] == event_id
    data = json.loads(created[0]["data"])
    assert set(data) == PAYLOAD_FIELDS  # flat ticket fields, not an {"event","data"} envelope
    assert data == {
        "ticket_id": "TCK-0123456789ab", "rfp_id": "RFP-0123456789ab", "client_name": "Andes Tech Solutions",
        "location": "Medellín", "service_type": "catering_recurrente", "status": "analizando",
        "created_at": "2026-12-01T14:32:00+00:00",
    }
    assert any(f.get("comment") == "keep-alive" for f in frames)  # idle connection kept open
    assert not any(f.get("event") == "message" for f in frames)


def test_a_ticket_registered_while_connected_is_pushed_live(redis_pair):
    timer = threading.Timer(0.3, publish_ticket, args=("TCK-bbbbbbbbbbbb",))
    with make_client().stream("GET", "/events/stream") as response:
        timer.start()
        body = "".join(response.iter_text())
    frames = parse_sse(body)
    opened = next(f for f in frames if f.get("event") == "stream_open")
    assert json.loads(opened["data"])["events"] == ["rfp_ticket_created"]
    created = [json.loads(f["data"]) for f in frames if f.get("event") == "rfp_ticket_created"]
    assert [c["ticket_id"] for c in created] == ["TCK-bbbbbbbbbbbb"]


def test_reconnecting_with_last_event_id_replays_only_what_was_missed(redis_pair):
    first = publish_ticket("TCK-aaaaaaaaaaaa")
    publish_ticket("TCK-bbbbbbbbbbbb")  # published while the client was offline
    publish_ticket("TCK-cccccccccccc")
    with make_client().stream("GET", "/events/stream", headers={"Last-Event-ID": first}) as response:
        frames = parse_sse("".join(response.iter_text()))
    replayed = [json.loads(f["data"])["ticket_id"] for f in frames if f.get("event") == "rfp_ticket_created"]
    assert replayed == ["TCK-bbbbbbbbbbbb", "TCK-cccccccccccc"]  # not TCK-aaa again: no duplicate
    replayed_ids = [f["id"] for f in frames if f.get("event") == "rfp_ticket_created"]
    opened = next(f for f in frames if f.get("event") == "stream_open")
    assert opened["id"] == json.loads(opened["data"])["last_event_id"] == replayed_ids[-1]  # the new cursor


def test_a_client_older_than_the_capped_stream_is_told_to_resync(redis_pair, monkeypatch):
    monkeypatch.setattr(realtime_events, "MAXLEN", 2)
    old = publish_ticket("TCK-aaaaaaaaaaaa")
    for suffix in ("b", "c", "d", "e"):
        publish_ticket(f"TCK-{suffix * 12}")
    redis_pair.xtrim(realtime_events.STREAM, maxlen=2, approximate=False)
    with make_client().stream("GET", "/events/stream", headers={"Last-Event-ID": old}) as response:
        frames = parse_sse("".join(response.iter_text()))
    assert frames[1]["event"] == "resync"  # never a silent gap: the client refetches the list
    assert not any(f.get("event") == "rfp_ticket_created" for f in frames)
    with make_client().stream("GET", "/events/stream", headers={"Last-Event-ID": "garbage"}) as response:
        assert parse_sse("".join(response.iter_text()))[1]["event"] == "resync"


def test_stream_answers_503_when_redis_is_down(monkeypatch):
    class Down:
        async def ping(self):
            raise ConnectionError("redis down")

    client = make_client()
    events.set_async_redis(Down())
    try:
        response = client.get("/events/stream")
        assert response.status_code == 503 and "tiempo real" in response.json()["detail"]
    finally:
        events.set_async_redis(None)


def test_a_ticket_is_announced_once_even_if_published_again(redis_pair):
    assert publish_ticket() is not None
    assert publish_ticket() is None  # retry / reprocess of the same ticket
    assert redis_pair.xlen(realtime_events.STREAM) == 1


def test_publishing_never_breaks_the_producer_when_redis_is_down():
    class Broken:
        def set(self, *args, **kwargs):
            raise ConnectionError("redis down")

    realtime_events.set_client(Broken())
    try:
        started = time.monotonic()
        assert publish_ticket() is None
        assert publish_ticket("TCK-bbbbbbbbbbbb") is None  # skipped at once, no new timeout
        assert time.monotonic() - started < 1
    finally:
        realtime_events.set_client(None)


def test_only_named_events_can_be_published(redis_pair):
    with pytest.raises(ValueError):
        realtime_events.publish("message", {"ticket_id": "x"})


def test_the_redis_socket_waits_longer_than_a_blocking_read():
    """Regression (found live): with a shorter socket timeout XREAD BLOCK failed after 5 s."""
    events.set_async_redis(None)
    client = events.async_redis()  # real redis.asyncio client; no connection is opened here
    try:
        timeout = client.connection_pool.connection_kwargs["socket_timeout"]
        assert timeout > events.KEEPALIVE_SECONDS
    finally:
        events.set_async_redis(None)
