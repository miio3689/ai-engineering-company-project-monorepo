/** Chat en vivo con el Manager support agent (WebSocket /agent/chat/ws). Nombres del BRIEFING. */

export type ChatSessionStatus = "active" | "interrupted" | "closed";

export interface ChatSession {
  session_id: string;
  agent_id: "manager_support";
  user_id: string;
  location_id: string;
  status: ChatSessionStatus;
  created_at: string;
}

export type ChatMessageStatus = "sent" | "streaming" | "completed" | "interrupted" | "failed";

export interface ChatMessage {
  message_id: string;
  role: "user" | "assistant";
  content: string;
  status: ChatMessageStatus;
  created_at?: string;
  /** Último `token_chunk` aplicado (solo mientras el asistente escribe). */
  sequence?: number;
}

/** Eventos servidor → cliente. */
export type ChatServerEvent =
  | {
      event: "session_snapshot";
      data: {
        session_id: string;
        agent_id: string;
        location_id: string;
        status: ChatSessionStatus;
        messages: ChatMessage[];
        generating: string | null;
      };
    }
  | { event: "user_message"; data: { session_id: string; message_id: string; text: string } }
  | { event: "token_chunk"; data: { session_id: string; message_id: string; token: string; sequence: number } }
  | { event: "generation_interrupted"; data: { session_id: string; message_id: string; status: "interrupted" } }
  | {
      event: "generation_completed";
      data: { session_id: string; message_id: string; text: string; memory_pending?: boolean };
    }
  | { event: "generation_failed"; data: { session_id: string; message_id: string; detail: string } }
  | { event: "error"; data: { session_id: string; code: string; detail: string } };

/** Eventos cliente → servidor. */
export type ChatClientEvent =
  | { event: "auth"; data: { token: string } }
  | { event: "user_message"; data: { session_id: string; text: string } }
  | { event: "interrupt_requested"; data: { session_id: string; new_input: string } };
