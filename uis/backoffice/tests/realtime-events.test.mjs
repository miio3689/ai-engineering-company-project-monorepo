import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { registerHooks } from "node:module";
import { afterEach, beforeEach, test } from "node:test";
import ts from "typescript";

registerHooks({
  resolve(specifier, context, nextResolve) {
    if (specifier.startsWith("@/")) {
      return nextResolve(new URL(`../${specifier.slice(2)}.ts`, import.meta.url).href, context);
    }
    return nextResolve(specifier, context);
  },
  load(url, context, nextLoad) {
    if (url.startsWith("file:") && url.endsWith(".ts")) {
      const { outputText } = ts.transpileModule(readFileSync(new URL(url), "utf8"), {
        compilerOptions: { module: ts.ModuleKind.ESNext, target: ts.ScriptTarget.ES2022 },
      });
      return { format: "module", source: outputText, shortCircuit: true };
    }
    return nextLoad(url, context);
  },
});

// apiRequest adds the backoffice JWT from localStorage, as in the browser.
globalThis.window = {
  localStorage: { getItem: () => "jwt-de-prueba", removeItem() {} },
  location: { pathname: "/rfp", assign() {} },
};

const { createSseParser } = await import("../lib/sse.ts");
const {
  backoffDelay, connectRealtimeEvents, mergeCreatedTicket, BASE_DELAY_MS, MAX_DELAY_MS,
} = await import("../services/realtime-events.ts");

const originalFetch = globalThis.fetch;
const originalBaseUrl = process.env.NEXT_PUBLIC_API_BASE_URL;

beforeEach(() => {
  process.env.NEXT_PUBLIC_API_BASE_URL = "http://api.test";
});

afterEach(() => {
  globalThis.fetch = originalFetch;
  if (originalBaseUrl === undefined) delete process.env.NEXT_PUBLIC_API_BASE_URL;
  else process.env.NEXT_PUBLIC_API_BASE_URL = originalBaseUrl;
});

const created = (ticketId, client = "Andes Tech Solutions") => ({
  ticket_id: ticketId, rfp_id: `RFP-${ticketId.slice(4)}`, client_name: client, location: "Medellín",
  service_type: "catering_recurrente", status: "analizando", created_at: "2026-12-01T14:32:00+00:00",
});

const frame = (id, event, data) => `id: ${id}\nevent: ${event}\ndata: ${JSON.stringify(data)}\n\n`;

function streamResponse(text, { split = 7 } = {}) {
  const bytes = new TextEncoder().encode(text);
  return new Response(new ReadableStream({
    start(controller) {
      // Arbitrary chunk boundaries, like the network: frames arrive cut in pieces.
      for (let i = 0; i < bytes.length; i += split) controller.enqueue(bytes.slice(i, i + split));
      controller.close();
    },
  }), { status: 200, headers: { "content-type": "text/event-stream" } });
}

test("el parser SSE reconstruye eventos con nombre partidos en trozos e ignora el keep-alive", () => {
  const events = [];
  const parser = createSseParser((event) => events.push(event));
  const wire = "retry: 3000\n\n: keep-alive\n\n" + frame("1-0", "rfp_ticket_created", created("TCK-aaaaaaaaaaaa"));
  for (const piece of wire.match(/[\s\S]{1,5}/g)) parser.push(piece);
  assert.equal(events.length, 1);
  assert.equal(events[0].event, "rfp_ticket_created");
  assert.equal(events[0].id, "1-0");
  assert.equal(JSON.parse(events[0].data).client_name, "Andes Tech Solutions");
  assert.equal(parser.retryMs(), 3000);
  assert.equal(parser.lastEventId(), "1-0");
});

test("el backoff crece de forma progresiva y tiene techo", () => {
  const noJitter = () => 0.5;
  assert.deepEqual([0, 1, 2, 3, 4].map((a) => backoffDelay(a, noJitter)), [1000, 2000, 4000, 8000, 16000]);
  assert.equal(backoffDelay(10, noJitter), MAX_DELAY_MS);
  assert.ok(backoffDelay(0, () => 0) >= BASE_DELAY_MS * 0.8 && backoffDelay(0, () => 1) <= BASE_DELAY_MS * 1.2);
});

