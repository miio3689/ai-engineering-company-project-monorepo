"use client";

import { useRef, useState, type FormEvent } from "react";

import {
  ArbitrationList,
  CeoApprovalPanel,
  DepartmentApprovalPanel,
  FinalDocumentPanel,
  TracePanel,
} from "@/components/rfp-approval";
import { LiveIndicator, RfpArrivals } from "@/components/rfp-live-notifications";
import { useRfpTickets } from "@/hooks/use-rfp-tickets";
import {
  SECTION_STATUS_LABELS,
  SERVICE_LABELS,
  STAGE_LABELS,
  STATUS_LABELS,
  isTicketInProgress,
  validateRfpFile,
} from "@/services/rfp";
import type { RfpDecision, RfpDepartmentApproval, RfpSection, RfpTicketDetail, RfpTicketSummary, RfpWorkstream } from "@/types/rfp";

type Decide = (departmentId: string, body: { decision: RfpDecision; approver: string; comments?: string }) => Promise<boolean>;

const card = "rounded-2xl border border-gray-200 bg-white p-5 shadow-sm sm:p-6";

function formatDate(value: string): string {
  const date = new Date(value);
  return Number.isNaN(date.getTime())
    ? value
    : date.toLocaleString("es-CO", { dateStyle: "short", timeStyle: "short" });
}

function StatusBadge({ ticket }: { ticket: Pick<RfpTicketSummary, "status" | "error" | "stage"> }) {
  if (ticket.error) {
    return <span className="rounded-full bg-red-100 px-2.5 py-0.5 text-xs font-semibold text-red-800">Error en el análisis</span>;
  }
  const styles: Record<string, string> = {
    analizando: "bg-amber-100 text-amber-900",
    descartado: "bg-gray-200 text-gray-800",
    analisis_completo: "bg-green-100 text-green-900",
    generando_borrador: "bg-amber-100 text-amber-900",
    "en_evaluación": "bg-blue-100 text-blue-900",
    needs_human_review: "bg-red-100 text-red-900",
  };
  return (
    <span className={`inline-flex items-center gap-1.5 rounded-full px-2.5 py-0.5 text-xs font-semibold ${styles[ticket.status] ?? "bg-blue-100 text-blue-900"}`}>
      {isTicketInProgress(ticket) && (
        <span className="h-2 w-2 animate-pulse rounded-full bg-amber-600" aria-hidden="true" />
      )}
      {STATUS_LABELS[ticket.status] ?? ticket.status}
    </span>
  );
}

function List({ title, items, tone = "text-gray-800" }: { title: string; items: string[]; tone?: string }) {
  if (!items.length) return null;
  return (
    <div>
      <p className="text-sm font-semibold text-gray-900">{title}</p>
      <ul className={`mt-1 list-disc space-y-1 pl-5 text-sm ${tone}`}>
        {items.map((item) => <li key={item}>{item}</li>)}
      </ul>
    </div>
  );
}

