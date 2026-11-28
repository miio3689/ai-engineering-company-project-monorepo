# Diseño del RAG de la base de conocimiento de Brasaland (Hito 7)

**Qué resuelve.** Felipe Guerrero (Director de Operaciones) pidió un asistente para que cualquier gerente de local responda **como un vendedor entrenado**:
- sobre Brasa Points, desperdicio, alérgenos y pedidos a proveedores;
- con los datos correctos de los manuales oficiales;
- sin inventar nada.

**Cómo lo resuelve.** El asistente busca en los manuales los fragmentos relevantes y un modelo de lenguaje redacta la respuesta **solo con ellos**. El cliente nunca recibe fragmentos crudos, fuentes ni puntuaciones.

| Pieza | Dónde |
|---|---|
| Corpus (4 manuales del BRIEFING, en español) | `docs/company-knowledge-base/` |
| `setup()`, `embed()` y chunking | `data/process/rag.py` |
| `retrieve()`, `generate_answer()` y `query()` | `data/pipelines/rag.py` |
| Endpoint `POST /knowledge/query` | `services/api/routes/knowledge.py` |
| Página de consulta | backoffice, `/knowledge` (`uis/backoffice/app/knowledge/`) |
| Pruebas unitarias | `tests/pipelines/test_rag.py` y `uis/backoffice/tests/knowledge.test.mjs` |
| Eval de recuperación | `data/eval/test-queries.json` y `scripts/eval_rag.py` |

```bash
docker compose up -d qdrant                                  # base de datos vectorial
uv run python scripts/rag_setup.py                           # indexa los manuales
uv run python scripts/eval_rag.py --generate                 # Recall@3 + respuestas
uv run --group test python -m pytest tests/pipelines/test_rag.py
```

---

## 1. Proceso RAG de extremo a extremo

```mermaid
flowchart LR
  subgraph Indexación ["setup() · una vez o cuando cambian los manuales"]
    D[docs/company-knowledge-base/*.es.md] --> C[Chunking por párrafo semántico]
    C --> E1["embed(título + sección + chunk)"]
    E1 --> Q[(Qdrant · brasaland_knowledge)]
  end
  subgraph Consulta ["query(question) · en cada pregunta"]
    P[Pregunta del gerente] --> E2["embed(pregunta)"]
    E2 --> R["retrieve(): top-5 por coseno, filtra score menor que 0,40"]
    Q --> R
    R --> G["generate_answer(): prompt con voz Brasaland + chunks"]
    G --> L[LLM de generación · deepseek-v4-flash]
    L --> A["{ answer }"]
  end
```

### Indexación: `setup()`

1. `setup()` lee los cuatro archivos del BRIEFING en `docs/company-knowledge-base/`. Si falta alguno, falla.
2. Cada manual se divide en chunks semánticos (sección 2).
3. Cada chunk pasa por `embed()` con su título y su sección delante.
4. La colección `brasaland_knowledge` se **borra y se vuelve a crear**, con distancia coseno y la dimensión que devuelve el modelo.
5. Se inserta un punto por chunk con un ID determinista: `uuid5(company/source_document/chunk_index)`. El payload lleva:
   - `company="brasaland"`, `source_document` (`loyalty-program`, `waste-protocol`, `menu-allergens` o `supplier-ordering`), `section`, `language="es"`, `chunk_index`, `text`;
   - `document_title`, para nombrar el manual en el prompt.

### Consulta: `query()`

1. `query(question)` es literalmente `generate_answer(question, retrieve(question))`. Es la única función que llama el endpoint.
2. `retrieve(question, k=5, min_score=0.40)` embebe la pregunta con **la misma `embed()`** del indexado. Después:
   - pide a Qdrant los 5 vecinos más cercanos;
   - **descarta** los que tienen una similitud menor que 0,40;
   - devuelve los payloads supervivientes (dicts, nunca objetos del SDK), que pueden ser menos de 5 o ninguno.

   Las fuentes y puntuaciones solo se registran en el log del servidor.
3. `generate_answer(question, context)` arma el prompt (sección 4) y llama al **modelo de generación**. Después revisa que la respuesta no tenga cifras ni alérgenos sin respaldo en los chunks (sección 4).
   - Si no hay chunks, el prompt lo dice y el modelo debe responder que no tiene información suficiente.
   - Si el modelo devuelve una respuesta vacía, se lanza un error: nunca se devuelven los chunks como respuesta.
