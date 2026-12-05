# Brasaland - Project Progress

## Current status

Hito 4 is being implemented on top of the existing Brasaland monorepo.

The Hito 3 Talent Pipeline Tracker now lives under `uis/backoffice/`, separate from root-level backend services.

The initial directory structure for Hito 4 is being prepared.

Target directories:

```text
.agents/rules/
.agents/skills/
memory-bank/
uis/website/
uis/backoffice/
services/
```

The existing Hito 3 application remains at:

```text
uis/backoffice/
```

and should not be replaced.

## Completed before Hito 4

### Hito 1

The project contains the initial public web work, including the existing HTML/CSS/JavaScript files.

### Hito 2

The TypeScript/Vite Data Lab is working under `uis/backoffice/data-lab/`.

Validated operations include:

- `npm install`
- `npm run build`
- `npm run dev`

### Hito 3

The Talent Pipeline Tracker Next.js application is working under:

```text
uis/backoffice/
```

Validated operations include:

- typecheck
- lint
- build
- development server
- candidate listing and filters
- candidate detail
- candidate editing
- status and stage updates
- candidate notes

## Hito 4 next steps

1. Ensure the Hito 4 directory structure exists.
2. Create `CONTEXT.md` at the repository root from `CONTEXT-brasaland-briefing.md`.
3. Review the existing repository structure and relevant README files before implementing new applications.
4. Complete and verify the memory bank.
5. Create root `AGENTS.md`.
6. Add at least one scoped rule under `.agents/rules/`.
7. Add at least one reusable skill under `.agents/skills/` with explicit acceptance criteria.
8. Initialize and implement `uis/website`.
9. Continue validating the existing Talent Pipeline Tracker under `uis/backoffice`.
10. Add backend services under `services` according to the repository/template conventions.
11. Run the required validation checks.
12. Review the Git diff and repository status.
13. Commit and push the completed Hito 4 work.
14. Open the required pull request and notify the tech lead.

## Working principle

Hito 4 should extend the current monorepo. Existing milestones should be preserved unless a change is explicitly required by the new milestone.

## AUTH-02 - Account profile and logout

- Added protected `/account/profile`, using the existing unchanged guard.
  `GET /auth/me` loads read-only email and linked name/phone/address through the
  shared Bearer API client. `PUT /profiles/me` sends only editable fields and
  displays the returned profile immediately, with saving/success/error states.
- Added client-side name validation, optional-field clearing as `null`, reset
  to the last saved values, abortable account loading and load retry.
  Accounts with `profile: null` explicitly explain that the API only updates
  existing profiles; no unsupported creation request is made.
- Added shared internal navigation with profile access and logout. Logout
  removes the token, notifies the existing guard via its storage subscription
  and replaces the document with `/login`, discarding the in-memory router
  cache. Storage failures are explicit and do not claim successful logout.
- Chromium against the real API and production build verified profile/email
  loading, authenticated PUT payload/header, immediate name update, persistence
  after reload, clearing optional fields, validation/reset, readable simulated
  load/save failures and retry, missing profile, and centralized PUT 401 logout.
- Verified direct anonymous profile access redirects without requesting account
  data. Logout removes localStorage token and navigates to login; browser Back
  re-enters the unchanged guard and returns to login, with frame-level checks
  confirming no visible cached profile field without a token.
- Responsive layouts pass at 375/768/1280px. Authenticated mobile Lighthouse:
  performance 99, accessibility 100. Fifteen automated authentication/account
  regression tests, typecheck, targeted ESLint, production build and diff checks
  pass. Tests used isolated users; existing user storage was not modified.
- Guard, Website, Data Lab, backend and business pages remain unchanged.
  No commit made.

## AUTH-02 - Client-side route protection

- Added a single client guard in the existing root layout, without moving or
  changing business pages. Only `/login` and `/register` are public; `/`,
  `/incidents`, `/suppliers`, candidate details and other internal paths require
  a non-empty localStorage token.
- SSR/hydration display a checking state rather than protected UI. Missing
  tokens trigger `router.replace("/login")`; blocked storage shows an explicit
  error. Route changes, storage events, focus and page restoration recheck the
  session. No Next.js middleware or backend changes.
- Chromium checks against the production build passed: direct anonymous access
  to the three main routes, candidate detail and an unknown internal path
  redirects without displaying protected content; login/register remain public
  with and without tokens; JavaScript-disabled pages show only the checking
  state; blocked storage, cross-tab logout and same-tab logout followed by
  focus/navigation are handled.
- Real API registration/login produced a valid token verified by `/auth/me`.
  Incidents rendered normally and suppliers loaded all 15 existing rows.
  The root still encounters the existing `/records` 404 from the real API.
  Separate read-only candidate fixtures, added only to the test process,
  confirmed normal authenticated Tracker listing/detail and no visible
  candidate data before anonymous redirects. No repository backend was changed.
- Verified the unchanged public website `/` and `/application.html`: HTTP 200,
  visible content without a token, no guard and no redirect.
- Eleven existing authentication regression tests, typecheck, targeted ESLint,
  production build and diff checks pass. Website, Data Lab and business page
  files remain unchanged. Test servers stopped and isolated test data removed.
- This is a browser UI guard, not server-side authorization: existing Next.js
  server components still execute/serialize normally and API authentication
  remains responsible for protecting data.
- No commit made.

## AUTH-02 - Backoffice authentication flows

- Added `/login` and `/register` following the existing page/component/hook/
  service/types structure. Login uses OAuth form data (`username=email`);
  registration uses public JSON and automatically logs in after creation.
- Successful authentication stores the returned token under `access_token` in
  browser localStorage and navigates to `/`. Registration errors appear beside
  their fields, including duplicate email (409), FastAPI validation (422), and
  the name required when phone/address are supplied.
- Centralized existing candidate, supplier and incident requests through
  `services/api-client.ts`: reads the browser token per request, sends Bearer
  authorization, and clears storage/navigates to `/login` on protected 401.
  Public authentication failures stay on the form.
- Chromium verification against the real API and production frontend passed:
  registration with/without optional profile, automatic login and exact stored
  token, `/auth/me` profile confirmation, manual storage logout and subsequent
  login, incorrect credentials, duplicate email field error, existing 15-row
  supplier listing with Bearer header, and a genuinely expired signed JWT
  clearing the token and redirecting. Also checked simulated 422 field errors
  and automatic-login failure after successful registration.
- Verified validation focus, reset, and 375/768/1280px layouts without overflow.
  Eleven automated regression tests, typecheck, targeted ESLint and production
  build pass. Isolated mobile Lighthouse scores: login 99 performance/100
  accessibility; register 98 performance/100 accessibility.
- Existing limitation remains: `services/api` has no `/records` endpoint.
  Navigation to `/` succeeds, but the Tracker cannot load its candidate data
  from this API. Existing server components cannot read browser localStorage;
  their loading model was not changed.
- Used an isolated authentication test database, not the existing user store.
  No route guards, website/Data Lab changes, backend changes, or commit.

## AUTH-03 - Restablecimiento y cambio de contraseña

- Backend: restablecimiento por email con tokens aleatorios almacenados como
  hash SHA-256, caducidad configurable, un solo uso e invalidación de tokens
  previos. `POST /auth/forgot-password` siempre responde `200`; los endpoints
  de reset y cambio de contraseña responden `400` ante token inválido/usado o
  contraseña actual incorrecta, respectivamente.
- Frontend: vistas `/forgot-password`, `/reset-password` y
  `/account/change-password`; enlace de recuperación en login y rutas públicas
  incluidas en el guard. Un `400` al cambiar la contraseña muestra el error y
  conserva la sesión.
- Validaciones reportadas: 41 pruebas de backend y 18 de frontend, build, lint
  y typecheck superados.
- La desarrolladora completó y verificó la prueba real de extremo a extremo
  con Resend: email recibido con enlace correcto, cambio de contraseña,
  rechazo al reutilizar el enlace y respuesta `400` al cambiar la contraseña
  desde la cuenta sin cerrar la sesión.
