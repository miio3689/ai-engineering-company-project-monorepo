# Chat en vivo con el Manager support agent por WebSocket (Sistemas en Tiempo Real, Parte 2)

Antes, un encargado de local enviaba una pregunta al agente de soporte, esperaba y recibía la respuesta entera de golpe. Si el agente se desviaba (local equivocado, proveedor incorrecto), no podía corregirlo hasta el final. Ahora la respuesta llega token a token y el encargado puede interrumpirla y redirigirla en el mismo canal.

El agente es el mismo de siempre (`services/agent/`): no cambia su lógica, sus herramientas, su memoria ni sus guardrails. Solo cambia el canal por el que habla.

## Recorrido

```
uis/backoffice /knowledge (chat)                         services/api/routes/agent.py
  WebSocket /agent/chat/ws?session_id=chat_… ──────────► chat_socket (JWT en el primer frame)
     ▲  session_snapshot / user_message / token_chunk         │ user_message / interrupt_requested
     │  generation_interrupted / generation_completed        ▼
     │                                         ChatHub (services/agent/chat/hub.py)
     │                                           una Generation por sesión: tarea asyncio + hilo
     │                                                   │ stream_agent_turn (runner.py)
     │                                                   ▼ grafo del agente, stream_mode=["debug","custom"]
     │                                           rag._chat: stream=True del modelo de 4Geeks
     │                                                   │ deltas → AnswerExtractor → LiveGuard
     │                                                   ▼
     └──────────── ChatBroker.publish("chat.<session_id>") ── pub/sub en memoria, una cola por suscriptor
```

| Pieza | Archivo |
| --- | --- |
| Sesión y mensajes (`ChatSession`, `ChatMessage`) | `services/agent/chat/store.py` |
| Pub/sub, turnos, abort y snapshot | `services/agent/chat/hub.py` |
| Texto visible: JSON → respuesta y guardrail en vivo | `services/agent/chat/live_text.py` |
| Turno en streaming del grafo | `services/agent/runner.py` (`stream_agent_turn`) |
| Streaming y cancelación de la llamada al modelo | `data/pipelines/rag.py` (`_chat`, `GenerationCancelled`) |
| Endpoint WebSocket y sesiones REST | `services/api/routes/agent.py` |
| Cliente WebSocket y reductor de eventos | `uis/backoffice/services/agent-chat.ts` |
| Hook y UI | `uis/backoffice/hooks/use-agent-chat.ts`, `components/knowledge-assistant.tsx` |

## Sesión de chat (BRIEFING §3)

`ChatSession` tiene exactamente los campos del BRIEFING: `session_id`, `agent_id` (`manager_support`), `user_id` (el encargado), `location_id`, `status` (`active`, `interrupted`, `closed`) y `created_at`. Se guarda en la misma base de datos del backoffice (tabla `chat_session`).

- `location_id` es uno de los 14 locales de Brasaland, con el mismo slug que el gestor de incidencias y la memoria del agente (`miami_doral`, `medellin_centro`…).
- `status`: `interrupted` tras un abort sin mensaje nuevo, `active` al empezar un turno y `closed` con `POST /agent/chat/sessions/{id}/close`. Una sesión cerrada no acepta conexiones (cierre 4409).
- El historial (`chat_message`) guarda cada mensaje con `message_id`, rol, contenido y estado (`sent`, `streaming`, `completed`, `interrupted`, `failed`).

**`session_id` y LangGraph.** El `session_id` es:

- el `conversation_id` del agente, donde vive su propuesta de memoria pendiente;
- la clave del historial;
- el prefijo del hilo de LangGraph de cada turno: `thread_id = <session_id>:<message_id>`.

