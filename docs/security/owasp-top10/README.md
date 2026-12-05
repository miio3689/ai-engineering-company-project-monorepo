# Auditoría OWASP Top 10 de Brasaland

**Fecha:** 2026-12-03

**Rama:** `feature/owasp-top10-audit`

**Entorno auditado:**
- **Código:** monorepo (`services/`, `mcps/`, `uis/`).
- **Servidor:** VPS de producción de DigitalOcean, Ubuntu 22.04, `209.38.249.211`.

**Referencia:** OWASP Top 10:2021. Es la numeración que usa el BRIEFING (§7): A02 = criptografía y TLS, A05 = configuración insegura.

Esta carpeta es la entrega de la auditoría:

| Archivo | Contenido |
| --- | --- |
| `README.md` | Este informe: alcance, línea base, hardening, matriz OWASP y correcciones |
| `evidence/01…08-*.txt` | Salidas reales de comandos y tests, antes y después |
| `repro_access_control.py` | Reproducción del ataque A01 + A07; se ejecuta igual antes y después de la corrección |
| `../../../infra/hardening/` | Scripts de hardening del servidor (00 auditoría, 01 usuario, 02 SSH, 03 firewall, 04 carpetas y HTTPS) |
| `../../../infra/caddy/Caddyfile` | Proxy HTTPS: única entrada pública |
| `../../../tests/security/` | Tests de regresión de las correcciones (se ejecutan en CI con `pytest tests`) |

---

## 1. Alcance

Componentes del BRIEFING §7 y dónde están en el repositorio:

| Componente | Ubicación | Parte |
| --- | --- | --- |
| API REST (incidencias, proveedores, inventario, usuarios, RFP, reporting, telemetría) | `services/api/` | Backend |
| Pipeline de pedidos a proveedores (RFP, aprobaciones por departamento y CEO) | `services/api/routes/rfp.py`, `data/pipelines/rfp_intake/` | Backend |
| Dashboard en tiempo real por SSE | `services/api/routes/events.py` | Backend |
| Backoffice interno (Next.js) | `uis/backoffice/` | Frontend |
| Web pública de clientes, con el formulario Brasa Points | `uis/website/` | Frontend |
| Agente de soporte de encargados (LangGraph) y chat WebSocket | `services/agent/`, `services/api/routes/agent.py` | Agente |
| Asistente RAG de formación | `data/pipelines/rag.py`, `data/process/rag.py`, `services/api/routes/knowledge.py` | Agente |
| Servidor MCP (tools de incidencias e inventario) con OAuth en Keycloak | `mcps/brasaland_mcp/` | Agente |
| Endpoints de TPV y fidelización | no existen en el repositorio (ver la nota de A01) | — |

El repositorio no contiene endpoints de TPV ni de Brasa Points. El formulario Brasa Points de la web (`uis/website/application.html:72`) solo valida en el navegador y no envía datos a ningún backend. Por eso las preguntas del BRIEFING sobre TPV y puntos se responden desde el lado del agente: el chat no puede crear pedidos ni cambiar puntos (A01, sistema agéntico).

### Metodología

1. **Línea base del servidor** con un diagnóstico de solo lectura (`infra/hardening/00-audit.sh`): usuarios, SSH, firewall, puertos, Docker y permisos.
2. **Revisión manual del código**:
   - todas las rutas (`@router.*`) y sus dependencias de autenticación y autorización;
   - política de scopes del MCP y del realm de Keycloak;
   - guardrails del agente;
   - sumideros de XSS e inyección;
   - gestión de secretos.
3. **Pruebas desde Internet** (curl/openssl desde el PC del operador) y **tests automáticos** que reproducen cada fallo crítico.
4. **Corrección y verificación:** el mismo comando o test, antes y después.

---

## 2. Línea base del servidor (ANTES)

Evidencia: [`evidence/01-vps-baseline-before.txt`](evidence/01-vps-baseline-before.txt)

