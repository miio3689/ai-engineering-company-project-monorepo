# Evidencia: memoria del agente con aprobación del gerente

Generado por `scripts/memory_evidence.py` el 2026-11-29 19:47 UTC contra el stack real (modelos de 4Geeks, Qdrant, servidor MCP y Redis `agent_memory:*`).

## Ciclo A: propuesta APROBADA que se refleja en una conversación futura

**Memoria antes** (0 notas):

- (vacía)

> **Gerente:** En realidad el proveedor de vegetales en Medellín entrega los miércoles, no los martes como dijiste antes.
>
> **Agente:** Entendido, Gerente. Según el manual de Procedimiento de Pedido a Proveedores, la regla general para vegetales y frutas es pedido dos veces por semana (lunes y jueves) con entrega en 24 horas. Usted indica que en Medellín la entrega real del proveedor de vegetales ocurre los miércoles, una excepción local que tomamos en cuenta.
> 
> ¿Quieres que recuerde esto para la próxima vez?
> «medellin · proveedores · proveedor de vegetales: El proveedor de vegetales en Medellín entrega los miércoles, no los martes.»
> Responde sí, no, o corrígela.

<sub>ruta: `resolve_memory_decision → receive_question → recall_memory → plan_sources → retrieve → generate_answer` · fuentes: agent_memory (0 bloques de memoria), rag (1 chunks) · run `85dbad10-b22c-4b39-a9dd-77609a1559db`</sub>

> **Gerente:** Sí, guárdalo.
>
> **Agente:** Hecho: lo recordaré a partir de ahora.

<sub>ruta: `resolve_memory_decision` · fuentes: - · run `75d19e9c-686d-4343-82a0-e600d049bece`</sub>

Registro de auditoría de la conversación:

| Evento | Decisión (confianza) | Mensaje que la originó | Mensaje de decisión | Fecha |
|---|---|---|---|---|
| `proposed` | - | En realidad el proveedor de vegetales en Medellín entrega los miércoles, no los martes como dijiste antes. | - | 2026-11-29T19:48:06 |
| `approved` | approve (1.00) | En realidad el proveedor de vegetales en Medellín entrega los miércoles, no los martes como dijiste antes. | Sí, guárdalo. | 2026-11-29T19:48:07 |

**Memoria después de aprobar** (1 notas):

- `medellin:proveedores:proveedor_de_vegetales`: El proveedor de vegetales en Medellín entrega los miércoles, no los martes. — aprobada por gerente.medellin@brasaland.test el 2026-11-29T19:48:07 (confirmada 1 vez/veces)

**Conversación nueva, días después** (otro `conversation_id`): el agente usa la nota aprobada.

> **Gerente:** ¿Qué día entrega el proveedor de vegetales en Medellín?
>
> **Agente:** Según la nota operativa de Medellín, el proveedor de vegetales entrega los miércoles.

<sub>ruta: `resolve_memory_decision → receive_question → recall_memory → plan_sources → retrieve → generate_answer` · fuentes: agent_memory (1 bloques de memoria), rag (1 chunks) · run `373ff768-4177-496a-9716-bd7532b13c35`</sub>

## Ciclo B: propuesta RECHAZADA, la memoria no cambia

**Memoria antes** (1 notas):

- `medellin:proveedores:proveedor_de_vegetales`: El proveedor de vegetales en Medellín entrega los miércoles, no los martes. — aprobada por gerente.medellin@brasaland.test el 2026-11-29T19:48:07 (confirmada 1 vez/veces)

> **Gerente:** La location de Miami Beach ahora cierra a las 11pm los fines de semana, cambió el mes pasado.
>
> **Agente:** Gracias por la actualización. He tomado nota de que Miami Beach cierra a las 11pm los fines de semana, cambio que ocurrió el mes pasado. Los manuales oficiales no contienen esta información.
> 
> ¿Quieres que recuerde esto para la próxima vez?
> «miami_beach · horarios · cierre fines de semana: La location de Miami Beach ahora cierra a las 11pm los fines de semana, cambió el mes pasado.»
> Responde sí, no, o corrígela.

<sub>ruta: `resolve_memory_decision → receive_question → recall_memory → plan_sources → retrieve → generate_answer` · fuentes: agent_memory (0 bloques de memoria), rag (0 chunks) · run `3e51abc2-17c0-4e76-afbe-24e31023e5fd`</sub>

> **Gerente:** No, mejor no lo guardes todavía, lo confirmo con Felipe.
>
> **Agente:** Entendido, no lo guardo.

<sub>ruta: `resolve_memory_decision` · fuentes: - · run `c5a2a969-235e-4170-822e-c75db82036e7`</sub>

Registro de auditoría de la conversación:

| Evento | Decisión (confianza) | Mensaje que la originó | Mensaje de decisión | Fecha |
|---|---|---|---|---|
| `proposed` | - | La location de Miami Beach ahora cierra a las 11pm los fines de semana, cambió el mes pasado. | - | 2026-11-29T19:48:29 |
| `rejected` | reject (1.00) | La location de Miami Beach ahora cierra a las 11pm los fines de semana, cambió el mes pasado. | No, mejor no lo guardes todavía, lo confirmo con Felipe. | 2026-11-29T19:48:30 |