No se reutiliza el mismo `thread_id` para todos los turnos porque el estado del agente es por pregunta (decisión de la Parte 1 del agente): `next_step` mira qué resultados están presentes, así que un hilo compartido arrastraría los resultados del turno anterior al siguiente. Cambiar eso sería tocar la lógica del agente, que queda fuera de alcance. La rehidratación sale del historial de mensajes, que es además el único sitio donde existe el texto parcial de un mensaje interrumpido (un checkpoint no lo tiene, porque el nodo no llegó a terminar).

REST:

- `POST /agent/chat/sessions {location_id}` → 201 con la sesión.
- `GET /agent/chat/sessions` → las del usuario, de la más reciente a la más antigua.
- `POST /agent/chat/sessions/{id}/close` → `closed`.

## Contrato de eventos (BRIEFING §4)

Todo frame es `{"event": <nombre>, "data": {...}}`. Los nombres son explícitos y no se mezcla ningún payload de RFP de la Parte 1.

| Dirección | Evento | `data` |
| --- | --- | --- |
| cliente → servidor | `auth` | `token` (primer frame) |
| cliente → servidor | `user_message` | `session_id`, `text` |
| cliente → servidor | `interrupt_requested` | `session_id`, `new_input` (vacío = solo detener) |
| servidor → cliente | `session_snapshot` | `session_id`, `agent_id`, `location_id`, `status`, `messages[]`, `generating` |
| servidor → cliente | `user_message` | `session_id`, `message_id`, `text` (eco para todos los suscriptores) |
| servidor → cliente | `token_chunk` | `session_id`, `message_id`, `token`, `sequence` |
| servidor → cliente | `generation_interrupted` | `session_id`, `message_id`, `status: "interrupted"` |
| servidor → cliente | `generation_completed` | `session_id`, `message_id`, `text`, `memory_pending` |
| servidor → cliente | `generation_failed` | `session_id`, `message_id`, `detail` |
| servidor → cliente | `error` | `session_id`, `code`, `detail` (`generation_in_progress`, `invalid_text`, `unknown_event`…) |

Sobre el ejemplo del BRIEFING se añaden dos campos:

- `message_id` en `token_chunk`: indica a qué mensaje pertenece cada token, para no mezclar los de la generación interrumpida con los de la nueva.
- `text` en `generation_completed`: es la respuesta final del agente tras `guard_output`. Casi siempre coincide con lo que ya se vio; puede añadir la pregunta de memoria o un aviso de herramienta, o redactar algo que el guardrail en vivo retuvo.

## Autenticación y vínculo con la sesión

- El mismo JWT del backoffice (`get_current_user`).
- **Primer frame:** `{"event": "auth", "data": {"token": …}}` en los primeros 5 s. Es lo que usa la UI, para que el token no quede en la URL. En la prueba en vivo se vio que uvicorn escribe la URL completa en el log de acceso, `?token=…` incluido.
- **`?token=`** también se acepta: si no es válido, se rechaza en el handshake (403) sin abrir el socket.
- Sin token válido: cierre `4401` antes de cualquier evento de chat.
- `session_id` obligatorio en la URL. Sesión de otro usuario → `4403`; inexistente → `4404`; cerrada → `4409`. El cliente no reintenta estos cierres.
- Como la autenticación va por token y no por cookies, otra web no puede abrir un socket en nombre del usuario (sin riesgo de *cross-site WebSocket hijacking*).

## Streaming de tokens

