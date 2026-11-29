"""Tests of the Brasaland MCP server: OAuth with MCP Auth, discovery, scopes,
read-only inventory, error codes, audit log and the real incident lifecycle.

    uv run --group test python -m pytest tests/mcps
"""

from __future__ import annotations

import json

import httpx
import pytest
from cryptography.hazmat.primitives.asymmetric import rsa
from fastmcp import Client
from fastmcp.client.transports import StreamableHttpTransport
from mcp_test_stack import ISSUER, MCP_HEADERS, RESOURCE, build_stack, jsonrpc, seed_incident

ALL_SCOPES = ["incidents:read", "incidents:write", "inventory:read"]


@pytest.fixture
def anyio_backend():
    return "asyncio"


@pytest.fixture
def stack(tmp_path, monkeypatch):
    built = build_stack(tmp_path, monkeypatch)
    yield built
    built.jwks.close()


def mcp_client(stack, token: str) -> Client:
    return Client(StreamableHttpTransport(
        "http://mcp.test/mcp", headers={"Authorization": f"Bearer {token}"}, httpx_client_factory=stack.http_factory()
    ))


async def call(stack, token, tool, arguments):
    async with mcp_client(stack, token) as client:
        result = await client.call_tool(tool, arguments, raise_on_error=False)
    if result.is_error:
        return json.loads(result.content[0].text)["error"]
    return result.structured_content


async def raw_post(stack, headers):
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=stack.app), base_url="http://mcp.test") as http:
        return await http.post("/mcp", json=jsonrpc("tools/list"), headers=MCP_HEADERS | headers)


# ------------------------------------------------------------- OAuth (MCP Auth)

@pytest.mark.anyio
async def test_protected_resource_metadata_is_public_and_describes_the_auth(stack):
    async with stack.running():
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=stack.app), base_url="http://mcp.test") as http:
            metadata = (await http.get("/.well-known/oauth-protected-resource/mcp")).json()
    assert metadata["resource"] == RESOURCE
    assert metadata["authorization_servers"] == [ISSUER]
    assert metadata["scopes_supported"] == ALL_SCOPES and metadata["bearer_methods_supported"] == ["header"]


@pytest.mark.anyio
async def test_without_a_token_a_client_cannot_even_list_the_tools(stack):
    async with stack.running():
        response = await raw_post(stack, {})
    assert response.status_code == 401
    assert response.json()["error"] == "missing_auth_header"
    assert 'resource_metadata="' in response.headers["www-authenticate"]


@pytest.mark.anyio
@pytest.mark.parametrize("case", ["malformed", "wrong_signature", "wrong_issuer", "wrong_audience", "expired"])
async def test_invalid_tokens_are_rejected_with_401(stack, case):
    tokens = {
        "malformed": "abc.def.ghi",
        "wrong_signature": stack.token(ALL_SCOPES, key=rsa.generate_private_key(public_exponent=65537, key_size=2048)),
        "wrong_issuer": stack.token(ALL_SCOPES, issuer="http://evil.test/realms/brasaland"),
        "wrong_audience": stack.token(ALL_SCOPES, audience="another-api"),
        "expired": stack.token(ALL_SCOPES, expires_in=-3600),
    }
    async with stack.running():
        response = await raw_post(stack, {"Authorization": f"Bearer {tokens[case]}"})
    assert response.status_code == 401, response.text
    assert response.json()["error"] in {"invalid_token", "invalid_issuer", "invalid_audience", "token_expired"}


@pytest.mark.anyio
async def test_a_valid_token_discovers_every_tool_with_description_and_schemas(stack):
    async with stack.running():
        async with mcp_client(stack, stack.token(["inventory:read"])) as client:
            tools = {tool.name: tool for tool in await client.list_tools()}

    assert set(tools) == {"get_incident", "list_incidents", "create_incident", "update_incident_status",
                          "get_inventory_stock", "update_inventory_stock"}
    for tool in tools.values():
        assert len(tool.description) > 80 and tool.inputSchema["properties"] and tool.outputSchema
    assert "incidents:write" in tools["update_incident_status"].description
    assert "PATCH /api/incidents/{id}/status" in tools["update_incident_status"].description
    assert tools["update_incident_status"].inputSchema["properties"]["status"]  # enum of the API
    assert tools["get_inventory_stock"].annotations.readOnlyHint is True
    assert "SOLO LECTURA" in tools["update_inventory_stock"].description


# ------------------------------------------------------------ least privilege

@pytest.mark.anyio
async def test_a_tool_without_its_scope_is_rejected_with_insufficient_scope(stack):
    async with stack.running():
        error = await call(stack, stack.token(["inventory:read"]), "get_incident", {"ticket_id": 1})
    assert error["code"] == "insufficient_scope" and error["status"] == 403
    assert stack.api_calls == []  # the Incidents Manager was never reached


