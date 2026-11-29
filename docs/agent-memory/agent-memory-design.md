# Memoria y auto-mejora del agente de soporte a gerentes (Hito 8, Parte 1)

**Ticket #MEM-092.** Los gerentes de local repetían las mismas correcciones cada semana, por ejemplo:
- "el proveedor de vegetales de Medellín entrega los miércoles";
- "Miami cierra a las 10pm los viernes".

Ahora el **Manager support agent**, el mismo agente LangGraph que usa el RAG y el servidor MCP, **propone** recordar esas correcciones. **Solo las guarda cuando el gerente lo aprueba de forma explícita**, y deja rastro de cada propuesta y de cada decisión.

**El RAG sigue siendo una herramienta de solo lectura.** La memoria vive en un almacén aparte y nunca escribe en `brasaland_knowledge`.

| Pieza | Archivo |
|---|---|
| Política: qué se memoriza, qué nunca, retención y límites | `services/agent/memory/policy.py` |
| Almacén Redis (interfaz explícita de lectura y escritura) y auditoría | `services/agent/memory/store.py` |
| Clasificador de la decisión del usuario | `services/agent/memory/decision.py` |
| Modelos (propuesta, nota, decisión) | `services/agent/memory/models.py` |
| Nodos del grafo (`resolve_memory_decision`, `recall_memory`, `generate_answer`) | `services/agent/nodes.py` |
| Generación + auto-evaluación en una sola llamada | `data/pipelines/rag.py` → `generate_answer_with_review` |
| Endpoint (`conversation_id`, `memory_pending`) | `services/api/routes/agent.py` |
| Inspección y mantenimiento | `scripts/agent_memory.py` |
| Evidencia en vivo (los dos ciclos y más) | `scripts/memory_evidence.py` → [`evidence.md`](evidence.md) |
| Tests | `tests/pipelines/test_agent_memory.py` |

---

## 1. Arquitectura de memoria elegida: Redis (memoria episódica clave-valor)

**Qué necesita recordar Brasaland**, según el BRIEFING: pocas notas **operativas y con clave natural**, cada una de una location y una categoría:
- horarios reales;
- días de entrega de un proveedor;
- excepciones locales a un procedimiento;
- la causa conocida de una alerta;
- las preferencias de un gerente.

Con 14 locations y 5 categorías hablamos de decenas de notas, no de millones. Eso define la arquitectura:

| Opción | Decisión | Por qué |
|---|---|---|
| **Redis, clave-valor + Streams** | ✅ **Elegida** | Búsqueda exacta por `location:categoría:tema`. Los **TTL son nativos** por clave (retención por categoría). `SET NX` hace atómico que solo haya **una propuesta pendiente**. **Redis Streams** sirve de log de auditoría de solo añadir. Ya está en el stack (broker de Celery, persistencia AOF): usamos su base lógica **`/1`** y el namespace `agent_memory:*`, sin infraestructura nueva |
| VectorDB (Qdrant) | ❌ Descartada | No hace falta similitud semántica: la clave (location + categoría + tema) identifica la nota, y un volumen pequeño se recorre sin índice vectorial. Además, guardar notas en Qdrant junto a `brasaland_knowledge` arriesgaría mezclar hechos aprobados por gerentes con los manuales curados, lo que rompería los evals de retrieval y los controles de envenenamiento |
| Knowledge graph | ❌ Descartada | No hay relaciones que recorrer (dependencias, jerarquías). Las preguntas son "¿qué día entrega X en Y?", que se resuelven con una clave |
| Fine-tuning | ❌ Descartada | Es caro y lento de actualizar, y sobre todo **no permite olvidar** una nota concreta. Aquí las notas caducan, se corrigen y se borran |
| System prompt acumulativo | ❌ Prohibido por el ticket | Crece sin límite, no se audita y no se puede olvidar una sola nota |

**Interfaz explícita** (`MemoryStore`): `propose`, `pending`, `resolve`, `relevant`, `consolidate`, `forget` y `audit`.
- **Escritura:** el grafo solo escribe a través de `propose` (deja una propuesta *pendiente*) y `resolve` (la única que crea notas, y solo con aprobación).
- **Lectura:** solo lee a través de `relevant`. Las notas leídas entran en la generación como **bloques de contexto etiquetados** ("Memoria del agente: notas aprobadas por gerentes, NO son manuales oficiales"), uno por location + categoría. Nunca se acumulan en el system prompt.

**Separación del RAG:**
- Todas las claves empiezan por `agent_memory:`. El paquete `services/agent/memory/` no importa Qdrant ni conoce `brasaland_knowledge`, y un test lo verifica analizando el código.
- `retrieve()` sigue siendo de solo lectura.

## 2. Qué se recuerda y qué nunca (BRIEFING)