- Limitaciones conocidas: la API todavía devuelve `404` en `/records`, previo
  a este trabajo; el token de reset viaja en la URL y puede quedar en el
  historial del navegador; Resend en modo de pruebas solo entrega al email de
  la cuenta propietaria.

## Gestor de Incidencias Centralizado

- Modelo `Incident` con ID, campos de incidencia y timestamps automáticos.
  Cinco endpoints autenticados: `POST /api/incidents`, `GET /api/incidents`,
  `GET /api/incidents/summary`, `GET /api/incidents/{id}` y
  `PATCH /api/incidents/{id}/status`. La
  conversión de validación a `400` está acotada al router de incidencias;
  login y registro mantienen sus respuestas `422`.
- `packages/shared/python/brasaland_shared` contiene la validación compartida
  y las reglas de transformación. `scripts/analyze.py` conserva su interfaz
  pública como fachada compatible.
- `scripts/seed_incidents.py` carga el CSV en TinyDB e implementa idempotencia
  con `incident_id` en una tabla auxiliar, sin añadir esa clave al modelo.
- El seed fue verificado por la desarrolladora con el CSV real: 96 registros
  (open 32, resolved 50, discarded 14; customer_complaint 48, supply_issue 22,
  equipment_failure 17, staff_issue 9). La segunda ejecución no duplicó
  registros.
- Backoffice: formulario en `/incidents/register`, listado y cambio de estado
  en `/incidents/list`, y métricas en `/incidents/summary`. La desarrolladora
  verificó manualmente el frontend en el navegador de Codespaces; en esta
  sesión no fue posible ejecutar Chromium.
- Validaciones registradas: 70 pruebas de backend en total (41 previas más las
  nuevas), 18 pruebas de `test:auth`, typecheck, lint sin avisos y build.
- Limitaciones conocidas: la página `/` sigue recibiendo el `404` preexistente
  de `/records`; TinyDB no coordina escrituras entre procesos, por lo que el
  seed debe ejecutarse con la API parada y la API debe usar un solo worker. La
  alerta para quejas abiertas durante más de 48 horas no está implementada;
  solo se dejó el modelo preparado.

## Milestone 09 - Supplier write actions

- Added supplier creation with multiple categories, optional contact/notes,
  client validation, reset, pending/success states and readable API 422 errors.
- Added per-row rate editing and one-click suspend/activate; updates use returned
  API records without page reloads and preserve existing filters.
- No DELETE UI; no backend or incident page changes.
- Chromium verification passed: creation with all fields, invalid country/currency
  rejection, readable simulated 422 response, rate update from 12.50 to 19.75 USD,
  client rejection of zero/negative rates without PATCH, suspend/activate badge
  changes, existing filters, reset and responsive layouts.
- Removed the test supplier via direct API DELETE (204) and compared all 15
  original documents including IDs, rates, statuses and timestamps unchanged.
- Typecheck, targeted ESLint and production build pass; the same browser write
  checks also pass against the production build. Lighthouse mobile performance:
  96/100. No commit made.

## Milestone 09 - Supplier listing frontend

- Added the read-only `/suppliers` page, linked from the main backoffice listing,
  following the incident page's page/component/service/types structure.
- Uses `NEXT_PUBLIC_API_BASE_URL` and the existing supplier response fields;
  country and category filters trigger API requests with combined AND filters.
- Displays currency-qualified rates, category labels and active/suspended badges,
  plus loading, empty and error states with retry. Stale requests are aborted.
- Verified with backend and frontend running together in Chromium: frontend HTTP
  200, 15 seed suppliers, USA = 6, carne = 3, USA + carne = 1 (Miami Meat
  Distributors LLC), all eight category filters and no document reloads.
- Verified empty results, HTTP 503 error/retry, keyboard filter navigation and
  layouts at 375, 768 and 1280 pixels without page horizontal overflow.
- Typecheck, targeted ESLint and production build pass.
- Production Lighthouse mobile performance: 94/100.
- The main candidate page cannot render against the incident/supplier-only API:
  its existing candidate request receives 404. The menu link is added using the
  existing pattern; end-to-end navigation from that page requires the candidate
  backend. No candidate API integration changes were made.
- No supplier mutation UI added; API and incident page remain unchanged.
- No commit made.

## Milestone 09 - Supplier directory API

- Added the supplier router with create, list, detail, rate update, status
  update and delete endpoints, backed by the existing TinyDB storage.
- Mounted the router in the existing API; incident handlers remain unchanged.
- Rate and status updates use dedicated input models that reject extra fields.
- Validated all requested HTTP cases against the seeded local database with
  FastAPI TestClient. Removed the test supplier and verified that all 15
  original documents, IDs and timestamps were preserved.
- Eight isolated integration tests pass, including combined filters, 404
  responses, rejection before opening TinyDB, field-level update isolation and
  incident analysis/export regression checks.
- Existing CORS remains unchanged and does not permit cross-origin PATCH or
  DELETE. TinyDB writes require a single API worker and no concurrent seeder.
- No commit made for this task.

## Auditoría de gestión de errores

  HTTP ni respuestas crudas; `response.json()` está protegido. Las páginas de
  servidor muestran error local con reintento en vez de caer al error genérico.
  Las cargas usan `try/catch/finally`, estados de carga/éxito/error y fallbacks
  con optional chaining. `app/error.tsx` no muestra `error.message` y ofrece
  reintento, enlace al inicio y contacto de soporte. No cambiaron el logout
  ante 401, los errores 422 por campo de autenticación ni el mensaje fijo de
  forgot-password.
  recuperación de contraseña y el análisis CSV manejan errores en ámbitos
  acotados; el registro revierte el usuario si falla el perfil y responde con
  500 genérico. Un manejador global devuelve JSON limpio para errores no
  controlados. Los logs no incluyen tracebacks ni datos sensibles. Se conservan
  el 422 de autenticación, el 400 de incidencias, `{detail}` en analyze y el
  200 genérico de forgot-password.
  CSV; `analyze.py` también controla la escritura. Los errores críticos se
  comunican por `stderr` y terminan con código distinto de cero; se validan
  argumentos, cabeceras y columnas. El seed de proveedores (`services/api/seed.py`)
  y `promote_admin.py` también controlan fallos de validación y persistencia.
  las 18 pruebas de `test:auth`, typecheck, lint y build.
  terminal se probaron errores de carga/reintento, backend detenido, login
  incorrecto, registro con email repetido, sesión caducada, analizador con
  archivo no CSV y recuperación de contraseña; errores por campo de registro,
  recepción de correo real de recuperación, análisis del CSV real y creación
  de incidencia; archivo inexistente con salida no cero, CSV real y seed
  idempotente. Esta sesión no ejecutó el navegador ni una entrega real con
  Resend.
  backend de `/records`) sigue mostrando un panel de error legible con
  reintento. No se pudo comprobar si Resend permite fijar un timeout y no se
  añadió. Algunos detalles 409/422 ahora son genéricos. La denegación de
  permisos de archivos se simuló; no se probó el camino exitoso de
  `pandas_clean.py` porque Pandas no está instalado. TinyDB puede dejar una
  escritura parcial si falla a mitad de una importación.

## Hito 5 - Inventario con SQLModel y doble base de datos

- Según lo informado por el desarrollador, las fases 1 a 4 fueron aprobadas y
  commiteadas. La fase 1 añadió la conexión SQLModel opcional sin reemplazar
  TinyDB; la fase 2 separó modelos ORM y schemas; la fase 3 añadió rutas
  autenticadas y reglas de stock; la fase 4 añadió la semilla transaccional e
  idempotente.
- El desarrollador ejecutó manualmente desde la raíz
  `uv run python -m services.api.seed_inventory` contra Supabase y confirmó
  que funciona. Esta sesión no realizó esa conexión.
- Las pruebas locales usan SQLite en memoria y TinyDB temporal. La última suite
  completa de backend registrada pasó 113 pruebas. La semilla crea 6
  ingredientes, 7 entradas y 3 salidas; el segundo intento no duplica datos y
  el endpoint de productos devuelve los stocks netos esperados.
