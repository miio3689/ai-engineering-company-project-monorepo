import { apiRequest } from "@/services/api-client";
import {
  INVALID_API_RESPONSE_MESSAGE,
  buildApiErrorMessage,
  readJsonResponse,
} from "@/services/api-errors";
import type { KnowledgeAnswer } from "@/types/knowledge";

export const KNOWLEDGE_UNAVAILABLE_MESSAGE =
  "El asistente de conocimiento no está disponible en este momento. Inténtalo de nuevo en unos minutos.";

/** Pregunta en lenguaje natural sobre los manuales oficiales de Brasaland. */
export async function askKnowledgeBase(
  question: string,
  signal?: AbortSignal,
): Promise<KnowledgeAnswer> {
  const trimmed = question.trim();
  if (trimmed.length < 3) throw new Error("Escribe una pregunta de al menos 3 caracteres.");

  const response = await apiRequest("/knowledge/query", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ question: trimmed }),
    signal,
  });
  if (response.status === 503) throw new Error(KNOWLEDGE_UNAVAILABLE_MESSAGE);
  if (!response.ok) throw new Error(await buildApiErrorMessage(response));

  const payload = await readJsonResponse<unknown>(response);
  if (
    typeof payload !== "object"
    || payload === null
    || typeof (payload as Record<string, unknown>).answer !== "string"
    || !(payload as { answer: string }).answer.trim()
  ) {
    // Una respuesta vacía nunca se muestra como si fuera una respuesta.
    throw new Error(INVALID_API_RESPONSE_MESSAGE);
  }
  return { answer: (payload as { answer: string }).answer };
}