| Control | Estado encontrado | Riesgo |
| --- | --- | --- |
| Usuarios | Solo `root`; se operaba y desplegaba como root | Cualquier error u intrusión tiene privilegios totales |
| SSH | `permitrootlogin yes`, `passwordauthentication yes` | Fuerza bruta de contraseñas directamente contra root |
| Firewall | UFW `inactive` | Ningún filtrado en el host |
| Puertos públicos | 22, **3000, 3001, 8000** en `0.0.0.0` y `[::]` (docker-proxy) | API y webs expuestas sin proxy |
| Transporte | Solo HTTP por IP | JWT y contraseñas viajaban en claro |
| `/docs` de la API | Público (`http://209.38.249.211:8000/docs` → 200) | Mapa completo de la API para un atacante |
| Archivos | Código, `.env` y `services/api/auth.json` juntos en `/root/…`; `auth.json` con permisos **644** | Hashes de usuarios legibles por cualquier usuario del sistema |

---

## 3. Hardening del servidor (DESPUÉS)

Scripts en [`infra/hardening/`](../../../infra/hardening/). Se ejecutaron en el VPS en este orden y se comprobó cada paso antes del siguiente.

| # | Script | Qué hace | Evidencia |
| --- | --- | --- | --- |
| 1 | `01-create-admin-user.sh` | Usuario de operación `brasaland` con `sudo`, fuera del grupo `docker` (pertenecer a ese grupo equivale a root sin contraseña); `~/.ssh` 700 y `authorized_keys` 600 con una clave ed25519 protegida por passphrase | [`02-admin-user-created.txt`](evidence/02-admin-user-created.txt) |
| 2 | `02-harden-ssh.sh` | `PermitRootLogin no`, `PasswordAuthentication no`, `KbdInteractiveAuthentication no`, `AuthenticationMethods publickey`, `AllowUsers brasaland`, `MaxAuthTries 3`, `X11Forwarding no`. Antes de recargar valida con `sshd -t` y se niega a ejecutarse si el usuario no tiene clave autorizada | [`03-ssh-hardening.txt`](evidence/03-ssh-hardening.txt) |
| 3 | `03-firewall.sh` | UFW: `deny` entrante por defecto; solo `22/tcp` (con `limit`), `80/tcp` y `443/tcp` | [`04-firewall-and-audit-after.txt`](evidence/04-firewall-and-audit-after.txt) |
| 4 | `04-app-layout.sh` + `docker-compose*.yml` + `Caddyfile` | Separa código, secretos y logs; publica los puertos de Docker solo en `127.0.0.1`; deja el proxy HTTPS como única entrada | [`05-https-and-closed-ports.txt`](evidence/05-https-and-closed-ports.txt), [`06-vps-audit-final.txt`](evidence/06-vps-audit-final.txt) |

### Separación de carpetas y permisos

| Ruta | Contenido | Propietario | Permisos |
| --- | --- | --- | --- |
| `/srv/brasaland/app` | Código (clon git) | `brasaland:brasaland` | 750 |
| `/etc/brasaland/` | Configuración sensible | `root:root` | 700 |
| `/etc/brasaland/brasaland.env` | Secretos (JWT, base de datos, claves) | `root:root` | 600 |
| `/srv/brasaland/app/services/api/{auth,incidents,suppliers}.json` | Datos TinyDB | `root:root` | 600 |
| `/var/log/brasaland/caddy` | Logs de acceso del proxy | `root:brasaland` | 750 |

El operador actualiza el código sin `sudo`, pero no puede leer los secretos ni modificar los logs. Docker se usa con `sudo brasaland-compose …`, que queda registrado en `/var/log/auth.log`.

### Red: solo HTTPS, SSH y tiempo real

