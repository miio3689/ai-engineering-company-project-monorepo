# Agente de soporte de Brasaland (LangGraph)

- **Parte 1:** el flujo RAG del Hito 7 como un **grafo de LangGraph** explícito, con estado mínimo, nodos de una sola responsabilidad, aristas condicionales, **checkpoints** y un **trace** por corrida.
- **Parte 2:** **tools de solo lectura** sobre los servicios en vivo que ya existen en el monorepo: el gestor de incidencias y el gestor de inventario. Desde el hito MCP, esas tools se consumen a través del **servidor MCP** (`mcps/`), nunca directamente. Un **router** decide por sí mismo si la pregunta necesita los manuales (RAG), una tool o ambos.

**Qué se reutiliza:** la lógica RAG no se reescribe. Los nodos llaman a `retrieve()` y `generate_answer()` de `data/pipelines/rag.py` como pasos separados. Nunca se usa el `query()` monolítico, y un test falla si se llama.

| Pieza | Archivo |
|---|---|
| Estado | `services/agent/state.py` |
| Nodos y condición de salida `next_step` | `services/agent/nodes.py` |
| Router (modelo + reglas de respaldo) | `services/agent/router.py` |
| Tool de incidencias | `services/agent/tools/incidents.py` |
| Tool de inventario (extra) | `services/agent/tools/inventory.py` |
| Cliente MCP del agente (OAuth + `langchain-mcp-adapters`) | `services/agent/mcp_client.py` |
| Grafo, compilación y checkpointer | `services/agent/graph.py` |
| Trace por corrida | `services/agent/tracing.py` |
| Ejecución | `services/agent/runner.py` |
| Endpoint `POST /agent/query` | `services/api/routes/agent.py` |
| Chat en vivo por WebSocket (`/agent/chat/ws`): tokens en streaming, abort y reconexión | `services/agent/chat/`, `stream_agent_turn` en `runner.py` (ver `docs/realtime/websocket-chat.md`) |
| Consultar una corrida | `scripts/agent_trace.py` |
| Grabar los traces de los evals | `scripts/record_agent_traces.py` |
| Evals (contra traces grabados) | `tests/pipelines/test_agent_evals.py` |
| Tests del agente como cliente MCP (contra el servidor MCP real) | `tests/mcps/test_agent_mcp_client.py` |
| Tests unitarios del grafo | `tests/pipelines/test_agent_graph.py` |

## Grafo

```mermaid
graph TD;
  START([START]) --> receive_question;
  receive_question -. rejected .-> END([END]);
  receive_question -. valid .-> plan_sources;
  plan_sources -.-> lookup_incidents;
  plan_sources -.-> lookup_stock;
  plan_sources -.-> retrieve;
  lookup_incidents -.-> lookup_stock;
  lookup_incidents -.-> retrieve;
  lookup_stock -.-> retrieve;
  lookup_incidents -.-> generate_answer;
  lookup_incidents -.-> tool_fallback;
  lookup_stock -.-> generate_answer;
  lookup_stock -.-> tool_fallback;
  retrieve -.-> generate_answer;
  retrieve -.-> tool_fallback;
  retrieve -.-> no_information;
  generate_answer --> END;
  tool_fallback --> END;
  no_information --> END;
```

| Nodo | Responsabilidad |
|---|---|
| `receive_question` | Normaliza la pregunta y rechaza una vacía o de menos de 3 caracteres (→ END) |
| `plan_sources` | **Router:** decide las fuentes (`knowledge`, `incidents`, `inventory`) a partir de la pregunta |
| `lookup_incidents` | **Tool:** consulta en vivo del gestor de incidencias (solo GET) |
| `lookup_stock` | **Tool (extra):** consulta en vivo del stock en el gestor de inventario (solo GET) |
| `retrieve` | `rag.retrieve(question)`: chunks de los manuales por encima de `min_score` |
| `generate_answer` | `rag.generate_answer(question, contexto)`. El contexto son los chunks del RAG más los datos encontrados por las tools, marcados como "dato en vivo". Si alguna tool falló, antepone su mensaje honesto |
| `tool_fallback` | Una tool falló (timeout, servicio caído, ticket inexistente) y no hay nada más con qué responder. Responde con honestidad **sin llamar al modelo**: nunca un estado ni un stock inventado |
| `no_information` | Los manuales no tienen nada por encima del umbral: "No tengo información suficiente…", sin llamar al modelo |