function SectionDraft({ section, maxIterations }: { section: RfpSection; maxIterations: number | null }) {
  const evaluation = section.evaluation_results;
  const status = section.generation_status ?? "pendiente";
  const tone: Record<string, string> = {
    evaluacion_superada: "border-green-300 bg-green-50 text-green-900",
    needs_human_review: "border-red-300 bg-red-50 text-red-900",
  };
  return (
    <div className="grid gap-3 rounded-lg border border-gray-200 bg-white p-3">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <p className="text-sm font-semibold text-gray-900">Borrador de la sección</p>
        <span className={`rounded-full border px-2.5 py-0.5 text-xs font-semibold ${tone[status] ?? "border-amber-300 bg-amber-50 text-amber-900"}`}>
          {SECTION_STATUS_LABELS[status] ?? status}
          {section.iterations ? ` · iteración ${section.iterations}${maxIterations ? `/${maxIterations}` : ""}` : ""}
        </span>
      </div>
      {status === "needs_human_review" && (
        <p role="note" className="rounded-md bg-red-50 p-2 text-sm text-red-900">
          Borrador provisional: no pasó la evaluación tras {section.iterations} iteraciones. {section.owner} debe revisarlo antes de aprobarlo.
        </p>
      )}
      {evaluation && (
        <ul className="grid gap-1 text-sm">
          <li>{evaluation.readability.pass ? "✅" : "❌"} Legibilidad · Flesch-Kincaid {evaluation.readability.score ?? "n/d"} · {evaluation.readability.details.words} palabras</li>
          <li>
            {evaluation.relevance.pass ? "✅" : "❌"} Pertinencia · {evaluation.relevance.details.covered}/{evaluation.relevance.details.total} aspectos clave
            {evaluation.relevance.missing_aspects.length > 0 && ` · faltan: ${evaluation.relevance.missing_aspects.join(", ")}`}
          </li>
          <li>
            {evaluation.compliance.pass ? "✅" : "❌"} Cumplimiento ({evaluation.compliance.rule_ids.join(", ")})
            {evaluation.compliance.violations.length > 0 && (
              <ul className="mt-1 list-disc pl-5 text-red-900">
                {evaluation.compliance.violations.map((v, index) => (
                  <li key={`${v.rule_id}-${index}`}><span className="font-mono text-xs">{v.rule_id}</span> · {v.detail}</li>
                ))}
              </ul>
            )}
          </li>
        </ul>
      )}
      {section.history.length > 1 && (
        <details className="text-sm text-gray-700">
          <summary className="cursor-pointer font-semibold">Historial del ciclo generador-evaluador ({section.history.length} borradores)</summary>
          <ol className="mt-2 grid gap-2">
            {section.history.map((item) => (
              <li key={item.iteration} className="rounded-md bg-gray-50 p-2">
                <p className="font-semibold">Iteración {item.iteration}: {item.overall_pass ? "pasó" : "no pasó"}</p>
                {item.feedback_for_generator && <p className="whitespace-pre-line text-xs text-gray-600">{item.feedback_for_generator}</p>}
              </li>
            ))}
          </ol>
        </details>
      )}
      {section.draft_content && (
        <details className="text-sm" open={status === "needs_human_review"}>
          <summary className="cursor-pointer font-semibold text-orange-900">Ver borrador</summary>
          <pre className="mt-2 max-h-[32rem] overflow-auto whitespace-pre-wrap break-words rounded-md bg-gray-50 p-3 font-sans text-sm leading-relaxed text-gray-900">{section.draft_content}</pre>
        </details>
      )}
    </div>
  );
}

function WorkstreamCard({
  workstream, section, maxIterations, approval, onDecide, decisionError,
}: {
  workstream: RfpWorkstream;
  section?: RfpSection;
  maxIterations: number | null;
  approval?: RfpDepartmentApproval;
  onDecide: Decide;
  decisionError: string | null;
}) {
  return (
    <article className="grid gap-3 rounded-xl border border-orange-200 bg-orange-50/40 p-4">
      <header className="flex flex-wrap items-baseline justify-between gap-2">
        <h4 className="font-bold text-gray-900">{workstream.department_name}</h4>
        <p className="text-sm text-gray-700">
          Pedir a <span className="font-semibold text-orange-900">{workstream.owner}</span>
          <span className="ml-1 font-mono text-xs text-gray-500">({workstream.department_id})</span>
        </p>
      </header>
      <List title="Qué pedirle" items={workstream.ask} tone="text-orange-950" />
      {workstream.key_aspects.length > 0 && (
        <div>
          <p className="text-sm font-semibold text-gray-900">Aspectos clave</p>
          <ul className="mt-1 grid gap-2">
            {workstream.key_aspects.map((aspect) => (
              <li key={aspect.aspecto} className="rounded-lg bg-white p-3 text-sm shadow-sm">
                <p className="font-semibold text-gray-900">{aspect.aspecto}</p>
                <p className="text-gray-700">{aspect.detalle}</p>
                {aspect.evidencia && (
                  <p className="mt-1 border-l-2 border-gray-300 pl-2 text-xs italic text-gray-500">
                    “{aspect.evidencia}”{!aspect.evidencia_verificada && " (cita no localizada literalmente en la RFP)"}
                  </p>
                )}
              </li>
            ))}
          </ul>
        </div>
      )}
      <List title="Datos que faltan en la RFP" items={workstream.missing_data} tone="text-amber-900" />
      <List title="Preguntas abiertas" items={workstream.open_questions} />
      <List title="Riesgos" items={workstream.risks} tone="text-red-900" />
      {approval && (
        <DepartmentApprovalPanel approval={approval} departmentId={workstream.department_id} onDecide={onDecide} error={decisionError} />
      )}
      {section && section.generation_status && <SectionDraft section={section} maxIterations={maxIterations} />}
    </article>
  );
}

function money(value: number | null | undefined): string | null {
  return typeof value === "number" ? value.toLocaleString("es-CO") : null;
}

