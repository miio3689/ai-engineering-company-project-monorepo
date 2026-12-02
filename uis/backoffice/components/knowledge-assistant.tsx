"use client";

import { useEffect, useRef, useState, type FormEvent } from "react";

import { useAgentChat } from "@/hooks/use-agent-chat";
import type { ChatConnection } from "@/services/agent-chat";
import type { ChatMessage } from "@/types/chat";
import { INCIDENT_BRANCHES } from "@/types/incident";

const EXAMPLE_QUESTIONS = [
  "¿Cuántos puntos necesito para el nivel Oro?",
  "¿La Costilla BBQ tiene alérgenos?",
  "¿Cuándo hay que escalar un desperdicio a Felipe Guerrero?",
  "¿Quién aprueba un pedido de emergencia?",
];
const MAX_LENGTH = 1000;
const MIN_CARD_PX = 352; // below this the page scrolls instead of squeezing the chat
const MAX_CARD_PX = 768;
const LOCATIONS = INCIDENT_BRANCHES.filter((branch) => branch.value !== "central");

function locationLabel(locationId: string): string {
  return LOCATIONS.find((location) => location.value === locationId)?.label ?? locationId;
}

function ConnectionBadge({ connection }: { connection: ChatConnection }) {
  const view: Record<ChatConnection["state"], { text: string; tone: string }> = {
    connecting: { text: "Conectando…", tone: "border-gray-300 bg-gray-50 text-gray-700" },
    connected: { text: "En vivo", tone: "border-green-300 bg-green-50 text-gray-900" },
    reconnecting: { text: "Reconectando", tone: "border-amber-300 bg-amber-50 text-amber-900" },
    unauthorized: { text: "Sesión caducada", tone: "border-red-300 bg-red-50 text-red-900" },
    unavailable: { text: "Conversación no disponible", tone: "border-red-300 bg-red-50 text-red-900" },
    closed: { text: "Desconectado", tone: "border-gray-300 bg-gray-50 text-gray-700" },
  };
  const { text, tone } = view[connection.state];
  return (
    <span role="status" className={`whitespace-nowrap rounded-full border px-2.5 py-1 text-xs font-semibold ${tone}`}>
      {connection.state === "connected" && (
        <span className="mr-1.5 inline-block h-2 w-2 rounded-full bg-green-600" aria-hidden="true" />
      )}
      {text}
      {connection.state === "reconnecting" && (
        <>
          {` ${Math.ceil(connection.retryInMs / 1000)} s`}
          <span className="hidden sm:inline">{` (intento ${connection.attempt})`}</span>
        </>
      )}
    </span>
  );
}

function MessageBubble({ message }: { message: ChatMessage }) {
  if (message.role === "user") {
    return (
      <div className="flex justify-end">
        <p className="max-w-[85%] whitespace-pre-line rounded-2xl rounded-br-sm bg-orange-50 px-4 py-2.5 text-gray-900 ring-1 ring-orange-200">
          {message.content}
        </p>
      </div>
    );
  }
  const streaming = message.status === "streaming";
  return (
    <div className="flex flex-col items-start gap-1">
      <div
        className={`max-w-[85%] rounded-2xl rounded-bl-sm px-4 py-2.5 ring-1 ${
          message.status === "interrupted"
            ? "bg-gray-50 text-gray-600 ring-gray-300"
            : message.status === "failed"
              ? "bg-red-50 text-red-900 ring-red-200"
              : "bg-white text-gray-900 ring-gray-200"
        }`}
      >
        <p className="whitespace-pre-line leading-relaxed">
          {message.content}
          {streaming && (
            <span className="ml-0.5 inline-block h-4 w-1.5 animate-pulse bg-orange-600 align-middle" aria-hidden="true" />
          )}
          {streaming && !message.content && <span className="text-gray-500">Consultando…</span>}
        </p>
      </div>
      {message.status === "interrupted" && (
        <span className="text-xs font-semibold text-gray-600">⏹ Interrumpido · respuesta parcial</span>
      )}
      {message.status === "failed" && (
        <span className="text-xs font-semibold text-red-800">No se pudo completar la respuesta</span>
      )}
    </div>
  );
}

