# RFP intake: recepción, enrutamiento, generación de respuestas y aprobación (Hito 9, Partes 1, 2 y 3)

Flujo agéntico que recibe las RFPs que llegan a Marketing (Camila Ospina hace de "Ventas" en Brasaland), decide si de verdad son RFPs y reparte el análisis entre los departamentos del BRIEFING. Con el resultado, Marketing sabe qué le toca a cada departamento y a quién pedírselo sin leer el PDF.

## Piezas y dónde viven

| Pieza | Ruta | Qué hace |
| --- | --- | --- |
| UI (modo ticket) | `uis/backoffice/app/rfp`, `components/rfp-intake.tsx`, `hooks/use-rfp-tickets.ts`, `services/rfp.ts` | Sube el PDF, lista los tickets y consulta su estado cada 3 s mientras hay alguno en `analizando`. |
| HTTP (API existente) | `services/api/routes/rfp.py` | `POST /rfp/tickets` (202), `GET /rfp/tickets`, `GET /rfp/tickets/{ticket_id}`. Solo dispara y consulta. |
| Trabajo async | `services/async_tasks/rfp_tasks.py` | Tarea Celery `rfp_intake.process_ticket`, ejecutada en el worker que ya existía (reintentos 10/20/40 s y DLQ). |
| Grafo dedicado | `data/pipelines/rfp_intake/graph.py` | LangGraph `rfp_intake`, separado del grafo CX/knowledge (`services/agent`). |
| Agentes | `data/pipelines/rfp_intake/agents.py` | Clasificador, extractor, orquestador, workers por departamento y synthesizer. |
| Persistencia | `data/pipelines/rfp_intake/models.py`, `store.py` | SQLModel sobre PostgreSQL (Supabase), con el mismo `DATABASE_URL` que inventario. |
| Conversión | `data/pipelines/rfp_intake/conversion.py` | PDF → Markdown (MarkItDown) y métricas de legibilidad (`py-readability-metrics`). |
| CLI | `scripts/rfp_intake.py` | `list`, `show`, `reprocess` (`--inline`) y `handoffs`. No es un segundo API. |

## Recorrido de un ticket

```
UI ──POST /rfp/tickets──► API: valida PDF, lo guarda en data/raw/rfp/<ticket_id>.pdf,
                          crea el ticket (analizando), encola el ticket_id ──► 202 {ticket_id}
                                         │
                              Celery worker: run_ticket(ticket_id)
                                         ▼
START → convert_pdf → classify ─(no es RFP)→ discard → END                  (descartado)
                               └(RFP)→ extract_metadata → orchestrate
        orchestrate ─Send×N→ department_worker  (uno por departamento, en paralelo)
        department_worker → synthesize → handoff → END                    (analisis_completo)
```

- **`convert_pdf`**: MarkItDown convierte el PDF antes de que ningún agente lo lea. El Markdown se guarda en `data/raw/rfp/<ticket_id>.md` y en `rfp_metadata.markdown`, para que la Parte 2 no vuelva a leer el PDF. También se calculan las métricas de legibilidad: palabras, tokens estimados, Flesch-Kincaid, Flesch y Gunning Fog, y un `cost_band` bajo/medio/alto.
- **`classify`**: lo explica la sección siguiente.
- **`extract_metadata`**: extrae cliente, ubicación, tipo de servicio, alcance, volumen, fecha límite, presupuesto y contacto. Toda cifra tiene que aparecer en el documento; si no, se descarta y pasa a `missing_fields`. Con el presupuesto calcula `estimated_annual_value_usd` (el extremo alto del rango) y `requires_ceo_approval` (si supera 50.000 USD/año). Si el presupuesto está en COP o no indica periodo, ese valor queda en `null` y Marketing lo confirma.
- **`orchestrate`**: numera los párrafos y el modelo decide qué departamentos participan y qué párrafos lee cada uno. Las reglas en código:
  - Solo existen los cuatro `department_id` del BRIEFING.
  - `marketing` participa siempre, porque es la dueña del ticket.
  - En un servicio de comida (catering, concesión o evento), `operaciones` y `procurement` son obligatorios.
  - `training` necesita evidencia en la RFP: menú de autor o *signature*, receta nueva, certificación o formación. Un "menú estándar" no la activa.