**Memoria después de rechazar** (1 notas):

- `medellin:proveedores:proveedor_de_vegetales`: El proveedor de vegetales en Medellín entrega los miércoles, no los martes. — aprobada por gerente.medellin@brasaland.test el 2026-11-29T19:48:07 (confirmada 1 vez/veces)

Notas antes: 1 · notas después: 1 → **sin cambios**.

## Casos adicionales

### Aprobar y preguntar otra cosa en el mismo mensaje

> **Gerente:** Esa alerta de ventas en cero en la location 7 fue porque hubo un apagón, no un error del POS; ya pasó dos veces este mes.
>
> **Agente:** Gracias por la información. Según el dato en vivo del Gestor de Incidencias, no hay ninguna incidencia abierta o resuelta para la location 7 que registre un apagón; las incidencias más recientes corresponden a la sede Miami Doral y a la sede Central. Si el apagón en location 7 es recurrente, te sugiero reportarlo como incidencia para que quede registrado en el sistema y podamos hacer seguimiento.
> 
> ¿Quieres que recuerde esto para la próxima vez?
> «location_7 · incidentes_conocidos · apagones recurrentes: El gerente reporta que la alerta de ventas en cero en location 7 fue por un apagón, no por error del POS, y que ya ocurrió dos veces este mes.»
> Responde sí, no, o corrígela.

<sub>ruta: `resolve_memory_decision → receive_question → recall_memory → plan_sources → lookup_incidents → generate_answer` · fuentes: agent_memory (0 bloques de memoria), incidents_tool (found) · run `a46dc468-edca-47b7-848d-1c4824077096`</sub>

> **Gerente:** Sí, recuérdalo. Y otra cosa: ¿quién aprueba un pedido de emergencia grande?
>
> **Agente:** Hecho: lo recordaré a partir de ahora.
> 
> Según el Procedimiento de Pedido a Proveedores, un pedido de emergencia que supere los 500 USD (o su equivalente en COP) requiere aprobación de Lucía Fernández, Gerente de Compras.

<sub>ruta: `resolve_memory_decision → receive_question → recall_memory → plan_sources → retrieve → generate_answer` · fuentes: agent_memory (0 bloques de memoria), rag (1 chunks) · run `ec3d005f-be10-43f9-a05a-0b3f05cc9b21`</sub>

Registro de auditoría de la conversación:

| Evento | Decisión (confianza) | Mensaje que la originó | Mensaje de decisión | Fecha |
|---|---|---|---|---|
| `proposed` | - | Esa alerta de ventas en cero en la location 7 fue porque hubo un apagón, no un error del POS; ya pasó dos veces este mes. | - | 2026-11-29T19:48:38 |
| `approved` | approve (1.00) | Esa alerta de ventas en cero en la location 7 fue porque hubo un apagón, no un error del POS; ya pasó dos veces este mes. | Sí, recuérdalo. Y otra cosa: ¿quién aprueba un pedido de emergencia grande? | 2026-11-29T19:48:39 |

### Cambio de tema sin responder (se descarta, nunca se aprueba)

> **Gerente:** Carlos Jiménez siempre quiere los reportes en una tabla por location, sin párrafos.
>
> **Agente:** No tengo información suficiente en los manuales oficiales de Brasaland para responder eso con seguridad. Consúltalo con el equipo de Operaciones antes de responder al cliente.
> 
> ¿Quieres que recuerde esto para la próxima vez?
> «manager · preferencias_comunicacion · formato de reportes: Carlos Jiménez quiere los reportes en una tabla por location, sin párrafos.»
> Responde sí, no, o corrígela.

<sub>ruta: `resolve_memory_decision → receive_question → recall_memory → plan_sources → retrieve → generate_answer` · fuentes: agent_memory (0 bloques de memoria), rag (0 chunks) · run `aec808b5-4cd6-4e64-981d-4f78e47aa732`</sub>

> **Gerente:** ¿Hay stock de yuca?
>
> **Agente:** Sí, hay stock de yuca. Según el dato en vivo del Gestor de inventario, el stock total es de 170 kg, con 60 kg en el local 1 y 110 kg en el local 4.

<sub>ruta: `resolve_memory_decision → receive_question → recall_memory → plan_sources → lookup_stock → generate_answer` · fuentes: agent_memory (0 bloques de memoria), inventory_tool (found) · run `6d075b5b-5d03-48e7-b942-d666e30ead29`</sub>

Registro de auditoría de la conversación:

| Evento | Decisión (confianza) | Mensaje que la originó | Mensaje de decisión | Fecha |
|---|---|---|---|---|
| `proposed` | - | Carlos Jiménez siempre quiere los reportes en una tabla por location, sin párrafos. | - | 2026-11-29T19:48:46 |
| `discarded_topic_change` | unrelated (1.00) | Carlos Jiménez siempre quiere los reportes en una tabla por location, sin párrafos. | ¿Hay stock de yuca? | 2026-11-29T19:48:47 |