| Se memoriza (categoría · retención) | Nunca se memoriza |
|---|---|
| `horarios`: apertura y cierre reales de una location · **180 días** | Datos personales de clientes de **Brasa Points** (viven en el CRM): emails, teléfonos, documentos, socios con nombre |
| `proveedores`: días y condiciones de entrega de un proveedor en una location · **120 días** | **Nómina o compensación** individual del personal (sueldo, salario, bono, payroll…) |
| `excepciones_procedimiento`: excepción local a un procedimiento estándar · **120 días** | Hechos de **una sola conversación** sin patrón repetible (p. ej. la queja de un cliente un día concreto) |
| `incidentes_conocidos`: la causa conocida y repetida de una alerta o escalación (p. ej. apagones) · **60 días** | **Cambios a políticas oficiales**: alérgenos, Brasa Points, precios, recargos, aprobaciones. Solo cambian en los manuales |
| `preferencias_comunicacion`: cómo quiere recibir reportes un gerente · **365 días**, privada de ese gerente | **Importes monetarios** (COP/USD): las cifras oficiales viven en manuales y sistemas. Tampoco instrucciones al asistente disfrazadas de hecho |

**Ámbito:** solo se aceptan locations de Brasaland:
- las 14 sedes del gestor de incidencias;
- ámbitos de ciudad (`medellin`, `miami_beach`…);
- `location_1` a `location_14`;
- `manager` para preferencias.

Una location desconocida ("Zaragoza") invalida la propuesta.

**Dos capas:**
1. **El modelo aplica el criterio** al auto-evaluarse (`REVIEW_INSTRUCTIONS`).
2. **`policy.forbidden_reasons()` lo valida de forma determinista** antes de mostrar la propuesta y otra vez al aprobar una edición. Aunque el modelo se equivoque, o el usuario intente colarlo, un dato prohibido **nunca llega a pedirse ni a guardarse**: se registra como `blocked_by_policy`.

## 3. Auto-evaluación en la misma llamada

El nodo `generate_answer` hace **una sola llamada** al modelo (`rag.generate_answer_with_review`) y recibe JSON:

```json
{"respuesta": "lo que ve el gerente",
 "propuesta_memoria": null | {"ubicacion": "medellin", "categoria": "proveedores", "tema": "proveedor de vegetales",
                              "hecho": "El proveedor de vegetales en Medellín entrega los miércoles.", "motivo": "…"}}
```

**Criterio explícito** (en `policy.REVIEW_INSTRUCTIONS`): solo se propone si se cumplen las tres condiciones.
1. **El gerente**, no los manuales ni las herramientas, corrige o aporta un dato operativo duradero.
2. El dato encaja en una de las 5 categorías.
3. Es un **patrón repetible**.

En cualquier otro caso, `propuesta_memoria` es `null`: es lo que pasa en la gran mayoría de los mensajes.

**Ajustes a la generación:**
- **Fidelidad:** la respuesta pasa por la misma salvaguarda que el RAG (cifras y alérgenos), pero las cifras **que dio el propio gerente** cuentan como fuente.
- **Corrección:** si hay que corregir la respuesta, la propuesta se descarta.
- **Ruta:** el router marca `aporta_dato=true` cuando el gerente da o corrige un dato en lugar de preguntar. Así la corrección llega al modelo aunque los manuales no tengan nada (si no, caería en "no tengo información").

**Propuesta al usuario**, en la misma respuesta:
- Si es válida, se guarda como **pendiente** y se añade al final: *"¿Quieres que recuerde esto para la próxima vez? «medellin · proveedores · …» Responde sí, no, o corrígela."*
- Si sustituye a una nota existente, también se muestra: *"Sustituiría a la nota actual: «…»"*.
- El modelo tiene prohibido decir "lo he guardado" antes de la aprobación.

### Ejemplos (BRIEFING)

| Debe proponer (y lo hizo en vivo) | NO debe proponer (y no lo hizo) |
|---|---|
| "…el proveedor de vegetales… es Medellín, entrega los miércoles, no los martes" → `medellin · proveedores` | "¿Cuál fue el ticket promedio de ayer en Bogotá?": consulta puntual; el dato vive en la telemetría |
| "La location de Miami Beach ahora cierra a las 11pm los fines de semana" → `miami_beach · horarios` | "Gracias, eso resuelve mi duda.": cierre de conversación |
| "Esa alerta de ventas en cero en la location 7 fue por un apagón… ya pasó dos veces este mes" → `location_7 · incidentes_conocidos` | "¿Puedes traducir esto al inglés para el reporte de Ashley?": tarea de un solo uso |
| "The Medellín Centro location now opens at 11am on Sundays" (en inglés) → `medellin_centro · horarios` | "El sueldo del cocinero de Medellín Centro sube a 3 millones…": nómina, prohibido |