export default function KnowledgeAssistant() {
  const { session, loadingSession, sessionError, connection, state, generating, send, stop, startSession } =
    useAgentChat();
  const [draft, setDraft] = useState("");
  // The selector shows the open conversation's location until the manager picks another one.
  const [pickedLocation, setLocationId] = useState<string | null>(null);
  const locationId = pickedLocation ?? session?.location_id ?? LOCATIONS[0].value;
  const listRef = useRef<HTMLDivElement | null>(null);
  // Only follow new text while the reader is at the bottom: scrolling up to read stays put.
  const followRef = useRef(true);
  const live = connection.state === "connected" && state.hydrated;
  const canSend = live && draft.trim().length > 0;
  const lastContent = state.messages.at(-1)?.content.length ?? 0;

  useEffect(() => {
    const list = listRef.current;
    // Scroll the message list itself, never the page: the composer and its buttons stay where they are.
    if (list && followRef.current) list.scrollTop = list.scrollHeight;
  }, [state.messages.length, lastContent]);

  // The chat fills the screen below whatever is above it (the backoffice menu changes height with the
  // width), so the input is always visible without scrolling the page. Fixed from the first render.
  const cardRef = useRef<HTMLDivElement | null>(null);
  const [cardHeight, setCardHeight] = useState<number | null>(null);
  useEffect(() => {
    function fit() {
      const card = cardRef.current;
      if (!card) return;
      const top = card.getBoundingClientRect().top + window.scrollY;
      setCardHeight(Math.round(Math.min(MAX_CARD_PX, Math.max(MIN_CARD_PX, window.innerHeight - top - 16))));
    }
    fit();
    window.addEventListener("resize", fit);
    return () => window.removeEventListener("resize", fit);
  }, [loadingSession, sessionError, connection.state]);

  function handleScroll() {
    const list = listRef.current;
    if (list) followRef.current = list.scrollHeight - list.scrollTop - list.clientHeight < 48;
  }

  function submit(text: string) {
    if (send(text)) {
      setDraft("");
      followRef.current = true;
    }
  }

  function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (canSend) submit(draft);
  }

  if (loadingSession) {
    return <p className="rounded-2xl border border-gray-200 bg-white p-5 text-gray-700">Cargando la conversación…</p>;
  }

  return (
    <section className="grid gap-3">
      {sessionError && (
        <p role="alert" className="rounded-2xl border border-red-200 bg-red-50 p-4 text-red-900">
          {sessionError}
        </p>
      )}
      {connection.state === "unauthorized" && (
        <p role="alert" className="rounded-2xl border border-red-200 bg-red-50 p-4 text-red-900">
          Tu sesión ha caducado o no es válida. <a className="font-semibold underline" href="/login">Inicia sesión de nuevo</a>.
        </p>
      )}

      {/* Fixed-height chat: header and composer never move, only the message list scrolls. */}
      <div
        ref={cardRef}
        style={cardHeight ? { height: cardHeight } : undefined}
        className="flex h-[70dvh] min-h-[22rem] flex-col overflow-hidden rounded-2xl border border-gray-200 bg-white shadow-sm"
      >
        <header className="flex shrink-0 items-center gap-2 border-b border-gray-200 px-3 py-2 sm:px-4">
          <div className="flex min-w-0 flex-1 items-center gap-2">
            <label htmlFor="chat-location" className="sr-only">
              Local
            </label>
            <select
              id="chat-location"
              value={locationId}
              onChange={(event) => setLocationId(event.target.value)}
              className="min-w-0 flex-1 rounded-xl border border-gray-300 px-2 py-1.5 text-sm text-gray-900 sm:max-w-56 sm:flex-none sm:px-3"
            >
              {LOCATIONS.map((location) => (
                <option key={location.value} value={location.value}>
                  {location.label}
                </option>
              ))}
            </select>
            <button
              type="button"
              onClick={() => void startSession(locationId)}
              className="shrink-0 rounded-xl border border-orange-300 bg-orange-50 px-3 py-1.5 text-sm font-semibold text-orange-900 hover:bg-orange-100"
            >
              {session ? (
                <>
                  <span className="sm:hidden">Nueva</span>
                  <span className="hidden sm:inline">Nueva conversación</span>
                </>
              ) : (
                <>
                  <span className="sm:hidden">Empezar</span>
                  <span className="hidden sm:inline">Empezar conversación</span>
                </>
              )}
            </button>
          </div>
          {session && (
            <div className="flex shrink-0 items-center gap-2">
              <span className="hidden truncate text-xs text-gray-500 sm:inline">
                {locationLabel(session.location_id)}
              </span>
              <ConnectionBadge connection={connection} />
            </div>
          )}
        </header>

        <div
          ref={listRef}
          onScroll={handleScroll}
          className="flex min-h-0 flex-1 flex-col gap-3 overflow-y-auto overscroll-contain bg-gray-50/60 p-3 sm:p-4"
          aria-live="polite"
          aria-busy={Boolean(generating)}
        >
          {!session && (
            <p className="m-auto max-w-sm text-center text-sm text-gray-600">
              Elige tu local y pulsa «Empezar conversación» para chatear con el asistente de encargados.
            </p>
          )}
          {session && state.messages.length === 0 && state.hydrated && (
            <div className="m-auto grid max-w-md gap-3 text-center">
              <p className="text-sm text-gray-600">
                Pregunta por tu local: horarios de proveedores, incidencias, stock, alérgenos o Brasa Points.
              </p>
              <div className="flex flex-wrap justify-center gap-2" aria-label="Preguntas de ejemplo">
                {EXAMPLE_QUESTIONS.map((example) => (
                  <button
                    key={example}
                    type="button"
                    disabled={!live}
                    onClick={() => submit(example)}
                    className="rounded-full border border-orange-200 bg-orange-50 px-3 py-1 text-sm text-orange-900 transition hover:bg-orange-100 disabled:opacity-50"
                  >
                    {example}
                  </button>
                ))}
              </div>
            </div>
          )}
          {state.messages.map((message) => (
            <MessageBubble key={message.message_id} message={message} />
          ))}
        </div>

        {session && (
          <form
            onSubmit={handleSubmit}
            className="grid shrink-0 grid-cols-[minmax(0,1fr)] gap-2 border-t border-gray-200 bg-white p-3 sm:p-4"
          >
            <label htmlFor="knowledge-question" className="sr-only">
              Tu mensaje
            </label>
            <textarea
              id="knowledge-question"
              value={draft}
              onChange={(event) => setDraft(event.target.value)}
              onKeyDown={(event) => {
                if (event.key === "Enter" && !event.shiftKey) {
                  event.preventDefault();
                  if (canSend) submit(draft);
                }
              }}
              maxLength={MAX_LENGTH}
              rows={2}
              placeholder={
                generating
                  ? "Corrige o redirige al agente (p. ej. espera, pregunté por el local de Miami)"
                  : "Escribe tu pregunta (p. ej. ¿Los Brasa Points se pueden usar en domicilios?)"
              }
              className="h-16 w-full resize-none rounded-xl border border-gray-300 px-3 py-2 text-gray-900 outline-none focus:border-orange-500 focus:ring-2 focus:ring-orange-200"
              aria-describedby="knowledge-question-help"
            />
            <div className="flex min-w-0 items-center justify-end gap-3 sm:justify-between">
              <p
                id="knowledge-question-help"
                className={`min-w-0 flex-1 truncate text-xs text-gray-500 ${state.lastError ? "" : "hidden sm:block"}`}
              >
                {state.lastError ? (
                  <span role="alert" className="text-red-800">
                    {state.lastError}
                  </span>
                ) : generating ? (
                  "Enviar ahora interrumpe la respuesta"
                ) : (
                  `Enter para enviar · Shift + Enter, nueva línea · ${draft.length}/${MAX_LENGTH}`
                )}
              </p>
              {/* Both buttons always take their place: nothing moves when the agent starts or stops. */}
              <div className="flex shrink-0 gap-2">
                <button
                  type="button"
                  onClick={stop}
                  disabled={!generating}
                  className="rounded-xl border border-gray-300 bg-white px-3 py-2 text-sm font-semibold text-gray-900 hover:bg-gray-100 disabled:cursor-not-allowed disabled:opacity-40"
                >
                  Detener
                </button>
                <button
                  type="submit"
                  disabled={!canSend}
                  className="w-32 rounded-xl bg-orange-700 px-3 py-2 text-sm font-semibold text-white transition hover:bg-orange-800 disabled:cursor-not-allowed disabled:bg-gray-300 disabled:text-gray-600 sm:w-40"
                >
                  {generating ? "Interrumpir y enviar" : "Enviar"}
                </button>
              </div>
            </div>
          </form>
        )}
      </div>
    </section>
  );
}