- **Modo de LangGraph: `custom`.** El agente llama al modelo con el SDK de OpenAI directamente, no con un chat model de LangChain, así que el modo `messages` no vería sus tokens. `rag._chat`, cuando corre dentro de un turno del chat (su config trae `cancel_event`), llama al modelo con `stream=True` y escribe cada delta con `get_stream_writer()`. El runner usa `stream_mode=["debug", "custom"]`: `debug` alimenta el trace igual que antes y `custom` lleva los tokens.
- **Solo se streamea la respuesta.** Únicamente los nodos `generate_answer` y `casual_reply` emiten tokens. El router, el clasificador de memoria y un reintento de fidelidad nunca se muestran en vivo.
- **Solo el texto de la respuesta.** `generate_answer` pide al modelo JSON `{"respuesta": …, "propuesta_memoria": …}`. `AnswerExtractor` decodifica en vivo solo el valor de `respuesta` (con escapes partidos entre deltas), así que el JSON y la propuesta de memoria nunca se ven.
- **Guardrails en vivo.** `LiveGuard` aplica `check_output` al texto antes de que salga cada token. Retiene la palabra que se está escribiendo y cualquier número al final (podría ser un teléfono), para redactar un email o un teléfono antes de mostrarlo. Si el guardrail bloquearía la respuesta (instrucciones internas, receta con cantidades, proveedores, nómina), el stream se para y `generation_completed` trae la respuesta segura del agente.
- **Medido en vivo:** el primer token llega unos 3–5 s después de la pregunta, tras el router y la búsqueda; desde ahí, la respuesta se va escribiendo por trozos.

## Abort: interrumpir y redirigir

Al recibir `interrupt_requested`, en este orden:

1. **Compuerta.** La generación se marca cerrada en el bucle de eventos. Desde ese momento no se publica nada más de ella: un delta que llegue tarde del hilo se descarta, así que nunca hay un `token_chunk` después de `generation_interrupted`.
2. **Cancelación real.** Se activa su `cancel_event`. `rag._chat` lo comprueba entre deltas, lanza `GenerationCancelled` y **cierra el stream HTTP con el modelo**, que deja de generar. El runner también lo comprueba entre nodos, así que no se ejecuta ningún nodo más. El trace queda con `status = interrupted`.
3. **Mensaje parcial.** Se publica `generation_interrupted` y el mensaje del asistente se guarda con el texto ya mostrado y `status = interrupted`. No se borra ni se sobrescribe.
4. **Turno nuevo.** Si `new_input` no está vacío, empieza un turno nuevo: `user_message` y un mensaje nuevo del asistente con otro `message_id`. Como el agente no guarda historial en su estado, la pregunta que recibe lleva la corrección y, entre paréntesis, la pregunta interrumpida, para que sepa qué se corrige.

Esto **no** es `interrupt()` de LangGraph (HITL): nada se pausa ni se reanuda, la generación se cancela. Este chat no usa `interrupt()`.

Un `user_message` mientras el agente responde se rechaza con `error` `generation_in_progress`. La UI no lo envía: mientras el agente escribe, enviar es siempre `interrupt_requested`.

## Pub/sub (BRIEFING §5)

- **Canal por sesión:** `chat.<session_id>`. `ChatBroker` es un pub/sub en memoria con una cola `asyncio` por suscriptor; basta porque el API corre en un solo proceso.
- **La generación es de la sesión, no del socket.**
  - Un socket que se cae no la detiene.
  - Varios sockets en la misma sesión (el encargado y un supervisor) reciben los mismos eventos de una única llamada al agente.
  - Un socket nuevo no vuelve a llamar al agente.
- Cada sesión tiene su propio candado, para que dos frames simultáneos no arranquen dos turnos.
- Las escrituras en la base de datos se hacen en un hilo aparte (`asyncio.to_thread`). Primero se publica y después se guarda, así que una escritura lenta no frena los tokens de nadie. En la prueba en vivo, el aviso de interrupción pasó de 1,4 s a 0,15 s con este cambio.

## Reconexión sin perder el hilo

- **Cliente:**
  - Backoff progresivo: 1 s, 2 s, 4 s… hasta 30 s, con ±20 % de jitter (la misma función que el SSE de la Parte 1).
  - Siempre el mismo `session_id`.
  - Vuelve a 1 s en cuanto recibe un snapshot.
- **Rehidratación:**
  - El servidor se suscribe primero y luego lee el historial, así que no se pierde nada publicado entretanto.
  - Envía `session_snapshot` antes de cualquier otro evento: el historial completo, más el mensaje que se está escribiendo con su texto parcial y su último `sequence`.
  - Después solo envía lo que el snapshot no contiene.
