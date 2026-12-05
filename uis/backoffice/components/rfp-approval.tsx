"use client";

import { useState } from "react";

import { useLanguage } from "@/components/language-provider";
import { DECISION_LABELS, downloadFinalDocument, getRfpTrace } from "@/services/rfp";
import type { RfpApproval, RfpDecision, RfpDepartmentApproval, RfpTraceEvent } from "@/types/rfp";

type Decide = (departmentId: string, body: { decision: RfpDecision; approver: string; comments?: string }) => Promise<boolean>;

const DECISION_STYLES: Record<RfpDecision, string> = {
  aprobar: "bg-green-700 text-white hover:bg-green-800",
  solicitar_cambios: "border border-amber-400 bg-amber-50 text-amber-900 hover:bg-amber-100",
  rechazar: "border border-red-300 bg-white text-red-900 hover:bg-red-50",
};

function formatDate(value: string | null, locale: string): string {
  if (!value) return "";
  const date = new Date(value);
  return Number.isNaN(date.getTime()) ? value : date.toLocaleString(locale, { dateStyle: "short", timeStyle: "short" });
}

function money(value: number | null | undefined, locale: string): string {
  return typeof value === "number" ? value.toLocaleString(locale) : "—";
}

/** Punto de aprobación humana de una sección: paquete mínimo para decidir + decisión del responsable. */
export function DepartmentApprovalPanel({
  approval, departmentId, onDecide, error,
}: { approval: RfpDepartmentApproval; departmentId: string; onDecide: Decide; error: string | null }) {
  const { t, localize, locale } = useLanguage();
  const m = t.rfp.approval;
  const dateLocale = locale("es-CO");
  const [comments, setComments] = useState("");
  const [sending, setSending] = useState<RfpDecision | null>(null);
  const { packet } = approval;

  async function send(decision: RfpDecision) {
    setSending(decision);
    const ok = await onDecide(departmentId, { decision, approver: approval.approver, comments });
    setSending(null);
    if (ok) setComments("");
  }

  if (!approval.awaiting) {
    const tone = approval.approval_status === "aprobado" ? "bg-green-50 text-green-900" : approval.approval_status === "rechazado" ? "bg-red-50 text-red-900" : "bg-amber-50 text-amber-900";
    return (
      <p className={`rounded-lg p-3 text-sm font-semibold ${tone}`}>
        {approval.approval_status === "aprobado" && m.approvedBy(approval.approver, formatDate(approval.approved_at, dateLocale))}
        {approval.approval_status === "rechazado" && m.rejectedBy(approval.approver, formatDate(approval.approved_at, dateLocale))}
        {approval.approval_status === "pendiente" && m.revising}
      </p>
    );
  }

  return (
    <div className="grid gap-3 rounded-lg border-2 border-orange-300 bg-white p-3">
      <p className="font-semibold text-gray-900">{m.pendingFrom(approval.approver)}</p>
      <ul className="grid gap-1 text-sm text-gray-800">
        <li>
          {m.autoEvaluation}{packet.evaluation.overall_pass ? m.passed : m.notPassed}
          {packet.provisional && m.provisional}
        </li>
        {packet.evaluation.violations.length > 0 && <li>{m.brokenRules(packet.evaluation.violations.join(", "))}</li>}
        {packet.evaluation.missing_aspects.length > 0 && <li>{m.uncovered(packet.evaluation.missing_aspects.join(", "))}</li>}
        {packet.conflicts.length > 0 && <li className="text-red-900">{m.conflicts(packet.conflicts.join(", "))}</li>}
        {packet.client_prices.map((price) => (
          <li key={price.concepto}>{m.clientPrice}{price.concepto} · {money(price.cop, dateLocale)} COP ({money(price.usd, dateLocale)} USD) {price.unidad.replace("_", " ")}</li>
        ))}
        <li>{m.changeRounds(packet.change_rounds, packet.max_change_rounds)}</li>
      </ul>
      <label className="grid gap-1 text-sm">
        <span className="font-semibold text-gray-900">{m.comments}</span>
        <textarea
          value={comments}
          onChange={(event) => setComments(event.target.value)}
          rows={2}
          maxLength={2000}
          className="rounded-lg border border-gray-300 px-3 py-2 outline-none focus:border-orange-500 focus:ring-2 focus:ring-orange-200"
        />
      </label>
      <div className="flex flex-wrap gap-2">
        {packet.allowed_decisions.map((decision) => (
          <button
            key={decision}
            type="button"
            disabled={sending !== null}
            onClick={() => void send(decision)}
            className={`rounded-xl px-4 py-2 text-sm font-semibold transition disabled:opacity-50 ${DECISION_STYLES[decision]}`}
          >
            {sending === decision ? m.sending : m.decideAs(localize(DECISION_LABELS[decision]), approval.approver)}
          </button>
        ))}
      </div>
      {error && <p role="alert" className="text-sm font-semibold text-red-800">{localize(error)}</p>}
    </div>
  );
}