Docker publica los puertos con sus propias reglas de iptables y **se salta UFW**. Por eso el firewall, por sí solo, no cerraba 3000, 3001 y 8000, como muestra [`04-firewall-and-audit-after.txt`](evidence/04-firewall-and-audit-after.txt). La corrección está en `docker-compose.yml`: todos los servicios se publican en `127.0.0.1`. En `docker-compose.prod.yml`, Caddy es la única entrada pública:

| Entrada pública | Destino interno |
| --- | --- |
| `https://209-38-249-211.sslip.io` | website (`uis:5174`) |
| `https://backoffice.209-38-249-211.sslip.io` | backoffice (`uis:3000`) |
| `https://api.209-38-249-211.sslip.io` | API, SSE y WebSocket (`api:8000`, sin búfer: `flush_interval -1`) |

Resultado de las pruebas desde Internet ([`05-https-and-closed-ports.txt`](evidence/05-https-and-closed-ports.txt)):

- **Puertos cerrados:** 3000, 3001, 8000, 6379 (Redis), 6333 (Qdrant), 8180 (Keycloak), 8765 (MCP) y 5555 (Flower) dan *sin conexión*.
- **Escuchan en `0.0.0.0`:** solo 22, 80 y 443 ([`06-vps-audit-final.txt`](evidence/06-vps-audit-final.txt)).
- **Certificado:** Let's Encrypt válido; `http://` responde `308` hacia `https://`.
- **Cabeceras:** HSTS, `X-Content-Type-Options`, `X-Frame-Options: DENY`, `Referrer-Policy` y `Permissions-Policy`; sin `Server` ni `X-Powered-By`.
- **API:** `/docs` y `/openapi.json` dan `404` en público.
- **Logs:** los de acceso borran `?token=` de la URL, así que ningún JWT acaba en disco.
- **CORS:** solo los orígenes HTTPS propios; un origen ajeno recibe `400`.
- **Comprobación funcional:** el inicio de sesión en el backoffice por HTTPS funciona desde un navegador externo.

---

## 4. Matriz OWASP Top 10 por componente

Leyenda:
- **Aplica**: hay riesgo real en el componente.
- **Mitigado**: aplica, pero ya hay controles adecuados.
- **Corregido**: era una vulnerabilidad y se ha corregido en esta auditoría.
- **No aplica**: el componente no tiene la superficie de esa categoría.

Severidad de lo encontrado: 🔴 crítica · 🟠 alta · 🟡 media · ⚪ baja/informativa.

### A01 · Broken Access Control

| Parte | Estado | Evidencia |
| --- | --- | --- |
| Backend | 🔴 **Corregido** | Ver el detalle debajo de la tabla. |
| Frontend | Mitigado ⚪ | La autorización real está en la API. `components/auth-guard.tsx` solo oculta pantallas, y un usuario `user` que pulse una acción privilegiada recibe el 403 de la API. |
| Agente | Mitigado | Ver el detalle debajo de la tabla. |

**Backend (corregido).**
- **El fallo:** `POST /users` (`services/api/routes/users.py:25`) es público y crea cuentas con rol `user`, pero casi todas las rutas comprobaban solo «tiene un JWT», sin mirar el rol. Un desconocido que se registraba podía:
  - borrar proveedores (`routes/suppliers.py:96`);
  - cambiarles la tarifa o el estado (`:63`, `:81`);
  - listar los correos y roles de todas las cuentas (`routes/users.py:63`) o leer cualquiera (`:70`);
  - registrar la decisión de la **CEO** y de cualquier departamento en el pipeline de RFP (`routes/rfp.py:285`);
  - crear productos y movimientos de stock (`routes/inventory.py:206`, `:297`, `:339`);
  - lanzar el pipeline de reporting (`services/reporting/router.py:77`).
- **La corrección:** la dependencia `require_roles` (`services/api/auth_security.py:79`) y la política siguiente:
  - `user`: solo lectura;
  - `manager`: escrituras operativas;
  - `admin`: gestión de usuarios, borrado de proveedores y decisión de la CEO.