4. El endpoint `POST /knowledge/query` recibe `{ "question": "..." }` y responde `{ "answer": "..." }`. Si Qdrant o el gateway LLM fallan, responde **503** con un mensaje, nunca una respuesta vacía. Requiere sesión, como el resto del backoffice.

`retrieve()` y `generate_answer()` están separadas a propósito. El agente LangGraph de un hito posterior podrá llamarlas como dos pasos de su grafo sin recuperar dos veces.

---

## 2. Estrategia de chunking

**Resumen:** un chunk por párrafo semántico. Cada lista va con la frase que la introduce y las líneas cortadas se vuelven a unir.

### Por qué este corpus pide chunking por párrafo

Los cuatro manuales son cortos (1,0 a 1,5 KB). No tienen subtítulos: solo un título `#`. Cada **párrafo** es una unidad de significado completa, de uno de dos tipos:
- **una regla en prosa:** "Los puntos se pueden redimir desde 15 puntos…", "Regla de stock mínimo: …";
- **una frase introductoria que termina en ":" seguida de la lista que depende de ella:** "Niveles del programa:" + Bronce/Plata/Oro, "Platos principales y sus alérgenos declarados:" + platos, "Causas que requieren escalamiento a Felipe Guerrero directamente:" + causas.

Cortar por número fijo de caracteres separaría una lista de su condición. Por ejemplo, "Oro (50+ puntos)" sin "Niveles del programa", o las causas de escalamiento sin saber que se escalan a Felipe. Así se produciría justo la respuesta inventada que el ticket quiere evitar.

### Reglas del chunker (`chunk_document`)

- **Separador de chunk:** la línea en blanco. Un chunk nunca empieza ni termina a mitad de frase: el test `test_chunks_never_cut_a_sentence_nor_separate_a_list_from_its_intro` lo comprueba.
- **Líneas cortadas a ~80 columnas:** se vuelven a unir. Los elementos de lista (`-` o `1.`) quedan uno por línea.
- **Campo `section`:**
  - la frase introductoria del párrafo, si la tiene ("Niveles del programa");
  - o su etiqueta inicial ("Meta operativa", "Regla de stock mínimo");
  - si no, el título del manual. Los manuales no tienen otra estructura de secciones.
- **Párrafos largos:** si uno supera 1.500 caracteres, se partiría entre elementos de lista repitiendo la frase introductoria. Ningún párrafo del corpus actual llega a ese tamaño (el mayor tiene 503).
- **Sin solapamiento:** cada chunk ya es autocontenido, y el solapamiento solo duplicaría reglas en el contexto.

### Resultado: 18 chunks (de 128 a 503 caracteres; el BRIEFING pide al menos 3 por documento)

| `source_document` | Chunks | Secciones |
|---|---:|---|
| `loyalty-program` | 5 | acumulación y vigencia · Niveles del programa · redención · tarjeta física y app · Preguntas frecuentes de clientes |
| `waste-protocol` | 5 | categorías · Procedimiento diario · Causas aceptadas sin nota · Causas que se escalan a Felipe Guerrero · Meta operativa |
| `menu-allergens` | 4 | normativa · Platos principales y sus alérgenos declarados · Protocolo ante alergias · Costilla BBQ sin versión sin gluten |
| `supplier-ordering` | 4 | pedido semanal de los lunes · Categorías y frecuencia · Regla de stock mínimo · aprobación de pedidos de emergencia |

---

## 3. Prácticas de embeddings

Los dos modelos son del **acceso LLM de estudiante de 4Geeks** (`https://llm.4geeks.ai`, compatible con la API de OpenAI). Son IDs **distintos**, y `llm_settings()` se niega a arrancar si coinciden:

| Uso | Variable | Modelo |
|---|---|---|
| Embeddings (`embed()`) | `LLM_EMBEDDING_MODEL` | `madrid-spain/openrouter/perplexity/pplx-embed-v1-0.6b` |
| Generación (`generate_answer()`) | `LLM_GENERATION_MODEL` | `madrid-spain/openrouter/deepseek/deepseek-v4-flash` |