@pytest.mark.anyio
async def test_a_read_only_client_cannot_create_tickets(stack):
    async with stack.running():
        error = await call(stack, stack.token(["incidents:read", "inventory:read"], client_id="brasaland-agent"),
                           "create_incident", {"title": "Prueba", "description": "Una descripción suficiente.",
                                               "category": "other", "origin": "internal", "branch": "central"})
    assert error["code"] == "insufficient_scope"


@pytest.mark.anyio
async def test_inventory_writes_are_explicitly_rejected_whatever_the_token(stack):
    async with stack.running():
        error = await call(stack, stack.token(ALL_SCOPES + ["inventory:write"]), "update_inventory_stock",
                           {"product_id": 2, "quantity": 99})
    assert error["code"] == "read_only_resource" and error["status"] == 405
    assert not any(path.startswith("/inventory") and method != "GET" for method, path in stack.api_calls)


def test_the_api_client_refuses_writes_outside_the_incident_manager(stack):
    from mcps.brasaland_mcp.api_client import BrasalandApi
    from mcps.brasaland_mcp.errors import McpToolError

    client = BrasalandApi(stack.settings)
    with pytest.raises(McpToolError) as error:
        client.write("POST", "/inventory/products/2/adjust", {"quantity": 1})
    assert error.value.code == "read_only_resource"


# ------------------------------------------------- incidents: real lifecycle

@pytest.mark.anyio
async def test_create_query_and_move_a_ticket_through_its_lifecycle(stack):
    ops = stack.token(ALL_SCOPES)
    async with stack.running():
        created = await call(stack, ops, "create_incident", {
            "title": "Datáfono sin conexión", "description": "El datáfono de la caja 2 no conecta desde las 9.",
            "category": "pos_system", "origin": "branch", "branch": "bogota_chapinero"})
        fetched = await call(stack, ops, "get_incident", {"ticket_id": created["id"]})
        moved = await call(stack, ops, "update_incident_status", {"ticket_id": created["id"], "status": "in_progress"})
        listed = await call(stack, ops, "list_incidents", {"status": "in_progress"})

    assert created["status"] == "open" and fetched["title"] == "Datáfono sin conexión"
    assert moved["status"] == "in_progress" and [ticket["id"] for ticket in listed["incidents"]] == [created["id"]]
    assert ("PATCH", f"/api/incidents/{created['id']}/status") in stack.api_calls  # the lifecycle endpoint
    assert not any(method == "PATCH" and path == f"/api/incidents/{created['id']}" for method, path in stack.api_calls)


@pytest.mark.anyio
async def test_domain_errors_have_their_own_codes(stack):
    ticket = seed_incident(stack, status="resolved")
    ops = stack.token(ALL_SCOPES)
    async with stack.running():
        missing = await call(stack, ops, "get_incident", {"ticket_id": 99999})
        transition = await call(stack, ops, "update_incident_status", {"ticket_id": ticket["id"], "status": "open"})
        bad_value = await call(stack, ops, "update_incident_status", {"ticket_id": ticket["id"], "status": "closed"})
        bad_type = await call(stack, ops, "get_incident", {"ticket_id": -4})
        no_product = await call(stack, ops, "get_inventory_stock", {"product": "caviar"})

    assert (missing["code"], missing["status"]) == ("not_found", 404)
    assert (transition["code"], transition["status"]) == ("invalid_transition", 409)
    assert (bad_value["code"], bad_value["status"]) == ("validation_error", 422) and "in_progress" in bad_value["message"]
    assert bad_type["code"] == "validation_error"
    assert no_product["code"] == "not_found"


@pytest.mark.anyio
async def test_inventory_stock_is_read_and_filtered(stack):
    async with stack.running():
        stock = await call(stack, stack.token(["inventory:read"], client_id="brasaland-partner"),
                           "get_inventory_stock", {"product": "costilla de cerdo"})
    assert [product["sku"] for product in stock["products"]] == ["BRS-PORK-001"]
    assert stack.api_calls == [("POST", "/auth/login"), ("GET", "/inventory/products")]


# ------------------------------------------------------------------- audit

@pytest.mark.anyio
async def test_every_invocation_is_logged_with_tool_client_and_outcome(stack):
    async with stack.running():
        await call(stack, stack.token(["inventory:read"], client_id="brasaland-partner"), "get_inventory_stock", {"product": "costilla"})
        await call(stack, stack.token(["inventory:read"], client_id="brasaland-partner"), "get_incident", {"ticket_id": 1})

    ok, denied = stack.audit()
    assert (ok["tool"], ok["client_id"], ok["outcome"], ok["status"]) == ("get_inventory_stock", "brasaland-partner", "ok", 200)
    assert (denied["tool"], denied["outcome"], denied["status"]) == ("get_incident", "insufficient_scope", 403)
    assert denied["scopes"] == ["inventory:read"] and denied["arguments"] == {"ticket_id": 1}
    assert "eyJ" not in stack.audit_log.read_text(encoding="utf-8")  # tokens are never logged
