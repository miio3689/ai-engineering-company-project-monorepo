"""Error codes of the MCP server. Each failure has its own code, HTTP-like status and message.

Two layers:

* Transport (HTTP, before any MCP message, handled by MCP Auth):
    401 invalid_token       no token, malformed, expired, bad signature, wrong issuer or audience
                            (+ WWW-Authenticate pointing to the Protected Resource Metadata)
* Tool call (MCP result with isError=true and this JSON as text):
    403 insufficient_scope  valid token, but without the scope the tool needs
    405 read_only_resource  the operation is not allowed by policy (inventory writes), whatever the scope
    422 validation_error    arguments that do not match the tool's input schema or domain values
    404 not_found           the ticket / product does not exist
    409 invalid_transition  status change not allowed by the incident lifecycle
    503 upstream_unavailable the incident / inventory API is down or failing
    504 upstream_timeout    the incident / inventory API did not answer in UPSTREAM_TIMEOUT_SECONDS
"""

from __future__ import annotations

import json
from dataclasses import dataclass

from fastmcp.exceptions import ToolError

ERROR_STATUS = {
    "insufficient_scope": 403,
    "read_only_resource": 405,
    "validation_error": 422,
    "not_found": 404,
    "invalid_transition": 409,
    "upstream_unavailable": 503,
    "upstream_timeout": 504,
    "internal_error": 500,
}


@dataclass
class McpToolError(Exception):
    code: str
    message: str

    @property
    def status(self) -> int:
        return ERROR_STATUS[self.code]

    def to_tool_error(self) -> ToolError:
        return ToolError(json.dumps({"error": {"code": self.code, "status": self.status, "message": self.message}}, ensure_ascii=False))
