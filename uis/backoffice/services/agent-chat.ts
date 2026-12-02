import { ACCESS_TOKEN_KEY, apiRequest } from "@/services/api-client";
import { buildApiErrorMessage, readJsonResponse } from "@/services/api-errors";
import { backoffDelay } from "@/services/realtime-events";
import type { ChatClientEvent, ChatMessage, ChatServerEvent, ChatSession, ChatSessionStatus } from "@/types/chat";

/**
 * Chat en vivo con el Manager support agent por WebSocket (`/agent/chat/ws`).
 *
 * - Bidireccional: el cliente envía `user_message` e `interrupt_requested` mientras
 *   el servidor sigue enviando `token_chunk`.
 * - Autenticación: el mismo JWT del backoffice, en un primer frame `auth` (no en
 *   la URL, para que no quede en logs ni en el historial).
 * - Reconexión con backoff progresivo (1 s, 2 s, 4 s … hasta 30 s, con jitter)
 *   y el MISMO `session_id`: el servidor responde primero con `session_snapshot`
 *   (historial + respuesta a medias) y solo después llegan tokens nuevos.
 * - `applyChatEvent` es el reductor puro del estado de la conversación.
 */
export const CHAT_SOCKET_PATH = "/agent/chat/ws";
/** Cierres que no se reintentan: sin sesión válida, sesión ajena, inexistente o cerrada. */
export const CLOSE_UNAUTHORIZED = 4401;
export const FINAL_CLOSE_CODES = [4401, 4403, 4404, 4409];

export interface ChatState {
  sessionId: string | null;
  status: ChatSessionStatus | null;
  messages: ChatMessage[];
  /** message_id del asistente que está escribiendo, si hay uno. */
  generating: string | null;
  /** false hasta recibir el `session_snapshot` de la conexión actual: antes no se aceptan tokens. */
  hydrated: boolean;
  lastError: string | null;
}

export const initialChatState: ChatState = {
  sessionId: null,
  status: null,
  messages: [],
  generating: null,
  hydrated: false,
  lastError: null,
};

function upsert(messages: ChatMessage[], id: string, update: (current: ChatMessage) => ChatMessage): ChatMessage[] {
  const index = messages.findIndex((message) => message.message_id === id);
  if (index === -1) {
    return [...messages, update({ message_id: id, role: "assistant", content: "", status: "streaming", sequence: 0 })];
  }
  return messages.map((message, position) => (position === index ? update(message) : message));
}

/** Aplica un evento del servidor al estado de la conversación (sin efectos secundarios). */
export function applyChatEvent(state: ChatState, incoming: ChatServerEvent | { event: "disconnected" }): ChatState {
  switch (incoming.event) {
    case "disconnected":
      // Una conexión nueva vuelve a rehidratar: hasta su snapshot no se aplican tokens.
      return { ...state, hydrated: false };
    case "session_snapshot":
      return {
        ...state,
        sessionId: incoming.data.session_id,
        status: incoming.data.status,
        messages: incoming.data.messages.map((message) => ({ ...message })),
        generating: incoming.data.generating,
        hydrated: true,
        lastError: null,
      };
  }
  if (!state.hydrated) return state;
  switch (incoming.event) {
    case "user_message": {
      const { message_id: id, text } = incoming.data;
      if (state.messages.some((message) => message.message_id === id)) return state;
      return {
        ...state,
        status: "active",
        lastError: null,
        messages: [...state.messages, { message_id: id, role: "user", content: text, status: "sent" }],
      };
    }
    case "token_chunk": {
      const { message_id: id, token, sequence } = incoming.data;
      const current = state.messages.find((message) => message.message_id === id);
      if (current && current.status !== "streaming") return state; // interrumpido o terminado: nada más
      const expected = (current?.sequence ?? 0) + 1;
      if (sequence !== expected) return state; // repetido o fuera de orden: nunca se duplica texto
      return {
        ...state,
        generating: id,
        messages: upsert(state.messages, id, (message) => ({
          ...message,
          content: message.content + token,
          sequence,
        })),
      };
    }
    case "generation_interrupted":
      return {
        ...state,
        status: "interrupted",
        generating: state.generating === incoming.data.message_id ? null : state.generating,
        messages: upsert(state.messages, incoming.data.message_id, (message) => ({
          ...message,
          status: "interrupted",
        })),
      };
    case "generation_completed":
      return {
        ...state,
        generating: state.generating === incoming.data.message_id ? null : state.generating,
        messages: upsert(state.messages, incoming.data.message_id, (message) => ({
          ...message,
          // Texto final del agente tras sus guardrails (normalmente el mismo que ya se vio).
          content: incoming.data.text,
          status: "completed",
        })),
      };
    case "generation_failed":
      return {
        ...state,
        generating: state.generating === incoming.data.message_id ? null : state.generating,
        lastError: incoming.data.detail,
        messages: upsert(state.messages, incoming.data.message_id, (message) => ({ ...message, status: "failed" })),
      };
    case "error":
      return { ...state, lastError: incoming.data.detail };
  }
  return state;
}

export function isChatServerEvent(value: unknown): value is ChatServerEvent {
  if (typeof value !== "object" || value === null) return false;
  const record = value as Record<string, unknown>;
  return typeof record.event === "string" && typeof record.data === "object" && record.data !== null;
}