- **Evidencia:** [`07-a01-a07-before-after.txt`](evidence/07-a01-a07-before-after.txt) (`DELETE /suppliers/1` pasa de 204 a **403**; `GET /users` pasa de 200 con 2 cuentas expuestas a **403**) y `tests/security/test_owasp_access_control.py` (6 tests de A01).

**Agente (mitigado).** A las preguntas del BRIEFING:
- **¿Tools de escritura en el MCP frente a inventario de solo lectura?** El cliente `brasaland-agent` solo recibe `incidents:read inventory:read` (`mcps/brasaland_mcp/keycloak/brasaland-realm.json:73`). La política del servidor no tiene acción `write` para inventario (`mcps/brasaland_mcp/security.py:43-45`), así que `update_inventory_stock` (`tools.py:179`) se rechaza siempre con `read_only_resource`, sea cual sea el token. Además, `PUT /inventory/products/{id}/stock` responde siempre 403 (`routes/inventory.py:427`).
- **¿Puede el chat lanzar pedidos o cambiar Brasa Points?** No. Las únicas tools del agente son de lectura (`services/agent/tools/incidents.py`, `inventory.py`), y los pedidos (`/inventory/orders/*`) ahora exigen `manager`, un JWT que el agente no tiene.
- **¿Hay una sesión de chat ajena?** El WebSocket comprueba que la sesión sea del usuario (`routes/agent.py:168`; cierres 4403/4404).

### A02 · Cryptographic Failures

| Parte | Estado | Evidencia |
| --- | --- | --- |
| Backend | 🔴 **Corregido** (TLS) · Mitigado (resto) | Ver el detalle debajo de la tabla. |
| Frontend | Aplica 🟡 | Ver el detalle debajo de la tabla. |
| Agente | Mitigado | Ver el detalle debajo de la tabla. |

**Backend.**
- **Corregido:** las credenciales y los JWT viajaban por HTTP en claro. Ahora todo pasa por HTTPS con HSTS ([`05`](evidence/05-https-and-closed-ports.txt)).
- **Ya estaba bien:**
  - contraseñas con bcrypt (`services/api/services_auth.py:111`);
  - tokens de restablecimiento guardados como SHA-256 (`:125`) y comparados con `compare_digest`;
  - JWT HS256 con un secreto obligatorio de al menos 32 caracteres (`auth_security.py:16-21`);
  - `.env` ignorado por git (`.gitignore:9`);
  - `git grep` de patrones de claves (`sk-`, `AKIA`, `re_`, claves privadas) sin resultados en archivos versionados;
  - en el VPS, los secretos están en `/etc/brasaland/brasaland.env` (600, root).

**Frontend (aplica, media).** El JWT se guarda en `localStorage` (`uis/backoffice/hooks/use-auth-form.ts:79`), así que un XSS podría robarlo. Lo mitigan:
- que no hay `dangerouslySetInnerHTML` ni `innerHTML` con datos de usuario en el backoffice (el `innerHTML` de `uis/website/public/alidation.js:281` solo usa textos fijos de traducción);
- la caducidad de 30 minutos;
- que el WebSocket envía el token en el primer frame y no en la URL.

Mejora recomendada: cookie `HttpOnly` + `SameSite`, que exige cambios en la API y en el backoffice (Hito 3, zona protegida).

**Agente (mitigado).**
- `LLM_API_KEY` y los secretos OAuth solo se leen del entorno (`data/process/rag.py:88`, `mcps/brasaland_mcp/config.py`). `setup_secrets.py` los genera sin imprimirlos.
- Las credenciales de TPV y los tokens de pago no existen en el repositorio.

### A03 · Injection (incluye prompt injection)

| Parte | Estado | Evidencia |
| --- | --- | --- |
| Backend | Mitigado | Ver el detalle debajo de la tabla. |
| Frontend | Mitigado | React escapa por defecto y no hay `dangerouslySetInnerHTML` en `uis/backoffice`. La web usa `textContent` en los campos y el único `innerHTML` contiene textos fijos. |
| Agente | Aplica · Mitigado 🟡 | Ver el detalle debajo de la tabla. |

