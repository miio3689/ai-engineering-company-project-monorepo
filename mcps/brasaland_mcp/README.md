# Servidor MCP de Brasaland (`mcps/brasaland_mcp`)

> Siguiendo la convención de `mcps/`, esta carpeta contiene un único servidor MCP con todo lo suyo: código, Dockerfile, realm de OAuth, scripts y esta documentación.

Expone las herramientas de la compañía (Incidents Manager e inventario) como un **servidor MCP** independiente y protegido con **OAuth 2.1**. Cualquier cliente MCP autorizado puede descubrirlas y usarlas: el agente LangGraph, otros equipos o partners.

El servidor **no reemplaza** los servicios existentes: llama a sus APIs HTTP (`/api/incidents…` y `/inventory/products`) con su propia cuenta de servicio.

| Pieza | Archivo |
|---|---|
| App ASGI: MCP Auth + FastMCP, transporte Streamable HTTP | `brasaland_mcp/server.py` |
| Tools (nombres, descripciones, esquemas) | `brasaland_mcp/tools.py` |
| Política de permisos, autorización y log de auditoría | `brasaland_mcp/security.py` |
| Códigos de error | `brasaland_mcp/errors.py` |
| Cliente de la API (timeout, cuenta de servicio, solo escribe en incidencias) | `brasaland_mcp/api_client.py` |
| Proveedor OAuth: realm de Keycloak | `keycloak/brasaland-realm.json` |
| Imagen Docker del servidor | `Dockerfile`, `requirements.txt` |
| Token para probar desde un cliente MCP | `get_token.py` |
| Generar los secretos OAuth en `services/api/.env` | `setup_secrets.py` |
| Tests | `tests/mcps/` |

## Transporte: Streamable HTTP

Se eligió **Streamable HTTP** (`/mcp`) y no stdio por cuatro motivos:

- **Clientes remotos y varios a la vez:** el servidor lo consumen el agente (desde el contenedor de la API), otros equipos, partners y MCP Playground. Con stdio, el servidor es un proceso hijo de *un* cliente local.
- **OAuth necesita HTTP:** el cliente envía un `Authorization: Bearer` en cada petición y descubre cómo obtenerlo en la Protected Resource Metadata. Un servidor stdio no tiene capa HTTP: hereda las credenciales de quien lanza el proceso y no puede autenticar a cada cliente por separado.
- **Sin sesión:** el servidor funciona en modo `stateless_http`. Cada petición se autentica por sí sola, así que no hay estado de sesión que proteger.
- **Despliegue:** corre como servicio de Docker Compose (`mcp`, puerto 8765), igual que el resto del backend.

## Autenticación: OAuth 2.1 con MCP Auth (no la auth de FastMCP)

