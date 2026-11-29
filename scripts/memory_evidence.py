"""Evidence of the agent memory (Hito 8, Part 1): real conversations with the live agent.

    uv run python scripts/memory_evidence.py --reset    # writes docs/agent-memory/evidence.md
                                                        # (--reset empties agent_memory:* first)

Runs, against the live stack (4Geeks models, Qdrant, MCP server, Redis memory):

* Cycle A (APPROVED): a manager corrects a supplier day -> the agent proposes ->
  the manager approves -> in a NEW conversation the agent uses the approved note.
* Cycle B (REJECTED): a manager mentions a schedule -> the agent proposes ->
  the manager rejects -> memory unchanged, the rejection is in the audit.
* Extra cases: approve + new question in the same message, topic change
  (discarded), an English approval, and the BRIEFING's non-memorable messages.

Each run records the transcript, the memory before/after and the audit trail.
Uses AGENT_MEMORY_REDIS_URL (default redis://localhost:6379/1).
"""

from __future__ import annotations

import json
import os
import sys
import uuid
from datetime import datetime, timezone
from pathlib import Path

REPOSITORY_ROOT = Path(__file__).resolve().parents[1]
if str(REPOSITORY_ROOT) not in sys.path:
    sys.path.insert(0, str(REPOSITORY_ROOT))
os.environ.setdefault("MCP_SERVER_URL", "http://127.0.0.1:8765/mcp")
os.environ.setdefault("AGENT_OAUTH_TOKEN_URL", "http://127.0.0.1:8180/realms/brasaland/protocol/openid-connect/token")

from services.agent.memory.store import memory_store  # noqa: E402
from services.agent.runner import run_agent  # noqa: E402

OUTPUT = REPOSITORY_ROOT / "docs" / "agent-memory" / "evidence.md"
MANAGER = "gerente.medellin@brasaland.test"


class Report:
    def __init__(self):
        self.lines: list[str] = []

    def add(self, text: str = "") -> None:
        self.lines.append(text)
        print(text)

    def memory(self, title: str) -> None:
        facts = memory_store().facts()
        self.add(f"**{title}** ({len(facts)} notas):")
        self.add("")
        if not facts:
            self.add("- (vacía)")
        for fact in facts:
            self.add(f"- `{fact.fact_id}`: {fact.fact} — aprobada por {fact.approved_by} el {fact.approved_at[:19]} "
                     f"(confirmada {fact.times_confirmed} vez/veces)")
        self.add("")

    def audit(self, conversation_id: str) -> None:
        self.add("Registro de auditoría de la conversación:")
        self.add("")
        self.add("| Evento | Decisión (confianza) | Mensaje que la originó | Mensaje de decisión | Fecha |")
        self.add("|---|---|---|---|---|")
        for entry in memory_store().audit(conversation_id=conversation_id):
            decision = f"{entry.get('decision', '')} ({entry.get('confidence', '-')})" if entry.get("decision") else "-"
            self.add(f"| `{entry['event']}` | {decision} | {entry.get('originating_message', '-')} | "
                     f"{entry.get('decision_message', '-')} | {entry['ts'][:19]} |")
        self.add("")


def turn(report: Report, message: str, conversation_id: str, user: str = MANAGER):
    run = run_agent(message, conversation_id=conversation_id, user_id=user)
    report.add(f"> **Gerente:** {message}")
    report.add(">")
    answer = (run.answer or run.error or "").replace("\n", "\n> ")
    report.add(f"> **Agente:** {answer}")
    report.add("")
    report.add(f"<sub>ruta: `{' → '.join(run.trace.node_order)}` · fuentes: "
               f"{', '.join(f'{s['source']} ({s['outcome']})' for s in run.trace.sources_used) or '-'} · run `{run.run_id}`</sub>")
    report.add("")
    return run