- **El cliente no aplica tokens hasta tener el snapshot de la conexión actual.** Tampoco aplica un `sequence` repetido o fuera de orden, así que nunca duplica texto.
- Un mensaje que quedó en `streaming` sin generación viva (por ejemplo, el API se reinició a mitad de respuesta) se restaura como `interrupted`, nunca con un cursor parpadeando para siempre.
- Al recargar la página, la UI retoma la última sesión abierta del usuario (`GET /agent/chat/sessions`).

## UI (`/knowledge`)

El asistente de `/knowledge` era la interfaz de preguntas existente, con petición/respuesta a `/knowledge/query`. Ahora es el chat en vivo con el Manager support agent, que también responde con los manuales (RAG) y además con incidencias, inventario y memoria. `POST /knowledge/query` y `POST /agent/query` siguen funcionando para otros clientes.

- Tarjeta de altura fija desde el primer momento: ocupa el alto que queda en pantalla bajo el menú del backoffice (entre 352 y 768 px; se recalcula al redimensionar), así que la página no se desplaza y el campo de texto siempre está a la vista. La cabecera y el campo de texto con sus botones quedan anclados; solo la lista de mensajes se desplaza, con su propia barra. La lista sigue el texto nuevo solo si estás abajo del todo: si subes a leer, no te arrastra.
- "Detener" ocupa siempre su sitio (desactivado si el agente no responde) y "Enviar" tiene ancho fijo, así que ningún botón se mueve al empezar o terminar una respuesta.
- Selector de local, "Empezar conversación" / "Nueva conversación" e indicador **En vivo / Reconectando en N s (intento k) / Sesión caducada**.
- La respuesta se escribe en vivo, con un cursor.
- **Mientras el agente escribe:**
  - el campo pasa a "Corrige o redirige al agente";
  - "Interrumpir y enviar" manda `interrupt_requested` con el texto;
  - "Detener" para sin escribir nada.
- El mensaje cortado queda en gris con "⏹ Interrumpido · respuesta parcial". La respuesta redirigida es un mensaje nuevo debajo.

## Pruebas

| Archivo | Qué cubre |
| --- | --- |
| `tests/realtime/test_chat_websocket.py` (15) | Contrato por el WebSocket real: snapshot, `user_message`, `token_chunk` (campos, `sequence` 1…n, solo el texto de la respuesta), `generation_completed`. Abort a mitad de respuesta: ningún token de la generación original tras `generation_interrupted`, el productor deja de generar (medido), parcial `interrupted` conservado y turno nuevo con `new_input`. Detener sin texto. `generation_in_progress`. Reconexión con el mismo `session_id` (historial) y a mitad de respuesta (parcial + solo tokens nuevos, sin repetir ni saltar). Mensaje cortado por un reinicio. JWT (`?token=` y primer frame, 4401), vínculo con la sesión (4403, 4404, 4409, `session_id` obligatorio). Sesiones REST. Dos suscriptores con una sola llamada al agente. Extracción del JSON y guardrail en vivo. Grafo real: solo streamea `generate_answer` y cancelar cierra el stream del modelo y detiene el grafo |
| `uis/backoffice/tests/agent-chat.test.mjs` (6, `npm run test:chat`) | Reductor: tokens en orden y sin duplicados, interrupción con parcial y mensaje nuevo, rehidratación antes de tokens nuevos. Socket: JWT en el primer frame (no en la URL), reconexión con backoff y el mismo `session_id`, sin reintentos ante 4401/4403 |

### Verificación en vivo (Docker y el modelo de 4Geeks)

Script contra el API en marcha, con la cuenta de servicio del agente:

1. Sin autenticación → cierre `4401`. `?token=not-a-jwt` → handshake rechazado (`403`).
2. Pregunta larga sobre Brasa Points en Medellín Centro: primer token a los 3,4 s.
3. Interrupción con "espera, pregunté por el local de Miami Doral: ¿cómo se canjean allí?" a los 3,78 s:
   - `generation_interrupted` a los 3,93 s;
   - 24 tokens de la respuesta original antes y **0 después**;
   - el trace de ese turno: `status = interrupted`, con `GenerationCancelled` en `generate_answer` y sin `guard_output`, porque la generación se cortó de verdad;
   - el turno nuevo responde sobre Miami Doral.
4. Reconexión con el mismo `session_id`: el snapshot devuelve los 4 mensajes (pregunta, parcial `interrupted`, corrección y respuesta `completed`).

### Verificación manual en el navegador

1. Inicia sesión y abre `http://localhost:3001/knowledge`. Elige un local y pulsa "Empezar conversación": el indicador dice **En vivo**.
2. Pregunta algo largo (por ejemplo, cómo funciona Brasa Points paso a paso). La respuesta se va escribiendo.
3. Mientras escribe, teclea una corrección y pulsa "Interrumpir y enviar":
   - la respuesta se corta al momento y queda "⏹ Interrumpido";
   - debajo aparece tu corrección y una respuesta nueva.
4. Reconexión: ejecuta `docker compose stop api`. El indicador pasa a **Reconectando en 1 s, 2 s, 4 s…**. Ejecuta `docker compose start api`: vuelve a **En vivo** con la misma conversación.
5. Recarga la página: se retoma la misma sesión con todo el historial.

## Preguntas de diseño

**¿Por qué WebSockets y no lo de la Parte 1?**

SSE es de un solo sentido: el servidor habla y el navegador escucha. Aquí el requisito que obliga a un canal bidireccional es la interrupción: el cliente tiene que enviar `interrupt_requested` (y el mensaje nuevo) **mientras** el servidor sigue enviando `token_chunk` de la misma generación, y el servidor tiene que reaccionar al instante sobre esa generación concreta.

Con SSE habría que abrir peticiones `POST` aparte y correlacionarlas con un stream que vive en otra conexión. Con un WebSocket, el abort viaja por el mismo canal y en orden con los tokens, y el servidor sabe a qué sesión y a qué generación se refiere.

**Varios clientes en la misma sesión (un supervisor observando).**

Productor y consumidores están desacoplados. La generación pertenece a la sesión: hay una por sesión, con un candado, y publica cada evento una sola vez en `chat.<session_id>`. Cada socket es solo un suscriptor con su cola.

Felipe puede observar la conversación del encargado en vivo y recibe exactamente los mismos eventos, en el mismo orden, sin una segunda llamada al agente (hay un test que lo comprueba). Un suscriptor que llega tarde recibe el snapshot (historial, parcial y `sequence`) y luego solo lo nuevo.

Con varios procesos del API, el broker en memoria se sustituiría por uno compartido (Redis Pub/Sub o Streams, como en la Parte 1) sin cambiar ni el productor ni los sockets. La generación seguiría corriendo en un solo proceso, protegida por un candado distribuido.

**Abort del stream frente a `interrupt()` de LangGraph.**

No se usa `interrupt()`. `interrupt()` pausa el grafo para que un humano decida y luego se reanuda desde el checkpoint: es lo que usa el flujo de RFPs (Hito 9) para las aprobaciones.

Aquí no se reanuda nada: la generación se cancela. Primero, la compuerta en el servidor (no se publica nada más). Después, el `cancel_event` cierra el stream HTTP con el modelo y detiene el grafo entre nodos. El trace queda `interrupted`.

El mensaje parcial del asistente se conserva tal y como se vio, marcado `interrupted`, y no se reescribe. El siguiente turno es un mensaje nuevo, con otro `message_id` y otro hilo de LangGraph, cuya pregunta lleva la corrección del encargado y la referencia a la pregunta interrumpida.