function TicketDetail({
  ticket, onGenerate, proposalError, onDecide, decisionError,
}: {
  ticket: RfpTicketDetail;
  onGenerate: (ticketId: string) => void;
  proposalError: string | null;
  onDecide: Decide;
  decisionError: string | null;
}) {
  const metadata = ticket.metadata;
  const synthesis = ticket.synthesis;
  const readability = metadata?.readability;
  const budget = metadata?.budget_range;
  const budgetText = budget
    ? [money(budget.minimo), money(budget.maximo)].filter(Boolean).join(" – ") || budget.texto
    : null;

  return (
    <section className={`${card} grid gap-5`} aria-live="polite">
      <header className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <p className="font-mono text-xs text-gray-500">{ticket.ticket_id} · {ticket.rfp_id}</p>
          <h3 className="text-xl font-bold text-gray-900">{metadata?.client_name ?? ticket.original_filename}</h3>
          <p className="text-sm text-gray-600">{ticket.original_filename} · subido {formatDate(ticket.created_at)}</p>
        </div>
        <div className="grid justify-items-end gap-1">
          <StatusBadge ticket={ticket} />
          <p className="text-xs text-gray-500">{STAGE_LABELS[ticket.stage] ?? ticket.stage}</p>
        </div>
      </header>

      {ticket.error && (
        <div role="alert" className="rounded-xl border border-red-200 bg-red-50 p-4 text-sm text-red-900">
          <p className="font-semibold">El proceso falló. El sistema lo reintenta hasta 3 veces; si el error sigue, avisa al equipo técnico para reprocesarlo.</p>
          <p>{ticket.error}</p>
        </div>
      )}

      {ticket.status === "descartado" && (
        <div className="rounded-xl border border-gray-300 bg-gray-50 p-4 text-sm text-gray-800">
          <p className="font-semibold">El clasificador descartó el documento: no es una RFP.</p>
          <p className="mt-1">{ticket.discard_reason}</p>
        </div>
      )}

      {isTicketInProgress(ticket) && (
        <div className="flex items-center gap-3 rounded-xl border border-amber-200 bg-amber-50 p-4 text-sm text-amber-900">
          <span className="h-4 w-4 animate-spin rounded-full border-2 border-amber-600 border-t-transparent" aria-hidden="true" />
          {STAGE_LABELS[ticket.stage] ?? "Analizando"}… la página se actualiza sola.
        </div>
      )}

      {metadata && (metadata.client_name || readability) && (
        <dl className="grid gap-3 text-sm sm:grid-cols-2 lg:grid-cols-3">
          {[
            ["Cliente", metadata.client_name],
            ["Ubicación", metadata.location],
            ["Servicio", metadata.service_type ? SERVICE_LABELS[metadata.service_type] ?? metadata.service_type : null],
            ["Fecha límite", metadata.deadline],
            ["Presupuesto", budgetText ? `${budgetText} ${budget?.moneda ?? ""} ${budget?.periodo ? `(${budget.periodo})` : ""}` : null],
            ["Aprobación CEO", metadata.requires_ceo_approval === null ? "Por confirmar" : metadata.requires_ceo_approval ? "Sí (> 50.000 USD/año)" : "No"],
          ].map(([label, value]) => (
            <div key={label} className="rounded-lg bg-gray-50 p-3">
              <dt className="text-xs font-semibold uppercase tracking-wide text-gray-500">{label}</dt>
              <dd className="mt-0.5 text-gray-900">{value || <span className="text-amber-800">No indicado en la RFP</span>}</dd>
            </div>
          ))}
          {metadata.scope && (
            <div className="rounded-lg bg-gray-50 p-3 sm:col-span-2 lg:col-span-3">
              <dt className="text-xs font-semibold uppercase tracking-wide text-gray-500">Alcance</dt>
              <dd className="mt-0.5 text-gray-900">{metadata.scope}</dd>
            </div>
          )}
          {readability && (
            <div className="rounded-lg bg-gray-50 p-3 sm:col-span-2 lg:col-span-3">
              <dt className="text-xs font-semibold uppercase tracking-wide text-gray-500">Legibilidad y costo de procesamiento</dt>
              <dd className="mt-0.5 text-gray-900">
                Costo <strong>{readability.cost_band}</strong> · {readability.words} palabras · ~{readability.estimated_tokens} tokens
                {readability.flesch_kincaid_grade !== null && ` · Flesch-Kincaid ${readability.flesch_kincaid_grade}`}
                {readability.gunning_fog !== null && ` · Gunning Fog ${readability.gunning_fog}`}
                {readability.note && <span className="block text-xs text-gray-500">{readability.note}</span>}
              </dd>
            </div>
          )}
        </dl>
      )}

      {synthesis && (
        <>
          <div className="rounded-xl border border-green-200 bg-green-50 p-4">
            <p className="text-sm font-semibold text-green-900">Resumen para Marketing</p>
            <p className="mt-1 text-gray-900">{synthesis.summary}</p>
          </div>
          <List title="Avisos" items={synthesis.flags} tone="text-gray-800" />
          <div className="grid gap-4">
            <h4 className="text-lg font-bold text-gray-900">Qué le toca a cada departamento</h4>
            {synthesis.workstreams.map((workstream) => (
              <WorkstreamCard
                key={workstream.department_id}
                workstream={workstream}
                section={ticket.sections.find((s) => s.department_id === workstream.department_id)}
                maxIterations={ticket.approval_handoff?.kpis?.max_iterations ?? null}
                approval={ticket.approval?.departments.find((d) => d.department_id === workstream.department_id)}
                onDecide={onDecide}
                decisionError={decisionError}
              />
            ))}
          </div>
          {synthesis.contradictions.length > 0 && (
            <List
              title="Contradicciones detectadas (se arbitran en la Parte 3)"
              items={synthesis.contradictions.map((c) => `${c.departments.join(" vs ")} · ${c.topic}: ${c.detail}`)}
              tone="text-red-900"
            />
          )}
          <List title="Preguntas para el cliente" items={synthesis.client_questions} />
          {ticket.handoff && (
            <p className="rounded-lg bg-gray-50 p-3 text-xs text-gray-600">
              Handoff a la Parte 2: <span className="font-mono">{ticket.handoff.target_stage}</span> · {ticket.handoff.status} · {formatDate(ticket.handoff.created_at)}
            </p>
          )}
          {ticket.status === "analisis_completo" && ticket.handoff?.status === "pendiente" && (
            <button
              type="button"
              onClick={() => onGenerate(ticket.ticket_id)}
              className="justify-self-start rounded-xl bg-orange-700 px-4 py-2 text-sm font-semibold text-white hover:bg-orange-800"
            >
              Generar borrador de propuesta
            </button>
          )}
          {proposalError && <p role="alert" className="text-sm font-semibold text-red-800">{proposalError}</p>}
          {ticket.approval && <FinalDocumentPanel ticketId={ticket.ticket_id} approval={ticket.approval} />}
          {ticket.approval && <CeoApprovalPanel approval={ticket.approval} onDecide={onDecide} error={decisionError} />}
          {ticket.approval && <ArbitrationList approval={ticket.approval} />}
          {ticket.approval_handoff && (
            <div className={`rounded-lg p-3 text-sm ${ticket.approval_handoff.needs_human_review.length ? "bg-red-50 text-red-900" : "bg-green-50 text-green-900"}`}>
              <p className="font-semibold">
                Handoff a la Parte 3 (<span className="font-mono">{ticket.approval_handoff.target_stage}</span>) · {ticket.approval_handoff.status}
              </p>
              {ticket.approval_handoff.needs_human_review.length > 0 ? (
                <p>Secciones con borrador provisional (needs_human_review): {ticket.approval_handoff.needs_human_review.join(", ")}.</p>
              ) : (
                <p>Todas las secciones pasaron la evaluación.</p>
              )}
              {ticket.approval_handoff.kpis && (
                <p className="text-xs">
                  Iteraciones promedio por sección: {ticket.approval_handoff.kpis.average_iterations} (límite {ticket.approval_handoff.kpis.max_iterations}) · a la primera: {ticket.approval_handoff.kpis.sections_passed_first_try}
                </p>
              )}
            </div>
          )}
        </>
      )}
    </section>
  );
}

