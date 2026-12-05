"use client";

import { useLanguage } from "@/components/language-provider";
import { SERVICE_LABELS } from "@/services/rfp";
import type { LiveState } from "@/services/realtime-events";
import type { RfpTicketCreated } from "@/types/rfp";

function formatTime(value: string, locale: string): string {
  const date = new Date(value);
  return Number.isNaN(date.getTime()) ? value : date.toLocaleTimeString(locale, { hour: "2-digit", minute: "2-digit" });
}

/** State of the real-time connection: the user always knows whether notifications are live. */
export function LiveIndicator({ live }: { live: LiveState }) {
  const { t } = useLanguage();
  const m = t.rfp.live;
  const views: Record<LiveState["state"], { dot: string; text: string; tone: string }> = {
    connecting: { dot: "bg-amber-500 animate-pulse", text: m.connecting, tone: "text-amber-900 bg-amber-50 border-amber-200" },
    connected: { dot: "bg-green-600 animate-pulse", text: m.connected, tone: "text-green-900 bg-green-50 border-green-200" },
    reconnecting: { dot: "bg-amber-500", text: m.reconnecting, tone: "text-amber-900 bg-amber-50 border-amber-200" },
    unauthorized: { dot: "bg-red-600", text: m.unauthorized, tone: "text-red-900 bg-red-50 border-red-200" },
    closed: { dot: "bg-gray-400", text: m.closed, tone: "text-gray-700 bg-gray-50 border-gray-200" },
  };
  const view = views[live.state];
  const detail = live.state === "reconnecting" ? m.retry(Math.max(1, Math.round(live.retryInMs / 1000)), live.attempt) : "";
  return (
    <span
      role="status"
      aria-live="polite"
      className={`inline-flex items-center gap-1.5 rounded-full border px-2.5 py-0.5 text-xs font-semibold ${view.tone}`}
      title={m.title}
    >
      <span className={`h-2 w-2 rounded-full ${view.dot}`} aria-hidden="true" />
      {view.text}{detail}
    </span>
  );
}

/** New RFP tickets pushed by the server: visually distinct from the rest of the dashboard. */
export function RfpArrivals({
  arrivals, onOpen, onDismiss,
}: { arrivals: RfpTicketCreated[]; onOpen: (ticketId: string) => void; onDismiss: (ticketId: string) => void }) {
  const { t, localize, locale } = useLanguage();
  const m = t.rfp.live;
  if (!arrivals.length) return null;
  return (
    <section aria-label={m.arrivalsAria} aria-live="assertive" className="grid gap-2">
      {arrivals.map((arrival) => (
        <article
          key={arrival.ticket_id}
          className="flex flex-wrap items-center justify-between gap-3 rounded-2xl border-2 border-indigo-400 bg-indigo-50 p-4 shadow-md"
        >
          <div className="min-w-0">
            <p className="text-xs font-bold uppercase tracking-wide text-indigo-700">
              {m.arrival(formatTime(arrival.created_at, locale("es-CO")))}
            </p>
            <p className="truncate text-lg font-bold text-indigo-950">{arrival.client_name ?? m.unknownClient}</p>
            <p className="text-sm text-indigo-900">
              {[arrival.location, arrival.service_type ? localize(SERVICE_LABELS[arrival.service_type] ?? arrival.service_type) : null]
                .filter(Boolean)
                .join(" · ")}
              <span className="ml-2 font-mono text-xs text-indigo-700">{arrival.ticket_id} · {arrival.status}</span>
            </p>
          </div>
          <div className="flex gap-2">
            <button
              type="button"
              onClick={() => onOpen(arrival.ticket_id)}
              className="rounded-xl bg-indigo-700 px-4 py-2 text-sm font-semibold text-white hover:bg-indigo-800"
            >
              {m.viewTicket}
            </button>
            <button
              type="button"
              onClick={() => onDismiss(arrival.ticket_id)}
              aria-label={m.dismissAria(arrival.client_name ?? arrival.ticket_id)}
              className="rounded-xl border border-indigo-300 bg-white px-3 py-2 text-sm font-semibold text-indigo-900 hover:bg-indigo-100"
            >
              {m.dismiss}
            </button>
          </div>
        </article>
      ))}
    </section>
  );
}