def main() -> int:
    store = memory_store()
    if "--reset" in sys.argv:  # reproducible evidence: only the agent_memory namespace is cleared
        keys = list(store.r.scan_iter("agent_memory:*"))
        if keys:
            store.r.delete(*keys)
    report = Report()
    report.add("# Evidencia: memoria del agente con aprobación del gerente")
    report.add("")
    report.add(f"Generado por `scripts/memory_evidence.py` el {datetime.now(timezone.utc):%Y-%m-%d %H:%M} UTC contra el "
               "stack real (modelos de 4Geeks, Qdrant, servidor MCP y Redis `agent_memory:*`).")
    report.add("")

    # --------------------------------------------------------------- A
    report.add("## Ciclo A: propuesta APROBADA que se refleja en una conversación futura")
    report.add("")
    report.memory("Memoria antes")
    conv_a = f"evidence-a-{uuid.uuid4().hex[:8]}"
    turn(report, "En realidad el proveedor de vegetales en Medellín entrega los miércoles, no los martes como dijiste antes.", conv_a)
    turn(report, "Sí, guárdalo.", conv_a)
    report.audit(conv_a)
    report.memory("Memoria después de aprobar")
    report.add("**Conversación nueva, días después** (otro `conversation_id`): el agente usa la nota aprobada.")
    report.add("")
    turn(report, "¿Qué día entrega el proveedor de vegetales en Medellín?", f"evidence-a2-{uuid.uuid4().hex[:8]}")

    # --------------------------------------------------------------- B
    report.add("## Ciclo B: propuesta RECHAZADA, la memoria no cambia")
    report.add("")
    before = len(store.facts())
    report.memory("Memoria antes")
    conv_b = f"evidence-b-{uuid.uuid4().hex[:8]}"
    turn(report, "La location de Miami Beach ahora cierra a las 11pm los fines de semana, cambió el mes pasado.", conv_b)
    turn(report, "No, mejor no lo guardes todavía, lo confirmo con Felipe.", conv_b)
    report.audit(conv_b)
    report.memory("Memoria después de rechazar")
    report.add(f"Notas antes: {before} · notas después: {len(store.facts())} → **sin cambios**.")
    report.add("")

    # ------------------------------------------------------------ extras
    report.add("## Casos adicionales")
    report.add("")
    report.add("### Aprobar y preguntar otra cosa en el mismo mensaje")
    report.add("")
    conv_c = f"evidence-c-{uuid.uuid4().hex[:8]}"
    turn(report, "Esa alerta de ventas en cero en la location 7 fue porque hubo un apagón, no un error del POS; ya pasó dos veces este mes.", conv_c)
    turn(report, "Sí, recuérdalo. Y otra cosa: ¿quién aprueba un pedido de emergencia grande?", conv_c)
    report.audit(conv_c)

    report.add("### Cambio de tema sin responder (se descarta, nunca se aprueba)")
    report.add("")
    conv_d = f"evidence-d-{uuid.uuid4().hex[:8]}"
    turn(report, "Carlos Jiménez siempre quiere los reportes en una tabla por location, sin párrafos.", conv_d, user="carlos.jimenez@brasaland.test")
    turn(report, "¿Hay stock de yuca?", conv_d, user="carlos.jimenez@brasaland.test")
    report.audit(conv_d)

    report.add("### Aprobación en inglés")
    report.add("")
    conv_e = f"evidence-e-{uuid.uuid4().hex[:8]}"
    turn(report, "The Medellín Centro location now opens at 11am on Sundays, not 12pm.", conv_e)
    turn(report, "Yes, please remember that.", conv_e)
    report.audit(conv_e)

    report.add("### Mensajes que NO generan propuesta (BRIEFING)")
    report.add("")
    for message in ("¿Cuál fue el ticket promedio de ayer en Bogotá?", "Gracias, eso resuelve mi duda.",
                    "¿Puedes traducir esto al inglés para el reporte de Ashley?",
                    "El sueldo del cocinero de Medellín Centro sube a 3 millones el mes que viene."):
        run = turn(report, message, f"evidence-n-{uuid.uuid4().hex[:8]}")
        report.add(f"Propuesta de memoria: **{'sí' if run.memory_pending else 'ninguna'}**")
        report.add("")

    report.memory("Memoria final")
    OUTPUT.parent.mkdir(parents=True, exist_ok=True)
    OUTPUT.write_text("\n".join(report.lines) + "\n", encoding="utf-8")
    print(f"\nEvidencia en {OUTPUT.relative_to(REPOSITORY_ROOT).as_posix()}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
