"use client";

import { useState, type FormEvent } from "react";

import { useKnowledgeQuery } from "@/hooks/use-knowledge-query";

const EXAMPLE_QUESTIONS = [
  "¿Cuántos puntos necesito para el nivel Oro?",
  "¿La Costilla BBQ tiene alérgenos?",
  "¿Cuándo hay que escalar un desperdicio a Felipe Guerrero?",
  "¿Quién aprueba un pedido de emergencia?",
];
const MAX_LENGTH = 1000;

export default function KnowledgeAssistant() {
  const [question, setQuestion] = useState("");
  const { result, error, loading, ask, retry } = useKnowledgeQuery();
  const canSubmit = question.trim().length >= 3 && !loading;

  function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (canSubmit) void ask(question);
  }

  function askExample(example: string) {
    setQuestion(example);
    void ask(example);
  }

  return (
    <section className="grid gap-5">
      <form
        onSubmit={handleSubmit}
        className="grid gap-3 rounded-2xl border border-gray-200 bg-white p-5 shadow-sm sm:p-6"
      >
        <label htmlFor="knowledge-question" className="font-semibold text-gray-900">
          Tu pregunta
        </label>
        <textarea
          id="knowledge-question"
          value={question}
          onChange={(event) => setQuestion(event.target.value)}
          onKeyDown={(event) => {
            if (event.key === "Enter" && !event.shiftKey) {
              event.preventDefault();
              if (canSubmit) void ask(question);
            }
          }}
          maxLength={MAX_LENGTH}
          rows={3}
          placeholder="Ejemplo: ¿Los Brasa Points se pueden usar en domicilios?"
          className="w-full resize-y rounded-xl border border-gray-300 px-4 py-3 text-gray-900 outline-none focus:border-orange-500 focus:ring-2 focus:ring-orange-200"
          aria-describedby="knowledge-question-help"
        />
        <div className="flex flex-wrap items-center justify-between gap-3">
          <p id="knowledge-question-help" className="text-sm text-gray-500">
            Enter para enviar · Shift + Enter para una línea nueva · {question.length}/{MAX_LENGTH}
          </p>
          <button
            type="submit"
            disabled={!canSubmit}
            className="rounded-xl bg-orange-700 px-5 py-2.5 font-semibold text-white transition hover:bg-orange-800 disabled:cursor-not-allowed disabled:bg-gray-300 disabled:text-gray-600"
          >
            {loading ? "Consultando…" : "Preguntar"}
          </button>
        </div>
        <div className="flex flex-wrap gap-2" aria-label="Preguntas de ejemplo">
          {EXAMPLE_QUESTIONS.map((example) => (
            <button
              key={example}
              type="button"
              disabled={loading}
              onClick={() => askExample(example)}
              className="rounded-full border border-orange-200 bg-orange-50 px-3 py-1 text-sm text-orange-900 transition hover:bg-orange-100 disabled:opacity-50"
            >
              {example}
            </button>
          ))}
        </div>
      </form>

      <div aria-live="polite" aria-busy={loading}>
        {loading && (
          <div className="flex items-center gap-3 rounded-2xl border border-gray-200 bg-white p-5 text-gray-700">
            <span
              className="h-4 w-4 animate-spin rounded-full border-2 border-orange-600 border-t-transparent"
              aria-hidden="true"
            />
            Buscando en los manuales de Brasaland y redactando la respuesta…
          </div>
        )}

        {error && !loading && (
          <div role="alert" className="grid gap-3 rounded-2xl border border-red-200 bg-red-50 p-5 text-red-900">
            <p className="font-semibold">No se pudo obtener una respuesta</p>
            <p>{error}</p>
            <button
              type="button"
              onClick={retry}
              className="justify-self-start rounded-xl border border-red-300 bg-white px-4 py-2 font-semibold text-red-900 hover:bg-red-100"
            >
              Reintentar
            </button>
          </div>
        )}

        {result && !loading && (
          <article className="grid gap-3 rounded-2xl border border-orange-200 bg-white p-5 shadow-sm sm:p-6">
            <p className="text-sm font-semibold text-orange-800">Pregunta</p>
            <p className="text-gray-900">{result.question}</p>
            <p className="mt-2 text-sm font-semibold text-orange-800">Respuesta</p>
            <p className="whitespace-pre-line leading-relaxed text-gray-900">{result.answer}</p>
            <p className="mt-2 border-t border-gray-100 pt-3 text-xs text-gray-500">
              Generada a partir de los manuales oficiales de Brasaland. Ante dudas de alérgenos,
              sigue siempre la Guía de Alérgenos del Menú.
            </p>
          </article>
        )}
      </div>
    </section>
  );
}