**Aristas.** Después de `plan_sources` y de cada fuente, la condición `next_step` decide:
1. Si hay una **fuente planificada sin resultado**, va a su nodo. El orden es fijo: tools en vivo primero, RAG después.
2. Si hay algo con qué responder (chunks o datos de una tool) → `generate_answer`.
3. Si una tool falló o no encontró nada → `tool_fallback`.
4. Si no → `no_information`.

Cada nodo declara solo los destinos que pueden seguirle de verdad.

## Router: RAG, tool o ambos

El usuario nunca indica la fuente. `plan_sources` le pasa la pregunta al modelo de generación con un prompt que describe las tres fuentes. El modelo devuelve un JSON que se valida con `RoutePlan`:

```json
{"sources": ["incidents", "knowledge"], "ticket_id": 3, "incident_status": null, "product": null, "decided_by": "model"}
```

- **Respaldo:** si el modelo falla o devuelve algo inválido, decide `plan_with_rules`, con reglas fijas: número de ticket, palabras de estado y "stock de …". El trace guarda quién decidió (`decided_by`).
- **Plan coherente:** inventario sin producto se descarta, y un plan nunca queda vacío.
- **Ejemplos reales de enrutamiento:**
  - "¿En qué estado está el ticket 3?" → `incidents`
  - "¿Tenemos stock de costilla de cerdo?" → `inventory`
  - "¿Cuántos puntos necesito para el nivel Oro?" → `knowledge`
  - "¿La incidencia 3 sigue abierta y qué dice el protocolo si se desperdician más de 2 kg?" → `incidents` + `knowledge`

## Tools (a través del servidor MCP)

Desde el hito MCP, el agente **no llama directamente** al Incidents Manager ni al inventario. Sus dos nodos de tools son **clientes MCP** del servidor `mcps/brasaland_mcp` (ver `mcps/brasaland_mcp/README.md`):

| Nodo del grafo | Tools MCP que llama | Datos de origen |
|---|---|---|
| `lookup_incidents` | `get_incident` (por número) o `list_incidents` (filtros) | Incidents Manager |
| `lookup_stock` | `get_inventory_stock` | Gestor de inventario |

| | Incidencias | Inventario (extra) |
|---|---|---|
| Entrada tipada | `IncidentQuery(ticket_id, status, category, branch, origin)` | `StockQuery(product)` |
| Salida tipada | `IncidentLookupResult(via, status, incidents: list[IncidentRecord])` | `StockLookupResult(via, status, products: list[ProductStock])` |
| Estados | `found`, `not_found`, `timeout`, `unavailable` | iguales |
| Fallback | "No encontré la incidencia #482…" / "No pude confirmar el estado de la incidencia #3 ahora mismo…" | "No encontré «…» en el inventario…" / "No pude confirmar el stock ahora mismo…" |

- **Cliente MCP:** `services/agent/mcp_client.py` carga las tools del servidor con `langchain-mcp-adapters` (`MultiServerMCPClient`, transporte `streamable_http`). Los errores del servidor (`not_found`, `upstream_timeout`…) se traducen a los estados de arriba.
- **OAuth:** el agente es el cliente `brasaland-agent` de Keycloak (client credentials, secreto `AGENT_OAUTH_CLIENT_SECRET` desde el entorno). Su token solo trae `incidents:read inventory:read`: aunque lo intentara, el servidor MCP le rechazaría cualquier escritura (`insufficient_scope`). El token se guarda hasta poco antes de caducar.
- **Timeout:** `MCP_CALL_TIMEOUT_SECONDS = 8.0` por llamada. Incluye los 4 s que el propio servidor MCP se da para llamar a la API. Si el servidor MCP o Keycloak no responden, la tool devuelve `timeout` o `unavailable` y la corrida termina en `tool_fallback`: el agente no se rompe.
- **Un solo camino:** el cliente HTTP directo anterior (`tools/api_client.py`) se **eliminó**. Un test recorre `services/agent/` y falla si aparece una llamada directa a `/api/incidents`, `/inventory/products` o `/auth/login`. El trace muestra `via: mcp:get_incident` en cada consulta.
- **El enrutamiento no cambió:** el contrato de los nodos (`IncidentQuery` → `IncidentLookupResult`) es el mismo que antes, así que el router, `next_step`, el fallback y los evals siguen igual.
- **Una responsabilidad por tool:** incidencias e inventario son dos nodos y tools MCP distintas.
- **Por qué no se indexan los tickets en el RAG:** su estado cambia en tiempo real. La tool siempre lee el dato actual.

## Estado mínimo

