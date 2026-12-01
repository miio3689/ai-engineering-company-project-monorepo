# Notificaciones SSE de tickets de RFP (Sistemas en Tiempo Real, Parte 1)

Antes, Marketing (el equipo de Camila Ospina) solo se enteraba de una RFP nueva recargando el dashboard `/rfp`. Ahora el servidor empuja la notificación en cuanto el ticket entra al flujo, y la pantalla la muestra sola.

## Recorrido

```
POST /rfp/tickets (UI) → worker Celery: grafo rfp_intake
   classify (RFP válida) → extract_metadata → publish("rfp_ticket_created")   (ticket en «analizando»)
                                                    │  XADD
                                                    ▼
                                   Redis Stream brasaland:realtime_events (≈1000 eventos)
                                                    │  XREAD BLOCK / XRANGE
                                                    ▼
GET /events/stream (API existente, mismo JWT) ──SSE──► uis/backoffice /rfp (fetch + ReadableStream)
```

- **Productor:** `data/pipelines/rfp_intake/graph.py`, en `announce_new_ticket`, publica justo después de `extract_metadata`. En ese momento el clasificador ya aceptó el documento como RFP válida, el ticket sigue en `analizando` y ya se conocen el cliente, la ubicación y el servicio.
  - Los documentos descartados nunca notifican.
  - Cada ticket se anuncia una sola vez (`SET NX`), aunque haya reintentos o reprocesos.
  - Si Redis no responde, el flujo sigue: la lista de tickets en PostgreSQL es la fuente de verdad.
- **Bus:** `data/pipelines/realtime_events.py`, un Redis Stream con tope (`MAXLEN`). Cada evento tiene un id ordenado.
- **Endpoint:** `services/api/routes/events.py`, `GET /events/stream`, en el mismo API de siempre.
- **Cliente:** `uis/backoffice/services/realtime-events.ts` y `lib/sse.ts`. Se integra en el hook `use-rfp-tickets.ts` y en `components/rfp-live-notifications.tsx`.

No se llama a ningún modelo ni agente en esta capa.

## Evento `rfp_ticket_created`

```text
id: 1796133575224-0
event: rfp_ticket_created
data: {"ticket_id": "TCK-b29f6ad7cdec", "rfp_id": "RFP-5afad6a648c4", "client_name": "Andes Tech Solutions", "location": "Medellín", "service_type": "catering_recurrente", "status": "analizando", "created_at": "2026-12-01T13:59:17.968405+00:00"}
```

Es la salida real del stack en vivo.

- `data` lleva solo los campos del ticket, sin un sobre `{"event","data"}` anidado.
- **Nombres:** se usan los mismos campos y valores que el sistema de RFPs ya construido (`rfp_ticket` y `rfp_metadata`), como exige el §5 del BRIEFING. El ejemplo del BRIEFING traduce los valores al inglés (`analyzing`, `recurring_catering`), pero el sistema real usa los del BRIEFING del Hito 9 (`analizando`, `catering_recurrente`), así que no se inventan otros.
- **Eventos de control:**
  - `stream_open`: da el cursor inicial, para poder reanudar aunque no llegue ningún evento.
  - `resync`: avisa de que hay que recargar la lista.
  - `: keep-alive`: comentario cada 15 s.
  - `retry: 3000`: retardo base de reconexión.

  Nunca se emite un evento genérico `message`.

## Endpoint `GET /events/stream`

- **Autenticación:** el mismo JWT del backoffice (`Depends(get_current_user)`, `Authorization: Bearer …`). Sin token, o con uno no válido, responde 401 sin leer ningún evento.
- **Cabeceras:** `Content-Type: text/event-stream`, `Cache-Control: no-cache, no-transform`, `Connection: keep-alive` y `X-Accel-Buffering: no`.
- **Keep-alive:** si no hay eventos, el `XREAD BLOCK` de 15 s termina y se envía `: keep-alive`. El socket de Redis espera 25 s: con menos, la lectura bloqueante se cortaba (fallo encontrado en la prueba en vivo).
- **Reciclado:** cada conexión se recicla a los 30 minutos; el cliente reconecta con su `Last-Event-ID` sin perder nada.
- **Errores:** Redis caído → 503 con un mensaje claro. CORS permite la cabecera `Last-Event-ID`.

## Cliente: reconexión y recuperación

- Usa `fetch` y `ReadableStream`, no `EventSource`, para que el JWT viaje en `Authorization` (`apiRequest` lo añade, como en cualquier otra llamada).
- **Backoff progresivo:** 1 s, 2 s, 4 s, 8 s, 16 s, con un máximo de 30 s y ±20 % de jitter. Se aplica tras un corte de red, una respuesta 5xx o Redis caído. Vuelve a 1 s cuando el stream se abre. Si la sesión caducó (401), no reintenta: el usuario va a `/login`.
- **Estrategia de recuperación: replay por `Last-Event-ID`.** Al reconectar, el cliente envía el último id que vio y el servidor reenvía con `XRANGE` lo que se perdió.
  - Si el cliente estuvo fuera más tiempo del que cubre el stream (o el id no es válido), el servidor envía `resync` y el dashboard recarga la lista una vez. Después, el SSE sigue solo con lo nuevo.
  - Nunca hay un hueco silencioso.