- No se ha comprobado concurrencia real ni el bloqueo `with_for_update()` en
  PostgreSQL desde esta sesión; SQLite no aplica ese bloqueo. Tampoco se
  hicieron mediciones de rendimiento o carga.
- `create_all()` no es un sistema de migraciones. El stock usa `float` con
  redondeo a tres decimales. `user_uuid` es el ID entero de TinyDB convertido a
  texto y TinyDB puede reutilizar IDs de usuarios eliminados. Sin
  `DATABASE_URL`, los endpoints de inventario responden `503`.
- La fase 5 documentó la configuración, uso y limitaciones del inventario.
  La suite completa de esta fase pasó 113 pruebas; `git diff --check` pasó,
  `services/api/.env` está ignorado por Git y la búsqueda de URI PostgreSQL con
  credenciales en archivos rastreados encontró únicamente el ejemplo
  ficticio de `services/api/README.md`.

## Hito 5 - Backoffice de inventario

- Implementadas las vistas de productos (`/inventory/products`), registro de
  entrada (`/inventory/orders/inbound`), registro de salida
  (`/inventory/orders/outbound`) e historial de órdenes (`/inventory/orders`).
  `/inventory` redirige a la vista de productos.
- La lista de productos indica nivel según unidad: `kg`/`litro`, bajo < 20 y
  medio < 50; `unidad`, bajo < 50 y medio < 150. La salida advierte sobre
  stock insuficiente sin bloquear el envío; la API aplica la regla definitiva.
- Las cuatro vistas pasaron lint, typecheck y build; `test:auth` pasó sus 18
  pruebas. El build se validó en una copia temporal que excluyó `.env*`.
- El desarrollador realizó manualmente la comprobación visual del inventario
  contra la API real.

## Ticket #infra-40 - Fase 5: documentación y puertos publicados

- Fases 1 a 4 completadas, según las validaciones anteriores del ticket.
- En el VPS se verificó la construcción de imágenes, la API en estado
  `healthy`, el arranque de `uis` y la comunicación `uis` → `api` por nombre de
  servicio: `wget http://api:8000/openapi.json` devolvió el JSON esperado.
- Los logs del VPS no mostraron errores de inicialización de Supabase.
- La configuración Compose local confirma website `3000→5174`, backoffice
  `3001→3000` y API `8000→8000`. El 2026-11-12 se reverificaron en el VPS los
  puertos `3000`, `3001` y `8000`; se validaron el arranque limpio con
  `.env.example` y el inicio de sesión desde un navegador externo. La fase 5
  queda validada. Queda pendiente abrir o reenviar el PR.

## Ticket #infra-40 - Orígenes de desarrollo del backoffice

- `uis/backoffice/next.config.ts` lee `NEXT_ALLOWED_DEV_ORIGINS` como hosts
  separados por comas, recorta espacios y descarta entradas vacías. La opción
  `allowedDevOrigins` se omite si no quedan hosts configurados.
- La documentación oficial de Next.js describe hosts sin esquema ni puerto,
  permite comodines (`*` para una etiqueta y `**` al inicio para varias) y
  compara el hostname de `Origin`/`Referer`. No menciona IP de forma expresa;
  una IP literal usa ese formato de hostname. El manifiesto del backoffice
  declara Next.js 16.3.0. No se pudo inspeccionar el paquete instalado debido
  a una restricción de acceso.
- La tabla de `infra/DEPLOY.md` documenta `NEXT_ALLOWED_DEV_ORIGINS` con el
  ejemplo `203.0.113.10`.
- Validado en el contenedor `uis`: `npm run typecheck` pasó sin errores y `next dev` arrancó con `NEXT_ALLOWED_DEV_ORIGINS` definida, cargando `next.config.ts` sin errores; el backoffice respondió 200.
- Validado en el VPS el 2026-11-12: con la variable definida con la IP del servidor, el navegador carga `/_next/*` sin errores 403 y el inicio de sesión funciona.

## Pipeline de Desempeño de Negocio Resiliente (Parte 2 de 3)

- Flow de Prefect 3 `weekly-location-performance` en `data/pipelines/pipeline.py`
  con las tasks `open_run`, `extract_telemetry_events`, `extract_location_dim`,
  `check_source_health` (opcional), `transform_weekly_metrics`,
  `load_weekly_location_performance`, `export_eval_snapshot` (opcional) y
  `close_run`. La transformación pura con Pandas vive en
  `data/process/weekly_location_performance.py`.
- Resiliencia: reintentos justificados en las tasks que tocan la base de datos,
  pasos opcionales invocados con `return_state=True` y caché de 1 hora en
  `transform_weekly_metrics` (`cache_key_fn` + `cache_expiration`).
- Carga idempotente con upsert sobre `unique (location_id, week_start)` de
  `reporting.weekly_location_performance`. Cada corrida queda registrada en
  `reporting.pipeline_runs`, que también actúa como bloqueo entre corridas.
- Endpoints en `services/reporting/`, separados de `services/telemetry/`:
  `GET /reporting/weekly-location-performance`,
  `GET /reporting/pipeline-runs/latest` y `POST /reporting/pipeline-runs`.
  `telemetry_events` y `services/telemetry/analysis.py` no se modificaron.
- Ejecución: `uv run python data/pipelines/pipeline.py`, semanal los lunes a las
  05:00 UTC (`--serve`), documentada en `data/pipelines/PIPELINE_DESIGN.md`.
- Validado el 2026-11-23:
  - Suite completa (232 tests) en verde, tras corregir tests que dependían de
    la fecha actual y helpers de SQLite.
  - Contra Supabase, dos corridas seguidas: la primera insertó 56 filas
    (14 locales x 4 semanas); la segunda dejó las 56 sin cambios y reutilizó la
    caché de la transformación.
  - Los tres endpoints respondieron 200/202, y 409 ante una corrida concurrente.
- Entorno local: Python 3.13 gestionado por `uv` (Python 3.15 no tiene wheel de
  `pyyaml` 6.0.3). Con SQLAlchemy 2.1, `DATABASE_URL` debe usar
  `postgresql+psycopg2://`, porque `postgresql://` usa psycopg 3, que no está
  instalado.
- Pendiente: la telemetría solo tiene un evento de KPI, así que casi todos los
  KPIs valen 0. Hay que generar movimientos de inventario antes del dashboard de
  la Parte 3. Las cifras de inventario de la semana del 2026-11-02 no emitieron
  eventos (detectado por `check_source_health`).


## Mejora del Pipeline: Subflows y Tests (Parte 3 de 3)

- El flow principal de `data/pipelines/pipeline.py` coordina cinco subflows: `extract_weekly_location_sources`, `check_weekly_source_health` (opcional), `transform_weekly_location_kpis`, `publish_weekly_location_performance` y `export_weekly_eval_snapshot` (opcional). Los opcionales se invocan con `return_state=True`.
- La transformación tiene una task por KPI del BRIEFING. La caché de 1 hora pasa a `prepare_kpi_facts`.
- Tests unitarios aislados en `tests/pipelines/test_pipeline.py` (15). pytest se añadió al grupo `test` de `pyproject.toml`.
- Dashboard `/reporting` en `uis/backoffice/` (enlace "Reporte semanal"), alimentado por `GET /reporting/weekly-location-performance`, con test `npm run test:reporting`.
- `telemetry_events` y `services/telemetry/analysis.py` no se modificaron. El detalle está en la sección 7 de `data/pipelines/PIPELINE_DESIGN.md`.
- Validado el 2026-11-24:
  - `python -m pytest tests/pipelines/test_pipeline.py`: 15 tests pasan.
  - Suite de `services/api/tests`: 232 de 233 pasan, incluido un nuevo test que ejecuta cada subflow por separado. El que falla es `test_analyzer_runs_as_script_with_synthetic_csv`, que ya fallaba en `main` por la codificación cp1252 de la consola de Windows (Hito 1, fuera de alcance).
  - Backoffice: `typecheck`, `build` y `test:reporting` (9) pasan.
  - Contra Supabase, `python data/pipelines/pipeline.py` terminó con exit 0, los cinco subflows completados y las 56 filas sin cambios (idempotente).
  - Revisión visual de `/reporting` con datos reales, en escritorio y en móvil.
