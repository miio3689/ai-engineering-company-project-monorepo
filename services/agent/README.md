# Agente de soporte de Brasaland (LangGraph), Parte 1

El flujo RAG del Hito 7 convertido en un **grafo de LangGraph** explícito. Tiene estado mínimo, nodos de una sola responsabilidad y aristas condicionales, y cada corrida deja **checkpoints** y un **trace** consultable.

No reescribe la lógica RAG. Los nodos llaman a `retrieve()` y `generate_answer()` de `data/pipelines/rag.py` como **dos pasos separados**. Nunca se usa el `query()` monolítico, y un test falla si se llama.

| Pieza | Archivo |
|---|---|
| Estado | `services/agent/state.py` |
| Nodos y condiciones de salida | `services/agent/nodes.py` |
| Grafo, compilación y checkpointer | `services/agent/graph.py` |
| Trace por corrida | `services/agent/tracing.py` |
| Ejecución (respuesta + trace + checkpoints) | `services/agent/runner.py` |
| Endpoint `POST /agent/query` | `services/api/routes/agent.py` |
| Consultar una corrida | `scripts/agent_trace.py` |
| Grabar los traces de los evals | `scripts/record_agent_traces.py` |
| Evals (contra traces grabados) | `tests/pipelines/test_agent_evals.py` |
| Tests unitarios del grafo | `tests/pipelines/test_agent_graph.py` |

## Grafo

```mermaid
graph TD;
  __start__([START]) --> receive_question;
  receive_question -. rejected .-> __end__([END]);
  receive_question -. valid .-> retrieve;
  retrieve -. has_context .-> generate_answer;
  retrieve -. no_context .-> no_information;
  generate_answer --> __end__;
  no_information --> __end__;
```

| Nodo | Responsabilidad | Salida |
|---|---|---|
| `receive_question` | Normaliza la pregunta y rechaza una vacía o de menos de 3 caracteres | `rejected` → END · `valid` → `retrieve` |
| `retrieve` | `rag.retrieve(question)`: los chunks por encima de `min_score` (0,40), que pueden ser ninguno | `has_context` → `generate_answer` · `no_context` → `no_information` |
| `generate_answer` | `rag.generate_answer(question, context)` con el contexto que ya produjo `retrieve` (voz del BRIEFING y salvaguarda de cifras y alérgenos) | END |
| `no_information` | Respuesta honesta ("No tengo información suficiente…") **sin llamar al modelo**: no se genera sobre contexto vacío | END |

**Aristas.** Las dos bifurcaciones son `add_conditional_edges` con condiciones sobre el estado: `after_receive` y `after_retrieve`. No hay una secuencia fija.

## Estado mínimo

```python
class AgentState(TypedDict, total=False):
    question: str              # pregunta normalizada
    context: list[dict]        # payloads de retrieve() (solo los que pasan min_score)
    answer: str                # respuesta final
    error: str | None          # motivo del rechazo de la pregunta
```

**Sin historial de conversación.** Cada pregunta sobre los manuales se responde sola: la respuesta sobre el nivel Oro no depende de lo que se preguntó antes. Arrastrar el historial solo añadiría tokens y ruido al trace. Si la Parte 2 necesita preguntas de seguimiento, se añadirá entonces un campo con su justificación.

## Compilación

`compile_agent_graph()` compila el grafo **antes de cualquier ejecución**. La API lo compila una sola vez, en su primer uso. Falla con `AgentGraphError` y un mensaje claro en dos casos:
- **Errores que detecta LangGraph:** sin entrada desde START, o una arista a un nodo que no existe.
- **Errores que LangGraph no detecta:** un nodo al que no se llega desde START, o que no llega a END. Lo comprueba `_check_structure`.

## Checkpointing

Usa `SqliteSaver` en `data/agent_runs/checkpoints.sqlite`, fuera de Git. Cada corrida es su propio hilo (`thread_id = run_id`).
- **Qué guarda:** LangGraph guarda un checkpoint en **cada transición**: entrada, START y uno tras cada nodo. Una corrida completa tiene 5.
- **Inspección:** el estado entre nodos se puede consultar después. Por ejemplo, el `context` justo antes de generar.
- **Reanudación:** el test `test_a_run_can_be_paused_and_resumed_from_its_checkpoint` interrumpe antes de `generate_answer` y retoma desde el checkpoint sin volver a recuperar.

## Trace de cada corrida

No hay acceso a LangSmith, así que el trace es un log estructurado propio. Se escribe un JSON por corrida en `data/agent_runs/traces/<run_id>.json`, construido con el `stream_mode="debug"` de LangGraph. Recoge:
- la pregunta;
- cada nodo ejecutado, en orden, con su paso, su duración, lo que produjo (en `retrieve`, cada chunk con fuente, sección, puntuación y texto) y la ruta que tomó después (`next`);
- la respuesta final o el error;
- el estado (`completed`, `rejected` o `failed`);
- el número de checkpoints.

Si un nodo falla, el trace se guarda igualmente, con el nodo y el error.

```bash
uv run python scripts/agent_trace.py                  # últimas corridas
uv run python scripts/agent_trace.py <run_id>         # trace + historial de checkpoints
uv run python scripts/agent_trace.py <run_id> --json  # export del trace
```

El trace incluye fuentes y puntuaciones, así que **se queda en el servidor**. El endpoint solo devuelve `answer` y `run_id`, para poder localizar el trace.

## Evals

Los casos están en `tests/pipelines/fixtures/agent_eval_cases.json`: 4 preguntas con respuesta en los manuales, 1 fuera de alcance y 1 vacía. `scripts/record_agent_traces.py` los ejecuta **una vez en vivo** y guarda sus traces en `tests/pipelines/fixtures/agent_traces/`. Los evals **leen esos traces**: no llaman a Qdrant ni al LLM.

```bash
uv run --group test python -m pytest tests/pipelines/test_agent_evals.py -v
```

**Qué comprueban:**
- **Ruta exacta** de cada caso, y que cada paso sea una arista real del grafo con duración y checkpoints.
- **`retrieve` antes de `generate_answer`:** una sola recuperación, y la generación solo con contexto.
- **Fuera de alcance:** termina en `no_information`, sin generar.
- **Pregunta vacía:** termina sin recuperar.
- **Anclaje en el BRIEFING:**
  - se recuperó el chunk que contiene el dato;
  - la respuesta lo dice: "50 puntos", "soya" y "maní", "Lucía Fernández" y "500 USD", "5 kg" y "tres semanas consecutivas";
  - no aparece "sin riesgo";
  - no hay cifras ni alérgenos sin respaldo en los chunks;
  - los chunks del trace son texto literal de `docs/company-knowledge-base/`.

Estos evals **amplían** los tests RAG de `tests/pipelines/test_rag.py`, que siguen pasando. Hay que volver a grabar los traces si cambian el grafo, el prompt, los manuales o el índice.

## Endpoint

`POST /agent/query` convive con `POST /knowledge/query`.

- **Petición:** `{ "question": "..." }`.
- **Respuesta:** `{ "answer": "...", "run_id": "..." }`.
- **Sin lógica propia:** el endpoint llama a `run_agent` y traduce el resultado a HTTP.
  - Pregunta rechazada por el grafo → **422** con el motivo.
  - Fallo en cualquier nodo → **503** con un mensaje claro y la referencia `run_id`, nunca un stack trace.