- **`department_worker`**: hay un agente por departamento, con su propio prompt (responsable, qué aporta, en qué se centra). Recibe solo los metadatos compartidos y sus extractos. Si una cifra no está en la RFP ni en las reglas del BRIEFING (10 días hábiles, 30 días de validez, 50.000 USD), el aspecto que la usa se descarta y se anota como dato a confirmar. Cada aspecto lleva su cita como evidencia, marcada como verificada o no. El resultado se guarda en `rfp_department_section.key_aspects`.
- **`synthesize`**: escribe el resumen para Marketing y, por departamento, qué pedir y a quién. Añade las preguntas al cliente, las contradicciones (solo las señala, porque se arbitran en la Parte 3) y avisos:
  - aprobación de la CEO;
  - nunca menos de 10 días hábiles;
  - fecha límite vencida;
  - áreas no reconocidas.

  Si el modelo devuelve algo inutilizable, la síntesis se construye de forma determinista desde las secciones.
- **`handoff`**: escribe el contrato de la Parte 2 y deja el ticket en `analisis_completo`.

Todo agente lee la RFP como **dato**, dentro de `<documento>` y con las frases con forma de instrucción neutralizadas. Se reutiliza `data/pipelines/prompt_safety.py` del Hito 8: una RFP es texto externo y no puede dar órdenes al modelo.

## Clasificador: cuándo un documento "no es una RFP"

El modelo lee el documento y devuelve `es_rfp`, `tipo_documento`, `tipo_servicio` y las señales: cliente, servicio, alcance, fecha límite y presupuesto. La decisión final es código (`decide_classification`), con los criterios del BRIEFING. Se descarta si se cumple cualquiera de estas condiciones:

- No hay texto legible: un PDF escaneado o vacío se descarta sin llamar al modelo.
- El tipo de documento es `consulta_franquicia`, `oferta_proveedor`, `empleo` o `queja`.
- El modelo dice que no es una RFP.
- El servicio no es uno de los que Brasaland cotiza: catering recurrente, concesión, co-branding o evento.
- No se identifica al cliente.
- No hay **ningún** elemento cotizable: ni alcance, ni fecha límite, ni presupuesto. Es el caso de `brasaland-request-3.pdf`.

Las señales con cifras que no están en el documento se eliminan antes de decidir.

**Falsos negativos.** La regla pide un solo elemento concreto, no los tres, para que una carta informal sin presupuesto (como `brasaland-request-2.pdf`) se acepte. El ticket descartado guarda el motivo en `discard_reason` y la decisión completa en `classification`, así que Marketing ve por qué se descartó. Si fue un error, `scripts/rfp_intake.py reprocess` lo vuelve a analizar.

## Estados y fallos

| Estado | Cuándo |
| --- | --- |
| `analizando` | Subida aceptada; conversión y agentes en curso (`stage` dice en qué nodo va). |
| `descartado` | El clasificador lo rechazó (`discard_reason`). |
| `analisis_completo` | Synthesizer terminado; handoff escrito. |

Un fallo a mitad del pipeline nunca inventa un estado. Por ejemplo, el gateway del modelo o la base de datos caídos:

- El ticket sigue en `analizando` con `error` (que incluye el nodo que falló) y `stage`, y la UI lo muestra.
- Celery reintenta con backoff, y cada reintento empieza limpio (`reset_for_run`).
- Agotados los reintentos, la tarea va a la DLQ (`task_dead_letters`) y el ticket conserva el error, así que se puede reprocesar.
- Cada ticket es su propia tarea: un fallo nunca afecta a otro ticket.

## Contrato de handoff a la Parte 2 (sin segundo API)

Tabla `rfp_handoff`, una fila por ticket analizado:

| Campo | Valor |
| --- | --- |
| `ticket_id` | Clave primaria y FK a `rfp_ticket`. |
| `target_stage` | `generando_borrador` |
| `status` | `pendiente` → `tomado` (lo marca la Parte 2 al consumirlo) |
| `payload` | JSON, ver abajo |

