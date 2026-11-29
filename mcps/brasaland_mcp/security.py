"""Permissions, authorization and audit of every tool call.

Least privilege is a policy table, not a convention:

    resource   action  scope required
    incidents  read    incidents:read
    incidents  write   incidents:write
    inventory  read    inventory:read
    inventory  write   (none: NOT ALLOWED by policy, whatever the token says)

Each tool declares its (resource, action). ``GovernanceMiddleware`` runs
before every tool call and:

1. takes the caller identity MCP Auth validated (client, subject, scopes);
2. rejects the call if the policy has no such action (``read_only_resource``)
   or the token lacks the scope (``insufficient_scope``);
3. turns any failure into a distinct error code (errors.py);
4. writes one audit line per invocation: tool, client, subject, scopes,
   arguments, outcome and duration.
"""

from __future__ import annotations

import json
import logging
import time
from contextvars import ContextVar
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from fastmcp.exceptions import ToolError
from fastmcp.exceptions import ValidationError as FastMcpValidationError
from fastmcp.server.middleware import Middleware
from mcpauth.types import AuthInfo
from pydantic import ValidationError
from starlette.types import ASGIApp, Receive, Scope, Send

from mcps.brasaland_mcp.errors import McpToolError

logger = logging.getLogger("mcp.audit")

POLICY: dict[str, dict[str, str]] = {
    "incidents": {"read": "incidents:read", "write": "incidents:write"},
    "inventory": {"read": "inventory:read"},  # no "write": inventory is read-only by design
}
SCOPES_SUPPORTED = sorted({scope for actions in POLICY.values() for scope in actions.values()})

# Tool name -> (resource, action). Filled by the @governed decorator in tools.py.
TOOL_POLICY: dict[str, tuple[str, str]] = {}


def governed(name: str, resource: str, action: str) -> str:
    TOOL_POLICY[name] = (resource, action)
    return name


def authorize(auth: AuthInfo | None, resource: str, action: str) -> None:
    """Raise unless the policy allows (resource, action) AND the token has its scope."""
    required = POLICY.get(resource, {}).get(action)
    if required is None:
        raise McpToolError(
            "read_only_resource",
            f"La política del servidor no permite '{action}' sobre '{resource}': es de solo lectura por diseño.",
        )
    granted = set(auth.scopes) if auth else set()
    if required not in granted:
        raise McpToolError(
            "insufficient_scope",
            f"Esta tool requiere el scope '{required}'; el token tiene {sorted(granted) or 'ninguno'}.",
        )


# ------------------------------------------------- identity of the caller

# MCP Auth validates the bearer token in a Starlette middleware and stores the
# result in its context var; this ASGI middleware copies it to the request
# state, which the MCP handlers can reach through get_http_request().
current_auth: ContextVar[AuthInfo | None] = ContextVar("mcp_auth_context", default=None)


class AuthInfoToRequestState:
    def __init__(self, app: ASGIApp):
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] == "http":
            scope.setdefault("state", {})["auth_info"] = current_auth.get()
        await self.app(scope, receive, send)


def caller() -> AuthInfo | None:
    from fastmcp.server.dependencies import get_http_request

    try:
        return getattr(get_http_request().state, "auth_info", None)
    except RuntimeError:  # in-process calls (tests without HTTP)
        return current_auth.get()


# --------------------------------------------------------------- middleware

class GovernanceMiddleware(Middleware):
    def __init__(self, audit_log: Path | None = None):
        self.audit_log = audit_log

    async def on_call_tool(self, context, call_next):
        name = context.message.name
        arguments = context.message.arguments or {}
        auth = caller()
        started = time.perf_counter()
        outcome, error = "ok", None
        try:
            if name not in TOOL_POLICY:
                raise McpToolError("validation_error", f"La tool '{name}' no existe en este servidor.")
            resource, action = TOOL_POLICY[name]
            authorize(auth, resource, action)
            return await call_next(context)
        except Exception as exc:
            error = classify(exc)
            outcome = error.code
            if error.code == "internal_error":  # never leak a stack trace to the client
                logger.exception("tool %s crashed", name)
            raise error.to_tool_error() from exc
        finally:
            self._audit(name, auth, arguments, outcome, error, started)

    def _audit(self, tool: str, auth: AuthInfo | None, arguments: dict, outcome: str, error, started: float) -> None:
        record = {
            "ts": datetime.now(timezone.utc).isoformat(),
            "tool": tool,
            "client_id": auth.client_id if auth else None,
            "subject": auth.subject if auth else None,
            "scopes": auth.scopes if auth else [],
            "arguments": arguments,
            "outcome": outcome,
            "status": error.status if error else 200,
            "message": error.message if error else None,
            "duration_ms": round((time.perf_counter() - started) * 1000, 1),
        }
        line = json.dumps(record, ensure_ascii=False, default=str)
        logger.info(line)
        if self.audit_log:
            self.audit_log.parent.mkdir(parents=True, exist_ok=True)
            with self.audit_log.open("a", encoding="utf-8") as file:
                file.write(line + "\n")


def classify(exc: BaseException) -> McpToolError:
    """The MCP error code of any failure. FastMCP wraps errors raised inside a
    tool in a generic ToolError, so the original is searched in the cause chain."""
    seen: BaseException | None = exc
    while seen is not None:
        if isinstance(seen, McpToolError):
            return seen
        if isinstance(seen, ValidationError):
            return McpToolError("validation_error", _validation_message(seen))
        if isinstance(seen, FastMcpValidationError):
            return McpToolError("validation_error", str(seen).replace("\n", " "))
        seen = seen.__cause__
    if isinstance(exc, ToolError):  # e.g. arguments FastMCP could not parse
        return McpToolError("validation_error", str(exc))
    return McpToolError("internal_error", "Error interno del servidor MCP.")


def _validation_message(exc: ValidationError) -> str:
    return "; ".join(f"{'.'.join(str(p) for p in error['loc'])}: {error['msg']}" for error in exc.errors())