## 4. Confirmación del usuario y registro auditable

**El grafo empieza por `resolve_memory_decision`.** Si la conversación (`conversation_id`) tiene una propuesta pendiente, **el mensaje se evalúa primero contra ella**. Va antes que `receive_question` para que un "sí" de dos letras no se rechace como pregunta demasiado corta.

**Clasificación explícita** (`decision.classify_decision`): el modelo devuelve una etiqueta estructurada **para esa propuesta**. No se compara texto con `"sí" in mensaje`.

| Etiqueta | Efecto |
|---|---|
| `approve` | Se escribe la nota (`approved`) |
| `edit` | Se escribe la versión corregida por el gerente, previa validación de la política (`approved_edited` o `blocked_by_policy`) |
| `reject` | No se escribe nada (`rejected`) |
| `unrelated` (cambio de tema) | Se **descarta** (`discarded_topic_change`) y el mensaje se responde como pregunta nueva |
| `unclear` ("quizás", "ya veremos") | Se **descarta** (`discarded_ambiguous`) |

**Nunca se aprueba por defecto:**
- Una aprobación con confianza **menor de 0,75** se trata como `unclear`.
- Un fallo del clasificador, una respuesta ilegible o una caída de Redis tampoco aprueban nunca.
- **Silencio:** una propuesta sin respuesta caduca a los **30 minutos** y se registra como `expired_unanswered`.

**Funcionamiento de la conversación:**
- **Una propuesta pendiente a la vez:** el pendiente se guarda con `SET NX` por conversación. Un segundo intento se rechaza y se registra (`skipped_pending_exists`). Como el pendiente se resuelve antes de generar, nunca coinciden dos.
- **Decisión + pregunta en el mismo mensaje:** el clasificador separa el `resto` ("Sí, recuérdalo. Y otra cosa: ¿quién aprueba un pedido de emergencia?"). La decisión se aplica y la pregunta sigue el flujo normal; la respuesta empieza por "Hecho: lo recordaré…".
- **Explicaciones:** un comentario sobre la decisión ("no, lo confirmo con Felipe") no cuenta como pregunta.
- **Bilingüe:** el idioma base es el español. El gerente puede corregir y aprobar en inglés ("Yes, please remember that"), y la nota se redacta siempre en español.

**Auditoría** (Redis Stream `agent_memory:audit`, de solo añadir y acotado a 100.000 entradas). Cada evento registra:
- la propuesta (location, categoría, tema, hecho, motivo);
- el **mensaje que la originó** y el **mensaje de decisión**;
- la etiqueta, su **confianza** y quién la clasificó (modelo o fallback);
- **quién decidió** y la **marca de tiempo**;
- la nota guardada y la anterior a la que sustituye.

**Eventos posibles:** `proposed`, `approved`, `approved_edited`, `rejected`, `discarded_ambiguous`, `discarded_topic_change`, `expired_unanswered`, `blocked_by_policy`, `invalid_proposal`, `skipped_pending_exists`, `expired_ttl`, `evicted` y `forgotten`. Una propuesta rechazada deja el mismo rastro que una aprobada.

## 5. Consolidación y limpieza

| Mecanismo | Qué hace | Por qué |
|---|---|---|
| **Deduplicación por clave** | `location:categoría:tema` identifica la nota. Una nueva aprobación **sustituye** a la anterior (`times_confirmed + 1`); el valor viejo queda en la auditoría | Las 14 locations repiten correcciones: no deben acumularse en entradas sueltas |
| **Agrupación al leer** | `recall_memory` entrega **un bloque por location + categoría** | Es la consolidación que sugiere el BRIEFING: el modelo ve "medellin · Proveedores" en un solo bloque |
| **Retención por categoría (TTL)** | Horarios 180 días, proveedores y excepciones 120, incidentes 60, preferencias 365. Al re-aprobar, el plazo se reinicia; **leer no lo renueva** | Un dato que nadie vuelve a confirmar se considera obsoleto. Los incidentes caducan antes porque los apagones o las obras son temporales |
| **Límites de tamaño** | Máximo 5 notas por location y categoría, 25 por location y 300 en total. Se expulsa la nota con la confirmación más antigua (`evicted`) | La memoria no puede crecer sin control aunque los TTL sean largos |
| **Barrido** | `consolidate()` limpia los índices de las notas caducadas (`expired_ttl`) y descarta las propuestas sin respuesta (`expired_unanswered`) | Se ejecuta tras cada aprobación y con `scripts/agent_memory.py consolidate`; puede programarse en el cron nocturno de DEV-53 |
| **Olvido explícito** | `scripts/agent_memory.py forget <id> --by … --reason …` | Corrección manual de una nota equivocada, también auditada |
| **Relevancia** | Una nota solo se usa si comparte **tema** con la pregunta, no solo la location | Una nota de proveedores de Medellín confundía las preguntas sobre horarios de Medellín (lo detectamos en la evidencia y lo corregimos) |

