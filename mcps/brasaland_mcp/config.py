"""Settings of the MCP server, from the environment (never hardcoded secrets)."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv

from mcps.brasaland_mcp import REPOSITORY_ROOT

# Same env files as the rest of the backend; real environment variables win.
load_dotenv(REPOSITORY_ROOT / ".env")
load_dotenv(REPOSITORY_ROOT / "services" / "api" / ".env")


@dataclass(frozen=True)
class Settings:
    # OAuth (Keycloak realm "brasaland", see mcps/brasaland_mcp/keycloak/brasaland-realm.json).
    issuer: str
    jwks_uri: str  # may differ from the issuer host inside Docker (backchannel)
    audience: str
    # Protected Resource Metadata: the identifier (URL) of this MCP server.
    resource_url: str
    # Brasaland API the tools call, with the MCP server's service account.
    api_base_url: str
    api_email: str
    api_password: str
    audit_log: Path

    @classmethod
    def from_env(cls) -> "Settings":
        issuer = os.getenv("MCP_OAUTH_ISSUER", "http://localhost:8180/realms/brasaland").rstrip("/")
        return cls(
            issuer=issuer,
            jwks_uri=os.getenv("MCP_OAUTH_JWKS_URI", f"{issuer}/protocol/openid-connect/certs"),
            audience=os.getenv("MCP_OAUTH_AUDIENCE", "brasaland-mcp"),
            resource_url=os.getenv("MCP_RESOURCE_URL", "http://localhost:8765/mcp").rstrip("/"),
            api_base_url=os.getenv("MCP_API_BASE_URL", os.getenv("AGENT_API_BASE_URL", "http://localhost:8000")).rstrip("/"),
            # The service account created for the agent tools is reused by default.
            api_email=os.getenv("MCP_API_EMAIL") or os.getenv("AGENT_API_EMAIL", ""),
            api_password=os.getenv("MCP_API_PASSWORD") or os.getenv("AGENT_API_PASSWORD", ""),
            audit_log=Path(os.getenv("MCP_AUDIT_LOG", str(REPOSITORY_ROOT / "data" / "mcp_runs" / "audit.jsonl"))),
        )