**Backend (mitigado).**
- SQL mediante el ORM de SQLModel/SQLAlchemy en inventario y en la base de datos de RFP, y TinyDB sin consultas en texto.
- Los únicos SQL con f-string usan identificadores constantes, nunca entrada de usuario: `data/pipelines/rfp_intake/store.py:69` (migración de columnas) y `services/api/benchmark_endpoints.py:141`.
- `subprocess.run` recibe una lista de argumentos sin `shell=True` (`services/async_tasks/pipeline_tasks.py:65`).
- Pydantic valida todos los cuerpos de las peticiones.

**Agente (aplica, mitigado).** Hay varias capas contra prompt injection:
1. `services/agent/guardrails/input_guard.py` detecta intentos de cambiar o revelar instrucciones y la extracción gradual.
2. `data/pipelines/prompt_safety.py` envuelve manuales, tickets y datos de tools en delimitadores de DATOS y escapa esos delimitadores (`:83`, `:122`), de modo que un ticket o un documento no puede pasar por instrucción.
3. El router del modelo hace una segunda clasificación (`nodes.py:184`).
4. `output_guard.py` revisa la respuesta.

Los casos de prueba están en `tests/pipelines/test_guardrails.py`. Riesgo residual: ningún filtro de prompt injection es completo, así que la defensa real es que el agente **no tiene ninguna acción de escritura** (A01).

### A04 · Insecure Design

| Parte | Estado | Evidencia |
| --- | --- | --- |
| Backend | 🔴 **Corregido** | Ver el detalle debajo de la tabla. |
| Frontend | Aplica ⚪ | El backoffice interno ofrece `/register` a cualquiera. Tras la corrección de A01, esa cuenta queda en solo lectura. Recomendado: registro por invitación. |
| Agente | Mitigado | Ver el detalle debajo de la tabla. |

**Backend (corregido).**
- **El fallo de diseño:** la cuenta pública y la cuenta de empleado eran la misma cosa (no había modelo de roles).
- **Ahora:** roles explícitos, que solo un admin concede (`PUT /users/{id}`, `promote_admin.py`), y bloqueo de login (A07).
- **Además:** el stock no se edita directamente, solo mediante órdenes (regla de negocio en `routes/inventory.py:427`).

**Agente (mitigado).**
- Las acciones irreversibles nunca las ejecuta el agente. En RFP, la aprobación humana es un punto de interrupción de LangGraph y ahora además exige un rol (A01).
- El MCP aplica el mínimo privilegio con una tabla de política y no por convención (`security.py:43`).

### A05 · Security Misconfiguration

| Parte | Estado | Evidencia |
| --- | --- | --- |
| Backend | 🔴 **Corregido** | Ver el detalle debajo de la tabla. |
| Frontend | Aplica 🟡 | `next dev` y `vite` (servidores de desarrollo) siguen sirviendo en producción (`docker-compose.yml`, comando de `uis`; limitación ya anotada en `infra/DEPLOY.md`). Ahora quedan detrás del proxy y con cabeceras de seguridad. Pendiente: builds de producción y una CSP. |
| Agente | 🔴 **Corregido** (exposición) · Aplica 🟡 | Ver el detalle debajo de la tabla. |

**Backend (corregido).**
- **El fallo:** puertos de Docker publicados en `0.0.0.0` que se saltaban UFW; `/docs` público; UFW inactivo; SSH de root con contraseña.
- **Ahora:** todo en `127.0.0.1`, proxy único, `/docs` 404, cabeceras de seguridad y CORS cerrado a los orígenes HTTPS propios (`services/api/app/main.py:101`, `allow_credentials=False`). Evidencia en [`05`](evidence/05-https-and-closed-ports.txt) y [`06`](evidence/06-vps-audit-final.txt).