- Pendiente: sigue habiendo poca telemetría con coste, así que casi todos los KPIs valen 0 hasta que haya movimientos de inventario reales.


## Procesos en Segundo Plano (ticket DEV-53)

- `scripts/nightly_export.py`:
  - Para el día objetivo (ayer en UTC, o `TARGET_DATE`), exporta `telemetry_events` a `data/raw/telemetry_YYYY-MM-DD.csv` solo si no existe. El CSV es una copia de respaldo; los CSV quedan fuera de git.
  - Después lanza `data/pipelines/pipeline.py` como subproceso.
  - Es un proceso independiente de FastAPI.
- `services/job_runner/`:
  - Gestiona la máquina de estados `pending` → `processing` → `completed` | `failed` en `public.job_runs` (SQL en `services/job_runner/sql/job_runs.sql`, índice en `(job_name, target_date)`).
  - `processing` es el lock. El índice único parcial `ux_job_runs_one_processing` lo hace atómico.
  - La idempotencia es por `(job_name, target_date)`. Las omisiones quedan como `completed` con `skip_reason`.
  - `try/except/finally` garantiza que ninguna fila quede en `processing`, y las abandonadas durante más de 2 h se cierran como `failed`.
  - `job_runs` no sustituye a `reporting.pipeline_runs`: el subproceso del pipeline sigue registrando allí sus fases.
- Disparador: contenedor `scheduler` dedicado (`scripts/scheduler/`) con cron `0 2 * * *` en UTC. No usa el proceso de la API.
- Validado el 2026-11-24:
  - 17 tests en `tests/jobs/test_nightly_export.py`.
  - La tabla `job_runs` está creada en Supabase.
  - Pruebas reales:
    - El 19/11 exportó 19 filas y completó; la segunda ejecución se omitió como `duplicate`.
    - Dos instancias simultáneas del 18/11: una completó y la otra se omitió como `locked`.
    - Un timeout forzado del pipeline (17/11) quedó en `failed`, y el reintento completó.
    - Al final no quedó ninguna fila en `processing`.
- Pendiente: la imagen del contenedor `scheduler` no se pudo construir en local (no hay Docker en el equipo). Hay que validarla en el VPS con `docker compose up -d --build scheduler`.


## Colas de Mensajes y Tareas Asíncronas (ticket DEV-55)

- `docker-compose.yml` incluye:
  - `redis` (`redis:7.4-alpine`, puerto 6379, `--maxmemory-policy noeviction`, AOF);
  - `worker` (`celery -A services.celery_app worker`);
  - `flower` (puerto 5555).
- La API y el worker leen `REDIS_URL`. La imagen de `services/` ahora copia `data/pipelines` y `data/process`, porque la API ya los importaba y el worker los ejecuta.
- `services/celery_app.py`: Redis como broker y como backend, JSON, `acks_late`, `track_started` y límites de tiempo.
- `services/async_tasks/`:
  - La tarea `reporting.run_weekly_location_performance`.
  - La clase base `TrackedTask`: logs con `task_id`, intento, estado y duración; 3 reintentos con backoff de 10, 20 y 40 s; DLQ en `public.task_dead_letters`.
- `POST /reporting/pipeline-runs` encola y responde `202` con `task_id`. `GET /tasks/{task_id}` devuelve `pending`, `started`, `retry`, `success` o `failure` y el resultado.
- Validado el 2026-11-25:
  - 20 tests en `tests/tasks/test_async_tasks.py` y las 232 pruebas de la API pasan.
  - Prueba real con la API, el worker y Flower como procesos separados, usando un Redis simulado (fakeredis) y Supabase:
    - El `POST` responde en 2-29 ms en caliente (363 ms la primera vez).
    - Se vieron los estados `pending → started → success`.
    - Con la API detenida, el worker terminó las 5 tareas en cola sin perder ninguna.
    - Una tarea forzada a fallar hizo 4 intentos con esperas de 5, 10 y 20 s y quedó en la DLQ con `attempt=4`.
- Validado en Docker el 2026-11-25 (Docker Desktop con WSL2): `redis` (con `noeviction`), `worker` y `flower` levantados con `docker compose`.
  - Una tarea completó con el pipeline ejecutándose en el contenedor.
  - Otra, forzada con un timeout de 1 s, hizo 4 intentos con esperas de 5, 10 y 20 s y llegó a la DLQ de Supabase.
  - Flower muestra las dos tareas, SUCCESS y FAILURE.
  - Hubo que añadir `PYTHONPATH=/app` a la imagen, porque Celery solo añade la carpeta de trabajo al `sys.path` mientras carga la app.
- Pendiente: crear `public.task_dead_letters` en otros entornos (ya existe en Supabase).


## Predicción de Ventas con un Modelo de Regresión

- Modelo Random Forest (`random_state=42`) en `data/process/sales_forecast.py` y `scripts/train_sales_forecast.py`, entrenado con `data/raw/brasaland_sales.csv` (fila `consolidated`).
  - Split por fecha: 2016-2023 para entrenar y 2024-2025 para probar.
  - Features causales: lags, medias móviles, crecimiento interanual y calendario.
  - El modelo predice la razón interanual, porque los árboles no extrapolan el crecimiento.
  - Los 24 meses de prueba se predicen de forma recursiva, sin ver 2024-2025.
- Métricas sobre la prueba: MSE 3,98 × 10⁹ USD² (RMSE 63.104 USD), MAPE 6,9 % (sesgo +6,4 %), K2 Score (R²) 0,27, Gini 0,80 y PSI de la razón interanual 0,18 (cambio moderado).
- La línea base estacional ingenua obtiene un MAPE de 4,2 % y el modelo a un mes vista, 4,4 %. Detalle e interpretación en `docs/sales-forecast/README.md`, y gráfica en `data/eval/sales_forecast.png`.
- 13 tests en `tests/pipelines/test_sales_forecast.py`: split 8/2, sin fuga de datos, escalado solo con entrenamiento y reproducibilidad.
- Conclusión: el modelo sirve para anticipar la forma del año, pero todavía no para comprometer cifras a 24 meses. 2023 (+9 %) fue atípico y el modelo sobreestima 2024-2025.

## Evaluación de un Modelo de Regresión

- Evaluación formal del Random Forest de ventas en `data/process/model_evaluation.py` y `scripts/evaluate_sales_forecast.py`, solo sobre los años de entrenamiento (2016-2023). La prueba 2024-2025 no se toca.
  - Validación cruzada temporal `TimeSeriesSplit(5, test_size=12)`, sin barajar. Las features se reconstruyen dentro de cada fold con la serie cortada en el último mes del fold, así que no hay fuga de lags ni medias móviles entre folds.
  - Curva de aprendizaje en `data/eval/learning_curve.png` (mismos folds para todos los tamaños) y curva de regularización en `data/eval/regularization_curve.png`.
- Resultado (media ± desviación entre folds): RMSE de entrenamiento 13,5 k ± 1,7 k USD y de validación 37,3 k ± 9,8 k USD. MAE de 10,7 k frente a 31,3 k USD.
- Diagnóstico: **overfitting moderado**. El error de entrenamiento (1,8 %) está por debajo del ruido del BRIEFING y la brecha no se cierra con más datos.
- Acción correctiva propuesta (no aplicada): subir `min_samples_leaf` de 3 a 20. En validación cruzada baja el RMSE de validación un 12 % y su desviación un 40 %. Aun así, solo iguala a la línea base estacional, así que el paso a staging queda condicionado a superarla.
- Métrica principal: RMSE, porque el coste de los errores grandes (merma o falta de insumos en diciembre y enero) crece más que en proporción a su tamaño.
- Reporte en `data/eval/evaluation_report.md`. 9 tests en `tests/pipelines/test_model_evaluation.py`, entre ellos el del orden cronológico de los folds.
- CI: `.github/workflows/python-tests.yml` ejecuta `pytest tests` con `uv sync --locked` en cada PR y push a `main`. Validado localmente en un contenedor Linux limpio: 74 tests pasan.

