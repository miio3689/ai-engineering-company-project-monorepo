"""Record the traces the agent evals run against (live Qdrant + 4Geeks models).

    uv run python scripts/record_agent_traces.py

Runs every case of tests/pipelines/fixtures/agent_eval_cases.json through the
compiled graph once and saves its trace as
tests/pipelines/fixtures/agent_traces/<case id>.json. Re-record after changing
the graph, the prompt, the manuals or the index; the evals themselves
(tests/pipelines/test_agent_evals.py) never call Qdrant, the LLM or the APIs.

Needs the stack running (docker compose up -d: api, qdrant, keycloak, mcp) and
the agent's OAuth client secret in services/api/.env (AGENT_OAUTH_CLIENT_SECRET):
the agent reads tickets and stock only through the MCP server. A case with
"simulate": "incidents_service_down" is recorded with the agent's MCP client
pointing to a closed port, so the trace shows the real fallback route.
"""

from __future__ import annotations

import json
import sys
from dataclasses import asdict
from pathlib import Path

REPOSITORY_ROOT = Path(__file__).resolve().parents[1]
if str(REPOSITORY_ROOT) not in sys.path:
    sys.path.insert(0, str(REPOSITORY_ROOT))

from services.agent.runner import run_agent  # noqa: E402
from services.agent import mcp_client as agent_mcp  # noqa: E402

# A closed local port: the real connection error the agent gets when the MCP server is down.
DEAD_MCP_URL = "http://127.0.0.1:9/mcp"

FIXTURES = REPOSITORY_ROOT / "tests" / "pipelines" / "fixtures"
CASES_FILE = FIXTURES / "agent_eval_cases.json"
TRACES_DIR = FIXTURES / "agent_traces"


def main() -> int:
    cases = json.loads(CASES_FILE.read_text(encoding="utf-8"))["cases"]
    TRACES_DIR.mkdir(parents=True, exist_ok=True)
    for case in cases:
        if case.get("simulate") == "incidents_service_down":
            live = agent_mcp.McpClientSettings.from_env()
            agent_mcp._client = agent_mcp.AgentMcpClient(
                agent_mcp.McpClientSettings(DEAD_MCP_URL, live.token_url, live.client_id, live.client_secret)
            )
        try:
            run = run_agent(case["question"])
        finally:
            agent_mcp._client = None  # back to the real MCP server for the next case
        trace = asdict(run.trace)
        (TRACES_DIR / f"{case['id']}.json").write_text(json.dumps(trace, indent=2, ensure_ascii=False), encoding="utf-8")
        print(f"{case['id']:24s} {run.trace.status:9s} {' -> '.join(run.trace.node_order)}")
    print(f"Traces en {TRACES_DIR.relative_to(REPOSITORY_ROOT).as_posix()}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
