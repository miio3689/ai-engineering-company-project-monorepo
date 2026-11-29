"""HTTP client of the MCP server towards the Brasaland API (incident and inventory managers).

* Logs in with the MCP server's service account (env), caches the token and
  logs in again on a 401. No hardcoded token.
* Every call has an explicit UPSTREAM_TIMEOUT_SECONDS budget.
* Translates API failures to the MCP error codes (errors.py).
* Inventory is read-only by design: the tools layer only ever calls ``get`` on
  /inventory paths, and ``write`` refuses any non-incident path.
"""

from __future__ import annotations

from threading import Lock
from typing import Any

import httpx

from mcps.brasaland_mcp.config import Settings
from mcps.brasaland_mcp.errors import McpToolError

UPSTREAM_TIMEOUT_SECONDS = 4.0
WRITABLE_PREFIX = "/api/incidents"  # the only API the MCP server may change


class BrasalandApi:
    def __init__(self, settings: Settings, transport: httpx.BaseTransport | None = None):
        self.settings = settings
        self._http = httpx.Client(
            base_url=settings.api_base_url, timeout=httpx.Timeout(UPSTREAM_TIMEOUT_SECONDS), transport=transport
        )
        self._token: str | None = None
        self._lock = Lock()

    def _login(self) -> str:
        if not (self.settings.api_email and self.settings.api_password):
            raise McpToolError("upstream_unavailable", "El servidor MCP no tiene configurada su cuenta de servicio de la API.")
        try:
            response = self._http.post(
                "/auth/login", data={"username": self.settings.api_email, "password": self.settings.api_password}
            )
        except httpx.TimeoutException as exc:
            raise McpToolError("upstream_timeout", "La API de Brasaland no respondió al iniciar sesión.") from exc
        except httpx.HTTPError as exc:
            raise McpToolError("upstream_unavailable", "No se pudo conectar con la API de Brasaland.") from exc
        if response.status_code != 200:
            raise McpToolError("upstream_unavailable", "La API rechazó la cuenta de servicio del servidor MCP.")
        return response.json()["access_token"]

    def _bearer(self, refresh: bool) -> str:
        with self._lock:
            if refresh or self._token is None:
                self._token = self._login()
            return self._token

    def _request(self, method: str, path: str, **kwargs: Any) -> Any:
        for attempt in (1, 2):
            headers = {"Authorization": f"Bearer {self._bearer(refresh=attempt == 2)}"}
            try:
                response = self._http.request(method, path, headers=headers, **kwargs)
            except httpx.TimeoutException as exc:
                raise McpToolError(
                    "upstream_timeout", f"La API de Brasaland no respondió en {UPSTREAM_TIMEOUT_SECONDS:g} s."
                ) from exc
            except httpx.HTTPError as exc:
                raise McpToolError("upstream_unavailable", "No se pudo conectar con la API de Brasaland.") from exc
            if response.status_code == 401 and attempt == 1:
                continue
            return self._check(response)
        raise McpToolError("upstream_unavailable", "La API rechazó la cuenta de servicio del servidor MCP.")

    @staticmethod
    def _check(response: httpx.Response) -> Any:
        if response.status_code in (200, 201):
            return response.json()
        try:
            body = response.json()
        except ValueError:
            body = {}
        if response.status_code == 404:
            raise McpToolError("not_found", str(body.get("detail") or "El recurso no existe."))
        if response.status_code in (400, 422):
            errors = body.get("errors") or []
            fields = {error.get("field") for error in errors if isinstance(error, dict)}
            message = "; ".join(f"{e.get('field')}: {e.get('message')}" for e in errors if isinstance(e, dict))
            code = "invalid_transition" if fields == {"status"} and "transición" in message else "validation_error"
            raise McpToolError(code, message or str(body.get("detail") or "Datos no válidos."))
        raise McpToolError("upstream_unavailable", f"La API de Brasaland respondió {response.status_code}.")

    # ------------------------------------------------------------ public
    def get(self, path: str, params: dict[str, Any] | None = None) -> Any:
        return self._request("GET", path, params={k: v for k, v in (params or {}).items() if v is not None})

    def write(self, method: str, path: str, payload: dict[str, Any]) -> Any:
        """POST/PATCH, only on the incident manager."""
        if method not in {"POST", "PATCH"} or not path.startswith(WRITABLE_PREFIX):
            raise McpToolError("read_only_resource", f"El servidor MCP no puede hacer {method} sobre {path}.")
        return self._request(method, path, json=payload)