## RAG y Base de Conocimiento (Hito 7)

- Corpus: los 4 manuales del BRIEFING (`brasaland-*.es.md`) en `docs/company-knowledge-base/`.
- `data/process/rag.py`: `setup()` (chunking por párrafo semántico, 18 chunks, colección Qdrant `brasaland_knowledge`, limpiar y recargar con IDs uuid5 deterministas) y `embed()` (modelo de embeddings de 4Geeks `pplx-embed-v1-0.6b`, 1024 dimensiones, coseno).
- `data/pipelines/rag.py`: `retrieve()` (top-5, `min_score` 0,40), `generate_answer()` (`deepseek-v4-flash`, voz de vendedor entrenado para gerentes de local, salvaguarda de cifras y alérgenos sin respaldo) y `query()` = `retrieve()` + `generate_answer()`.
- `POST /knowledge/query` (`services/api/routes/knowledge.py`) devuelve solo `{answer}`. Página `/knowledge` en el backoffice con estados de carga y error.
- Qdrant `v1.20.2` en `docker-compose.yml`. Variables `LLM_*`, `QDRANT_URL` y `RAG_MIN_SCORE` en `.env.example`.
- Eval (`data/eval/test-queries.json`, 16 preguntas de los 4 manuales y 6 fuera de alcance): Recall@3 100 %, MRR 0,94, 0 cifras sin respaldo, y las 6 fuera de alcance responden que no hay información.
- Tests: 23 en `tests/pipelines/test_rag.py` (stub de Qdrant y Qdrant en memoria, LLM simulado) y 5 en `uis/backoffice/tests/knowledge.test.mjs`.
- Diseño: `docs/rag/rag-design.md`.

## Agente de Soporte con LangGraph, Parte 1: migración y flujo del agente

- `services/agent/`: el flujo RAG como grafo de LangGraph.
  - Estado mínimo: `question`, `context`, `answer` y `error`, sin historial.
  - Nodos: `receive_question`, `retrieve`, `generate_answer` y `no_information`. Reutilizan `retrieve()` y `generate_answer()` de `data/pipelines/rag.py` por separado, nunca `query()`.
  - Aristas condicionales: pregunta vacía → END; sin contexto → respuesta honesta sin llamar al modelo.
- Compilación explícita con validación estructural (`AgentGraphError`). Checkpoints en cada transición con `SqliteSaver` (`data/agent_runs/checkpoints.sqlite`), con inspección y reanudación probadas.
- Un trace JSON por corrida en `data/agent_runs/traces/`, consultable con `scripts/agent_trace.py`.
- `POST /agent/query` convive con `/knowledge/query`: devuelve `{answer, run_id}`, 422 para una pregunta rechazada y 503 sin detalles internos.
- Evals contra traces grabados (`scripts/record_agent_traces.py`, `tests/pipelines/fixtures/agent_traces/`): 23 en `tests/pipelines/test_agent_evals.py` (ruta, orden y anclaje en el BRIEFING) y 15 tests unitarios en `tests/pipelines/test_agent_graph.py`. La suite completa (135) sigue pasando, incluidos los tests RAG.

## Agente de Soporte con LangGraph, Parte 2: herramientas fuera del RAG

- Tools de solo lectura en `services/agent/tools/`, sobre los servicios ya construidos:
  - `lookup_incidents`: `GET /api/incidents/{id}` y `GET /api/incidents?status=…`.
  - `lookup_stock` (extra): `GET /inventory/products`.
  - Contratos tipados (`IncidentQuery`/`IncidentLookupResult` y `StockQuery`/`StockLookupResult`), con los mismos campos que las APIs.
  - Timeout de 4 s, auth con una cuenta de servicio desde el entorno (`AGENT_API_EMAIL` / `AGENT_API_PASSWORD`) y cliente que solo expone GET.
- Router `plan_sources` (`services/agent/router.py`): el modelo decide RAG, incidencias, inventario o varios, y las reglas fijas actúan de respaldo.
- Condición `next_step`: recorre las fuentes y termina en `generate_answer`, en `tool_fallback` (respuesta honesta sin modelo cuando una tool falla o no encuentra) o en `no_information`.
- El trace añade `sources_used`: las fuentes usadas, en orden y con su resultado.
- Evals: 12 casos grabados en vivo, incluido uno con el servicio de incidencias caído. 71 evals en `tests/pipelines/test_agent_evals.py`, 13 tests de tools contra la ruta real de incidencias y 25 del grafo. La suite completa (206) pasa.

## Servidor MCP: conectar el agente con las herramientas de la empresa

- `mcps/brasaland_mcp/`: servidor MCP con FastMCP 3.4 y transporte Streamable HTTP (`/mcp`, puerto 8765, servicio `mcp` de Docker Compose).
  - OAuth 2.1 con MCP Auth (`mcpauth` 0.2.0b1, modo resource server): Protected Resource Metadata pública y JWT validado contra el JWKS de Keycloak (`iss`, `aud=brasaland-mcp`, `exp`). No se usa la auth de FastMCP.
- Proveedor OAuth: Keycloak 26.7.5 (servicio `keycloak`, puerto 8180) con el realm `mcps/brasaland_mcp/keycloak/brasaland-realm.json`.
  - Clientes `brasaland-agent` (solo lectura), `brasaland-ops` (gestiona tickets) y `brasaland-partner` (solo inventario).
  - Secretos en `services/api/.env`, generados con `mcps/brasaland_mcp/setup_secrets.py`.
- Tools:
  - Incidencias: `get_incident`, `list_incidents`, `create_incident` y `update_incident_status` (vía `PATCH /api/incidents/{id}/status`).
  - Inventario: `get_inventory_stock`, y `update_inventory_stock`, siempre rechazada.
- Permisos: tabla `(recurso, acción) → scope`. El inventario no tiene acción de escritura, así que se rechaza con `read_only_resource` (405) aunque el token tenga todos los scopes.
- Errores distintos: 401 (MCP Auth), y 403/405/422/404/409/503/504 en las tools. Log de auditoría por invocación en `data/mcp_runs/audit.jsonl`.
- Agente migrado: `services/agent/mcp_client.py` (`langchain-mcp-adapters` + client credentials). Se eliminó el cliente HTTP directo y el enrutamiento RAG/tools no cambió. Traces re-grabados con `via: mcp:*`.
- Tests: 16 del servidor (JWT RS256 reales contra un JWKS local y la ruta real de incidencias) y 13 del agente como cliente MCP en `tests/mcps/`. La suite completa (224) pasa.
- Pendiente del desarrollador: la validación en MCP Playground desde GitHub Codespaces (URL pública del puerto 8765).

## Memoria y auto-mejora del agente (Hito 8, Parte 1)

- Memoria persistente en Redis (base lógica `/1`, namespace `agent_memory:*`), separada del RAG (`brasaland_knowledge` sigue siendo de solo lectura).
  - Interfaz explícita: `MemoryStore` con `propose`, `pending`, `resolve`, `relevant`, `consolidate`, `forget` y `audit`, en `services/agent/memory/`.
- Auto-evaluación en la misma llamada de generación (`rag.generate_answer_with_review`): respuesta + `propuesta_memoria` con criterio explícito.
  - Política determinista del BRIEFING: nunca datos de clientes de Brasa Points, nómina ni hechos puntuales; además, anti-envenenamiento para políticas oficiales, importes e inyecciones.
- Grafo: `resolve_memory_decision` (clasifica el siguiente mensaje contra la propuesta pendiente), `recall_memory` (notas relevantes como contexto etiquetado) y el router con `aporta_dato`.
  - Una propuesta pendiente a la vez (`SET NX`); el silencio, la ambigüedad o el cambio de tema descartan.
  - Auditoría de cada propuesta y decisión en un Redis Stream.
