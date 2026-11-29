"""Brasaland MCP server: the company's tools (incidents, inventory) over MCP + OAuth.

Lives under mcps/ (not services/): it is an independent service any authorized
MCP client can use (the LangGraph agent, other teams, partners). It does not
replace the incident and inventory managers: it calls their HTTP APIs.
"""

from __future__ import annotations

import sys
from pathlib import Path

REPOSITORY_ROOT = Path(__file__).resolve().parents[2]
# brasaland_shared (incident enums and labels) is shared with the API.
for _path in (REPOSITORY_ROOT, REPOSITORY_ROOT / "packages" / "shared" / "python"):
    if str(_path) not in sys.path:
        sys.path.insert(0, str(_path))
