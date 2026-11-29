"""Tests of the agent tools (incidents, inventory): typed contract, auth, read-only,
timeout and failures.

The incidents tool is exercised against the REAL incident router of
services/api/routes/incidents.py (with a temporary TinyDB), not a fake dataset.
The inventory router needs Postgres, so its tool runs against a transport that
answers with the exact schema of GET /inventory/products (IngredientRead).

    uv run --group test python -m pytest tests/pipelines/test_agent_tools.py
"""

from __future__ import annotations

import httpx
import pytest
from fastapi import FastAPI, HTTPException, Request
from fastapi.testclient import TestClient

import services.api.tests  # noqa: F401  sets the fake JWT_SECRET_KEY the API needs to import
from services.agent.tools import api_client as api
from services.agent.tools.incidents import (
    IncidentQuery,
    IncidentRecord,
    incident_fallback_text,
    lookup_incidents,
)
from services.agent.tools.inventory import ProductStock, StockQuery, lookup_stock, stock_fallback_text
from services.api import database
from services.api.auth_security import get_current_user
from services.api.inventory.schemas import IngredientRead
from services.api.models import Incident, UserResponse, UserRole
from services.api.routes import incidents as incidents_route

SETTINGS = api.ApiSettings(base_url="http://brasaland.test", email="agente@brasaland.test", password="from-env")
SERVICE_USER = UserResponse(
    id=99, email="agente@brasaland.test", is_active=True, role=UserRole.user, created_at="2026-01-01T00:00:00+00:00"
)


# ------------------------------------------------- real incident manager

@pytest.fixture
def incident_service(tmp_path, monkeypatch):
    """The real incidents router + a login that issues tokens, behind an httpx transport."""
    monkeypatch.setattr(database, "INCIDENTS_DATABASE_PATH", tmp_path / "incidents.json")
    state = {"valid_token": "token-1", "logins": 0, "methods": []}

    app = FastAPI()
    app.include_router(incidents_route.router)

    @app.middleware("http")
    async def record_methods(request: Request, call_next):
        state["methods"].append((request.method, request.url.path))
        return await call_next(request)

    @app.post("/auth/login")
    async def login(request: Request):
        form = await request.form()
        if (form.get("username"), form.get("password")) != (SETTINGS.email, SETTINGS.password):
            raise HTTPException(401, "Credenciales inválidas.")
        state["logins"] += 1
        state["valid_token"] = f"token-{state['logins']}"
        return {"access_token": state["valid_token"], "token_type": "bearer"}

    def service_user(request: Request) -> UserResponse:
        if request.headers.get("Authorization") != f"Bearer {state['valid_token']}":
            raise HTTPException(401, "No se pudo validar el token.")
        return SERVICE_USER

    app.dependency_overrides[get_current_user] = service_user
    http = TestClient(app)

    def create(**overrides):
        payload = {"title": "Cámara de frío sin enfriar", "description": "La cámara 2 marca 9 °C desde la mañana.",
                   "category": "equipment_failure", "status": "open", "origin": "branch", "branch": "miami_doral"}
        app.dependency_overrides[get_current_user] = lambda: SERVICE_USER
        created = http.post("/api/incidents", json=payload | overrides).json()
        app.dependency_overrides[get_current_user] = service_user
        state["methods"].clear()
        return created

    def forward(request: httpx.Request) -> httpx.Response:
        # Bridge: the tool's own httpx.Client -> the real FastAPI app.
        response = http.request(request.method, request.url.path, params=request.url.params,
                                headers=dict(request.headers), content=request.content)
        return httpx.Response(response.status_code, headers=response.headers, content=response.content)

    client = api.ReadOnlyApiClient(SETTINGS, transport=httpx.MockTransport(forward))
    return SimpleService(client=client, state=state, create=create, transport=httpx.MockTransport(forward))


class SimpleService:
    def __init__(self, client, state, create, transport):
        self.client, self.state, self.create, self.transport = client, state, create, transport


def test_contracts_match_the_real_apis():
    """Typed output contracts = the fields the incident and inventory APIs expose."""
    assert set(IncidentRecord.model_fields) == set(Incident.model_fields)
    assert set(ProductStock.model_fields) == set(IngredientRead.model_fields)


def test_ticket_lookup_reads_the_incident_manager(incident_service):
    created = incident_service.create(status="in_progress")
    result = lookup_incidents(IncidentQuery(ticket_id=created["id"]), incident_service.client)

    assert result.status == "found" and len(result.incidents) == 1
    ticket = result.incidents[0]
    assert (ticket.id, ticket.status.value, ticket.branch.value) == (created["id"], "in_progress", "miami_doral")


def test_filters_are_passed_to_the_list_endpoint(incident_service):
    incident_service.create(status="open")
    incident_service.create(status="resolved", title="Datáfono sin conexión")
    result = lookup_incidents(IncidentQuery(status="resolved"), incident_service.client)

    assert result.status == "found" and [ticket.title for ticket in result.incidents] == ["Datáfono sin conexión"]
    assert ("GET", "/api/incidents") in incident_service.state["methods"]