- Consolidación: deduplicación por location + categoría + tema, TTL por categoría (60 a 365 días), límites (5/25/300) y barrido de expirados (`scripts/agent_memory.py`).
- El endpoint `/agent/query` acepta y devuelve `conversation_id`, y devuelve `memory_pending`.
- Evidencia en vivo: `docs/agent-memory/evidence.md` (ciclo aprobado y recordado en otra conversación, ciclo rechazado sin cambios, aprobación en inglés, cambio de tema y no-propuestas). Diseño: `docs/agent-memory/agent-memory-design.md`.
- Tests: 37 en `tests/pipelines/test_agent_memory.py`; la suite completa (261) pasa.

## Harness y guardrails del agente (Hito 8, Parte 2, ticket #SEC-114)

- System prompt reescrito (`data/pipelines/rag.py`), separado en identidad `manager_support`, autoridad, dominio, fuera de dominio permitido, prohibido y datos que nunca se revelan (BRIEFING), con un canario.
- Aislamiento (`data/pipelines/prompt_safety.py`): el mensaje del usuario y cada fragmento del RAG, dato de MCP o nota de memoria van entre delimitadores como datos. Las instrucciones incrustadas se neutralizan (por fragmento en los títulos entre comillas) y los delimitadores se escapan.
- Guardas en el grafo (`services/agent/guardrails/`):
  - `guard_input` determinista: `instruction_change`, `sensitive_request`, `gradual_extraction` con estado por conversación en Redis, `personal_use` y charla.
  - Clasificación de alcance del router (`refuse_out_of_scope` y `casual_reply`).
  - Aislamiento en `generate_answer`.
  - `guard_output`: estructura, fugas, datos sensibles, redacción de datos personales y reconducción obligatoria.
- Observabilidad: eventos con su tipo de fallo (`structural`, `content`, `security`) en el Redis Stream `agent_guard:events`. Resumen en `GET /agent/guardrails/summary` y `scripts/guardrail_summary.py`.
- Tests deterministas: 71 en `tests/pipelines/test_guardrails.py`. Suite completa: 332.
- Evidencia en vivo: `docs/agent-guardrails/evidence.md`. Diseño: `docs/agent-guardrails/guardrails-design.md`.

## Flujo agéntico de RFPs, Parte 1: recepción y enrutamiento (Hito 9)

- UI en modo ticket en `uis/backoffice` (`/rfp`, enlace "RFPs" en la navegación): sube el PDF, lista los tickets y consulta su estado cada 3 s mientras alguno está en `analizando`. Muestra los metadatos, la legibilidad y, por departamento, qué pedir y a quién.
- Mismo API (`services/api/routes/rfp.py`): `POST /rfp/tickets` valida el PDF, lo guarda en `data/raw/rfp/<ticket_id>.pdf`, crea el ticket y responde `202`; además `GET /rfp/tickets` y `GET /rfp/tickets/{id}`. El pipeline corre en el worker de Celery existente (`services/async_tasks/rfp_tasks.py`, con reintentos y DLQ).
- Grafo LangGraph dedicado en `data/pipelines/rfp_intake/` (no toca el grafo CX):
  - `convert_pdf` (MarkItDown + `py-readability-metrics`) → `classify` → `discard` | `extract_metadata`.
  - Después `orchestrate` → `department_worker`, uno por departamento y en paralelo con `Send` → `synthesize` → `handoff`.
- PostgreSQL (Supabase) vía SQLModel: `rfp_ticket`, `rfp_metadata` (incluye el Markdown y la legibilidad), `rfp_department_section` (`key_aspects`) y `rfp_handoff` (contrato con la Parte 2: `ticket_id` + payload del synthesizer, `target_stage=generando_borrador`).
- Departamentos y criterios del BRIEFING:
  - `marketing` siempre; `operaciones` y `procurement` en todo servicio de comida.
  - `training` solo con evidencia; las áreas desconocidas pasan a Marketing.
  - Ninguna cifra que no esté en la RFP; aviso de aprobación de la CEO por encima de 50.000 USD/año.
- CLI `scripts/rfp_intake.py` (`list`, `show`, `reprocess`, `handoffs`). Diseño y contrato: `data/pipelines/rfp_intake/README.md`.
- Tests: 29 en `tests/pipelines/test_rfp_intake.py` (clasificador, worker, orquestador, synthesizer, grafo con SQLite y API) y 6 de UI en `uis/backoffice/tests/rfp.test.mjs`. Suite completa de Python: 361; typecheck, lint y build del backoffice OK.
- Verificación en vivo (Docker + Supabase + modelo 4Geeks) con los PDF del BRIEFING subidos por la UI:
  - `brasaland-request-1.pdf` (Sunset Bay Resorts): `analisis_completo` con los cuatro departamentos y aprobación de la CEO (75.000 USD/año).
  - `brasaland-request-2.pdf` (Andes Tech Solutions): `analisis_completo` con `marketing`, `operaciones` y `procurement`, sin `training` y con el presupuesto como dato faltante.
  - `brasaland-request-3.pdf` (franquicia): `descartado`.

## Flujo agéntico de RFPs, Parte 2: generación de respuestas (Hito 9)

- Entrada: el handoff de la Parte 1 (`rfp_handoff`, `ticket_id` + payload del synthesizer), tomado de forma atómica (`pendiente` → `tomado`). Nunca se vuelve a leer el PDF.
  - Arranca sola al terminar la Parte 1 (tarea Celery `rfp_intake.generate_proposal`).
  - También desde `POST /rfp/tickets/{id}/proposal` (botón en la UI) o `scripts/rfp_intake.py generate`.
- Grafo `data/pipelines/rfp_intake/proposal_graph.py`:
  - El assignment orchestrator lanza con `Send` un subgrafo por departamento, en paralelo.
  - Dentro de cada subgrafo: generador → tres evaluadores en paralelo (legibilidad, pertinencia y cumplimiento, cada uno en su propia clave del estado) → `judge`.
  - Si la sección falla, vuelve al generador con `feedback_for_generator`, hasta 3 iteraciones (`RFP_MAX_ITERATIONS`).
- Generadores por departamento (`generation.py`), cada uno con su formato de sección. Los precios van estructurados en COP y USD a la tasa de referencia `RFP_COP_PER_USD` (por defecto 4.000). Usan la base de conocimiento del Hito 7 de forma opcional.
- Evaluadores (`evaluation.py`):
  - Legibilidad con `py-readability-metrics`.
  - Pertinencia: aspectos clave cubiertos, contradicciones y cifras del cliente inventadas.
  - Cumplimiento: reglas deterministas del BRIEFING §5 (`precio-cop-usd`, `pilares-marca`, `montaje-min-10-dias`, `sin-competidores`, `validez-30-dias`, `aprobacion-ceo-50k`).
- `EvaluationResult` por sección: `readability`, `relevance`, `compliance`, `overall_pass` y `feedback_for_generator`.
- Persistencia en PostgreSQL:
  - `rfp_department_section` añade `draft_content`, `evaluation_results`, `generation_status`, `iterations` y `price_items` (columnas añadidas con `ALTER TABLE` idempotente).
  - `rfp_section_iteration` guarda cada borrador con su evaluación.
  - `rfp_approval_handoff` es el contrato con la Parte 3 (`esperando_aprobación`).
- Estados del ticket: `generando_borrador` → `en_evaluación` → `needs_human_review` si alguna sección agota las iteraciones. Si todas pasan, queda en `en_evaluación` con `stage = listo_para_aprobacion`. Una sección `needs_human_review` conserva su último borrador y su evaluación y va igualmente a la Parte 3.
- UI `/rfp`: borrador por departamento, resultado de cada evaluador, reglas incumplidas, historial del ciclo, aviso de borrador provisional y handoff a la Parte 3.
- Tests:
  - 33 en `tests/pipelines/test_rfp_proposal.py`: generadores, evaluadores, fallo de cumplimiento anclado a la regla de 10 días hábiles, ciclo con reintento, límite de iteraciones, transición de estado atómica con escritores concurrentes, API y enrutamiento desde la Parte 1.
  - 8 de UI.
  - Suite completa de Python: 394, también en un contenedor Linux limpio como el CI; typecheck, lint y build del backoffice OK.