/** Puerta de la CEO (BRIEFING §6): más de 50.000 USD/año bloquea el documento final hasta su aprobación. */
export function CeoApprovalPanel({ approval, onDecide, error }: { approval: RfpApproval; onDecide: Decide; error: string | null }) {
  const { t, localize } = useLanguage();
  const m = t.rfp.approval;
  const [comments, setComments] = useState("");
  if (!approval.ceo.required) return null;
  const { ceo } = approval;
  return (
    <div className="grid gap-2 rounded-xl border border-purple-200 bg-purple-50 p-4 text-sm text-purple-950">
      <p className="font-semibold">{m.ceoTitle(ceo.approver)}</p>
      {!ceo.awaiting && <p>{m.status(ceo.status)}{ceo.status === "pendiente" && m.ceoPendingHint}</p>}
      {ceo.awaiting && (
        <>
          <textarea
            value={comments}
            onChange={(event) => setComments(event.target.value)}
            rows={2}
            placeholder={m.ceoComments}
            className="rounded-lg border border-purple-300 bg-white px-3 py-2"
          />
          <div className="flex flex-wrap gap-2">
            {(["aprobar", "rechazar"] as RfpDecision[]).map((decision) => (
              <button
                key={decision}
                type="button"
                onClick={() => void onDecide("ceo", { decision, approver: ceo.approver, comments })}
                className={`rounded-xl px-4 py-2 font-semibold ${DECISION_STYLES[decision]}`}
              >
                {m.decideAs(localize(DECISION_LABELS[decision]), ceo.approver)}
              </button>
            ))}
          </div>
        </>
      )}
      {error && <p role="alert" className="font-semibold text-red-800">{localize(error)}</p>}
    </div>
  );
}

export function ArbitrationList({ approval }: { approval: RfpApproval }) {
  const { t } = useLanguage();
  if (!approval.arbitrations.length) return null;
  return (
    <div className="grid gap-1 rounded-xl border border-gray-200 bg-gray-50 p-4 text-sm">
      <p className="font-semibold text-gray-900">{t.rfp.approval.arbitration}</p>
      <ul className="grid gap-1">
        {approval.arbitrations.map((item, index) => (
          <li key={`${item.trigger_id}-${index}`}>
            <span className="font-mono text-xs">{item.trigger_id}</span>{t.rfp.approval.round(item.round)}<strong>{item.arbiter}</strong>: {item.resolution}
          </li>
        ))}
      </ul>
    </div>
  );
}

export function FinalDocumentPanel({ ticketId, approval }: { ticketId: string; approval: RfpApproval }) {
  const { t, localize, locale } = useLanguage();
  const m = t.rfp.approval;
  const dateLocale = locale("es-CO");
  const [error, setError] = useState<string | null>(null);
  const document = approval.final_document;
  if (!document) return null;
  const total = document.total_estimated_value;
  return (
    <section className="grid gap-3 rounded-xl border-2 border-green-300 bg-green-50 p-4">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h4 className="text-lg font-bold text-green-950">{m.finalDocument}</h4>
        <button
          type="button"
          onClick={() => void downloadFinalDocument(ticketId).catch((e: unknown) => setError(e instanceof Error ? e.message : m.downloadFailed))}
          className="rounded-xl bg-green-700 px-4 py-2 text-sm font-semibold text-white hover:bg-green-800"
        >
          {m.download}
        </button>
      </div>
      <p className="text-sm text-green-950">
        {m.generated(formatDate(document.generated_at, dateLocale))}
        {document.sections.map((s) => s.approver).join(", ")}.
        {total?.usd ? m.annualValue(money(total.cop, dateLocale), money(total.usd, dateLocale)) : ""}
      </p>
      {error && <p role="alert" className="text-sm text-red-800">{localize(error)}</p>}
      <details>
        <summary className="cursor-pointer text-sm font-semibold text-green-950">{m.viewDocument}</summary>
        <pre className="mt-2 max-h-[40rem] overflow-auto whitespace-pre-wrap break-words rounded-md bg-white p-3 font-sans text-sm leading-relaxed text-gray-900">{document.content}</pre>
      </details>
    </section>
  );
}

/** Qué agente hizo qué y en qué orden, de la Parte 1 al documento final. */
export function TracePanel({ ticketId }: { ticketId: string }) {
  const { t, localize, locale } = useLanguage();
  const m = t.rfp.approval;
  const [events, setEvents] = useState<RfpTraceEvent[] | null>(null);
  const [error, setError] = useState<string | null>(null);

  async function load() {
    setError(null);
    try {
      setEvents(await getRfpTrace(ticketId));
    } catch (caught: unknown) {
      setError(caught instanceof Error ? caught.message : m.traceFailed);
    }
  }

  return (
    <details
      className="rounded-xl border border-gray-200 bg-white p-4 text-sm"
      onToggle={(event) => {
        if ((event.target as HTMLDetailsElement).open && events === null) void load();
      }}
    >
      <summary className="cursor-pointer font-semibold text-gray-900">{m.trace}</summary>
      {error && <p role="alert" className="mt-2 text-red-800">{localize(error)}</p>}
      {events && (
        <ol className="mt-3 grid gap-1">
          {events.map((event) => (
            <li key={event.id} className={`grid gap-0.5 rounded-md p-2 ${event.error ? "bg-red-50" : "bg-gray-50"}`}>
              <span>
                <span className="font-mono text-xs text-gray-500">P{event.part} · {formatDate(event.timestamp, locale("es-CO"))}</span>{" "}
                <strong>{event.agent}</strong> <span className="text-gray-500">({event.node})</span>
              </span>
              {event.thread_id && <span className="font-mono text-xs text-gray-500">{event.thread_id}</span>}
              {event.error && <span className="text-red-800">{event.error}</span>}
              <details>
                <summary className="cursor-pointer text-xs text-gray-600">{m.inputOutput}</summary>
                <pre className="mt-1 max-h-64 overflow-auto whitespace-pre-wrap break-words text-xs">{JSON.stringify({ input: event.input, output: event.output }, null, 2)}</pre>
              </details>
            </li>
          ))}
        </ol>
      )}
    </details>
  );
}
