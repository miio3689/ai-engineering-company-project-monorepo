import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { registerHooks } from "node:module";
import { test } from "node:test";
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

globalThis.window = {
  localStorage: { getItem: () => "jwt-de-prueba", removeItem() {} },
  location: { pathname: "/knowledge", assign() {} },
};

const { applyChatEvent, chatSocketUrl, connectChatSocket, initialChatState } = await import(
  "../services/agent-chat.ts"
);

const SESSION = "chat_0123456789ab";
const snapshot = (messages = [], generating = null) => ({
  event: "session_snapshot",
  data: { session_id: SESSION, agent_id: "manager_support", location_id: "miami_doral", status: "active", messages, generating },
});
const chunk = (messageId, token, sequence) => ({
  event: "token_chunk",
  data: { session_id: SESSION, message_id: messageId, token, sequence },
});
const run = (events, state = initialChatState) => events.reduce(applyChatEvent, state);

test("tokens build the answer live, in order, without duplicates", () => {
  const state = run([
    snapshot(),
    { event: "user_message", data: { session_id: SESSION, message_id: "msg_u1", text: "¿Qué día entrega carnes?" } },
    chunk("msg_a1", "El proveedor ", 1),
    chunk("msg_a1", "entrega ", 2),
    chunk("msg_a1", "entrega ", 2), // repeated
    chunk("msg_a1", "fuera de orden", 5), // gap: never applied
    chunk("msg_a1", "los martes.", 3),
  ]);
  const answer = state.messages.at(-1);
  assert.equal(answer.content, "El proveedor entrega los martes.");
  assert.equal(answer.status, "streaming");
  assert.equal(state.generating, "msg_a1");
  const done = applyChatEvent(state, {
    event: "generation_completed",
    data: { session_id: SESSION, message_id: "msg_a1", text: "El proveedor entrega los martes." },
  });
  assert.equal(done.messages.at(-1).status, "completed");
  assert.equal(done.generating, null);
});

test("an interruption keeps the partial message and the redirect is a new message", () => {
  const state = run([
    snapshot(),
    { event: "user_message", data: { session_id: SESSION, message_id: "msg_u1", text: "Horario de entregas" } },
    chunk("msg_a1", "En Medellín ", 1),
    chunk("msg_a1", "entrega ", 2),
    { event: "generation_interrupted", data: { session_id: SESSION, message_id: "msg_a1", status: "interrupted" } },
    chunk("msg_a1", "tarde", 3), // a late token of the aborted generation is ignored
    { event: "user_message", data: { session_id: SESSION, message_id: "msg_u2", text: "espera, pregunté por Miami" } },
    chunk("msg_a2", "En Miami ", 1),
    { event: "generation_completed", data: { session_id: SESSION, message_id: "msg_a2", text: "En Miami entrega los lunes." } },
  ]);
  assert.deepEqual(
    state.messages.map((m) => [m.message_id, m.role, m.status, m.content]),
    [
      ["msg_u1", "user", "sent", "Horario de entregas"],
      ["msg_a1", "assistant", "interrupted", "En Medellín entrega "],
      ["msg_u2", "user", "sent", "espera, pregunté por Miami"],
      ["msg_a2", "assistant", "completed", "En Miami entrega los lunes."],
    ],
  );
});

test("after a reconnection the snapshot rehydrates the thread before any new token", () => {
  let state = run([snapshot(), chunk("msg_a1", "Hola ", 1)]);
  state = applyChatEvent(state, { event: "disconnected" });
  state = applyChatEvent(state, chunk("msg_a1", "perdido ", 2)); // before the new snapshot: ignored
  assert.equal(state.messages.at(-1).content, "Hola ");
  state = run(
    [
      snapshot(
        [
          { message_id: "msg_u1", role: "user", content: "Hola", status: "sent" },
          { message_id: "msg_a1", role: "assistant", content: "Hola Camila, ", status: "streaming", sequence: 2 },
        ],
        "msg_a1",
      ),
      chunk("msg_a1", "Camila, ", 2), // already in the snapshot
      chunk("msg_a1", "¿en qué te ayudo?", 3),
    ],
    state,
  );
  assert.equal(state.messages.length, 2);
  assert.equal(state.messages.at(-1).content, "Hola Camila, ¿en qué te ayudo?");
});

class FakeSocket {
  static all = [];
  constructor(url) {
    this.url = url;
    this.readyState = 0;
    this.sent = [];
    this.onopen = this.onmessage = this.onclose = this.onerror = null;
    FakeSocket.all.push(this);
  }
  open() {
    this.readyState = 1;
    this.onopen?.({});
  }
  receive(event) {
    this.onmessage?.({ data: JSON.stringify(event) });
  }
  drop(code = 1006) {
    this.readyState = 3;
    this.onclose?.({ code });
  }
  send(data) {
    this.sent.push(JSON.parse(data));
  }
  close() {
    this.readyState = 3;
  }
}

test("the socket authenticates with a first frame and reconnects to the same session with backoff", async () => {
  FakeSocket.all = [];
  const delays = [];
  const connections = [];
  const events = [];
  const socket = connectChatSocket(
    SESSION,
    { onEvent: (event) => events.push(event.event), onConnection: (state) => connections.push(state) },
    {
      createSocket: (url) => new FakeSocket(url),
      baseUrl: "https://api.brasaland.test",
      sleep: async (ms) => { delays.push(ms); },
      random: () => 0.5,
    },
  );
  const first = FakeSocket.all[0];
  assert.equal(first.url, "wss://api.brasaland.test/agent/chat/ws?session_id=chat_0123456789ab");
  assert.equal(first.url.includes("jwt"), false); // the JWT never goes in the URL
  first.open();
  assert.deepEqual(first.sent[0], { event: "auth", data: { token: "jwt-de-prueba" } });
  first.receive(snapshot());
  assert.equal(connections.at(-1).state, "connected");

  first.drop(1006); // network drop
  await Promise.resolve();
  const second = FakeSocket.all[1];
  second.drop(1006); // the API is still down
  await Promise.resolve();
  const third = FakeSocket.all[2];
  assert.deepEqual(delays, [1000, 2000]); // progressive backoff
  assert.ok([second, third].every((s) => s.url === first.url)); // same session_id
  third.open();
  assert.equal(third.sent[0].event, "auth");
  third.receive(snapshot());
  assert.equal(connections.at(-1).state, "connected");
  assert.ok(events.includes("disconnected"));

  assert.equal(
    socket.send({ event: "interrupt_requested", data: { session_id: SESSION, new_input: "espera, era Miami" } }),
    true,
  );
  assert.deepEqual(third.sent.at(-1), {
    event: "interrupt_requested",
    data: { session_id: SESSION, new_input: "espera, era Miami" },
  });
  socket.close();
});

test("an expired session or a foreign session is not retried", async () => {
  for (const [code, state] of [[4401, "unauthorized"], [4403, "unavailable"]]) {
    FakeSocket.all = [];
    const connections = [];
    connectChatSocket(SESSION, { onEvent() {}, onConnection: (s) => connections.push(s) }, {
      createSocket: (url) => new FakeSocket(url),
      baseUrl: "http://api.test",
      sleep: async () => {},
    });
    FakeSocket.all[0].open();
    FakeSocket.all[0].drop(code);
    await Promise.resolve();
    assert.equal(FakeSocket.all.length, 1);
    assert.equal(connections.at(-1).state, state);
  }
});

test("http becomes ws and https becomes wss", () => {
  assert.equal(chatSocketUrl("http://localhost:8000/", SESSION), "ws://localhost:8000/agent/chat/ws?session_id=chat_0123456789ab");
});