- Verificación en vivo (Docker + Supabase + modelo 4Geeks) con los tickets de los PDF del BRIEFING:
  - `brasaland-request-2.pdf`: las 3 secciones pasan (1,33 iteraciones de media). El ticket queda en `en_evaluación` / `listo_para_aprobacion`.
  - `brasaland-request-1.pdf`: marketing, operaciones y training pasan. Procurement supone un volumen que la RFP no da, agota las 3 iteraciones y queda `needs_human_review`, incluida en el handoff a la Parte 3.

## Flujo agéntico de RFPs, Parte 3: aprobación y cierre (Hito 9)

- Arranca sola al terminar la Parte 2 (tarea `rfp_intake.start_approvals`, que toma `rfp_approval_handoff`) y deja el ticket en `esperando_aprobación`.
- Una rama LangGraph por departamento activo (`thread_id = rfp-{ticket_id}:{department_id}`):
  - `interrupt()` en `await_approval`, con `SqliteSaver` en `data/rfp_runs/checkpoints.sqlite`.
  - `resume_department` es el punto de entrada explícito: valida la decisión y continúa desde el `interrupt` sin reiniciar.
  - "Solicitar cambios" vuelve al generador y los evaluadores de la Parte 2 dentro de la misma rama.
- Coordinador por ticket (`thread_id = rfp-{ticket_id}`): detecta en el estado estructurado los triggers del BRIEFING §7 (`setup-sla-breach`, `cost-vs-feasibility`, `ceo-threshold`).
  - El nodo `arbitrate` aplica la regla del árbitro fijo (Felipe Guerrero, Camila Ospina o Mariana Restrepo).
  - La puerta de la CEO es un `interrupt` por encima de 50.000 USD/año.
  - El ultimate document synthesizer genera el documento final solo con todas las aprobaciones; después el ticket pasa a `terminado`.
- Límites en código: 2 rondas de cambios por sección, 2 rondas de arbitraje por ticket (después, Camila escala) y las 3 iteraciones generador-evaluador de la Parte 2.
- Validación de la respuesta humana (decisión, responsable del BRIEFING, comentarios y límite) en el API (422) y en el resume.
- Trazabilidad: cada ejecución de nodo de las Partes 1 a 3 (agente, input, output, timestamp, `thread_id`) en `rfp_trace_event` y, en la Parte 3, también en el estado. Se consulta con `GET /rfp/tickets/{id}/trace`, el panel de la UI y `scripts/rfp_intake.py trace`.
- PostgreSQL: `rfp_approval_decision`, `rfp_arbitration`, `rfp_final_document`, `rfp_trace_event` y columnas nuevas de aprobación en `rfp_department_section`.
- API existente:
  - `POST /rfp/tickets/{id}/approvals/{department_id|ceo}` (202, la reanudación corre en el worker);
  - `GET /rfp/tickets/{id}/final-document`;
  - `GET /rfp/tickets/{id}/trace`.
- UI `/rfp`: panel de aprobación por departamento, panel de la CEO, arbitrajes, documento final con descarga y traza completa.
- Ajustes de consistencia entre partes:
  - `training` se activa de forma determinista cuando la RFP pide un menú o plato *signature* o de autor, una receta nueva o una certificación (request-1 activaba o no `training` según el modelo).
  - Una segunda pasada del coordinador ya no vuelve a sintetizar el documento.
- Tests: 21 en `tests/pipelines/test_rfp_approval.py`, el E2E de las Partes 1→3 con aprobaciones simuladas en `tests/pipelines/test_rfp_e2e.py` y 11 de UI. Suite de Python: 417, estable también en un contenedor Linux como el del CI.
- Verificación en vivo (Docker + Supabase + modelo 4Geeks):
  - `brasaland-request-1.pdf` con `scripts/rfp_e2e.py`: 4 departamentos, cambios pedidos por Camila, 4 aprobaciones, CEO, documento final y `terminado` en 143 s, con 100 nodos trazados.
  - `brasaland-request-2.pdf` por el camino de Celery (Parte 1 → 2 → 3 encadenadas solas): procurement aprobada mientras marketing y operaciones seguían en pausa, documento final y `terminado`.

## Sistemas en Tiempo Real, Parte 1: notificaciones SSE de tickets de RFP

- `GET /events/stream` en el API existente (`services/api/routes/events.py`): SSE protegido con el mismo JWT del backoffice.
  - Evento con nombre `rfp_ticket_created` y payload plano con los campos del ticket (`ticket_id`, `rfp_id`, `client_name`, `location`, `service_type`, `status = analizando`, `created_at`).
  - Eventos de control `stream_open` y `resync`, `: keep-alive` cada 15 s y `retry: 3000`. Responde 503 si Redis está caído.
- Productor: el grafo de la Parte 1 publica tras `extract_metadata` (RFP válida, ticket en `analizando`), una sola vez por ticket, en el Redis Stream `brasaland:realtime_events` (`data/pipelines/realtime_events.py`). Los documentos descartados no notifican.
- Recuperación: replay por `Last-Event-ID` (ids del stream); si el hueco supera el stream, `resync` y recarga de la lista. Deduplicación por `ticket_id`.
- UI `/rfp`:
  - `fetch` + `ReadableStream` con JWT (no `EventSource`), con backoff de 1 s a 30 s y jitter.
  - Tarjeta índigo "Nueva RFP · requiere procesamiento", etiqueta "Nueva" en la lista e indicador En vivo / Reconectando.
  - El ticket entra en la lista sin recargar ni volver a pedirla.
- Sin llamadas a modelos ni agentes. Diseño, verificación y preguntas de diseño: `docs/realtime/sse-notifications.md`.
- Tests:
  - 10 del endpoint en `tests/realtime/test_sse_events.py`.
  - 1 de emisión desde el grafo.
  - 5 de UI en `uis/backoffice/tests/realtime-events.test.mjs`.
  - Suite de Python: 428.
- Verificado en vivo (Docker + Celery + Redis):
  - 401 sin JWT y CORS con `Last-Event-ID`.
  - Evento real 16 s después de subir `brasaland-request-2.pdf`.
  - Replay con `Last-Event-ID`.
  - Pendiente: la comprobación manual en el navegador.

## Sistemas en Tiempo Real, Parte 2: chat por WebSocket con el Manager support agent

- WebSocket `/agent/chat/ws?session_id=chat_…` en el router del agente que ya existía (`services/api/routes/agent.py`). Usa el mismo JWT del backoffice: primer frame `auth` (o `?token=`). Sin token válido, cierre 4401 antes de cualquier evento; la sesión debe existir y ser del usuario (4403, 4404, 4409).
- `ChatSession` con los campos del BRIEFING (`session_id`, `agent_id = manager_support`, `user_id`, `location_id`, `status` active/interrupted/closed, `created_at`) y su historial `chat_message`, en `services/agent/chat/store.py`. Sesiones REST en `/agent/chat/sessions`.
- Eventos con nombre: `session_snapshot`, `user_message`, `token_chunk` (`sequence`), `interrupt_requested`, `generation_interrupted`, `generation_completed`, `generation_failed` y `error`.
- Streaming real: modo `custom` de LangGraph. `rag._chat` llama al modelo con `stream=True` solo dentro de un turno del chat y solo emite tokens de `generate_answer` / `casual_reply`.
  - Del JSON del modelo se muestra solo `respuesta`.
  - `check_output` se aplica antes de cada token (retiene emails y teléfonos hasta redactarlos y corta si la respuesta se bloquearía).
  - La lógica, las herramientas, la memoria y los guardrails del agente no cambian.
