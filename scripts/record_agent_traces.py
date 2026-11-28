"""Record the traces the agent evals run against (live Qdrant + 4Geeks models).

    uv run python scripts/record_agent_traces.py

Runs every case of tests/pipelines/fixtures/agent_eval_cases.json through the
compiled graph once and saves its trace as
tests/pipelines/fixtures/agent_traces/<case id>.json. Re-record after changing
the graph, the prompt, the manuals or the index; the evals themselves
(tests/pipelines/test_agent_evals.py) never call Qdrant or the LLM.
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

FIXTURES = REPOSITORY_ROOT / "tests" / "pipelines" / "fixtures"
CASES_FILE = FIXTURES / "agent_eval_cases.json"
TRACES_DIR = FIXTURES / "agent_traces"


def main() -> int:
    cases = json.loads(CASES_FILE.read_text(encoding="utf-8"))["cases"]
    TRACES_DIR.mkdir(parents=True, exist_ok=True)
    for case in cases:
        run = run_agent(case["question"])
        trace = asdict(run.trace)
        (TRACES_DIR / f"{case['id']}.json").write_text(json.dumps(trace, indent=2, ensure_ascii=False), encoding="utf-8")
        print(f"{case['id']:20s} {run.trace.status:9s} {' -> '.join(run.trace.node_order)}")
    print(f"Traces en {TRACES_DIR.relative_to(REPOSITORY_ROOT).as_posix()}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
