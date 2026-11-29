"""Print an OAuth access token for the Brasaland MCP server (client credentials).

For testing the server from an MCP client such as MCP Playground: paste the
token as the ``Authorization: Bearer <token>`` header. The client secret is
read from the environment (services/api/.env), never typed on the command line.

    uv run python mcps/brasaland_mcp/get_token.py brasaland-ops        # incidents:read/write + inventory:read
    uv run python mcps/brasaland_mcp/get_token.py brasaland-partner    # inventory:read only
    uv run python mcps/brasaland_mcp/get_token.py brasaland-agent      # incidents:read + inventory:read
    uv run python mcps/brasaland_mcp/get_token.py brasaland-ops --claims   # also show the decoded claims
"""

from __future__ import annotations

import argparse
import base64
import json
import os
import sys
from pathlib import Path

import httpx
from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parents[2]
load_dotenv(ROOT / ".env")
load_dotenv(ROOT / "services" / "api" / ".env")

SECRET_ENV = {
    "brasaland-agent": "AGENT_OAUTH_CLIENT_SECRET",
    "brasaland-ops": "OPS_OAUTH_CLIENT_SECRET",
    "brasaland-partner": "PARTNER_OAUTH_CLIENT_SECRET",
}


def main() -> int:
    parser = argparse.ArgumentParser(description="Access token OAuth para el servidor MCP de Brasaland.")
    parser.add_argument("client", choices=sorted(SECRET_ENV))
    parser.add_argument("--claims", action="store_true", help="muestra también los claims del token")
    args = parser.parse_args()

    secret = os.getenv(SECRET_ENV[args.client], "")
    if not secret:
        print(f"Falta {SECRET_ENV[args.client]} en services/api/.env", file=sys.stderr)
        return 1
    token_url = os.getenv("MCP_OAUTH_TOKEN_URL", "http://localhost:8180/realms/brasaland/protocol/openid-connect/token")
    response = httpx.post(token_url, data={"grant_type": "client_credentials", "client_id": args.client,
                                           "client_secret": secret}, timeout=10)
    if response.status_code != 200:
        print(f"Keycloak respondió {response.status_code}: {response.text[:200]}", file=sys.stderr)
        return 1
    token = response.json()["access_token"]
    if args.claims:
        claims = json.loads(base64.urlsafe_b64decode(token.split(".")[1] + "=="))
        print(json.dumps({key: claims.get(key) for key in ("iss", "aud", "azp", "scope", "exp")}, indent=2), file=sys.stderr)
    print(token)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
