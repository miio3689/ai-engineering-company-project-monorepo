"""Add the OAuth secrets of the MCP server to services/api/.env (development).

Generates long random values for the variables that are still missing and
appends them; existing values are never changed and secrets are never printed.

    uv run python mcps/brasaland_mcp/setup_secrets.py
"""

from __future__ import annotations

import secrets
from pathlib import Path

from dotenv import dotenv_values

ENV_FILE = Path(__file__).resolve().parents[2] / "services" / "api" / ".env"
GENERATED = ("KC_BOOTSTRAP_ADMIN_PASSWORD", "AGENT_OAUTH_CLIENT_SECRET", "OPS_OAUTH_CLIENT_SECRET", "PARTNER_OAUTH_CLIENT_SECRET")


def main() -> int:
    current = dotenv_values(ENV_FILE) if ENV_FILE.exists() else {}
    lines = []
    if not current.get("KC_BOOTSTRAP_ADMIN_USERNAME"):
        lines.append("KC_BOOTSTRAP_ADMIN_USERNAME=admin")
    lines += [f"{name}={secrets.token_urlsafe(32)}" for name in GENERATED if not current.get(name)]
    if not lines:
        print("services/api/.env ya tiene todos los secretos de OAuth. No se cambió nada.")
        return 0
    with ENV_FILE.open("a", encoding="utf-8") as file:
        file.write("\n# OAuth del servidor MCP (Keycloak), generado por mcps/brasaland_mcp/setup_secrets.py\n" + "\n".join(lines) + "\n")
    print("Añadidas a services/api/.env: " + ", ".join(line.split("=", 1)[0] for line in lines))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
