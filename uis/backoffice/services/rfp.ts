import { apiRequest } from "@/services/api-client";
import {
  INVALID_API_RESPONSE_MESSAGE,
  buildApiErrorMessage,
  readJsonResponse,
} from "@/services/api-errors";
import type { RfpTicketAccepted, RfpTicketDetail, RfpTicketSummary } from "@/types/rfp";

export const RFP_UNAVAILABLE_MESSAGE =
  "El servicio de RFPs no está disponible en este momento. Inténtalo de nuevo en unos minutos.";
export const MAX_RFP_BYTES = 15 * 1024 * 1024;

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null;
}

function isTicketSummary(value: unknown): value is RfpTicketSummary {
  return isRecord(value)
    && typeof value.ticket_id === "string"
    && typeof value.status === "string"
    && typeof value.stage === "string"
    && typeof value.original_filename === "string"
    && Array.isArray(value.departments_needed);
}

/** Comprueba el fichero antes de subirlo: solo PDF y como máximo 15 MB. */
export function validateRfpFile(file: File | null): string | null {
  if (!file) return "Selecciona la RFP en PDF.";
  const isPdf = file.type === "application/pdf" || file.name.toLowerCase().endsWith(".pdf");
  if (!isPdf) return "Solo se aceptan RFPs en PDF.";
  if (file.size === 0) return "El fichero está vacío.";
  if (file.size > MAX_RFP_BYTES) return "El PDF supera el tamaño máximo de 15 MB.";
  return null;
}

/** Sube la RFP: el backend crea el ticket (analizando) y responde 202 sin esperar al análisis. */
export async function uploadRfp(file: File): Promise<RfpTicketAccepted> {
  const problem = validateRfpFile(file);
  if (problem) throw new Error(problem);

  const formData = new FormData();
  formData.append("file", file);
  const response = await apiRequest("/rfp/tickets", { method: "POST", body: formData });
  if (response.status === 503) throw new Error(RFP_UNAVAILABLE_MESSAGE);
  if (response.status !== 202) throw new Error(await buildApiErrorMessage(response));

  const payload = await readJsonResponse<unknown>(response);
  if (!isRecord(payload) || typeof payload.ticket_id !== "string" || typeof payload.status !== "string") {
    throw new Error(INVALID_API_RESPONSE_MESSAGE);
  }
  return payload as unknown as RfpTicketAccepted;
}

export async function listRfpTickets(signal?: AbortSignal): Promise<RfpTicketSummary[]> {
  const response = await apiRequest("/rfp/tickets", { signal });
  if (response.status === 503) throw new Error(RFP_UNAVAILABLE_MESSAGE);
  if (!response.ok) throw new Error(await buildApiErrorMessage(response));
  const payload = await readJsonResponse<unknown>(response);
  if (!Array.isArray(payload) || !payload.every(isTicketSummary)) throw new Error(INVALID_API_RESPONSE_MESSAGE);
  return payload;
}

export async function getRfpTicket(ticketId: string, signal?: AbortSignal): Promise<RfpTicketDetail> {
  const response = await apiRequest(`/rfp/tickets/${encodeURIComponent(ticketId)}`, { signal });
  if (response.status === 503) throw new Error(RFP_UNAVAILABLE_MESSAGE);
  if (!response.ok) throw new Error(await buildApiErrorMessage(response));
  const payload = await readJsonResponse<unknown>(response);
  if (!isTicketSummary(payload) || !Array.isArray((payload as unknown as Record<string, unknown>).sections)) {
    throw new Error(INVALID_API_RESPONSE_MESSAGE);
  }
  return payload as RfpTicketDetail;
}

/** Parte 2 bajo demanda: encola la redacción de un ticket analizado (normalmente es automática). */
export async function generateRfpProposal(ticketId: string): Promise<RfpTicketAccepted> {
  const response = await apiRequest(`/rfp/tickets/${encodeURIComponent(ticketId)}/proposal`, { method: "POST" });
  if (response.status === 503) throw new Error(RFP_UNAVAILABLE_MESSAGE);
  if (response.status === 409) {
    throw new Error("Este ticket no tiene un análisis pendiente de redactar o ya se está redactando.");
  }
  if (response.status !== 202) throw new Error(await buildApiErrorMessage(response));
  const payload = await readJsonResponse<unknown>(response);
  if (!isRecord(payload) || typeof payload.ticket_id !== "string") throw new Error(INVALID_API_RESPONSE_MESSAGE);
  return payload as unknown as RfpTicketAccepted;
}

/** El flujo sigue trabajando en el ticket (hay que seguir consultando) mientras no haya error. */
export function isTicketInProgress(ticket: Pick<RfpTicketSummary, "status" | "error" | "stage">): boolean {
  if (ticket.error) return false;
  if (ticket.status === "analizando" || ticket.status === "generando_borrador") return true;
  return ticket.status === "en_evaluación" && ticket.stage !== "listo_para_aprobacion";
}

export const STATUS_LABELS: Record<string, string> = {
  analizando: "Analizando",
  descartado: "Descartado",
  analisis_completo: "Análisis completo",
  generando_borrador: "Generando borrador",
  "en_evaluación": "En evaluación",
  needs_human_review: "Necesita revisión humana",
};

export const SECTION_STATUS_LABELS: Record<string, string> = {
  pendiente: "Pendiente",
  generando: "Generando borrador",
  evaluando: "Evaluando",
  evaluacion_superada: "Evaluación superada",
  needs_human_review: "Revisión humana: borrador provisional",
};

export const STAGE_LABELS: Record<string, string> = {
  recibido: "Recibido, en cola",
  convirtiendo_pdf: "Convirtiendo PDF a Markdown",
  clasificando: "Clasificando el documento",
  extrayendo_metadatos: "Extrayendo metadatos",
  orquestando: "Repartiendo por departamento",
  analizando_departamentos: "Departamentos analizando",
  sintetizando: "Sintetizando para Marketing",
  descartado: "Descartado",
  analisis_completo: "Análisis listo; redacción en cola",
  generando_borradores: "Generadores redactando las secciones",
  evaluando: "Evaluadores revisando las secciones",
  listo_para_aprobacion: "Propuesta evaluada: lista para aprobación (Parte 3)",
  revision_humana: "Alguna sección agotó las iteraciones: revisión humana",
};

export const SERVICE_LABELS: Record<string, string> = {
  catering_recurrente: "Catering recurrente",
  concesion: "Concesión",
  co_branding: "Co-branding",
  evento: "Catering de evento",
};