// ------------------------------------------------------------------ REST de sesiones

export async function listChatSessions(): Promise<ChatSession[]> {
  const response = await apiRequest("/agent/chat/sessions");
  if (!response.ok) throw new Error(await buildApiErrorMessage(response));
  return readJsonResponse<ChatSession[]>(response);
}

export async function createChatSession(locationId: string): Promise<ChatSession> {
  const response = await apiRequest("/agent/chat/sessions", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ location_id: locationId }),
  });
  if (!response.ok) throw new Error(await buildApiErrorMessage(response));
  return readJsonResponse<ChatSession>(response);
}

export async function closeChatSession(sessionId: string): Promise<void> {
  const response = await apiRequest(`/agent/chat/sessions/${encodeURIComponent(sessionId)}/close`, {
    method: "POST",
  });
  if (!response.ok) throw new Error(await buildApiErrorMessage(response));
}

// ------------------------------------------------------------------ socket

export type ChatConnection =
  | { state: "connecting" }
  | { state: "connected" }
  | { state: "reconnecting"; retryInMs: number; attempt: number }
  | { state: "unauthorized" }
  | { state: "unavailable"; code: number }
  | { state: "closed" };

export interface ChatSocketHandlers {
  onEvent(event: ChatServerEvent | { event: "disconnected" }): void;
  onConnection(connection: ChatConnection): void;
}

interface MinimalSocket {
  readyState: number;
  send(data: string): void;
  close(code?: number): void;
  onopen: ((event: unknown) => void) | null;
  onmessage: ((event: { data: unknown }) => void) | null;
  onclose: ((event: { code: number }) => void) | null;
  onerror: ((event: unknown) => void) | null;
}

export interface ChatSocketOptions {
  /** Inyectables en los tests. */
  createSocket?: (url: string) => MinimalSocket;
  getToken?: () => string | null;
  baseUrl?: string;
  sleep?: (ms: number) => Promise<void>;
  random?: () => number;
}

export function chatSocketUrl(baseUrl: string, sessionId: string): string {
  const url = new URL(`${baseUrl.replace(/\/$/, "")}${CHAT_SOCKET_PATH}`);
  url.protocol = url.protocol === "https:" ? "wss:" : "ws:";
  url.searchParams.set("session_id", sessionId);
  return url.toString();
}

function storedToken(): string | null {
  try {
    return window.localStorage.getItem(ACCESS_TOKEN_KEY);
  } catch {
    return null;
  }
}

const OPEN = 1;

/** Abre el socket de la sesión y lo mantiene abierto hasta `close()`; reconecta solo. */
export function connectChatSocket(
  sessionId: string,
  handlers: ChatSocketHandlers,
  options: ChatSocketOptions = {},
): { send(event: ChatClientEvent): boolean; close(): void } {
  const createSocket = options.createSocket ?? ((url: string) => new WebSocket(url) as unknown as MinimalSocket);
  const getToken = options.getToken ?? storedToken;
  const sleep = options.sleep ?? ((ms: number) => new Promise<void>((resolve) => setTimeout(resolve, ms)));
  const random = options.random ?? Math.random;
  const baseUrl = options.baseUrl ?? process.env.NEXT_PUBLIC_API_BASE_URL ?? "";

  let socket: MinimalSocket | null = null;
  let stopped = false;
  let attempt = 0;

  function open(): void {
    if (stopped) return;
    const token = getToken();
    if (!token) {
      handlers.onConnection({ state: "unauthorized" });
      return;
    }
    handlers.onConnection({ state: "connecting" });
    const current = createSocket(chatSocketUrl(baseUrl, sessionId));
    socket = current;
    current.onopen = () => {
      current.send(JSON.stringify({ event: "auth", data: { token } } satisfies ChatClientEvent));
    };
    current.onmessage = (message) => {
      if (typeof message.data !== "string") return;
      let parsed: unknown;
      try {
        parsed = JSON.parse(message.data);
      } catch {
        return; // un frame mal formado se ignora
      }
      if (!isChatServerEvent(parsed)) return;
      if (parsed.event === "session_snapshot") {
        attempt = 0; // conexión sana: el próximo corte vuelve a empezar en 1 s
        handlers.onConnection({ state: "connected" });
      }
      handlers.onEvent(parsed);
    };
    current.onerror = () => {
      // El cierre llega después por onclose, que decide si reintentar.
    };
    current.onclose = (event) => {
      if (socket === current) socket = null;
      handlers.onEvent({ event: "disconnected" });
      if (stopped) return;
      if (event.code === CLOSE_UNAUTHORIZED) {
        handlers.onConnection({ state: "unauthorized" });
        return;
      }
      if (FINAL_CLOSE_CODES.includes(event.code)) {
        handlers.onConnection({ state: "unavailable", code: event.code });
        return;
      }
      const retryInMs = backoffDelay(attempt, random);
      attempt += 1;
      handlers.onConnection({ state: "reconnecting", retryInMs, attempt });
      void sleep(retryInMs).then(open);
    };
  }

  open();

  return {
    send(event: ChatClientEvent): boolean {
      if (!socket || socket.readyState !== OPEN) return false;
      socket.send(JSON.stringify(event));
      return true;
    },
    close(): void {
      stopped = true;
      socket?.close(1000);
      socket = null;
      handlers.onConnection({ state: "closed" });
    },
  };
}