- **Deduplicación:** `mergeCreatedTicket` no añade un `ticket_id` que ya esté en la lista, y el aviso destacado de cada ticket solo aparece una vez (un `Set` de ids anunciados). Así, aunque el replay reenvíe un ticket que ya se había visto, la UI no lo duplica.
- **UI:**
  - Una tarjeta índigo "🔔 Nueva RFP · requiere procesamiento", con cliente, ubicación, servicio, `ticket_id` y estado, y los botones "Ver ticket" y "Descartar".
  - Una etiqueta "Nueva" en la lista.
  - El indicador "En vivo / Reconectando en N s (intento k) / Sesión caducada".

  Al recibir un evento, el ticket se añade desde el payload, sin volver a pedir toda la lista.

## Pruebas

| Archivo | Qué cubre |
| --- | --- |
| `tests/realtime/test_sse_events.py` | El endpoint por HTTP: `text/event-stream`, `event: rfp_ticket_created` con `id:`, JSON de `data` con los campos del BRIEFING, keep-alive, 401 sin JWT, evento en vivo, replay con `Last-Event-ID` sin repetir lo ya visto, `resync` por id antiguo o no válido, 503 con Redis caído, idempotencia y regresión del timeout del socket |
| `tests/pipelines/test_rfp_intake.py` (`…announced_once…`) | El grafo real de la Parte 1 publica una vez, con `status = analizando` y los campos del BRIEFING, y el documento descartado no publica |
| `uis/backoffice/tests/realtime-events.test.mjs` (`npm run test:realtime`) | Parser SSE con tramas partidas; secuencia del backoff; reconexión tras un corte y dos fallos de red con `Last-Event-ID` en la reconexión, JWT en `Authorization` y sin duplicar el ticket repetido por el replay; `resync` → recarga única |

### Verificación en vivo (Docker y el modelo de 4Geeks)

1. `curl -i http://localhost:8000/events/stream` sin token → `401 Unauthorized`.
2. El preflight de CORS desde `http://localhost:3001` permite `Authorization` y `Last-Event-ID`.
3. Con el generador SSE abierto, se sube `brasaland-request-2.pdf` por la cola de Celery. Llega `stream_open`, a los 15 s `: keep-alive` y, 16 s después de la subida, `rfp_ticket_created` (el payload de arriba).
4. Al reconectar con el `Last-Event-ID` anterior, se repite solo ese ticket.

### Verificación manual en el navegador (reconexión)

1. Abre `http://localhost:3001/rfp` con sesión iniciada: el indicador dice **En vivo**.
2. En otra pestaña, sube `brasaland-request-2.pdf`. Sin recargar, aparece la tarjeta índigo "Nueva RFP" (unos 15–20 s después) y el ticket arriba de la lista con la etiqueta "Nueva".
3. Sube otra RFP (`brasaland-request-1.pdf`) y, nada más aceptarse la subida, ejecuta `docker compose stop api`. El indicador pasa a **Reconectando en 1 s, 2 s, 4 s…** (el backoff crece). Mientras tanto, el worker sigue procesando y publica el evento con el API caído.
4. Espera unos 30 s y ejecuta `docker compose start api`. El cliente reconecta con su `Last-Event-ID`, recibe el ticket que se publicó mientras estaba desconectado (replay) y muestra su tarjeta una sola vez. El ticket anterior no se repite.

## Preguntas de diseño

**Conexiones independientes o una capa compartida (2 o 50 personas).**
- Cada pestaña abre su propia conexión SSE e independiente. Cada una mantiene su cursor (`Last-Event-ID`) y su replay; no hay estado compartido entre usuarios, solo el Redis Stream.
- Con 2 personas es lo más simple y correcto.
- Con 50, cada conexión ocupa un `XREAD BLOCK` (una conexión del pool de Redis) y una corrutina en el API. Uvicorn lo aguanta, porque son conexiones inactivas casi todo el tiempo, y Redis también.
- El siguiente paso, si creciera, es una capa intermedia por proceso del API: un único lector del stream que reparte cada evento a colas `asyncio` por cliente. El replay de cada reconexión seguiría saliendo del mismo stream. Más allá, un broker o servicio SSE dedicado (o un CDN que soporte streaming) delante de varios procesos del API.
- El reciclado de conexiones a los 30 minutos reparte la carga entre procesos sin perder eventos.

**Estrategia de recuperación y duplicados.** Se eligió el replay corto por `Last-Event-ID` sobre un Redis Stream con tope. Como respaldo, `resync` provoca una recarga de la lista cuando el hueco supera lo que guarda el stream. Los duplicados se evitan en tres capas: el productor anuncia cada ticket una sola vez (`SET NX`), el servidor solo reenvía ids posteriores al último visto y el cliente deduplica por `ticket_id`.

**Por qué SSE y no WebSockets.** El flujo es unidireccional: el servidor avisa y el navegador escucha. SSE va sobre HTTP normal, así que reutiliza el mismo API, el mismo JWT, CORS y proxies. Además, el protocolo ya trae `id` y `Last-Event-ID` para reanudar y `retry` para la reconexión, sin un protocolo propio encima. Dejaría de ser la herramienta adecuada si el usuario tuviera que reaccionar al ticket por el mismo canal, con mensajes frecuentes del cliente al servidor (asignárselo, comentar o aprobar en vivo, chat). Ahí conviene un WebSocket bidireccional, que es justo la Parte 2. Las acciones puntuales, como aprobar, pueden seguir siendo `POST` normales aunque las notificaciones lleguen por SSE.