El servidor es un **resource server**. La autenticación la resuelve [MCP Auth](https://mcp-auth.dev/) (`mcpauth` 0.2, modo `protected_resources`). No se usa la capa de auth integrada de FastMCP.

- **`GET /.well-known/oauth-protected-resource/mcp`:** es la **Protected Resource Metadata** (RFC 9728) y es pública. Indica:
  - el recurso (`MCP_RESOURCE_URL`);
  - el servidor de autorización (`http://localhost:8180/realms/brasaland`);
  - `scopes_supported` y `bearer_methods_supported`.
- **`/mcp`:** está protegido por `mcp_auth.bearer_auth_middleware("jwt", audience="brasaland-mcp", resource=…)`, que valida el JWT contra el **JWKS de Keycloak** (firma RS256, `iss`, `aud` y `exp`). **Sin un token válido no se puede ni listar las tools.**
- **Proveedor OAuth:** **Keycloak** 26 en Docker (servicio `keycloak`, puerto 8180), con el realm importado de `keycloak/brasaland-realm.json`. Los secretos de los clientes salen del entorno (`services/api/.env`), nunca del repo.

### Clientes y scopes: mínimo privilegio

| Cliente OAuth | Para qué | Scopes del token |
|---|---|---|
| `brasaland-agent` | El agente LangGraph | `incidents:read inventory:read` (no puede escribir nada) |
| `brasaland-ops` | Operaciones: gestiona tickets | `incidents:read incidents:write inventory:read` |
| `brasaland-partner` | Partner externo | `inventory:read` |

**No existe un scope `inventory:write`.** Todos los tokens llevan `aud=brasaland-mcp`: no sirven para otra API.

### Política de permisos (`security.py`)

| Recurso | Acción | Scope requerido | Tools |
|---|---|---|---|
| incidents | read | `incidents:read` | `get_incident`, `list_incidents` |
| incidents | write | `incidents:write` | `create_incident`, `update_incident_status` |
| inventory | read | `inventory:read` | `get_inventory_stock` |
| inventory | write | **ninguno: no permitido por la política** | `update_inventory_stock`, siempre rechazada |

`GovernanceMiddleware` aplica la política **antes de cada llamada**, con la identidad que validó MCP Auth.

**El inventario es de solo lectura por diseño**, no por omisión, en tres capas:
1. **Política:** no tiene acción `write`. Cualquier intento devuelve `read_only_resource` (405), **aunque el token tuviera todos los scopes**.
2. **Discovery:** la tool `update_inventory_stock` existe para que cualquier cliente vea explícitamente que esa operación está prohibida, y siempre se rechaza.
3. **Cliente de la API:** su método `write` solo admite rutas `/api/incidents`. Ni siquiera un error de programación podría escribir en `/inventory`.

## Tools (discovery)

Un cliente las ve con `tools/list`. Cada una lleva una descripción con qué hace, qué endpoint usa, el scope que exige y sus límites. Los esquemas de entrada y salida se generan de los tipos, con los **mismos campos y valores que las APIs existentes**: `Incident` de `services/api/models.py`, `IngredientRead` del inventario y los enums de `brasaland_shared.incidents`. También llevan anotaciones MCP (`readOnlyHint` y `destructiveHint`).

| Tool | Entrada | Salida | Scope |
|---|---|---|---|
| `get_incident` | `ticket_id` | `Incident` | `incidents:read` |
| `list_incidents` | `status?`, `category?`, `branch?`, `origin?` | `{total, incidents[]}` | `incidents:read` |
| `create_incident` | `title`, `description`, `category`, `origin`, `branch` (siempre nace `open`) | `Incident` | `incidents:write` |
| `update_incident_status` | `ticket_id`, `status` → **`PATCH /api/incidents/{id}/status`** (endpoint de ciclo de vida) | `Incident` | `incidents:write` |
| `get_inventory_stock` | `product?` (nombre o SKU), `product_id?` | `{products[]}` con stock total y por local | `inventory:read` |
| `update_inventory_stock` | `product_id`, `quantity` | siempre `read_only_resource` | no permitida |

**Transiciones válidas** (las del Incidents Manager):
- `open` → `in_progress` o `discarded`;
- `in_progress` → `resolved` o `discarded`;
- `resolved` y `discarded` son finales.

## Códigos de error

Hay dos capas.

**1. Transporte (HTTP, MCP Auth), antes de cualquier mensaje MCP.** Responde `401` con `WWW-Authenticate: Bearer error=…, resource_metadata="…/.well-known/oauth-protected-resource/mcp"`.

| HTTP | `error` | Cuándo |
|---|---|---|
| 401 | `missing_auth_header` | Petición sin `Authorization` |
| 401 | `invalid_token` | Token mal formado o firma inválida |
| 401 | `invalid_issuer` / `invalid_audience` / `token_expired` | Otro emisor, otra audiencia (no es para este servidor) o token caducado |

**2. Llamada a una tool.** El resultado MCP llega con `isError: true` y este JSON:

```json
{"error": {"code": "insufficient_scope", "status": 403, "message": "Esta tool requiere el scope 'incidents:write'; el token tiene ['incidents:read', 'inventory:read']."}}
```

| `code` | `status` | Cuándo |
|---|---|---|
| `insufficient_scope` | 403 | Token válido sin el scope de la tool (**autorización**) |
| `read_only_resource` | 405 | La política no permite la operación: escritura de inventario |
| `validation_error` | 422 | Argumentos fuera del esquema (p. ej. `status: "closed"`, que lista los valores válidos) o tool inexistente |
| `not_found` | 404 | El ticket o el producto no existe |
| `invalid_transition` | 409 | Cambio de estado no permitido por el ciclo de vida |
| `upstream_unavailable` | 503 | La API de incidencias o inventario está caída, o rechazó la cuenta de servicio |
| `upstream_timeout` | 504 | La API no respondió en 4 s (`UPSTREAM_TIMEOUT_SECONDS`) |
| `internal_error` | 500 | Error inesperado (se registra con su traza; al cliente nunca le llega un stack trace) |

## Log de auditoría

Cada invocación de tool, permitida o rechazada, escribe una línea JSON en el log del contenedor y en `data/mcp_runs/audit.jsonl` (fuera de Git):

```json
{"ts": "2026-11-29T00:45:15Z", "tool": "get_incident", "client_id": "brasaland-agent", "subject": "97ba84d1-…",
 "scopes": ["incidents:read", "inventory:read"], "arguments": {"ticket_id": 3},
 "outcome": "ok", "status": 200, "message": null, "duration_ms": 9.1}
```

El token nunca se registra.

## Puesta en marcha (local)

1. Genera los secretos OAuth en `services/api/.env`. Se añaden solo los que falten, y nunca se muestran:
   ```bash
   uv run python mcps/brasaland_mcp/setup_secrets.py
   ```
2. La API usa su cuenta de servicio: `AGENT_API_EMAIL` y `AGENT_API_PASSWORD`, o bien `MCP_API_EMAIL` y `MCP_API_PASSWORD`.
3. Levanta el stack:
   ```bash
   docker compose up -d --build keycloak mcp api
   ```
4. Pide un token y prueba:
   ```bash
   uv run python mcps/brasaland_mcp/get_token.py brasaland-ops --claims
   ```

## Probar con MCP Playground (Codespaces)

MCP Playground es una web pública, así que necesita una **URL pública**: `localhost` no sirve.

1. Abre el repo en **GitHub Codespaces**.
2. Ejecuta `uv run python mcps/brasaland_mcp/setup_secrets.py`.
3. Levanta el stack con `MCP_RESOURCE_URL` apuntando a la URL pública que tendrá el puerto:
   ```bash
   MCP_RESOURCE_URL=https://<codespace>-8765.app.github.dev/mcp docker compose up -d --build keycloak mcp api
   ```
4. En la pestaña **Ports**, pon el puerto **8765** en visibilidad **Public** y copia la URL reenviada.
5. Pide un token en la terminal del Codespace:
   ```bash
   uv run python mcps/brasaland_mcp/get_token.py brasaland-ops
   ```
6. En MCP Playground, conecta a `https://<codespace>-8765.app.github.dev/mcp` con transporte Streamable HTTP y la cabecera `Authorization: Bearer <token>`.
7. Ejecuta un flujo por tool:
   - `list_incidents`;
   - `create_incident`;
   - `get_incident`;
   - `update_incident_status` (`open` → `in_progress`);
   - `get_inventory_stock`;
   - y el intento de escritura `update_inventory_stock`, que debe devolver `read_only_resource` (405).
8. Repite con un token de `brasaland-partner` para ver `insufficient_scope` (403), y sin token para ver el 401.

**Por qué se pega el token a mano:** el emisor de los tokens es `http://localhost:8180`, que no es público. Por eso Playground no puede hacer el flujo de navegador contra Keycloak y el token se obtiene en la terminal (client credentials). Para un despliegue real, Keycloak tendría una URL pública y el cliente seguiría la Protected Resource Metadata.

## El agente como cliente MCP

El agente LangGraph ya **no llama al Incidents Manager ni al inventario directamente**:
- Sus nodos `lookup_incidents` y `lookup_stock` cargan las tools del servidor con `langchain-mcp-adapters` (`MultiServerMCPClient`, transporte `streamable_http`) y llaman a `get_incident`, `list_incidents` y `get_inventory_stock`. Ver `services/agent/mcp_client.py`.
- Se autentica con su propio cliente OAuth (`brasaland-agent`, client credentials), cuyo token solo es de lectura.
- El cliente HTTP directo anterior se **eliminó**: solo hay un camino, y un test lo comprueba.
- El enrutamiento entre RAG y tools no cambió: el contrato de los nodos es el mismo.