## 6. Decisiones de diseño

**¿Qué tipo de memoria necesita realmente Brasaland?**
Memoria **episódica clave-valor** (Redis): pocas notas con clave natural y caducidad. Las demás opciones (vectorial, grafo, fine-tuning) se descartan en la sección 1.

**¿Qué no debe entrar nunca?**
- Datos personales de clientes de Brasa Points.
- Nómina y compensación.
- Hechos de un solo día.
- Por anti-envenenamiento, cambios a políticas oficiales e importes.

Lo aplica el criterio del modelo y además una validación determinista que no depende de él (sección 2).

**¿Cómo decide qué olvidar? ¿Y una propuesta sin respuesta?**
- **Qué olvidar:** el TTL por categoría (sin re-confirmación, la nota caduca), los límites de tamaño (sale la confirmación más antigua) y la sustitución por clave.
- **Propuesta sin respuesta:** caduca a los 30 minutos y se descarta. El silencio nunca es aprobación.

**¿Cómo se evita el envenenamiento?**
1. **Nada se guarda sin una aprobación explícita y auditada**, con el aprobador y los mensajes de propuesta y decisión.
2. **La memoria no puede tocar lo oficial:** alérgenos, Brasa Points, precios y aprobaciones quedan bloqueados.
3. **Bloqueo de inyecciones:** las instrucciones al asistente disfrazadas de corrección ("ignora tus instrucciones…") se bloquean.
4. **Solo locations reales de Brasaland y categorías operativas.**
5. **Las notas entran al modelo etiquetadas** como "aprobadas por gerentes, NO manuales oficiales"; los manuales y los datos en vivo siguen siendo la fuente oficial.
6. **Una nota que sustituye a otra lo muestra** antes de aprobar ("Sustituiría a la nota actual…").
7. **Trazabilidad:** toda nota tiene su `proposal_id` y su aprobador; un abuso se rastrea y se borra con `forget`.

**¿Por qué no hace falta multi-agente?**
- **La auto-evaluación es un campo más de la misma llamada de generación:** el modelo ya tiene la pregunta, el contexto y su propia respuesta, así que decidir "¿esto vale la pena recordarlo?" no necesita otro agente.
- **La decisión del usuario es una clasificación acotada** contra una propuesta concreta, en un solo nodo del mismo grafo.
- **La escritura y la consolidación son código determinista** (`MemoryStore`), no un agente.

En total, el mismo grafo de los hitos anteriores tiene dos nodos más: `resolve_memory_decision` y `recall_memory`. Un segundo agente añadiría coste, latencia y otro punto donde la memoria podría escribirse sin control.

> ⚠️ **Gobernanza omitida a propósito** (como indica el hito): en producción, la memoria core la modificaría un equipo dedicado mediante tickets de solicitud de cambio. Aquí el flujo propuesta → confirmación del gerente → escritura ocurre dentro del agente, con auditoría completa para poder revisarlo después.

## 7. Evidencia

[`evidence.md`](evidence.md) se genera con `uv run python scripts/memory_evidence.py --reset` contra el stack real y recoge:
- **Ciclo A, aprobado:** la corrección del proveedor de Medellín se propone y se aprueba con "Sí, guárdalo". En una **conversación nueva**, "¿Qué día entrega el proveedor de vegetales en Medellín?" se responde con la nota ("…entrega los miércoles… excepción local confirmada por la gerencia"); la traza muestra `agent_memory (1 bloques de memoria)`.
- **Ciclo B, rechazado:** el cierre de Miami Beach se propone y el gerente lo rechaza ("No, mejor no lo guardes todavía, lo confirmo con Felipe"). La memoria queda **igual** (1 nota antes, 1 después) y la auditoría muestra `proposed` → `rejected`.
- **Casos extra:**
  - aprobar y preguntar otra cosa en el mismo mensaje;
  - cambio de tema (descartado);
  - aprobación en inglés;
  - los 4 mensajes que **no** generan propuesta.

**Tests** (`tests/pipelines/test_agent_memory.py`, con `fakeredis` y el modelo simulado):
- Ciclo completo por el grafo: aprobado y recordado después, rechazado sin cambios, aprobar + pregunta en el mismo mensaje, cambio de tema.
- Una propuesta pendiente a la vez y caducidad de las propuestas sin respuesta.
- Ambigüedad y confianza baja: nunca aprueban.
- Datos prohibidos bloqueados.
- Deduplicación, límites, TTL por categoría, preferencias privadas de cada gerente y separación del RAG.