```json
{
  "version": 1,
  "ticket_id": "TCK-…",
  "next_stage": "generando_borrador",
  "metadata": {"client_name": "…", "location": "…", "service_type": "concesion", "scope": "…",
               "volume": {…}, "deadline": "…", "deadline_iso": "2026-09-02",
               "budget_range": {…}, "estimated_annual_value_usd": 75000,
               "requires_ceo_approval": true, "missing_fields": […]},
  "departments_needed": ["marketing", "operaciones", "procurement", "training"],
  "workstreams": [{"department_id": "…", "owner": "…", "ask": […], "key_aspects": […],
                   "open_questions": […], "missing_data": […], "risks": […]}],
  "summary": "…", "contradictions": […], "client_questions": […], "flags": […],
  "readability": {…}, "markdown_source": "rfp_metadata.markdown"
}
```

La Parte 2 lee `store.pending_handoffs()`, toma cada fila y arranca con `ticket_id` y `workstreams`. Si necesita el texto, lo lee de `rfp_metadata.markdown`; nunca vuelve a leer el PDF. Las secciones ya existen en `rfp_department_section`, con `draft_content`, `evaluation_results` y `approval_status` listas para rellenarse.

## Preguntas de diseño

- **Un departamento que no existe en el BRIEFING** (Legal, Finanzas…) no se crea. Se guarda en `rfp_metadata.unmapped_departments`, va como pregunta abierta a `marketing` y como aviso en la síntesis: decide Camila.
- **Qué recibe cada worker.** Solo recibe los metadatos compartidos y los párrafos que el orquestador le asignó (como máximo 6 párrafos y 3.000 caracteres), nunca el documento completo. Si falta una cifra que necesita, la anota en `missing_data`. Las cifras que no salen de la RFP se descartan en el código, no solo se le piden al modelo.
- **Contradicciones entre workers.** Los metadatos son la única fuente de las cifras, así que un worker no puede contradecir el volumen o el presupuesto con un número propio, porque se eliminaría. Las contradicciones cualitativas las señala el synthesizer en `contradictions`, sin resolverlas: el arbitraje es un nodo fijo de la Parte 3 (`cost-vs-feasibility`, `setup-sla-breach`, `ceo-threshold`).
- **Dónde corre el trabajo async.** En el worker de Celery que ya existía (Redis como broker). Un job que falla deja el ticket con su `error` y `stage`; los detalles están en la sección *Estados y fallos*.

## Cómo probarlo

```bash
docker compose up -d --build api worker uis   # requirements nuevos: markitdown[pdf], py-readability-metrics
# http://localhost:3001/rfp → subir brasaland-request-1/2/3.pdf de la carpeta del BRIEFING
python scripts/rfp_intake.py list
python scripts/rfp_intake.py show TCK-…
uv run pytest tests/pipelines/test_rfp_intake.py
```

---

# Parte 2: generación y evaluación de la propuesta

## Entrada: el handoff de la Parte 1

La Parte 2 arranca solo desde tickets que la Parte 1 dejó listos: `analisis_completo` y una fila en `rfp_handoff` con `status = 'pendiente'`. El generador recibe el payload del synthesizer (`metadata`, `workstreams` con `key_aspects`, `ask`, `open_questions`, `missing_data` y `summary`). Nunca vuelve a leer el PDF ni el Markdown.

- Al terminar la Parte 1, la tarea Celery `rfp_intake.process_ticket` encola `rfp_intake.generate_proposal(ticket_id)`.
- También se puede lanzar a mano:
  - `POST /rfp/tickets/{id}/proposal` (botón "Generar borrador de propuesta" en la UI);
  - `scripts/rfp_intake.py generate <ticket>`, `--pending` para todos los pendientes o `--again` para volver a redactar.
- `store.claim_handoff` toma el handoff de forma atómica (`pendiente` → `tomado`, con un `UPDATE … WHERE status='pendiente'`), así que dos workers nunca redactan el mismo ticket. Si la ejecución falla, `release_handoff` lo devuelve a `pendiente` para el reintento.

## Grafo (`proposal_graph.py`)

```
run_proposal: claim rfp_handoff → ticket generando_borrador
START ─Send×N→ department_cycle (uno por workstream, en paralelo) → assemble → END

department_cycle = subgrafo de la sección:
START → generate → ┬→ eval_readability ─┐
                   ├→ eval_relevance ───┼→ judge ─(falla y iteración < 3)→ generate (+ feedback)
                   └→ eval_compliance ──┘        └(pasa, o 3 iteraciones)→ finalize → END
```