def test_unknown_ticket_is_not_found_and_the_fallback_invents_nothing(incident_service):
    result = lookup_incidents(IncidentQuery(ticket_id=482), incident_service.client)
    assert result.status == "not_found" and result.incidents == []
    text = incident_fallback_text(result)
    assert "482" in text and not any(word in text.lower() for word in ("abierta", "resuelta", "en progreso"))


def test_the_service_account_token_is_sent_and_renewed_when_it_expires(incident_service):
    created = incident_service.create()
    assert lookup_incidents(IncidentQuery(ticket_id=created["id"]), incident_service.client).status == "found"
    incident_service.state["valid_token"] = "rotated"  # the cached token is no longer valid
    assert lookup_incidents(IncidentQuery(ticket_id=created["id"]), incident_service.client).status == "found"
    assert incident_service.state["logins"] == 2


def test_tools_are_read_only(incident_service):
    created = incident_service.create()
    lookup_incidents(IncidentQuery(ticket_id=created["id"]), incident_service.client)
    lookup_incidents(IncidentQuery(status="open"), incident_service.client)

    data_calls = [(method, path) for method, path in incident_service.state["methods"] if path != "/auth/login"]
    assert data_calls and all(method == "GET" for method, _ in data_calls)
    public = {name for name in dir(api.ReadOnlyApiClient) if not name.startswith("_")}
    assert public == {"get"}  # no post / put / patch / delete for the tools


def test_wrong_credentials_degrade_to_unavailable(incident_service):
    client = api.ReadOnlyApiClient(
        api.ApiSettings(SETTINGS.base_url, SETTINGS.email, "wrong"), transport=incident_service.transport
    )
    assert lookup_incidents(IncidentQuery(ticket_id=1), client).status == "unavailable"


def test_missing_credentials_degrade_to_unavailable():
    client = api.ReadOnlyApiClient(api.ApiSettings(SETTINGS.base_url, "", ""))
    result = lookup_incidents(IncidentQuery(ticket_id=1), client)
    assert result.status == "unavailable" and "AGENT_API_EMAIL" in result.detail


# --------------------------------------------------------------- timeout

def _transport(handler):
    def route(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/auth/login":
            return httpx.Response(200, json={"access_token": "t", "token_type": "bearer"})
        return handler(request)

    return httpx.MockTransport(route)


def test_timeout_is_explicit_and_numeric():
    client = api.ReadOnlyApiClient(SETTINGS)
    assert api.TOOL_TIMEOUT_SECONDS == 4.0
    assert client._http.timeout.read == client._http.timeout.connect == 4.0


def test_a_timeout_becomes_an_honest_answer():
    def slow(request):
        raise httpx.ReadTimeout("no answer in 4 s", request=request)

    result = lookup_incidents(IncidentQuery(ticket_id=7), api.ReadOnlyApiClient(SETTINGS, transport=_transport(slow)))
    assert result.status == "timeout"
    assert "No pude confirmar el estado de la incidencia #7 ahora mismo" in incident_fallback_text(result)


def test_service_down_or_failing_becomes_unavailable():
    def down(request):
        raise httpx.ConnectError("connection refused", request=request)

    assert lookup_incidents(IncidentQuery(ticket_id=7), api.ReadOnlyApiClient(SETTINGS, transport=_transport(down))).status == "unavailable"
    failing = _transport(lambda request: httpx.Response(500, json={"detail": "boom"}))
    assert lookup_incidents(IncidentQuery(ticket_id=7), api.ReadOnlyApiClient(SETTINGS, transport=failing)).status == "unavailable"


# -------------------------------------------------------- inventory (extra)

PRODUCTS = [
    {"id": 1, "name": "Lomo de res", "sku": "PRO-LOMO-01", "unit": "kg", "category": "protein", "country": "CO",
     "current_stock": 42.5, "stock_by_location": [{"location_id": 1, "quantity": 30.0}, {"location_id": 2, "quantity": 12.5}]},
    {"id": 2, "name": "Pechuga de pollo", "sku": "PRO-POLLO-02", "unit": "kg", "category": "protein", "country": "US",
     "current_stock": 0.0, "stock_by_location": []},
]


def test_stock_lookup_matches_name_or_sku_without_accents():
    seen = []

    def products(request):
        seen.append((request.method, request.url.path))
        return httpx.Response(200, json=PRODUCTS)

    client = api.ReadOnlyApiClient(SETTINGS, transport=_transport(products))
    result = lookup_stock(StockQuery(product="lomo de rés"), client)
    assert result.status == "found" and [product.sku for product in result.products] == ["PRO-LOMO-01"]
    assert lookup_stock(StockQuery(product="PRO-POLLO"), client).products[0].current_stock == 0.0
    assert seen == [("GET", "/inventory/products")] * 2


def test_stock_lookup_failures_are_honest():
    client = api.ReadOnlyApiClient(SETTINGS, transport=_transport(lambda request: httpx.Response(200, json=PRODUCTS)))
    missing = lookup_stock(StockQuery(product="caviar"), client)
    assert missing.status == "not_found" and "caviar" in stock_fallback_text(missing)

    def slow(request):
        raise httpx.ReadTimeout("slow", request=request)

    timeout = lookup_stock(StockQuery(product="lomo"), api.ReadOnlyApiClient(SETTINGS, transport=_transport(slow)))
    assert timeout.status == "timeout" and "No pude confirmar el stock" in stock_fallback_text(timeout)