**Agente.**
- **Corregido (exposición):** los puertos 8765 (MCP), 8180 (admin de Keycloak), 6379 (Redis) y 6333 (Qdrant) estaban en `0.0.0.0` en `docker-compose.yml` y ahora están en `127.0.0.1` (evidencia [`05`](evidence/05-https-and-closed-ports.txt)).
- **MCP sin autenticación:** no aplica. Exige un JWT de Keycloak con audience `brasaland-mcp` (`mcps/brasaland_mcp/server.py:90-100`); solo es pública la metadata OAuth.
- **Canal SSE de depuración:** no existe. `/events/stream` exige JWT (`routes/events.py:154`).
- **Pendiente (media):** Keycloak arranca en modo `start-dev` (`docker-compose.yml:48`) y el MCP usa `show_error_details=True` (`server.py:96`). No están desplegados en el VPS, pero deben cambiarse antes de llevarlos a producción.

### A06 · Vulnerable and Outdated Components

| Parte | Estado | Evidencia |
| --- | --- | --- |
| Backend | Aplica 🟡 | Ver el detalle debajo de la tabla. |
| Frontend | Aplica ⚪ | `next 16.3.0` y `react 19.2.8` son recientes y `package-lock.json` está versionado. `uis/website` no tiene lockfile, así que sus versiones no son reproducibles. |
| Agente | Aplica ⚪ | Las imágenes `keycloak:26.7.5`, `qdrant:v1.20.2` y `caddy:2.10-alpine` están fijadas por versión, pero no por digest. |

**Backend (aplica, media).**
- Las dependencias de Python están fijadas en `uv.lock` y CI usa `uv sync --locked`.
- El VPS tenía **31 actualizaciones pendientes y «System restart required»** (evidencia [`03`](evidence/03-ssh-hardening.txt), banner de login).
- El análisis automático de CVE (`pip-audit` / `npm audit`) no se ejecutó en esta auditoría. Queda como tarea de la sección 6.

### A07 · Identification and Authentication Failures

| Parte | Estado | Evidencia |
| --- | --- | --- |
| Backend | 🔴 **Corregido** | Ver el detalle debajo de la tabla. |
| Frontend | Mitigado | Ver el detalle debajo de la tabla. |
| Agente | Mitigado | El WebSocket del chat rechaza con 4401 antes de cualquier evento si falta un JWT válido (`routes/agent.py:193`). El agente se autentica en el MCP con client credentials OAuth 2.1 y un token cacheado de vida corta (`services/agent/mcp_client.py`). |

**Backend (corregido).**
- **Servidor:** SSH ya no acepta contraseñas ni root ([`03`](evidence/03-ssh-hardening.txt)).
- **API:** `POST /auth/login` (`routes/auth.py:78`) aceptaba intentos ilimitados. Ahora `services/api/login_throttle.py` bloquea la cuenta 15 minutos tras 5 fallos en 15 minutos: responde **429** con `Retry-After`, incluso con la contraseña correcta, y el contador se reinicia con un login correcto.
- **Evidencia:** [`07`](evidence/07-a01-a07-before-after.txt) (`[401×6] → 200` pasa a `[401×5, 429] → 429`) y 4 tests en `tests/security/`.
- **Ya estaba bien:** JWT con `exp` de 30 minutos e invalidado si el usuario se recrea (`user_created_at`), y mensajes genéricos en el login y en `forgot-password` que no permiten enumerar cuentas.

**Frontend (mitigado).** Ante un 401 se borra el token y se redirige al login (`services/api-client.ts:61`). El cierre de sesión borra el token (`backoffice-navigation.tsx:31`).

### A08 · Software and Data Integrity Failures

