"""The agent as an MCP client of the Brasaland MCP server (mcps/brasaland_mcp).

The agent no longer calls the Incidents Manager (nor the inventory API)
directly: every lookup goes through the MCP server's tools, loaded with
``langchain-mcp-adapters``. The agent authenticates like any other client:

* OAuth 2.1 client credentials against the Keycloak realm ``brasaland``
  (client ``brasaland-agent``, secret from the environment). Its token only
  carries ``incidents:read inventory:read``: the agent can read tickets and
  stock but the MCP server would reject any write (least privilege).
* The token is cached until shortly before it expires.

Errors come back from the MCP server as JSON ``{"error": {"code", ...}}``;
``McpCallError.code`` keeps that code (not_found, upstream_timeout...), and
the agent's own failures (MCP server down, OAuth down, timeout) get
``mcp_unavailable`` / ``mcp_timeout``.
"""

from __future__ import annotations

import asyncio
import json
import os
import time
from dataclasses import dataclass
from threading import Lock
from typing import Any, Callable

import httpx

from data.process import rag as _env  # noqa: F401  loads .env and services/api/.env

MCP_CALL_TIMEOUT_SECONDS = 8.0  # the MCP server's own upstream budget (4 s) plus margin
TOKEN_TIMEOUT_SECONDS = 4.0
SERVER_NAME = "brasaland"


class McpCallError(Exception):
    def __init__(self, code: str, message: str = ""):
        super().__init__(f"{code}: {message}")
        self.code = code
        self.message = message


@dataclass(frozen=True)
class McpClientSettings:
    server_url: str
    token_url: str
    client_id: str
    client_secret: str

    @classmethod
    def from_env(cls) -> "McpClientSettings":
        return cls(
            server_url=os.getenv("MCP_SERVER_URL", "http://localhost:8765/mcp"),
            token_url=os.getenv(
                "AGENT_OAUTH_TOKEN_URL", "http://localhost:8180/realms/brasaland/protocol/openid-connect/token"
            ),
            client_id=os.getenv("AGENT_OAUTH_CLIENT_ID", "brasaland-agent"),
            client_secret=os.getenv("AGENT_OAUTH_CLIENT_SECRET", ""),
        )


class ClientCredentialsToken:
    """OAuth 2.1 client-credentials token of the agent, cached until it expires."""

    def __init__(self, settings: McpClientSettings, transport: httpx.BaseTransport | None = None):
        self.settings = settings
        self._transport = transport
        self._token: str | None = None
        self._expires_at = 0.0
        self._lock = Lock()

    def get(self) -> str:
        with self._lock:
            if self._token and time.time() < self._expires_at - 30:
                return self._token
            if not self.settings.client_secret:
                raise McpCallError("mcp_unavailable", "Falta AGENT_OAUTH_CLIENT_SECRET (cliente OAuth del agente).")
            try:
                with httpx.Client(timeout=TOKEN_TIMEOUT_SECONDS, transport=self._transport) as http:
                    response = http.post(
                        self.settings.token_url,
                        data={
                            "grant_type": "client_credentials",
                            "client_id": self.settings.client_id,
                            "client_secret": self.settings.client_secret,
                        },
                    )
            except httpx.TimeoutException as exc:
                raise McpCallError("mcp_timeout", "El servidor OAuth no respondió.") from exc
            except httpx.HTTPError as exc:
                raise McpCallError("mcp_unavailable", "No se pudo contactar con el servidor OAuth.") from exc
            if response.status_code != 200:
                raise McpCallError("mcp_unavailable", f"El servidor OAuth rechazó al agente ({response.status_code}).")
            body = response.json()
            self._token = body["access_token"]
            self._expires_at = time.time() + float(body.get("expires_in", 60))
            return self._token


class AgentMcpClient:
    """Calls one tool of the Brasaland MCP server and returns its structured result."""

    def __init__(
        self,
        settings: McpClientSettings | None = None,
        token: ClientCredentialsToken | None = None,
        httpx_client_factory: Callable[..., httpx.AsyncClient] | None = None,
    ):
        self.settings = settings or McpClientSettings.from_env()
        self.token = token or ClientCredentialsToken(self.settings)
        self.httpx_client_factory = httpx_client_factory

    def _connections(self) -> dict[str, Any]:
        connection: dict[str, Any] = {
            "transport": "streamable_http",
            "url": self.settings.server_url,
            "headers": {"Authorization": f"Bearer {self.token.get()}"},
            "timeout": MCP_CALL_TIMEOUT_SECONDS,
        }
        if self.httpx_client_factory:
            connection["httpx_client_factory"] = self.httpx_client_factory
        return {SERVER_NAME: connection}

    async def acall(self, tool_name: str, arguments: dict[str, Any]) -> dict[str, Any]:
        from langchain_mcp_adapters.client import MultiServerMCPClient

        connections = self._connections()  # outside the try: OAuth errors keep their own code
        try:
            async with asyncio.timeout(MCP_CALL_TIMEOUT_SECONDS):
                tools = {tool.name: tool for tool in await MultiServerMCPClient(connections).get_tools()}
                if tool_name not in tools:
                    raise McpCallError("mcp_unavailable", f"El servidor MCP no expone la tool {tool_name}.")
                message = await tools[tool_name].ainvoke(
                    {"type": "tool_call", "id": f"agent-{tool_name}", "name": tool_name, "args": arguments}
                )
        except McpCallError:
            raise
        except TimeoutError as exc:
            raise McpCallError("mcp_timeout", f"El servidor MCP no respondió en {MCP_CALL_TIMEOUT_SECONDS:g} s.") from exc
        except Exception as exc:  # connection refused, 401 from MCP Auth, protocol errors
            raise McpCallError("mcp_unavailable", f"{type(exc).__name__} al llamar al servidor MCP.") from exc
        return _parse(message)

    def call(self, tool_name: str, arguments: dict[str, Any]) -> dict[str, Any]:
        """Synchronous wrapper for the graph nodes (they run outside any event loop)."""
        return asyncio.run(self.acall(tool_name, arguments))


def _parse(message: Any) -> dict[str, Any]:
    """Structured result of the tool, or McpCallError with the MCP server's error code."""
    artifact = getattr(message, "artifact", None) or {}
    if isinstance(artifact, dict) and artifact.get("structured_content") is not None:
        return artifact["structured_content"]
    text = " ".join(block.get("text", "") for block in (message.content or []) if isinstance(block, dict))
    try:
        error = json.loads(text).get("error", {})
    except (ValueError, AttributeError):
        error = {}
    raise McpCallError(error.get("code", "mcp_unavailable"), error.get("message", text[:200]))


_client: AgentMcpClient | None = None
_client_lock = Lock()


def mcp_client() -> AgentMcpClient:
    global _client
    with _client_lock:
        if _client is None:
            _client = AgentMcpClient()
        return _client
