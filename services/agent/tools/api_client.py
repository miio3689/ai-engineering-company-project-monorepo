"""Read-only HTTP client the agent tools use to reach Brasaland's own API.

* Transport: HTTP to the services already built in this monorepo (incident
  manager and inventory manager), never a parallel dataset.
* Read-only: the client only exposes ``get``. Tools cannot create, update or
  delete anything; the only non-GET call is the login below, which reads no
  business data and changes none.
* Auth: both services require the same JWT as the backoffice. The agent uses
  a service account read from the environment (AGENT_API_EMAIL /
  AGENT_API_PASSWORD), logs in once, caches the token and logs in again on a
  401. No token is ever hardcoded.
* Timeout: every call has an explicit TOOL_TIMEOUT_SECONDS budget, so a slow
  or dead service never leaves the graph hanging.
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from threading import Lock
from typing import Any

import httpx

from data.process import rag as _env  # noqa: F401  loads .env and services/api/.env

TOOL_TIMEOUT_SECONDS = 4.0
DEFAULT_API_BASE_URL = "http://localhost:8000"


class ToolTimeout(Exception):
    """The service did not answer within TOOL_TIMEOUT_SECONDS."""


class ToolUnavailable(Exception):
    """The service could not be reached, rejected the credentials or failed (5xx)."""


class ToolNotFound(Exception):
    """The requested resource does not exist (404)."""


@dataclass(frozen=True)
class ApiSettings:
    base_url: str
    email: str
    password: str

    @classmethod
    def from_env(cls) -> "ApiSettings":
        return cls(
            base_url=os.getenv("AGENT_API_BASE_URL", DEFAULT_API_BASE_URL).rstrip("/"),
            email=os.getenv("AGENT_API_EMAIL", ""),
            password=os.getenv("AGENT_API_PASSWORD", ""),
        )


class ReadOnlyApiClient:
    """GET-only access to the Brasaland API with the agent's service account."""

    def __init__(self, settings: ApiSettings | None = None, transport: httpx.BaseTransport | None = None):
        self.settings = settings or ApiSettings.from_env()
        self._http = httpx.Client(
            base_url=self.settings.base_url,
            timeout=httpx.Timeout(TOOL_TIMEOUT_SECONDS),
            transport=transport,
        )
        self._token: str | None = None
        self._lock = Lock()

    # ------------------------------------------------------------- auth
    def _login(self) -> str:
        if not (self.settings.email and self.settings.password):
            raise ToolUnavailable("Faltan AGENT_API_EMAIL / AGENT_API_PASSWORD (cuenta de servicio del agente).")
        try:
            response = self._http.post(
                "/auth/login",
                data={"username": self.settings.email, "password": self.settings.password},
            )
        except httpx.TimeoutException as exc:
            raise ToolTimeout("login") from exc
        except httpx.HTTPError as exc:
            raise ToolUnavailable(f"login: {type(exc).__name__}") from exc
        if response.status_code != 200:
            raise ToolUnavailable(f"login rechazado ({response.status_code})")
        return response.json()["access_token"]

    def _bearer(self, refresh: bool = False) -> str:
        with self._lock:
            if refresh or self._token is None:
                self._token = self._login()
            return self._token

    # ------------------------------------------------------------- read
    def get(self, path: str, params: dict[str, Any] | None = None) -> Any:
        """GET `path` and return its JSON. The only data access the tools have."""
        clean_params = {key: value for key, value in (params or {}).items() if value is not None}
        for attempt in (1, 2):
            headers = {"Authorization": f"Bearer {self._bearer(refresh=attempt == 2)}"}
            try:
                response = self._http.get(path, params=clean_params, headers=headers)
            except httpx.TimeoutException as exc:
                raise ToolTimeout(path) from exc
            except httpx.HTTPError as exc:
                raise ToolUnavailable(f"{path}: {type(exc).__name__}") from exc
            if response.status_code == 401 and attempt == 1:
                continue  # expired token: log in again once
            if response.status_code == 404:
                raise ToolNotFound(path)
            if response.status_code != 200:
                raise ToolUnavailable(f"{path} respondió {response.status_code}")
            return response.json()
        raise ToolUnavailable(f"{path}: credenciales del agente rechazadas")


_client: ReadOnlyApiClient | None = None
_client_lock = Lock()


def api_client() -> ReadOnlyApiClient:
    """Shared client (one service-account token for every run)."""
    global _client
    with _client_lock:
        if _client is None:
            _client = ReadOnlyApiClient()
        return _client