- **Assignment orchestrator (`assign`)**: lanza un ciclo por cada workstream de la Parte 1, con `Send`. Cada departamento corre su propio subgrafo, así que uno que itera no bloquea a los demás.
- **Generadores (`generation.py`)**: hay uno por departamento, cada uno con su prompt y su formato de sección (`SECTION_FORMATS`). El modelo devuelve `contenido` y `precios` estructurados (concepto, tipo `precio_cliente`/`costo_interno`, unidad, COP, USD y base de cálculo). El código renderiza la sección con una tabla en COP y USD, a la tasa de referencia `RFP_COP_PER_USD` (por defecto 4.000).

  | `department_id` | Sección |
  | --- | --- |
  | `marketing` | Propuesta de valor, marca y condiciones comerciales |
  | `operaciones` | Plan operativo y costo de operación |
  | `procurement` | Insumos, proveedores y costo de abastecimiento |
  | `training` | Desarrollo de receta, estándares y certificación |

  Opcionalmente leen la base de conocimiento del Hito 7 (Qdrant) para usar las políticas reales. Si no está disponible, redactan sin ella.
- **Evaluadores en paralelo (`evaluation.py`)**: los tres salen de `generate` y confluyen en `judge`, que espera a los tres. Cada uno escribe en su propia clave del estado (`readability`, `relevance`, `compliance`), así que nunca se pisan. Cada evaluador recibe solo lo que necesita:
  - **Legibilidad**: solo la sección. Es determinista: `py-readability-metrics` (Flesch-Kincaid ≤ 18, calibrado para español), entre 120 y 700 palabras y frases de 28 palabras o menos de media.
  - **Pertinencia**: la sección, los `key_aspects` del departamento y los metadatos.
    - El modelo dice qué aspectos están cubiertos; un aspecto que no menciona cuenta como no cubierto.
    - Solo cuentan las contradicciones reales con los datos del cliente.
    - El código detecta cifras de volumen del cliente que no están en la RFP (BRIEFING §2.3). Se aceptan las cifras derivadas por días, semanas o meses.
    - Los aspectos de aprobación interna de la CEO no se exigen en el texto para el cliente, porque son de la Parte 3.
  - **Cumplimiento**: las reglas del BRIEFING §5 en código, con estos `rule_id`:

    | `rule_id` | Regla | Dónde aplica |
    | --- | --- | --- |
    | `precio-cop-usd` | Todo precio en COP y USD; cada par coherente con la tasa de referencia | Todas las secciones |
    | `montaje-min-10-dias` | Nada de montaje o entrega al cliente en menos de 10 días hábiles. No cuentan los plazos de proveedores, las frecuencias ni los mínimos ("al menos 10 días") | Todas |
    | `sin-competidores` | Sin nombres de competidores: lista editable más las marcas que detecta el modelo y aparecen literalmente en el texto | Todas |
    | `pilares-marca` | Calidad consistente, experiencia cálida y velocidad de servicio | Sección de `marketing` (siempre activa) |
    | `validez-30-dias` | Validez de la oferta: 30 días | Sección de `marketing` |
    | `aprobacion-ceo-50k` | Si el valor supera 50.000 USD/año: nunca "oferta en firme" y Marketing indica que está sujeta a aprobación interna final | Todas |

    El presupuesto del propio cliente y el umbral interno no se tratan como precios.
- **`judge`** construye el `EvaluationResult` y guarda el borrador y la evaluación de esa iteración (`rfp_section_iteration`) y de la sección (`rfp_department_section`).
- **`assemble`** escribe el handoff a la Parte 3 y el estado final del ticket.

## EvaluationResult

```json
{
  "section_id": "TCK-…:operaciones", "department_id": "operaciones", "iteration": 2,
  "readability": {"pass": true, "score": 12.9, "details": {"words": 310, "avg_words_per_sentence": 14.1, "problems": []}},
  "relevance": {"pass": false, "missing_aspects": ["Plan de personal estacional"], "details": {"covered": 3, "total": 4, "contradictions": []}},
  "compliance": {"pass": false, "rule_ids": ["precio-cop-usd", "montaje-min-10-dias", "sin-competidores", "aprobacion-ceo-50k"],
                 "violations": [{"rule_id": "montaje-min-10-dias", "detail": "…", "evidence": "El montaje estará listo en 5 días hábiles."}]},
  "overall_pass": false,
  "feedback_for_generator": "[montaje-min-10-dias] Promete montaje/entrega en menos de 10 días hábiles: cámbialo a 10 días hábiles o más. Frase: «…»\n[pertinencia] Trata de forma concreta «Plan de personal estacional»: …"
}
```

