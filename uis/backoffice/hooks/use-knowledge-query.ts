"use client";

import { useCallback, useEffect, useRef, useState } from "react";

import { askKnowledgeBase } from "@/services/knowledge";

interface KnowledgeExchange {
  question: string;
  answer: string;
}

/** Envía preguntas al asistente y guarda la última respuesta, el estado de carga y el error. */
export function useKnowledgeQuery() {
  const [result, setResult] = useState<KnowledgeExchange | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);
  const [lastQuestion, setLastQuestion] = useState<string | null>(null);
  const controllerRef = useRef<AbortController | null>(null);

  useEffect(() => () => controllerRef.current?.abort(), []);

  const ask = useCallback(async (question: string) => {
    controllerRef.current?.abort();
    const controller = new AbortController();
    controllerRef.current = controller;

    setLastQuestion(question);
    setLoading(true);
    setError(null);
    setResult(null);
    try {
      const { answer } = await askKnowledgeBase(question, controller.signal);
      if (!controller.signal.aborted) setResult({ question: question.trim(), answer });
    } catch (caught: unknown) {
      if (controller.signal.aborted) return;
      setError(
        caught instanceof Error
          ? caught.message
          : "No se pudo obtener una respuesta. Inténtalo de nuevo.",
      );
    } finally {
      if (!controller.signal.aborted) setLoading(false);
    }
  }, []);

  const retry = useCallback(() => {
    if (lastQuestion) void ask(lastQuestion);
  }, [ask, lastQuestion]);

  return { result, error, loading, ask, retry };
}
