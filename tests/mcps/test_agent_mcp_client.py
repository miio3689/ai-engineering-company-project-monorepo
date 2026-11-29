"""The LangGraph agent as an MCP client (langchain-mcp-adapters) of the Brasaland MCP server.

    uv run --group test python -m pytest tests/mcps
"""

from __future__ import annotations

from pathlib import Path

import httpx
import pytest
from mcp_test_stack import build_stack, seed_incident

from services.agent import mcp_client as agent_mcp
from services.agent.tools import incidents as incident_tool
from services.agent.tools import inventory as inventory_tool

AGENT_SCOPES = ["incidents:read", "inventory:read"]  # what Keycloak grants brasaland-agent
AGENT_DIR = Path(__file__).resolve().parents[2] / "services" / "agent"


@pytest.fixture
def anyio_backend():
    return "asyncio"


@pytest.fixture
def stack(tmp_path, monkeypatch):
    built = build_stack(tmp_path, monkeypatch)
    yield built
    built.jwks.close()


class FixedToken:
    def __init__(self, value: str):
        self.value = value

    def get(self) -> str:
        return self.value


def agent_client(stack, scopes=AGENT_SCOPES) -> agent_mcp.AgentMcpClient:
    settings = agent_mcp.McpClientSettings("http://mcp.test/mcp", "http://keycloak.test/token", "brasaland-agent", "secret")
    return agent_mcp.AgentMcpClient(settings, FixedToken(stack.token(scopes, client_id="brasaland-agent")),
                                    httpx_client_factory=stack.http_factory())


# ------------------------------------------- end to end through the MCP server

@pytest.mark.anyio
async def test_the_agent_reads_tickets_and_stock_through_the_mcp_server(stack):
    ticket = seed_incident(stack, status="in_progress")
    client = agent_client(stack)
    async with stack.running():
        one = await client.acall("get_incident", {"ticket_id": ticket["id"]})
        listed = await client.acall("list_incidents", {"status": "in_progress"})
        stock = await client.acall("get_inventory_stock", {"product": "costilla"})

    assert one["status"] == "in_progress" and listed["total"] == 1
    assert stock["products"][0]["current_stock"] == 35.0
    calls = [(entry["tool"], entry["client_id"], entry["outcome"]) for entry in stack.audit()]
    assert calls == [("get_incident", "brasaland-agent", "ok"), ("list_incidents", "brasaland-agent", "ok"),
                     ("get_inventory_stock", "brasaland-agent", "ok")]  # every call went through the MCP server


@pytest.mark.anyio
async def test_mcp_error_codes_reach_the_agent(stack):
    client = agent_client(stack)
    async with stack.running():
        with pytest.raises(agent_mcp.McpCallError) as missing:
            await client.acall("get_incident", {"ticket_id": 99999})
        with pytest.raises(agent_mcp.McpCallError) as denied:
            await client.acall("create_incident", {"title": "Prueba", "description": "Descripción suficiente aquí.",
                                                   "category": "other", "origin": "internal", "branch": "central"})
    assert missing.value.code == "not_found"
    assert denied.value.code == "insufficient_scope"  # the agent's token is read-only


@pytest.mark.anyio
async def test_an_mcp_server_that_is_down_is_reported_as_unavailable():
    settings = agent_mcp.McpClientSettings("http://127.0.0.1:9/mcp", "http://keycloak.test/token", "brasaland-agent", "x")
    client = agent_mcp.AgentMcpClient(settings, FixedToken("any"))
    with pytest.raises(agent_mcp.McpCallError) as error:
        await client.acall("get_incident", {"ticket_id": 1})
    assert error.value.code == "mcp_unavailable"


# ------------------------------------------------------------------ OAuth

def test_the_agent_gets_and_caches_its_client_credentials_token():
    requests = []

    def keycloak(request: httpx.Request) -> httpx.Response:
        requests.append(dict(httpx.QueryParams(request.content.decode())))
        return httpx.Response(200, json={"access_token": "agent-token", "expires_in": 300})

    settings = agent_mcp.McpClientSettings("http://mcp.test/mcp", "http://keycloak.test/token", "brasaland-agent", "s3cret")
    token = agent_mcp.ClientCredentialsToken(settings, transport=httpx.MockTransport(keycloak))
    assert token.get() == token.get() == "agent-token"
    assert len(requests) == 1
    assert requests[0] == {"grant_type": "client_credentials", "client_id": "brasaland-agent", "client_secret": "s3cret"}


def test_without_its_oauth_secret_the_agent_degrades_to_unavailable():
    settings = agent_mcp.McpClientSettings("http://mcp.test/mcp", "http://keycloak.test/token", "brasaland-agent", "")
    with pytest.raises(agent_mcp.McpCallError) as error:
        agent_mcp.ClientCredentialsToken(settings).get()
    assert error.value.code == "mcp_unavailable"


# ------------------------------------------------- agent tools: status mapping

class StubClient:
    def __init__(self, result=None, error=None):
        self.result, self.error, self.calls = result, error, []

    def call(self, tool, arguments):
        self.calls.append((tool, arguments))
        if self.error:
            raise agent_mcp.McpCallError(self.error, "detalle")
        return self.result


@pytest.mark.parametrize(("code", "status"), [
    ("not_found", "not_found"), ("upstream_timeout", "timeout"), ("mcp_timeout", "timeout"),
    ("upstream_unavailable", "unavailable"), ("mcp_unavailable", "unavailable"), ("insufficient_scope", "unavailable"),
])
def test_incident_lookup_maps_mcp_errors_to_graph_statuses(code, status):
    result = incident_tool.lookup_incidents(incident_tool.IncidentQuery(ticket_id=3), StubClient(error=code))
    assert result.status == status and result.via == "mcp:get_incident" and result.incidents == []


def test_incident_lookup_uses_get_or_list_by_query():
    one = StubClient(result={"id": 3, "title": "T", "description": "D", "category": "other", "status": "open",
                             "origin": "internal", "branch": "central", "created_at": "2026-11-23T09:48:00Z",
                             "updated_at": "2026-11-23T09:48:00Z"})
    assert incident_tool.lookup_incidents(incident_tool.IncidentQuery(ticket_id=3), one).status == "found"
    assert one.calls == [("get_incident", {"ticket_id": 3})]

    many = StubClient(result={"total": 0, "incidents": []})
    result = incident_tool.lookup_incidents(incident_tool.IncidentQuery(status="open"), many)
    assert many.calls == [("list_incidents", {"status": "open"})] and result.status == "not_found"


def test_stock_lookup_goes_through_the_mcp_tool():
    stub = StubClient(error="not_found")
    result = inventory_tool.lookup_stock(inventory_tool.StockQuery(product="caviar"), stub)
    assert stub.calls == [("get_inventory_stock", {"product": "caviar"})]
    assert result.status == "not_found" and result.via == "mcp:get_inventory_stock"


# ------------------------------------------------------ a single path

def test_the_agent_has_no_direct_path_to_the_incident_or_inventory_apis():
    sources = {path.relative_to(AGENT_DIR).as_posix(): path.read_text(encoding="utf-8")
               for path in AGENT_DIR.rglob("*.py")}
    assert "tools/api_client.py" not in sources  # the old direct client was removed
    for name, source in sources.items():
        for direct in ('"/api/incidents', "'/api/incidents", '"/inventory/products', "/auth/login"):
            assert direct not in source, f"{name} calls the API directly ({direct})"