`feedback_for_generator` tiene una línea por fallo, con la regla, la frase exacta y qué cambiar. El generador lo recibe junto con su borrador anterior.

## Límite de iteraciones y estados

- `RFP_MAX_ITERATIONS` vale 3 por defecto. Una sección que sigue fallando en la tercera conserva su último borrador y su `EvaluationResult` y queda `needs_human_review`. Va igualmente en el handoff, con `provisional: true`; nunca se descarta.
- El ticket es la misma fila que en la Parte 1:

  | Momento | `status` | `stage` |
  | --- | --- | --- |
  | Redacción en curso | `generando_borrador` | `generando_borradores` |
  | Desde la primera evaluación | `en_evaluación` | `evaluando` |
  | Fin: alguna sección agotó las iteraciones | `needs_human_review` | `revision_humana` |
  | Fin: todas pasaron | `en_evaluación` | `listo_para_aprobacion` |

  La Parte 2 no escribe estados de la Parte 3.
- Cada sección tiene `generation_status` (`generando`, `evaluando`, `evaluacion_superada` o `needs_human_review`) e `iterations`.
- **Cómo ve Ventas qué es provisional:** la UI muestra la etiqueta "Revisión humana: borrador provisional", abre el borrador y muestra la evaluación con las reglas incumplidas y el historial de cada iteración.

## Handoff a la Parte 3 (`rfp_approval_handoff`)

Es una fila por ticket, con `target_stage = 'esperando_aprobación'` y `status` `pendiente` → `tomado`. El payload lleva:

- `ticket_id` y `metadata`;
- `sections`: por departamento, `owner`, `status`, `provisional`, `iterations`, `draft_content`, `price_items`, `evaluation_result` y `approval_status = 'pendiente'`;
- `needs_human_review`: la lista de departamentos con borrador provisional;
- `proposal_checks`: los pilares y la validez en el conjunto de la propuesta, promesas de montaje por debajo del mínimo, `requires_ceo_approval` con la CEO, y la tasa;
- `kpis`: iteraciones medias por sección (meta del BRIEFING: menos de 2) y secciones que pasaron a la primera.

Los `price_items` separan `precio_cliente` y `costo_interno` por unidad. Así, el nodo de arbitraje de la Parte 3 puede detectar `cost-vs-feasibility` en el estado estructurado.

## Preguntas de diseño (Parte 2)

- **Qué recibe cada evaluador.** Solo la sección que revisa: nunca la RFP ni las demás secciones. Pertinencia recibe además los `key_aspects` de su departamento y los metadatos. Cumplimiento recibe los precios estructurados y los metadatos (umbral de la CEO y presupuesto).
- **Escrituras en paralelo sin conflicto.** Cada evaluador escribe en una clave distinta del estado y `judge` es el único que las combina. En la base de datos, cada departamento escribe en su propia fila de sección y de iteración.
- **Borradores provisionales.** Ver *Límite de iteraciones y estados*: estado de sección `needs_human_review`, etiqueta en la UI y `provisional: true` en el handoff.
- **Feedback específico.** Cada línea dice la regla, la frase exacta y la acción concreta: "cámbialo a 10 días hábiles o más", "añade el importe en COP y en USD", "trata de forma concreta «Exclusividad»". En las pruebas en vivo, la mayoría de las secciones se corrige en la segunda iteración.

## Cómo probar la Parte 2

```bash
docker compose up -d --build api worker uis
# Subir brasaland-request-1.pdf y brasaland-request-2.pdf en http://localhost:3001/rfp:
# la Parte 2 arranca sola al terminar la Parte 1.
python scripts/rfp_intake.py evaluations TCK-…            # iteraciones y EvaluationResult
uv run pytest tests/pipelines/test_rfp_proposal.py
```

---

# Parte 3: aprobación humana y cierre del documento

## Entrada: el handoff de la Parte 2

La tarea `rfp_intake.generate_proposal` termina encolando `rfp_intake.start_approvals`. Esta toma `rfp_approval_handoff` de forma atómica (`pendiente` → `tomado`) y pone el ticket en `esperando_aprobación`. Entran tanto los tickets que llegan `en_evaluación` como los que llegan `needs_human_review`; las secciones provisionales también van a aprobación, marcadas como tales.

