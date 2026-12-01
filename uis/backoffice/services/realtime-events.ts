import { createSseParser } from "@/lib/sse";
import { SESSION_EXPIRED_MESSAGE, apiRequest } from "@/services/api-client";
import type { RfpTicketCreated, RfpTicketSummary } from "@/types/rfp";

/**
 * Real-time events of the backoffice (GET /events/stream, Server-Sent Events).
 *
 * - `fetch` + `ReadableStream` instead of `EventSource`, so the backoffice JWT
 *   travels in `Authorization: Bearer …` (apiRequest adds it, like every call).
 * - Reconnection with progressive backoff (1 s, 2 s, 4 s … up to 30 s, with
 *   jitter) after a network drop or a 5xx; back to 1 s once a stream opens.
 * - Recovery strategy: `Last-Event-ID` replay. Every event has an id; on
 *   reconnection the client sends the last one it saw and the server replays
 *   what it missed. If the client was away too long, the server sends
 *   `resync` and the dashboard refetches the ticket list once.
 * - Deduplication by `ticket_id` happens in `mergeCreatedTicket`.
 */
export const EVENTS_PATH = "/events/stream";
export const RFP_TICKET_CREATED = "rfp_ticket_created";
export const BASE_DELAY_MS = 1000;
export const MAX_DELAY_MS = 30_000;

export type LiveState =
  | { state: "connecting" }
  | { state: "connected" }
  | { state: "reconnecting"; retryInMs: number; attempt: number }
  | { state: "unauthorized" }
  | { state: "closed" };

export interface RealtimeHandlers {
  onTicketCreated(ticket: RfpTicketCreated): void;
  onResync(): void;
  onState(state: LiveState): void;
}

export interface RealtimeOptions {
  /** Injected in tests; the real ones use timers and the network. */
  sleep?: (ms: number, signal: AbortSignal) => Promise<void>;
  random?: () => number;
  maxAttempts?: number;
}

/** Delay before reconnection attempt `attempt` (0-based): exponential, capped, with ±20 % jitter. */
export function backoffDelay(attempt: number, random: () => number = Math.random, baseMs = BASE_DELAY_MS): number {
  const exponential = Math.min(MAX_DELAY_MS, baseMs * 2 ** attempt);
  return Math.round(exponential * (0.8 + 0.4 * random()));
}

export function isRfpTicketCreated(value: unknown): value is RfpTicketCreated {
  if (typeof value !== "object" || value === null) return false;
  const record = value as Record<string, unknown>;
  return typeof record.ticket_id === "string"
    && typeof record.rfp_id === "string"
    && typeof record.status === "string"
    && typeof record.created_at === "string";
}

/** Add the announced ticket to the list unless it is already there (same `ticket_id`): no duplicates. */
export function mergeCreatedTicket(tickets: RfpTicketSummary[], created: RfpTicketCreated): RfpTicketSummary[] {
  if (tickets.some((ticket) => ticket.ticket_id === created.ticket_id)) return tickets;
  const summary: RfpTicketSummary = {
    ticket_id: created.ticket_id,
    rfp_id: created.rfp_id,
    status: created.status as RfpTicketSummary["status"],
    stage: "extrayendo_metadatos",
    original_filename: created.client_name ?? created.ticket_id,
    client_name: created.client_name,
    service_type: created.service_type,
    departments_needed: [],
    error: null,
    discard_reason: null,
    created_at: created.created_at,
    updated_at: created.created_at,
  };
  return [summary, ...tickets];
}

function defaultSleep(ms: number, signal: AbortSignal): Promise<void> {
  return new Promise((resolve) => {
    const timer = setTimeout(resolve, ms);
    signal.addEventListener("abort", () => {
      clearTimeout(timer);
      resolve();
    }, { once: true });
  });
}

/** Open the stream and keep it open until `close()`; reconnects on its own. */
export function connectRealtimeEvents(handlers: RealtimeHandlers, options: RealtimeOptions = {}): { close(): void } {
  const controller = new AbortController();
  const sleep = options.sleep ?? defaultSleep;
  const random = options.random ?? Math.random;
  let lastEventId: string | null = null;

  async function readOnce(): Promise<"ended" | "unauthorized"> {
    const headers: Record<string, string> = { Accept: "text/event-stream" };
    if (lastEventId) headers["Last-Event-ID"] = lastEventId;
    const response = await apiRequest(EVENTS_PATH, { headers, signal: controller.signal });
    if (response.status === 401) return "unauthorized";
    if (!response.ok || !response.body) throw new Error(`stream ${response.status}`);

    const parser = createSseParser(({ event, data, id }) => {
      if (id) lastEventId = id;
      if (event === "stream_open") {
        handlers.onState({ state: "connected" });
      } else if (event === "resync") {
        handlers.onResync();
      } else if (event === RFP_TICKET_CREATED) {
        try {
          const payload: unknown = JSON.parse(data);
          if (isRfpTicketCreated(payload)) handlers.onTicketCreated(payload);
        } catch {
          // A malformed frame is ignored; the next ones keep flowing.
        }
      }
    });
    const reader = response.body.pipeThrough(new TextDecoderStream()).getReader();
    for (;;) {
      const { value, done } = await reader.read();
      if (done) return "ended";
      parser.push(value);
    }
  }

  void (async () => {
    let attempt = 0;
    handlers.onState({ state: "connecting" });
    while (!controller.signal.aborted && (options.maxAttempts === undefined || attempt < options.maxAttempts)) {
      try {
        const outcome = await readOnce();
        if (outcome === "unauthorized") {
          handlers.onState({ state: "unauthorized" });
          return;
        }
        // The server recycled the connection: reconnect after the base delay, resuming from lastEventId.
        attempt = 0;
        await sleep(BASE_DELAY_MS, controller.signal);
        continue;
      } catch (error) {
        if (controller.signal.aborted) break;
        // apiRequest already sent the user to /login: retrying would only repeat the 401.
        if (error instanceof Error && error.message === SESSION_EXPIRED_MESSAGE) {
          handlers.onState({ state: "unauthorized" });
          return;
        }
      }
      const retryInMs = backoffDelay(attempt, random);
      attempt += 1;
      handlers.onState({ state: "reconnecting", retryInMs, attempt });
      await sleep(retryInMs, controller.signal);
    }
    handlers.onState({ state: "closed" });
  })();

  return { close: () => controller.abort() };
}
