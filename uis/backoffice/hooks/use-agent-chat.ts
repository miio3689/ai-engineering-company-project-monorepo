"use client";

import { useCallback, useEffect, useReducer, useRef, useState } from "react";

import {
  applyChatEvent,
  closeChatSession,
  connectChatSocket,
  createChatSession,
  initialChatState,
  listChatSessions,
  type ChatConnection,
} from "@/services/agent-chat";
import type { ChatSession } from "@/types/chat";

/**
 * Conversación en vivo del encargado con el Manager support agent.
 *
 * Retoma la última sesión abierta del usuario (mismo `session_id` tras recargar
 * o tras un corte) y mantiene un WebSocket por sesión. Enviar un mensaje mientras
 * el agente escribe lo interrumpe y lo redirige (`interrupt_requested`).
 */
export function useAgentChat() {
  const [session, setSession] = useState<ChatSession | null>(null);
  const [loadingSession, setLoadingSession] = useState(true);
  const [sessionError, setSessionError] = useState<string | null>(null);
  const [connection, setConnection] = useState<ChatConnection>({ state: "closed" });
  const [state, dispatch] = useReducer(applyChatEvent, initialChatState);
  const socketRef = useRef<ReturnType<typeof connectChatSocket> | null>(null);

  useEffect(() => {
    let cancelled = false;
    listChatSessions()
      .then((sessions) => {
        if (!cancelled) setSession(sessions.find((item) => item.status !== "closed") ?? null);
      })
      .catch((caught: unknown) => {
        if (!cancelled) setSessionError(caught instanceof Error ? caught.message : "No se pudo cargar el chat.");
      })
      .finally(() => {
        if (!cancelled) setLoadingSession(false);
      });
    return () => {
      cancelled = true;
    };
  }, []);

  const sessionId = session?.session_id ?? null;
  useEffect(() => {
    if (!sessionId) return;
    const socket = connectChatSocket(sessionId, { onEvent: dispatch, onConnection: setConnection });
    socketRef.current = socket;
    return () => {
      socket.close();
      if (socketRef.current === socket) socketRef.current = null;
    };
  }, [sessionId]);

  const generating = state.hydrated ? state.generating : null;

  /** Un mensaje nuevo; si el agente está respondiendo, lo interrumpe y lo redirige. */
  const send = useCallback(
    (text: string): boolean => {
      const trimmed = text.trim();
      const socket = socketRef.current;
      if (!trimmed || !sessionId || !socket) return false;
      if (generating) {
        return socket.send({ event: "interrupt_requested", data: { session_id: sessionId, new_input: trimmed } });
      }
      return socket.send({ event: "user_message", data: { session_id: sessionId, text: trimmed } });
    },
    [generating, sessionId],
  );

  /** Detener la respuesta en curso sin escribir nada nuevo. */
  const stop = useCallback((): boolean => {
    const socket = socketRef.current;
    if (!sessionId || !socket || !generating) return false;
    return socket.send({ event: "interrupt_requested", data: { session_id: sessionId, new_input: "" } });
  }, [generating, sessionId]);

  /** Nueva conversación para un local (cierra la anterior). */
  const startSession = useCallback(
    async (locationId: string) => {
      setSessionError(null);
      try {
        if (sessionId) await closeChatSession(sessionId).catch(() => undefined);
        setSession(await createChatSession(locationId));
      } catch (caught: unknown) {
        setSessionError(caught instanceof Error ? caught.message : "No se pudo abrir la conversación.");
      }
    },
    [sessionId],
  );

  return { session, loadingSession, sessionError, connection, state, generating, send, stop, startSession };
}