export default function RfpIntake() {
  const {
    tickets, loaded, selectedId, detail, listError, detailError, uploadError, uploading, select, upload, reload,
    generateProposal, proposalError, decide, decisionError, live, arrivals, dismissArrival,
  } = useRfpTickets();
  const arrivalIds = new Set(arrivals.map((arrival) => arrival.ticket_id));
  const [file, setFile] = useState<File | null>(null);
  const [fileError, setFileError] = useState<string | null>(null);
  const inputRef = useRef<HTMLInputElement>(null);

  async function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const problem = validateRfpFile(file);
    setFileError(problem);
    if (problem || !file) return;
    if (await upload(file)) {
      setFile(null);
      if (inputRef.current) inputRef.current.value = "";
    }
  }

  return (
    <div className="grid gap-6">
      <RfpArrivals
        arrivals={arrivals}
        onOpen={(ticketId) => {
          select(ticketId);
          dismissArrival(ticketId);
        }}
        onDismiss={dismissArrival}
      />
      <form onSubmit={handleSubmit} className={`${card} grid gap-3`}>
        <label htmlFor="rfp-file" className="font-semibold text-gray-900">Nueva RFP (PDF)</label>
        <input
          id="rfp-file"
          ref={inputRef}
          type="file"
          accept="application/pdf,.pdf"
          onChange={(event) => {
            setFile(event.target.files?.[0] ?? null);
            setFileError(null);
          }}
          className="block w-full text-sm text-gray-700 file:mr-4 file:rounded-xl file:border-0 file:bg-orange-100 file:px-4 file:py-2 file:font-semibold file:text-orange-900 hover:file:bg-orange-200"
        />
        <div className="flex flex-wrap items-center justify-between gap-3">
          <p className="text-sm text-gray-500">Se crea un ticket por documento. El análisis tarda uno o dos minutos y corre en segundo plano.</p>
          <button
            type="submit"
            disabled={!file || uploading}
            className="rounded-xl bg-orange-700 px-5 py-2.5 font-semibold text-white transition hover:bg-orange-800 disabled:cursor-not-allowed disabled:bg-gray-300 disabled:text-gray-600"
          >
            {uploading ? "Subiendo…" : "Crear ticket"}
          </button>
        </div>
        {(fileError || uploadError) && <p role="alert" className="text-sm font-semibold text-red-800">{fileError ?? uploadError}</p>}
      </form>

      <section className={`${card} grid gap-3`}>
        <div className="flex items-center justify-between gap-3">
          <h2 className="flex flex-wrap items-center gap-3 text-lg font-bold text-gray-900">
            Tickets <LiveIndicator live={live} />
          </h2>
          <button type="button" onClick={reload} className="rounded-lg border border-gray-300 px-3 py-1 text-sm hover:bg-gray-50">Actualizar</button>
        </div>
        {listError && <p role="alert" className="text-sm text-red-800">{listError}</p>}
        {loaded && !listError && tickets.length === 0 && (
          <p className="text-sm text-gray-600">Todavía no hay RFPs. Sube la primera para crear su ticket.</p>
        )}
        {tickets.length > 0 && (
          <ul className="divide-y divide-gray-100">
            {tickets.map((ticket) => (
              <li key={ticket.ticket_id}>
                <button
                  type="button"
                  onClick={() => select(ticket.ticket_id)}
                  aria-current={selectedId === ticket.ticket_id ? "true" : undefined}
                  className={`grid w-full gap-1 rounded-lg px-3 py-2 text-left transition hover:bg-orange-50 sm:grid-cols-[1fr_auto] ${selectedId === ticket.ticket_id ? "bg-orange-50" : ""}`}
                >
                  <span className="min-w-0">
                    <span className="block truncate font-semibold text-gray-900">
                      {arrivalIds.has(ticket.ticket_id) && (
                        <span className="mr-2 rounded-full bg-indigo-600 px-2 py-0.5 align-middle text-xs font-bold text-white">Nueva</span>
                      )}
                      {ticket.client_name ?? ticket.original_filename}
                    </span>
                    <span className="block truncate text-xs text-gray-500">
                      {ticket.ticket_id} · {formatDate(ticket.created_at)}
                      {ticket.departments_needed.length > 0 && ` · ${ticket.departments_needed.join(", ")}`}
                    </span>
                  </span>
                  <span className="self-center"><StatusBadge ticket={ticket} /></span>
                </button>
              </li>
            ))}
          </ul>
        )}
      </section>

      {detailError && <p role="alert" className="text-sm text-red-800">{detailError}</p>}
      {detail && (
        <TicketDetail
          ticket={detail}
          onGenerate={(id) => void generateProposal(id)}
          proposalError={proposalError}
          onDecide={(departmentId, body) => decide(detail.ticket_id, departmentId, body)}
          decisionError={decisionError}
        />
      )}
      {detail && <TracePanel key={detail.ticket_id} ticketId={detail.ticket_id} />}
    </div>
  );
}