Los IDs van **sin** el prefijo `litellm/`: con él, el gateway responde 403. La clave (`LLM_API_KEY`) vive solo en `.env` o en `services/api/.env`, ambos fuera de Git.

| Parámetro | Valor |
|---|---|
| Dimensión del vector | **1024**: se toma del primer embedding, así que cambiar de modelo no exige tocar código |
| Distancia en Qdrant | **Coseno** |
| `k` | 5 |
| `min_score` | **0,40** (variable `RAG_MIN_SCORE`) |
| Qdrant | `qdrant/qdrant:v1.20.2` en `docker-compose.yml` (versión compatible con `qdrant-client` 1.20) |

**Uso consistente de `embed()`.** Es la **misma función** para los chunks al indexar y para la pregunta al consultar. En ambos casos se aplica el mismo preprocesado:
- normalización Unicode NFC;
- espacios repetidos reducidos a uno;
- recorte de los extremos.

La única diferencia es intencionada: al indexar se embebe `título — sección + texto` del chunk. Así, un párrafo corto ("Un pedido de emergencia requiere aprobación de Lucía Fernández…") conserva de qué manual viene. En el payload, en cambio, se guarda solo el texto, para el prompt.

### Cómo se eligió `min_score = 0,40`

Con `scripts/eval_rag.py` se miden, con el umbral en 0, dos valores:
- la similitud del **chunk correcto** de las 16 preguntas de prueba;
- la mejor similitud de **6 preguntas que los manuales no responden** (horario de Miami, precio del Lomo, wifi, vacaciones, fútbol e impresora).

| | Similitud |
|---|---:|
| Chunk correcto, mínima de las 16 preguntas | 0,480 |
| Fuera de alcance, máxima de las 6 preguntas | 0,349 ("¿Cuánto cuesta el Lomo a la Brasa?") |

**El umbral de 0,40 queda en medio del hueco**, con unas 0,05 a 0,08 de margen a cada lado:
- Todas las preguntas del corpus conservan su chunk correcto.
- Las 6 fuera de alcance llegan al modelo **sin ningún chunk** y responden que no hay información suficiente.
- Un umbral más alto (0,45) estaría a solo 0,03 del chunk correcto más débil, y perdería contexto en preguntas formuladas de otra forma.

---

## 4. Prompt de generación (voz del BRIEFING)

`SYSTEM_PROMPT` en `data/pipelines/rag.py`. Audiencia: **gerentes de local** que responden a clientes, prospectos y empleados nuevos. Voz: **vendedor entrenado**, con seguridad, cordial, clara y directa, en frases que se puedan repetir al cliente.

**Reglas obligatorias:**
- **Solo contexto:** usar únicamente los fragmentos recuperados, sin conocimiento general.
- **Nada añadido:** no incluir consejos, promesas ni consecuencias que el manual no diga, ni deducir lo que no dice. Si una regla aplica "si supera 500 USD", no afirmar qué pasa por debajo. No reformular una regla cambiando su sentido.
- **Sin información:** si no hay contexto, decir explícitamente que la base de conocimiento no tiene información suficiente.
- **Cifras:** solo las que aparecen en el contexto, copiadas tal cual. **Nunca convertir COP ↔ USD.**
- **Alérgenos:** nunca decir "sin riesgo", "seguro" ni "apto"; seguir la redacción de la Guía de Alérgenos e incluir que nunca se garantiza "cero riesgo de contaminación cruzada".
- **Formato:** español, de 2 a 5 frases.

**Ajuste con el eval.** La primera versión del prompt cumplía las cifras, pero añadía frases que no estaban en los manuales: "los puntos se suman automáticamente", "siempre tendremos productos frescos", "si el monto es menor, puedes gestionarlo directamente". Las reglas de "nada añadido" y "no reformular" se incorporaron por eso. La temperatura es 0.