test("un ticket que ya está en la lista no se duplica", () => {
  const once = mergeCreatedTicket([], created("TCK-aaaaaaaaaaaa"));
  const twice = mergeCreatedTicket(once, created("TCK-aaaaaaaaaaaa"));
  assert.equal(twice.length, 1);
  assert.equal(twice, once); // same array: nothing re-rendered
  assert.equal(once[0].status, "analizando");
});

test("tras una caída reconecta con backoff, reanuda con Last-Event-ID y no duplica tickets", async () => {
  const calls = [];
  const responses = [
    // 1. Connected: stream_open + a first ticket, then the connection drops (stream ends).
    () => streamResponse(frame("10-0", "stream_open", { last_event_id: "9-0" }) + frame("10-0", "rfp_ticket_created", created("TCK-aaaaaaaaaaaa"))),
    // 2. The network is down: fetch fails twice.
    () => Promise.reject(new TypeError("Failed to fetch")),
    () => Promise.reject(new TypeError("Failed to fetch")),
    // 3. Back online: the server replays what was missed after 10-0 (and the client already has TCK-aaa).
    () => streamResponse(
      frame("10-0", "rfp_ticket_created", created("TCK-aaaaaaaaaaaa"))
      + frame("11-0", "rfp_ticket_created", created("TCK-bbbbbbbbbbbb", "Sunset Bay Resorts"))
      + frame("11-0", "stream_open", { last_event_id: "11-0" }),
    ),
  ];
  let connection;
  const done = new Promise((resolve) => {
    globalThis.fetch = async (url, options) => {
      calls.push({ url, headers: new Headers(options.headers) });
      const next = responses.shift();
      if (!next) {
        connection.close();
        resolve();
        throw Object.assign(new Error("aborted"), { name: "AbortError" });
      }
      return next();
    };
  });

  let tickets = [];
  const announced = [];
  const states = [];
  const delays = [];
  connection = connectRealtimeEvents(
    {
      onTicketCreated(ticket) {
        announced.push(ticket.ticket_id);
        tickets = mergeCreatedTicket(tickets, ticket);
      },
      onResync() { states.push("resync"); },
      onState(state) { states.push(state.state); },
    },
    { sleep: async (ms) => { delays.push(ms); }, random: () => 0.5 },
  );
  await done;

  assert.equal(calls[0].url, "http://api.test/events/stream");
  assert.equal(calls[0].headers.get("authorization"), "Bearer jwt-de-prueba"); // same JWT, via fetch
  assert.equal(calls[0].headers.get("accept"), "text/event-stream");
  assert.equal(calls[0].headers.get("last-event-id"), null);
  assert.equal(calls[3].headers.get("last-event-id"), "10-0"); // resumes where it stopped
  // Stream ended -> base delay; two failures -> progressive backoff 1 s, 2 s; then reconnected.
  assert.deepEqual(delays.slice(0, 3), [1000, 1000, 2000]);
  assert.ok(states.includes("reconnecting") && states.lastIndexOf("connected") > states.indexOf("reconnecting"));
  // TCK-aaa arrived twice on the wire (before and in the replay) but is in the list once.
  assert.deepEqual(tickets.map((t) => t.ticket_id), ["TCK-bbbbbbbbbbbb", "TCK-aaaaaaaaaaaa"]);
  assert.deepEqual(announced, ["TCK-aaaaaaaaaaaa", "TCK-aaaaaaaaaaaa", "TCK-bbbbbbbbbbbb"]);
});

test("si el servidor pide resync, el dashboard vuelve a cargar la lista una vez", async () => {
  const resyncs = [];
  let connection;
  const done = new Promise((resolve) => {
    let served = false;
    globalThis.fetch = async () => {
      if (served) {
        connection.close();
        resolve();
        throw Object.assign(new Error("aborted"), { name: "AbortError" });
      }
      served = true;
      return streamResponse(frame("50-0", "resync", { reason: "Desconexión larga" }) + frame("50-0", "stream_open", { last_event_id: "50-0" }));
    };
  });
  connection = connectRealtimeEvents(
    { onTicketCreated() {}, onResync() { resyncs.push(true); }, onState() {} },
    { sleep: async () => {} },
  );
  await done;
  assert.equal(resyncs.length, 1);
});
