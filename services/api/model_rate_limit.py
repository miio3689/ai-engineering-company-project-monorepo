"""Rate limiting of the endpoints that call a language model (NIST AI security practices).

Every call to the 4Geeks gateway costs money and time. Without a limit, a script,
a bug in a client loop or a stolen token can fire thousands of model calls (the
"uncontrolled cost loop" of the ticket). Two sliding windows guard each call:

* per user and per scope: ``MODEL_RATE_LIMIT_REQUESTS`` calls within
  ``MODEL_RATE_LIMIT_WINDOW_SECONDS`` (default 10 per minute);
* global ceiling for the scope, all users together:
  ``MODEL_RATE_LIMIT_GLOBAL_REQUESTS`` in the same window (default 60 per minute).

RFP pipelines (PDF intake, proposal generation) run several model calls per
request, so they have their own, stricter limiter (``RFP_RATE_LIMIT_*``).

Over the limit the API answers 429 with ``Retry-After`` *before* the model is
called, and logs who hit which limit (user id, never the question). The state
is in memory, like the login throttle: the API runs a single process.
"""

from __future__ import annotations

import logging
import math
import os
import time
from collections import deque
from collections.abc import Callable
from threading import Lock

from fastapi import Depends, HTTPException, status

from .auth_security import get_current_user
from .models import UserResponse

logger = logging.getLogger("api.model_rate_limit")

GLOBAL_KEY = "*"


def _env_int(name: str, default: int) -> int:
    return int(os.getenv(name) or default)


class RateLimited(Exception):
    def __init__(self, retry_after: int, scope: str, limit: str):
        super().__init__(f"{scope}: {limit} limit, retry after {retry_after}s")
        self.retry_after = retry_after
        self.scope = scope
        self.limit = limit  # "user" or "global"


class ModelRateLimiter:
    """Sliding-window counter per (scope, key); ``hit`` records a call or raises RateLimited."""

    def __init__(
        self,
        max_requests: int,
        window_seconds: int,
        global_max_requests: int,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self.max_requests = max_requests
        self.window_seconds = window_seconds
        self.global_max_requests = global_max_requests
        self.clock = clock
        self._calls: dict[tuple[str, str], deque[float]] = {}
        self._lock = Lock()

    def _window(self, scope: str, key: str, now: float) -> deque[float]:
        calls = self._calls.setdefault((scope, key), deque())
        while calls and now - calls[0] >= self.window_seconds:
            calls.popleft()
        return calls

    def _retry_after(self, calls: deque[float], now: float) -> int:
        return max(1, math.ceil(self.window_seconds - (now - calls[0])))

    def hit(self, scope: str, user_key: str) -> None:
        now = self.clock()
        with self._lock:
            mine = self._window(scope, user_key, now)
            everyone = self._window(scope, GLOBAL_KEY, now)
            if len(mine) >= self.max_requests:
                raise RateLimited(self._retry_after(mine, now), scope, "user")
            if len(everyone) >= self.global_max_requests:
                raise RateLimited(self._retry_after(everyone, now), scope, "global")
            mine.append(now)
            everyone.append(now)

    def reset(self) -> None:
        with self._lock:
            self._calls.clear()


model_calls = ModelRateLimiter(
    max_requests=_env_int("MODEL_RATE_LIMIT_REQUESTS", 10),
    window_seconds=_env_int("MODEL_RATE_LIMIT_WINDOW_SECONDS", 60),
    global_max_requests=_env_int("MODEL_RATE_LIMIT_GLOBAL_REQUESTS", 60),
)
rfp_runs = ModelRateLimiter(
    max_requests=_env_int("RFP_RATE_LIMIT_REQUESTS", 5),
    window_seconds=_env_int("RFP_RATE_LIMIT_WINDOW_SECONDS", 3600),
    global_max_requests=_env_int("RFP_RATE_LIMIT_GLOBAL_REQUESTS", 20),
)


def user_key(user: UserResponse) -> str:
    return str(getattr(user, "id", None) or getattr(user, "email", "") or "anonymous")


def check_rate_limit(limiter: ModelRateLimiter, scope: str, user: UserResponse) -> None:
    """Record one model-backed call for ``user`` or raise 429 (also used by the WebSocket chat)."""
    try:
        limiter.hit(scope, user_key(user))
    except RateLimited as exc:
        logger.warning("Model rate limit reached (scope=%s, limit=%s, user_id=%s, retry_after=%ss).",
                       exc.scope, exc.limit, user_key(user), exc.retry_after)
        raise HTTPException(
            status.HTTP_429_TOO_MANY_REQUESTS,
            "Has hecho demasiadas consultas al asistente en poco tiempo. Espera un momento y vuelve a intentarlo.",
            headers={"Retry-After": str(exc.retry_after)},
        ) from exc


def rate_limited(scope: str, limiter: ModelRateLimiter | None = None) -> Callable[..., UserResponse]:
    """FastAPI dependency: authenticates the caller, then counts the call before the model runs."""

    def dependency(current_user: UserResponse = Depends(get_current_user)) -> UserResponse:
        check_rate_limit(limiter or model_calls, scope, current_user)
        return current_user

    return dependency