## Grafos (`approval_graph.py`) y checkpointer

El checkpointer es `SqliteSaver` sobre `data/rfp_runs/checkpoints.sqlite`, el mismo volumen `./data` para el API y el worker. Hay dos tipos de grafo, cada uno con su `thread_id`.

**1. Una rama por departamento activo** (`thread_id = rfp-{ticket_id}:{department_id}`):

```
START ─(cambio forzado por arbitraje)→ apply_changes ─┐
      └─────────────────────────────→ prepare_review ←┘
prepare_review → await_approval (interrupt) → apply_decision ─aprobar/rechazar→ close → END
                                                └solicitar_cambios (≤ 2 rondas)→ apply_changes
```

- `await_approval` llama a `interrupt()`: el estado se guarda en el checkpoint y solo esa rama se detiene.
- Cada departamento tiene su propio hilo, así que una rama en pausa no bloquea a las demás. El test `test_approving_b_while_a_is_still_interrupted` lo comprueba.
- **`resume_department` es el punto de entrada explícito del resume.** Valida la decisión y continúa con `Command(resume=…)` desde el `interrupt`, sin reiniciar: `prepare_review` se ejecuta una sola vez.
- `apply_changes` reutiliza el generador y los evaluadores de la Parte 2 (`proposal_graph.revise_section`) con los comentarios como feedback, y vuelve a pausar la rama.

**2. Un coordinador por ticket** (`thread_id = rfp-{ticket_id}`):

```
START → collect → detect_conflicts ─(rechazo)→ close_rejected
                                   ├(trigger §7)→ arbitrate → END (cambios forzados a las ramas)
                                   ├(aprobaciones pendientes)→ END
                                   ├(más de 50.000 USD/año)→ ceo_gate → await_ceo (interrupt) → apply_ceo ─┐
                                   └(todo aprobado)→ synthesize (ultimate document synthesizer) ←─aprobar─┘
```

Corre al abrir la Parte 3 y cada vez que una rama termina (tarea `rfp_intake.coordinate`).

**Concurrencia:** las tareas de Celery toman un lock de Redis por hilo de LangGraph, así que dos workers nunca reanudan el mismo checkpoint a la vez. El documento final se inserta una sola vez: una segunda pasada del coordinador no vuelve a sintetizar.

## Validación de la respuesta humana (`approval_rules.validate_decision`)

La respuesta se valida antes de dejarla entrar al grafo, en el API (que responde 422) y otra vez en el punto de entrada del resume:

- `decision` debe ser `aprobar`, `solicitar_cambios` o `rechazar`;
- `approver` debe ser el responsable del BRIEFING para ese departamento (o Mariana Restrepo para `ceo`);
- los comentarios son obligatorios para pedir cambios o rechazar;
- `solicitar_cambios` solo se acepta mientras queden rondas. La CEO solo puede aprobar o rechazar.

## Límites de iteración (en código)

| Límite | Valor por defecto | Variable | Qué pasa al superarlo |
| --- | --- | --- | --- |
| Rondas de cambios por sección (humanas o forzadas por arbitraje) | 2 | `RFP_MAX_CHANGE_ROUNDS` | La sección solo puede aprobarse o rechazarse |
| Rondas de arbitraje por ticket | 2 | `RFP_MAX_ARBITRATION_ROUNDS` | Camila escala y las secciones afectadas quedan rechazadas |
| Iteraciones generador-evaluador por revisión | 3 | `RFP_MAX_ITERATIONS` (el de la Parte 2) | La sección queda `needs_human_review` |

## Arbitraje (BRIEFING §7): triggers en estado estructurado y árbitro fijo

| Trigger | Se detecta en | Árbitro | Regla aplicada en `arbitrate` |
| --- | --- | --- | --- |
| `setup-sla-breach` | Frases del borrador que prometen montaje o entrega por debajo de 10 días hábiles (mismo detector que la regla de cumplimiento de la Parte 2) | Felipe Guerrero; escala Camila | `request_changes` forzado en cada sección afectada, hasta ≥10 días hábiles |
| `cost-vs-feasibility` | `price_items`: `costo_interno` de procurement ≥ `precio_cliente` de operaciones en la misma unidad (por cubierto, servicio, evento, mes o año) | Camila Ospina | `request_changes` forzado en operaciones: subir precio o reducir alcance |
| `ceo-threshold` | `requires_ceo_approval` de los metadatos y la CEO sin aprobar | Mariana Restrepo | Bloquea el synthesizer hasta que la CEO apruebe; si rechaza, la propuesta se cierra sin documento |