**Salvaguarda de fidelidad en código.** Aun con esas reglas, en 1 de cada 4 intentos el modelo explicaba que no hay Costilla BBQ sin gluten "porque la salsa importada contiene gluten". La guía no dice eso, e inventar un alérgeno es el error más grave posible. Por eso `generate_answer()` revisa cada respuesta antes de devolverla con `faithfulness_problems()`, que busca dos cosas:
- **Cifras sin respaldo** (`unsupported_numbers`): números que no aparecen en los chunks recuperados.
- **Afirmaciones de alérgenos sin respaldo** (`unsupported_allergen_claims`): frases "contiene / puede contener <alérgeno>" sin una cláusula de los chunks que diga lo mismo. Las negaciones ("no contiene gluten") se ignoran.

**Qué pasa si encuentra un problema:**
1. Pide al modelo **una corrección**: eliminar esas afirmaciones y responder con la redacción del contexto.
2. Si la corrección sigue sin respaldo, devuelve `SAFE_FALLBACK_ANSWER`: remite al manual (en alérgenos, a la Guía) o a Operaciones.

Un dato inventado es peor que no responder. Los tres casos están cubiertos por tests con el modelo simulado.

---

## 5. Evaluación

`data/eval/test-queries.json` tiene **16 preguntas**, 4 por cada uno de los 4 manuales. Para cada una indica:
- el chunk fuente esperado (`source_document` + `chunk_index`);
- una frase que ese chunk debe contener, que el test comprueba para que el archivo no quede obsoleto si cambia el chunking;
- la respuesta esperada.

También incluye 6 preguntas fuera de alcance.

| KPI del BRIEFING | Umbral | Resultado |
|---|---|---|
| **Recall@3** | ≥ 80 % | **100 %** (16/16), MRR 0,94 |
| **Faithfulness:** cifras de la respuesta que no están en los chunks | 0 | **0** en las 22 respuestas generadas (`unsupported_numbers`). Además, se revisaron a mano las 16 respuestas del corpus: se ciñen al manual y ninguna terminó en la respuesta de seguridad |
| **Umbral mínimo:** sin contexto, decir que no hay información | siempre | 6/6 preguntas fuera de alcance llegan sin chunks y responden que no hay información suficiente |

**Fallos y límites:**
- **Rango 2.** Dos preguntas tienen su chunk correcto en la posición 2:
  - "¿La Costilla BBQ tiene alérgenos?" recupera primero el chunk "No existe versión sin gluten certificada de la Costilla BBQ", que también es relevante y se usa junto al de la lista de platos.
  - "¿Pedido de emergencia y recargo?" recupera primero el chunk de aprobación de emergencias.
- **Variabilidad del modelo.** Incluso con temperatura 0, el gateway no es determinista. La salvaguarda automática solo cubre **cifras y alérgenos**: un matiz inventado en otro tipo de frase (un consejo, una consecuencia) no se detecta por código. La fidelidad del texto se revisó a mano en el eval, y conviene repetir `scripts/eval_rag.py --generate` cuando cambien los manuales o el prompt.

**Ejemplo, de la audiencia del BRIEFING:**

> **Pregunta:** ¿Cuántos puntos necesito para el nivel Oro?
>
> **Respuesta:** Para alcanzar el nivel Oro en Brasa Points necesitas acumular 50 puntos o más. Con ese nivel disfrutas de un 15% de descuento permanente y acceso anticipado al menú de temporada.

---

## 6. Idempotencia y operación

- **Estrategia de limpiar y recargar:** `setup()` borra y recrea `brasaland_knowledge` en cada ejecución, y cada punto tiene un ID determinista.
  - Ejecutarlo dos veces deja exactamente 18 puntos con los mismos IDs, como comprueba `test_setup_is_idempotent_with_deterministic_ids` con el cliente en memoria de Qdrant.
  - Un chunk que desaparece de un manual no queda como punto obsoleto.
  - Mientras se reindexa, la colección no está disponible unos segundos. Es aceptable en desarrollo; en producción se usaría una colección nueva más un alias.
- **Pruebas sin servicios externos:** los tests no usan Qdrant en vivo ni el LLM.
  - `retrieve()` se prueba con un cliente stub y con `QdrantClient(":memory:")`.
  - `query()` se prueba con `retrieve()` y el modelo simulados.
  - El endpoint se prueba con `query()` simulado.
- **En Docker Compose:**
  - la API usa `QDRANT_URL=http://qdrant:6333`;
  - desde la máquina local, `http://localhost:6333`;
  - el dashboard de Qdrant está en `http://localhost:6333/dashboard`.