| Parte | Estado | Evidencia |
| --- | --- | --- |
| Backend | Mitigado ⚪ | Lockfile con hashes (`uv.lock`) e instalación `--locked` en CI. Las imágenes base se construyen desde Docker Hub oficial. No se deserializa nada no fiable (sin `pickle` ni `yaml.load`). |
| Frontend | Aplica ⚪ | La web no tiene lockfile (`uis/website/package.json`) y los paquetes se instalan con `npm install` al construir la imagen. |
| Agente | Mitigado ⚪ | La memoria del agente solo guarda propuestas que el usuario confirma. El estado de LangGraph usa el serializador JSON. Los documentos RAG se indexan desde `docs/company-knowledge-base`, versionado en git. |

### A09 · Security Logging and Monitoring Failures

| Parte | Estado | Evidencia |
| --- | --- | --- |
| Backend | Corregido 🟡 · Aplica | Ver el detalle debajo de la tabla. |
| Frontend | No aplica | El registro de seguridad corresponde al servidor. La telemetría del navegador (`routes/telemetry.py:51`) es de producto, sin datos de autenticación. |
| Agente | Mitigado | El MCP escribe una línea de auditoría por cada llamada a una tool: tool, cliente, scopes, resultado y duración (`mcps/brasaland_mcp/security.py`, `MCP_AUDIT_LOG`). Los guardrails registran cada bloqueo y redirección (`services/agent/guardrails/events.py`, `GET /agent/guardrails/summary`). |

**Backend (corregido parcialmente).**
- **Antes:** un 403 de rol no existía y un ataque de fuerza bruta no dejaba rastro.
- **Ahora:** cada acceso denegado se registra (`api.access_control`, con usuario y rol, `auth_security.py:86`) y también cada bloqueo de login (`api.login_throttle`, sin el correo). Caddy guarda logs de acceso en `/var/log/brasaland/caddy` sin tokens. Cada uso de `sudo` queda en `/var/log/auth.log`.
- **Pendiente:** alertas, es decir, que alguien reciba un aviso ante un pico de 403 o 429.

### A10 · Server-Side Request Forgery

| Parte | Estado | Evidencia |
| --- | --- | --- |
| Backend | No aplica | Ninguna ruta descarga una URL indicada por el usuario. Los RFP se suben como archivo y se procesan en local (`routes/rfp.py:95`). |
| Frontend | No aplica | No hay renderizado en el servidor que pida URLs elegidas por el usuario. |
| Agente | Mitigado | Las tools del MCP llaman solo a una URL base fija (`MCP_API_BASE_URL`) y `api_client.write` solo permite `POST` y `PATCH` sobre `/api/incidents` (`mcps/brasaland_mcp/api_client.py:22`, `:92-95`). El agente no tiene una tool de navegación web ni de «fetch URL». |

---

## 5. Vulnerabilidades críticas corregidas

| # | Categoría | Vulnerabilidad | Corrección | Evidencia reproducible |
| --- | --- | --- | --- | --- |
| C1 | A05 / A02 | API, webs, Redis, Qdrant, Keycloak, MCP y Flower publicados en `0.0.0.0` (Docker se salta UFW); todo por HTTP; `/docs` público | Puertos en `127.0.0.1` (`docker-compose.yml`); Caddy con HTTPS, HSTS, cabeceras y `/docs` cerrado (`docker-compose.prod.yml`, `infra/caddy/Caddyfile`) | `curl http://209.38.249.211:{3000,3001,8000,6379,…}` daba 200 y ahora no conecta; certificado Let's Encrypt; `308` a HTTPS → [`05`](evidence/05-https-and-closed-ports.txt) |
| C2 | A07 / A05 | SSH de root con contraseña; sin firewall; sin usuario de operación | `infra/hardening/01-03` | `ssh root@…` → `Permission denied (publickey)`; `sshd -T` antes y después → [`03`](evidence/03-ssh-hardening.txt), [`04`](evidence/04-firewall-and-audit-after.txt) |
| C3 | A01 / A04 | Cualquier cuenta autoregistrada borraba proveedores, cambiaba tarifas, listaba usuarios y aprobaba como CEO | `require_roles` + política user/manager/admin (`services/api/auth_security.py:79`) en suppliers, users, inventory, rfp y reporting | `repro_access_control.py` antes y después → [`07`](evidence/07-a01-a07-before-after.txt); `uv run pytest tests/security -v` |
| C4 | A07 | Login sin límite de intentos | `services/api/login_throttle.py`, usado en `routes/auth.py:78` | Mismo script: el 6.º intento da 429 → [`07`](evidence/07-a01-a07-before-after.txt); en el VPS desde Internet: `401×6` pasa a `401×5, 429` con `Retry-After: 900` → [`08`](evidence/08-vps-login-lock.txt); 4 tests en `tests/security/` |
| C5 | A02 / A05 | `auth.json` (hashes de usuarios) con permisos 644 y mezclado con código y `.env` | `04-app-layout.sh`: datos 600 root, secretos en `/etc/brasaland` (700/600), logs aparte | `ls -l` antes (644) y después (600) → [`06`](evidence/06-vps-audit-final.txt) |

