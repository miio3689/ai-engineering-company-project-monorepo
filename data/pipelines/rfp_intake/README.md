# RFP intake: recepción y enrutamiento de RFPs (Hito 9, Parte 1)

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
