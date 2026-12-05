"""Shared test setup: the in-memory rate limiters start empty in every test.

The model rate limit (services/api/model_rate_limit.py) is process state, like the
login throttle. Without this reset, a test module that asks the agent more than
10 questions as the same fake user would get 429s that belong to another test.
"""

from __future__ import annotations

import pytest


@pytest.fixture(autouse=True)
def _fresh_model_rate_limits():
    try:
        from services.api.model_rate_limit import model_calls, rfp_runs
    except Exception:  # the API package cannot be imported without its settings: nothing to reset
        yield
        return
    model_calls.reset()
    rfp_runs.reset()
    yield
    model_calls.reset()
    rfp_runs.reset()
