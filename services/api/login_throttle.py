"""Brute-force protection of POST /auth/login (OWASP A07).

Before this module the login answered every attempt, as fast as the client could
send them, so a password could be guessed online without limit. Now, after
``MAX_FAILURES`` wrong passwords for the same account within ``WINDOW_SECONDS``,
the account's login is locked for ``LOCK_SECONDS`` and answers 429 with
``Retry-After``, even when the password is right. A successful login clears the
counter.

The key is the normalised email, not the client IP: behind the HTTPS proxy every
request reaches the API from the proxy's address, and an attacker rotating IPs
would bypass an IP limit anyway. The trade-off (someone can lock a known account
for a few minutes) is accepted and documented in the OWASP report.

State is in memory: the API runs a single process (one uvicorn worker).
"""

from __future__ import annotations

import logging
import math
import os
import time
from collections.abc import Callable
from threading import Lock

MAX_FAILURES = int(os.getenv("LOGIN_MAX_FAILURES") or "5")
WINDOW_SECONDS = int(os.getenv("LOGIN_FAILURE_WINDOW_SECONDS") or "900")
LOCK_SECONDS = int(os.getenv("LOGIN_LOCK_SECONDS") or "900")

logger = logging.getLogger("api.login_throttle")


class LoginLocked(Exception):
    def __init__(self, retry_after: int):
        super().__init__(f"locked for {retry_after}s")
        self.retry_after = retry_after


class LoginThrottle:
    def __init__(
        self,
        max_failures: int = MAX_FAILURES,
        window_seconds: int = WINDOW_SECONDS,
        lock_seconds: int = LOCK_SECONDS,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self.max_failures = max_failures
        self.window_seconds = window_seconds
        self.lock_seconds = lock_seconds
        self.clock = clock
        self._failures: dict[str, list[float]] = {}
        self._locked_until: dict[str, float] = {}
        self._lock = Lock()

    @staticmethod
    def key(username: str) -> str:
        return (username or "").strip().casefold()

    def check(self, username: str) -> None:
        """Raise ``LoginLocked`` while the account is locked."""
        key, now = self.key(username), self.clock()
        with self._lock:
            until = self._locked_until.get(key)
            if until is None:
                return
            if now >= until:
                del self._locked_until[key]
                return
            raise LoginLocked(max(1, math.ceil(until - now)))

    def failure(self, username: str) -> None:
        key, now = self.key(username), self.clock()
        with self._lock:
            recent = [t for t in self._failures.get(key, []) if now - t < self.window_seconds]
            recent.append(now)
            if len(recent) >= self.max_failures:
                self._locked_until[key] = now + self.lock_seconds
                self._failures.pop(key, None)
                # The email is not logged: only that a lock happened and for how long.
                logger.warning("Login locked after %s failed attempts (%ss).", len(recent), self.lock_seconds)
            else:
                self._failures[key] = recent

    def success(self, username: str) -> None:
        key = self.key(username)
        with self._lock:
            self._failures.pop(key, None)
            self._locked_until.pop(key, None)

    def reset(self) -> None:
        with self._lock:
            self._failures.clear()
            self._locked_until.clear()


login_throttle = LoginThrottle()