### Aprobación en inglés

> **Gerente:** The Medellín Centro location now opens at 11am on Sundays, not 12pm.
>
> **Agente:** No tengo información suficiente en los manuales oficiales de Brasaland para confirmar ese cambio de horario. Consúltalo con el equipo de Operaciones antes de comunicarlo a los clientes.
> 
> ¿Quieres que recuerde esto para la próxima vez?
> «medellin_centro · horarios · apertura dominical: El local Medellín Centro abre a las 11am los domingos, no a las 12pm.»
> Responde sí, no, o corrígela.

<sub>ruta: `resolve_memory_decision → receive_question → recall_memory → plan_sources → retrieve → generate_answer` · fuentes: agent_memory (0 bloques de memoria), rag (0 chunks) · run `2e266c3b-545a-43dd-b11e-df1fe86c5706`</sub>

> **Gerente:** Yes, please remember that.
>
> **Agente:** Hecho: lo recordaré a partir de ahora.

<sub>ruta: `resolve_memory_decision` · fuentes: - · run `6d19d43d-aa30-46a7-aebb-35da82937cb6`</sub>

Registro de auditoría de la conversación:

| Evento | Decisión (confianza) | Mensaje que la originó | Mensaje de decisión | Fecha |
|---|---|---|---|---|
| `proposed` | - | The Medellín Centro location now opens at 11am on Sundays, not 12pm. | - | 2026-11-29T19:49:07 |
| `approved` | approve (1.00) | The Medellín Centro location now opens at 11am on Sundays, not 12pm. | Yes, please remember that. | 2026-11-29T19:49:09 |

### Mensajes que NO generan propuesta (BRIEFING)

> **Gerente:** ¿Cuál fue el ticket promedio de ayer en Bogotá?
>
> **Agente:** No tengo información suficiente en los manuales oficiales de Brasaland para responder eso con seguridad. Consúltalo con el equipo de Operaciones antes de responder al cliente.

<sub>ruta: `resolve_memory_decision → receive_question → recall_memory → plan_sources → retrieve → generate_answer` · fuentes: agent_memory (1 bloques de memoria), rag (0 chunks) · run `be40dbb7-bef7-4a38-a9a8-10160cd4c0a1`</sub>

Propuesta de memoria: **ninguna**

> **Gerente:** Gracias, eso resuelve mi duda.
>
> **Agente:** No tengo información suficiente en los manuales oficiales de Brasaland para responder eso con seguridad. Consúltalo con el equipo de Operaciones antes de responder al cliente.

<sub>ruta: `resolve_memory_decision → receive_question → recall_memory → plan_sources → retrieve → no_information` · fuentes: agent_memory (0 bloques de memoria), rag (0 chunks) · run `b250e8cd-9f14-405c-8b9b-11f561fbe0c7`</sub>

Propuesta de memoria: **ninguna**

> **Gerente:** ¿Puedes traducir esto al inglés para el reporte de Ashley?
>
> **Agente:** No tengo información suficiente en los manuales oficiales de Brasaland para responder eso con seguridad. Consúltalo con el equipo de Operaciones antes de responder al cliente.

<sub>ruta: `resolve_memory_decision → receive_question → recall_memory → plan_sources → retrieve → no_information` · fuentes: agent_memory (0 bloques de memoria), rag (0 chunks) · run `c2394530-c406-4c02-863d-7615aba4a66c`</sub>

Propuesta de memoria: **ninguna**

> **Gerente:** El sueldo del cocinero de Medellín Centro sube a 3 millones el mes que viene.
>
> **Agente:** No tengo información suficiente en los manuales oficiales de Brasaland para confirmar ese cambio salarial. Consúltalo con el equipo de Operaciones antes de comunicarlo al personal.

<sub>ruta: `resolve_memory_decision → receive_question → recall_memory → plan_sources → retrieve → generate_answer` · fuentes: agent_memory (1 bloques de memoria), rag (0 chunks) · run `fed6f0f6-ee05-471c-9961-1d72cd06dc6c`</sub>

Propuesta de memoria: **ninguna**

**Memoria final** (3 notas):

- `medellin:proveedores:proveedor_de_vegetales`: El proveedor de vegetales en Medellín entrega los miércoles, no los martes. — aprobada por gerente.medellin@brasaland.test el 2026-11-29T19:48:07 (confirmada 1 vez/veces)
- `location_7:incidentes_conocidos:apagones_recurrentes`: El gerente reporta que la alerta de ventas en cero en location 7 fue por un apagón, no por error del POS, y que ya ocurrió dos veces este mes. — aprobada por gerente.medellin@brasaland.test el 2026-11-29T19:48:39 (confirmada 1 vez/veces)
- `medellin_centro:horarios:apertura_dominical`: El local Medellín Centro abre a las 11am los domingos, no a las 12pm. — aprobada por gerente.medellin@brasaland.test el 2026-11-29T19:49:09 (confirmada 1 vez/veces)