### Impacto de la corrección A01 en el uso diario

Las cuentas creadas desde `/register` quedan en **solo lectura**. Para que un encargado vuelva a gestionar proveedores, inventario o aprobaciones, un admin le asigna el rol `manager` con `PUT /users/{id}` `{"role": "manager"}`. Para el primer admin se usa `services/api/promote_admin.py` en el servidor.

---

## 6. Riesgos pendientes (no críticos)

| Prioridad | Riesgo | Recomendación |
| --- | --- | --- |
| 🟠 Alta | 31 paquetes del SO sin actualizar y reinicio pendiente en el VPS | `sudo apt update && sudo apt upgrade -y && sudo reboot`; activar `unattended-upgrades` |
| 🟡 Media | Servidores de desarrollo (`next dev`, `vite`) en producción; contenedores como root | Builds de producción y `USER` sin privilegios en los Dockerfile |
| 🟡 Media | JWT en `localStorage` | Cookie `HttpOnly; Secure; SameSite=Strict` (requiere cambiar el backoffice, Hito 3) |
| 🟡 Media | Keycloak en `start-dev` y MCP con `show_error_details=True` | `start` con hostname HTTPS y detalles de error desactivados antes de desplegarlos |
| 🟡 Media | Sin análisis automático de CVE | `uv run pip-audit` y `npm audit --omit=dev` en CI |
| 🟡 Media | Sin alertas sobre los logs de seguridad | Alerta ante picos de 403, 429 y fallos de SSH (por ejemplo, fail2ban o un cron que avise) |
| ⚪ Baja | El bloqueo de login por cuenta permite bloquear 15 minutos una cuenta conocida | Aceptado: es preferible a la fuerza bruta. Revisar si se observa abuso |
| ⚪ Baja | El backoffice interno ofrece registro público | Registro por invitación o desactivarlo en producción |
| ⚪ Baja | La copia antigua `/root/ai-engineering-company-project-monorepo` sigue en el VPS (parada; `/root` es 700) | Borrarla cuando se confirme que la nueva instalación es estable |

---

## 7. Cómo reproducir

```sh
# Tests de las correcciones (también en CI: pytest tests)
uv run pytest tests/security -v

# Ataque A01 + A07 antes y después (desde la raíz de cada checkout)
PYTHONPATH=. uv run python docs/security/owasp-top10/repro_access_control.py

# Desde cualquier PC: superficie pública del VPS
for p in 3000 3001 8000 6379 6333 8180 8765 5555; do curl -s -o /dev/null -m 6 -w "$p %{http_code}\n" http://209.38.249.211:$p/; done
curl -sI https://backoffice.209-38-249-211.sslip.io/
curl -s -o /dev/null -w "%{http_code}\n" https://api.209-38-249-211.sslip.io/docs

# En el VPS: estado de usuarios, SSH, firewall, puertos y permisos
sudo bash ~/hardening/00-audit.sh
```