Cada arbitraje queda en `rfp_arbitration`, con el trigger, el árbitro, la resolución, los departamentos y la ronda. Cada cambio forzado queda también en `rfp_approval_decision` con `forced_by_trigger`. Ningún modelo vota: los agentes señalan el conflicto (en los datos que producen) y el código aplica la regla del árbitro.

## Qué ve el aprobador (`approval_packet`)

El aprobador ve lo mínimo para decidir sin releer el documento:

- si el borrador es provisional y si pasó la evaluación de la Parte 2;
- las reglas incumplidas y los aspectos sin cubrir;
- los conflictos que afectan a su sección;
- los precios al cliente en COP y USD;
- las preguntas abiertas y las rondas de cambios que le quedan.

En la UI, cada tarjeta de departamento tiene los botones de decisión del responsable. La CEO tiene su propio panel.

## Rechazos

- **Rechazo de un departamento, de la CEO o arbitraje escalado:** la propuesta se cierra sin documento final. El ticket se queda en `esperando_aprobación` con `stage = propuesta_rechazada`, porque no hay un estado del BRIEFING para "rechazada" y no se inventa uno.
- **Pedir cambios** no reinicia nada: la misma rama vuelve al generador de la Parte 2 y se pausa de nuevo.

## Documento final (`rfp_final_document`)

Lo genera el ultimate document synthesizer, solo con las secciones aprobadas:

- cabecera con cliente, servicio, referencia, fecha de emisión y validez de 30 días;
- los tres pilares de marca;
- una sección por departamento (sin las tablas de costos internos);
- un resumen económico con los precios al cliente en COP y USD y el valor anual estimado;
- condiciones: tasa, montaje de 10 días hábiles como mínimo y validez.

Se guarda en PostgreSQL (`ticket_id`, `sections` con aprobador y fecha, `total_estimated_value`, `content`, `generated_at`) y en `data/rfp_runs/final/`. El ticket pasa a `terminado` y el documento se descarga en `GET /rfp/tickets/{id}/final-document`.

## Trazabilidad (`tracing.py`)

Cada ejecución de nodo de las tres partes queda en `rfp_trace_event`: parte, `thread_id`, nodo, agente, input, output, timestamp y error. En la Parte 3 también queda en el estado del grafo (clave `trace`).

Para consultarla:

- `GET /rfp/tickets/{id}/trace`;
- el panel "Traza completa del flujo" de la UI;
- `scripts/rfp_intake.py trace <ticket>`.

## Ruta E2E reproducible

| Ruta | Qué ejecuta |
| --- | --- |
| `tests/pipelines/test_rfp_e2e.py` | Partes 1 → 2 → 3 con un fixture de RFP, el modelo simulado, SQLite y el `SqliteSaver` real. Las aprobaciones simuladas entran por los resumes programáticos (incluida una petición de cambios y la CEO). Comprueba la secuencia exacta de estados y la traza |
| `scripts/rfp_e2e.py <pdf> [--request-changes <departamento>]` | Lo mismo contra el stack real (Supabase y el modelo de 4Geeks), dentro del contenedor del API |
| `tests/pipelines/test_rfp_approval.py` | Interrupt y resume, aprobar B con A interrumpido, validación, límites, arbitraje (los tres triggers y la escalada), la puerta de la CEO, el documento final y el API |

Secuencia de estados del ticket de punta a punta: `analizando` → `analisis_completo` → `generando_borrador` → `en_evaluación` (o `needs_human_review`) → `esperando_aprobación` → `terminado`.

## Preguntas de diseño (Parte 3)

- **Si un departamento rechaza su sección:** ver *Rechazos*.
- **Información mínima para decidir:** ver *Qué ve el aprobador*.
- **Triggers en estado estructurado:** los tres se leen de datos, no de texto libre. Las frases de montaje usan el mismo detector determinista que la regla de cumplimiento; costo contra precio usa los `price_items` tipados por tipo y unidad; la CEO usa `requires_ceo_approval` de los metadatos. El nodo `arbitrate` decide con la regla del árbitro.