```python
class AgentState(TypedDict, total=False):
    question: str               # pregunta normalizada
    error: str | None           # motivo del rechazo
    plan: dict                  # RoutePlan del router
    context: list[dict]         # chunks de retrieve()
    incident_result: dict       # IncidentLookupResult de la tool de incidencias
    stock_result: dict          # StockLookupResult de la tool de inventario
    answer: str                 # respuesta final
```

**Sin historial de conversación:** cada pregunta se responde sola.

**Fuentes pendientes sin campo propio:** se deducen del propio estado. Una fuente está hecha cuando su campo de resultado existe.

## Compilación y checkpointing

- **Compilación:** `compile_agent_graph()` compila **antes de cualquier ejecución** y falla con `AgentGraphError` si hay errores estructurales. Detecta los de LangGraph, y además los nodos inalcanzables desde START o que no llegan a END.
- **Checkpoints:** se guardan con `SqliteSaver` en `data/agent_runs/checkpoints.sqlite`, uno en **cada transición**. Cada corrida es su propio hilo (`thread_id = run_id`).
  - Un test pausa una corrida antes de `generate_answer` y la retoma desde el checkpoint.

## Trace de cada corrida

Se escribe un JSON por corrida en `data/agent_runs/traces/<run_id>.json` (fuera de Git), construido con el `stream_mode="debug"` de LangGraph. Recoge:
- los nodos en orden, con su paso, su duración, lo que produjo y la ruta siguiente;
- el plan del router;
- los resultados completos de cada tool;
- los chunks del RAG;
- la respuesta.

El campo **`sources_used`** resume qué fuentes se usaron, **en orden** y con su resultado. Por ejemplo:

```json
"sources_used": [
  {"source": "incidents_tool", "node": "lookup_incidents", "outcome": "found"},
  {"source": "rag", "node": "retrieve", "outcome": "4 chunks"}
]
```

```bash
uv run python scripts/agent_trace.py                  # últimas corridas
uv run python scripts/agent_trace.py <run_id>         # trace + fuentes + historial de checkpoints
uv run python scripts/agent_trace.py <run_id> --json  # export del trace
```

El endpoint solo devuelve `answer` y `run_id`. El trace, con sus fuentes y puntuaciones, se queda en el servidor.

## Evals

Hay 12 casos en `tests/pipelines/fixtures/agent_eval_cases.json`:

| Tipo | Casos |
|---|---|
| Manuales (RAG) | 4 casos + 1 fuera de alcance |
| Tool de incidencias | ticket, abiertas, ticket inexistente, servicio caído |
| Combinado | ticket + manual |
| Stock | 1 caso |
| Pregunta vacía | 1 caso |

`scripts/record_agent_traces.py` los ejecuta **una vez en vivo** (Qdrant, los modelos de 4Geeks y las APIs reales) y guarda sus traces en `tests/pipelines/fixtures/agent_traces/`. El caso "servicio caído" se graba con la tool apuntando a un puerto cerrado, así que su trace es la ruta de fallback real.

Los evals **leen esos traces**; no llaman a nada en vivo:

```bash
uv run --group test python -m pytest tests/pipelines/test_agent_evals.py -v
```

**Qué comprueban:**
- **Enrutamiento:**
  - las preguntas de manuales usan el RAG y ninguna tool;
  - las de tickets usan la tool de incidencias y no el RAG;
  - las de stock, la tool de inventario;
  - la combinada, la tool y luego el RAG;
  - el router decidió por sí mismo (`decided_by = model`).
- **Trace:** ruta exacta, `sources_used` en orden, aristas reales, duraciones y checkpoints.
- **Fallback:** el ticket inexistente y el servicio caído terminan en `tool_fallback` sin generar y sin inventar estado, y la corrida se completa.
- **Anclaje:**
  - en los manuales del BRIEFING ("50 puntos", "soya" y "maní", "Lucía Fernández"…);
  - en los datos vivos: la respuesta dice el estado real del ticket y el stock real;
  - no hay cifras ni alérgenos sin respaldo en las fuentes.

Estos evals amplían los tests RAG (`tests/pipelines/test_rag.py`), que siguen pasando. Hay que volver a grabar los traces si cambian el grafo, los prompts, los manuales, el índice o los datos de prueba.

## Endpoint

`POST /agent/query` convive con `POST /knowledge/query`.

- **Petición:** `{ "question": "..." }`.
- **Respuesta:** `{ "answer": "...", "run_id": "..." }`.
- **Sin lógica propia:** el endpoint invoca el grafo y traduce el resultado a HTTP.
  - Pregunta rechazada → **422**.
  - Fallo de un nodo → **503** con un mensaje claro y la referencia `run_id`.
  - Si falla una tool, **no** es un error: el grafo responde por la ruta de fallback.
