"""Brasaland MCP server: FastMCP + Streamable HTTP + OAuth with MCP Auth.

Transport: Streamable HTTP (not stdio). The server is consumed by several
remote clients (the LangGraph agent in the API container, other teams,
partners, MCP Playground), and OAuth needs HTTP: the client sends a bearer
token on every request and discovers where to get it from the Protected
Resource Metadata. A stdio server has no HTTP layer, so it would inherit the
credentials of whoever launches the process instead of authenticating each
client.

Auth: MCP Auth (``mcpauth``) in resource-server mode, NOT FastMCP's built-in auth.
* /.well-known/oauth-protected-resource[/mcp]  Protected Resource Metadata (public)
* /mcp  protected by MCP Auth's bearer middleware: JWT validated against the
  Keycloak realm's JWKS, issuer and audience "brasaland-mcp". Without a valid
  token a client cannot even list the tools (401 + WWW-Authenticate).
* Per-tool scopes: security.GovernanceMiddleware (least privilege).
"""

from __future__ import annotations

import logging
from typing import Any

from fastmcp import FastMCP
from mcpauth import MCPAuth
from mcpauth.config import AuthorizationServerMetadata, AuthServerConfig, AuthServerType
from mcpauth.types import ResourceServerConfig, ResourceServerMetadata
from starlette.applications import Starlette
from starlette.middleware import Middleware
from starlette.routing import Mount

from mcps.brasaland_mcp.api_client import BrasalandApi
from mcps.brasaland_mcp.config import Settings
from mcps.brasaland_mcp.security import SCOPES_SUPPORTED, AuthInfoToRequestState, GovernanceMiddleware, current_auth
from mcps.brasaland_mcp.tools import register_tools

INSTRUCTIONS = """Servidor MCP de Brasaland (restaurantes en Colombia y Florida).
Herramientas sobre los sistemas internos, con OAuth 2.1 (Keycloak, audience 'brasaland-mcp'):
- Incidents Manager: consultar tickets (incidents:read), crearlos y cambiar su estado por el ciclo
  de vida (incidents:write).
- Inventario: consultar stock (inventory:read). El inventario es de SOLO LECTURA: toda escritura se
  rechaza con read_only_resource.
Los errores devuelven JSON {"error": {"code", "status", "message"}} con códigos distintos:
insufficient_scope, read_only_resource, validation_error, not_found, invalid_transition,
upstream_unavailable, upstream_timeout."""


def build_mcp(settings: Settings, api: BrasalandApi | None = None) -> FastMCP:
    mcp = FastMCP(
        name="brasaland-tools",
        instructions=INSTRUCTIONS,
        version="1.0.0",
        middleware=[GovernanceMiddleware(settings.audit_log)],
        mask_error_details=True,
    )
    register_tools(mcp, api or BrasalandApi(settings))
    return mcp


def build_mcp_auth(settings: Settings) -> MCPAuth:
    """MCP Auth in resource-server mode, with the Keycloak metadata given explicitly
    (the JWKS may be fetched through an internal URL inside Docker)."""
    auth_server = AuthServerConfig(
        type=AuthServerType.OIDC,
        metadata=AuthorizationServerMetadata(
            issuer=settings.issuer,
            authorization_endpoint=f"{settings.issuer}/protocol/openid-connect/auth",
            token_endpoint=f"{settings.issuer}/protocol/openid-connect/token",
            jwks_uri=settings.jwks_uri,
            response_types_supported=["code"],
            grant_types_supported=["authorization_code", "client_credentials"],
            scopes_supported=SCOPES_SUPPORTED,
        ),
    )
    return MCPAuth(
        protected_resources=ResourceServerConfig(
            metadata=ResourceServerMetadata(
                resource=settings.resource_url,
                authorization_servers=[auth_server],
                scopes_supported=SCOPES_SUPPORTED,
                bearer_methods_supported=["header"],
                resource_name="Brasaland MCP tools (incidents, inventory)",
                resource_documentation="https://github.com/miio3689/ai-engineering-company-project-monorepo/blob/main/mcps/brasaland_mcp/README.md",
            )
        ),
        context_var=current_auth,
    )


def build_app(settings: Settings | None = None, *, api: BrasalandApi | None = None, verify: Any = "jwt") -> Starlette:
    """The ASGI app. ``verify`` is "jwt" (JWKS) in production; tests may pass a verifier."""
    settings = settings or Settings.from_env()
    mcp_auth = build_mcp_auth(settings)
    mcp_app = build_mcp(settings, api).http_app(path="/mcp", transport="streamable-http", stateless_http=True)
    bearer = mcp_auth.bearer_auth_middleware(
        verify, audience=settings.audience, resource=settings.resource_url, show_error_details=True
    )
    return Starlette(
        routes=[
            *mcp_auth.resource_metadata_router().routes,  # public: how to authenticate
            Mount("/", app=mcp_app, middleware=[Middleware(bearer), Middleware(AuthInfoToRequestState)]),
        ],
        lifespan=mcp_app.lifespan,
    )


def main() -> None:
    import os

    import uvicorn

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(message)s")
    uvicorn.run(build_app(), host=os.getenv("MCP_HOST", "0.0.0.0"), port=int(os.getenv("MCP_PORT", "8765")))


if __name__ == "__main__":
    main()
