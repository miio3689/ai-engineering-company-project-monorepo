"""A real, in-memory test stack for the Brasaland MCP server.

* OAuth: RS256 JWTs signed with a test key; its public key is served as a
  JWKS by a tiny local HTTP server, so MCP Auth runs in its production
  ``"jwt"`` mode (download JWKS, check signature, issuer, audience, expiry).
* Incidents: the REAL incident router of services/api (temporary TinyDB),
  reached by the MCP server's own httpx client through a bridge transport.
* Inventory: a transport answering with the exact schema of
  GET /inventory/products (the real router needs Postgres).
* The MCP server's ASGI app is reached in memory (httpx.ASGITransport), with
  its lifespan running.
"""

from __future__ import annotations

import json
import threading
import time
from contextlib import asynccontextmanager
from dataclasses import dataclass
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

import httpx
import jwt
from cryptography.hazmat.primitives.asymmetric import rsa
from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient

import services.api.tests  # noqa: F401  sets the fake JWT_SECRET_KEY the API needs to import
from mcps.brasaland_mcp.api_client import BrasalandApi
from mcps.brasaland_mcp.config import Settings
from mcps.brasaland_mcp.server import build_app
from services.api import database
from services.api.auth_security import get_current_user
from services.api.models import UserResponse, UserRole
from services.api.routes import incidents as incidents_route

ISSUER = "http://keycloak.test/realms/brasaland"
AUDIENCE = "brasaland-mcp"
RESOURCE = "http://mcp.test/mcp"
KID = "test-key"

PRODUCTS = [
    {"id": 1, "name": "Falda de ternera", "sku": "BRS-BEEF-001", "unit": "kg", "category": "meat", "country": "CO",
     "current_stock": 62.5, "stock_by_location": [{"location_id": 1, "quantity": 62.5}]},
    {"id": 2, "name": "Costilla de cerdo", "sku": "BRS-PORK-001", "unit": "kg", "category": "meat", "country": "US",
     "current_stock": 35.0, "stock_by_location": [{"location_id": 2, "quantity": 35.0}]},
]
SERVICE_USER = UserResponse(
    id=99, email="mcp@brasaland.test", is_active=True, role=UserRole.user, created_at="2026-01-01T00:00:00+00:00"
)


class _JwksServer:
    def __init__(self, jwks: dict):
        body = json.dumps(jwks).encode()

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self):  # noqa: N802
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, *args):
                pass

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.url = f"http://127.0.0.1:{self.server.server_address[1]}/certs"

    def close(self):
        self.server.shutdown()


@dataclass
class Stack:
    app: Any
    settings: Settings
    api_calls: list  # (method, path) the MCP server sent to the Brasaland API
    audit_log: Path
    private_key: Any
    jwks: _JwksServer

    def token(self, scopes: list[str], *, client_id: str = "brasaland-ops", audience: str = AUDIENCE,
              issuer: str = ISSUER, expires_in: int = 300, key: Any = None) -> str:
        now = int(time.time())
        claims = {"iss": issuer, "aud": audience, "azp": client_id, "sub": f"svc-{client_id}",
                  "scope": " ".join(scopes), "iat": now, "exp": now + expires_in}
        return jwt.encode(claims, key or self.private_key, algorithm="RS256", headers={"kid": KID})

    def http_factory(self):
        """httpx client factory that sends MCP traffic to the in-memory app."""
        app = self.app

        def factory(headers=None, timeout=None, auth=None, **kwargs):
            return httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://mcp.test",
                                     headers=headers, timeout=timeout, auth=auth, follow_redirects=True)

        return factory

    @asynccontextmanager
    async def running(self):
        async with self.app.router.lifespan_context(self.app):
            yield self

    def audit(self) -> list[dict]:
        if not self.audit_log.exists():
            return []
        return [json.loads(line) for line in self.audit_log.read_text(encoding="utf-8").splitlines()]


def build_stack(tmp_path: Path, monkeypatch) -> Stack:
    monkeypatch.setattr(database, "INCIDENTS_DATABASE_PATH", tmp_path / "incidents.json")
    api_calls: list = []

    # The real incident manager (+ a login endpoint) behind the MCP server's HTTP client.
    brasaland = FastAPI()
    brasaland.include_router(incidents_route.router)
    brasaland.dependency_overrides[get_current_user] = lambda: SERVICE_USER

    @brasaland.post("/auth/login")
    async def login():
        return {"access_token": "api-token", "token_type": "bearer"}

    http = TestClient(brasaland)

    def forward(request: httpx.Request) -> httpx.Response:
        api_calls.append((request.method, request.url.path))
        if request.url.path == "/inventory/products":
            return httpx.Response(200, json=PRODUCTS)
        if request.url.path.startswith("/inventory"):
            raise HTTPException(500, "the MCP server must never write inventory")
        response = http.request(request.method, request.url.path, params=request.url.params,
                                headers=dict(request.headers), content=request.content)
        return httpx.Response(response.status_code, headers=response.headers, content=response.content)

    private_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    public_jwk = json.loads(jwt.algorithms.RSAAlgorithm.to_jwk(private_key.public_key()))
    jwks = _JwksServer({"keys": [public_jwk | {"kid": KID, "alg": "RS256", "use": "sig"}]})

    settings = Settings(
        issuer=ISSUER, jwks_uri=jwks.url, audience=AUDIENCE, resource_url=RESOURCE,
        api_base_url="http://api.test", api_email="mcp@brasaland.test", api_password="from-env",
        audit_log=tmp_path / "audit.jsonl",
    )
    api = BrasalandApi(settings, transport=httpx.MockTransport(forward))
    app = build_app(settings, api=api)  # production "jwt" verification
    return Stack(app=app, settings=settings, api_calls=api_calls, audit_log=settings.audit_log,
                 private_key=private_key, jwks=jwks)


def seed_incident(stack: Stack, **overrides) -> dict:
    """Create a ticket directly in the incident manager (not through MCP)."""
    from services.api.routes.incidents import create_incident
    from services.api.models import IncidentCreate

    payload = {"title": "Cámara de frío sin enfriar", "description": "La cámara 2 marca 9 °C desde la mañana.",
               "category": "equipment_failure", "status": "open", "origin": "branch", "branch": "miami_doral"}
    return create_incident(IncidentCreate(**(payload | overrides))).model_dump(mode="json")


def jsonrpc(method: str, params: dict | None = None) -> dict:
    return {"jsonrpc": "2.0", "id": 1, "method": method, "params": params or {}}


MCP_HEADERS = {"Accept": "application/json, text/event-stream", "Content-Type": "application/json"}


def request_body(response: httpx.Response) -> Any:
    return response.json() if response.headers.get("content-type", "").startswith("application/json") else response.text