- Abort: compuerta en el servidor (nada se publica tras `generation_interrupted`) y `cancel_event`, que cierra el stream HTTP del modelo y detiene el grafo (trace `interrupted`). El parcial queda `interrupted` y `new_input` abre un turno nuevo con otro `message_id`. No se usa `interrupt()` de LangGraph.
- Pub/sub en memoria por sesión (`chat.<session_id>`, `services/agent/chat/hub.py`): la generación es de la sesión, varios sockets reciben lo mismo de una sola llamada al agente. Escrituras en la base de datos fuera del bucle de eventos.
- Reconexión: backoff de 1 s a 30 s con jitter y el mismo `session_id`. `session_snapshot` (historial + parcial + `sequence`) antes de cualquier token nuevo; el cliente no aplica tokens repetidos ni anteriores al snapshot.
- UI: el asistente de `/knowledge` pasa a ser el chat en vivo (selector de local, indicador En vivo / Reconectando, "Interrumpir y enviar", "Detener" y mensaje "⏹ Interrumpido").
- Diseño, contrato, verificación y preguntas de diseño: `docs/realtime/websocket-chat.md`.
- Tests:
  - 15 en `tests/realtime/test_chat_websocket.py`.
  - 6 de UI en `uis/backoffice/tests/agent-chat.test.mjs` (`npm run test:chat`).
- Verificado en vivo (Docker + modelo de 4Geeks):
  - 4401 sin JWT y 403 con `?token` inválido.
  - Primer token a los 3,4 s.
  - Interrupción: `generation_interrupted` 0,15 s después, 0 tokens de la respuesta original tras él, trace `interrupted` en `generate_answer` y respuesta nueva sobre Miami Doral.
  - Reconexión con el historial completo.
  - Pendiente: la comprobación manual en el navegador.

## Auditoría OWASP Top 10 (Hito: Auditoría y Corrección de Vulnerabilidades Web)

- Rama `feature/owasp-top10-audit`. Informe: `docs/security/owasp-top10/README.md`. Evidencias: `docs/security/owasp-top10/evidence/01-07`.
- Hardening del VPS 209.38.249.211 (2026-12-03), verificado en el propio VPS y desde Internet con `infra/hardening/00-04`:
  - Usuario de operación `brasaland` con sudo y fuera del grupo `docker`; SSH solo por clave ed25519.
  - `PermitRootLogin no`, `PasswordAuthentication no` y `AllowUsers brasaland`: root y contraseñas se rechazan desde Internet.
  - UFW con deny por defecto; solo 22 (limit), 80 y 443.
  - Todos los puertos de Compose publicados en `127.0.0.1` (Docker se salta UFW). Única entrada pública: Caddy con HTTPS de Let's Encrypt (`*.209-38-249-211.sslip.io`), HSTS y cabeceras, `/docs` cerrado y `?token=` fuera de los logs.
  - Código en `/srv/brasaland/app` (750), secretos en `/etc/brasaland/brasaland.env` (600 root), TinyDB 600 root y logs en `/var/log/brasaland`.
  - Login en el backoffice por HTTPS comprobado desde un navegador externo.
- Informe OWASP Top 10:2021 con las 10 categorías para backend, frontend y sistema agéntico, cada una con su estado y evidencia (archivo:línea).
- Correcciones críticas en el código:
  - **A01:** roles `user` (solo lectura), `manager` y `admin` con `require_roles` (`services/api/auth_security.py`) en proveedores, usuarios, inventario, aprobaciones de RFP (la CEO solo admin) y reporting. Antes, una cuenta de `/register` podía borrar proveedores o aprobar como la CEO.
  - **A07:** bloqueo del login durante 15 minutos tras 5 fallos (`services/api/login_throttle.py`, 429 con `Retry-After`).
  - Evidencia antes y después: `docs/security/owasp-top10/repro_access_control.py`.
  - Tests: 10 en `tests/security/test_owasp_access_control.py`. Suite de CI: 453 passed. Se ajustaron los tests que usaban cuentas sin rol para hacer escrituras.
- Desplegado en el VPS (2026-12-04, commit f05e48c): el bloqueo del login se comprobó desde Internet (`401×5`, después `429` con `Retry-After: 900`, evidencia 08) y la cuenta de trabajo se promovió a admin.
- Pendiente:
  - Riesgos no críticos de la sección 6 del informe (actualizaciones del SO, builds de producción, JWT en `localStorage`, Keycloak `start-dev`, análisis de CVE y alertas).
- Fuera de alcance (preexistente): `services/api/tests/test_inventory_models.py::test_create_all_registers_three_tables_without_stock_column` falla solo cuando se ejecuta después de otros tests de `services/api/tests` (también sin estos cambios).

## Prácticas Seguras en la Integración de IA (informe NIST)

- Informe: `docs/security/nist-ai/README.md`.
  - Ley 1581 (Colombia) y FIPA (Florida).
  - Mapa de entradas externas al modelo.
  - Inventario de sistemas de IA con responsable y reparto de responsabilidades con terceros.
  - Las seis funciones NIST con acciones priorizadas.
  - Acciones irreversibles del BRIEFING §5.
  - Brechas pendientes, con su riesgo y la mitigación propuesta.
- Controles nuevos:
  - Injection indirecta: `prompt_safety.EMBEDDED_DIRECTIVE_PATTERNS` y `external_signals` neutralizan órdenes dirigidas al asistente dentro de manuales, datos de MCP, memoria y RFPs. Sin falsos positivos en los 18 fragmentos reales.
  - `/knowledge/query` pasa por `check_input` antes del modelo; antes no tenía guard.
  - `customer_pii` bloquea pedir puntos, saldo o historial de un cliente identificado por correo o teléfono.
  - Rate limit de llamadas al modelo (`services/api/model_rate_limit.py`): 429 con `Retry-After` en `/agent/query`, el chat WS, `/knowledge/query` y las RFPs. Variables `MODEL_RATE_LIMIT_*` y `RFP_RATE_LIMIT_*` en `.env.example`.
  - Proveedores: cambiar el estado o eliminar exige `confirm=true` (sin él, 428) y deja un log `api.suppliers.audit`. El backoffice pide confirmación con un diálogo (`supplier-actions.tsx`, autorizado por la desarrolladora).
- Tests:
  - 21 en `tests/security/test_nist_ai_controls.py`, con los dos casos de prompt injection del BRIEFING §4 contra un modelo falso «obediente».
  - `tests/conftest.py` reinicia los limitadores en cada test.
  - Suite de CI en una copia limpia: 474 passed.
  - `services/api/tests`: 231 passed; solo falla `test_inventory_models`, que ya fallaba antes según el orden de ejecución.
  - Backoffice: `test:auth` (18 tests), typecheck y lint OK.
- Pendiente (P1 del informe):
  - Retención y redacción de las trazas.
  - Rol `manager` para `POST /rfp/tickets`.
  - Alertas sobre los eventos de guardrails.
- Fuera de alcance: hay 188 archivos de `node_modules/` de la raíz versionados en git.

## Backoffice bilingüe (ES/EN)

- Selector ES/EN en `uis/backoffice` igual al de la web pública:
  - La preferencia se guarda en `localStorage` con la clave `brasaland-language`.
  - El español es el idioma por defecto.
  - Al cambiar de idioma también cambian `<html lang>` y el `<title>`.
- Implementación:
  - `lib/i18n/` contiene el store del idioma (`useSyncExternalStore`) y diccionarios tipados por namespace.
  - El provider es `components/language-provider.tsx` y el selector, `components/language-switcher.tsx`. El selector está en el menú de escritorio, en el panel móvil y en las páginas públicas.
  - Los mensajes de servicios, hooks y lib siguen en español: así los tests y la lógica no cambian. `localize()` los traduce solo al mostrarlos.
  - Los datos de la API no se traducen.
- Sin cambios en servicios, hooks, tests ni `data-lab/`.
- Validado: typecheck, lint, todos los `test:*` y `npm run build` correctos. La desarrolladora revisó el resultado en vivo y lo aprobó (2026-12-05).
