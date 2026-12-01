/** Estados del ticket RFP. La Parte 1 solo produce los tres primeros. */
export type RfpTicketStatus =
  | "analizando"
  | "descartado"
  | "analisis_completo"
  | "generando_borrador"
  | "en_evaluación"
  | "needs_human_review"
  | "esperando_aprobación"
  | "terminado";

/** Payload de `event: rfp_ticket_created` (GET /events/stream): campos del ticket, sin sobre. */
export interface RfpTicketCreated {
  ticket_id: string;
  rfp_id: string;
  client_name: string | null;
  location: string | null;
  service_type: string | null;
  status: RfpTicketStatus;
  created_at: string;
}

export interface RfpTicketAccepted {
  ticket_id: string;
  rfp_id: string;
  status: RfpTicketStatus;
  status_url: string;
}

export interface RfpTicketSummary {
  ticket_id: string;
  rfp_id: string;
  status: RfpTicketStatus;
  stage: string;
  original_filename: string;
  client_name: string | null;
  service_type: string | null;
  departments_needed: string[];
  error: string | null;
  discard_reason: string | null;
  created_at: string;
  updated_at: string;
}

export interface RfpKeyAspect {
  aspecto: string;
  detalle: string;
  evidencia: string | null;
  evidencia_verificada: boolean;
}

export interface RfpWorkstream {
  department_id: string;
  department_name: string;
  owner: string;
  ask: string[];
  key_aspects: RfpKeyAspect[];
  open_questions: string[];
  missing_data: string[];
  risks: string[];
}

export interface RfpSynthesis {
  summary: string;
  workstreams: RfpWorkstream[];
  contradictions: { departments: string[]; topic: string; detail: string }[];
  client_questions: string[];
  flags: string[];
  unmapped_departments: string[];
}

export interface RfpReadability {
  words: number;
  sentences: number;
  estimated_tokens: number;
  language: string;
  flesch_kincaid_grade: number | null;
  flesch_reading_ease: number | null;
  gunning_fog: number | null;
  cost_band: "bajo" | "medio" | "alto";
  note: string | null;
}

export interface RfpMetadata {
  client_name: string | null;
  location: string | null;
  service_type: string | null;
  scope: string | null;
  deadline: string | null;
  deadline_iso: string | null;
  budget_range: {
    texto: string | null;
    minimo: number | null;
    maximo: number | null;
    moneda: string | null;
    periodo: string | null;
  } | null;
  estimated_annual_value_usd: number | null;
  requires_ceo_approval: boolean | null;
  contact: Record<string, string | null> | null;
  volume: Record<string, unknown> | null;
  departments_needed: string[];
  unmapped_departments: string[];
  missing_fields: string[];
  readability: RfpReadability | null;
  markdown_chars: number;
}

export type RfpSectionStatus = "pendiente" | "generando" | "evaluando" | "evaluacion_superada" | "needs_human_review";

export interface RfpPriceItem {
  concepto: string;
  tipo: "precio_cliente" | "costo_interno";
  unidad: string;
  cop: number | null;
  usd: number | null;
  base: string;
}

/** EvaluationResult de la Parte 2 (legibilidad / pertinencia / compliance). */
export interface RfpEvaluationResult {
  section_id: string;
  department_id: string;
  iteration: number;
  readability: { pass: boolean; score: number | null; details: { words: number; avg_words_per_sentence: number; problems: string[] } };
  relevance: { pass: boolean; missing_aspects: string[]; details: { covered: number; total: number; contradictions: string[] } };
  compliance: { pass: boolean; rule_ids: string[]; violations: { rule_id: string; rule: string; detail: string; evidence: string | null }[] };
  overall_pass: boolean;
  feedback_for_generator: string;
}

export interface RfpSection {
  department_id: string;
  owner: string;
  draft_content: string | null;
  evaluation_results: RfpEvaluationResult | null;
  generation_status: RfpSectionStatus | null;
  iterations: number | null;
  price_items: RfpPriceItem[] | null;
  approval_status: string;
  history: { iteration: number; overall_pass: boolean | null; feedback_for_generator: string | null; created_at: string }[];
}

export interface RfpTicketDetail extends RfpTicketSummary {
  raw_pdf_path: string;
  classification: {
    is_rfp: boolean;
    reason: string;
    confidence: number;
    document_type: string;
  } | null;
  metadata: RfpMetadata | null;
  synthesis: RfpSynthesis | null;
  handoff: { target_stage: string; status: string; created_at: string } | null;
  sections: RfpSection[];
  approval_handoff: {
    target_stage: string;
    status: string;
    created_at: string;
    needs_human_review: string[];
    kpis: { max_iterations: number; average_iterations: number; sections_passed_first_try: number } | null;
  } | null;
  approval: RfpApproval | null;
}

export type RfpDecision = "aprobar" | "solicitar_cambios" | "rechazar";

/** Paquete mínimo que ve el aprobador para decidir sin releer todo el documento. */
export interface RfpApprovalPacket {
  approver: string;
  provisional: boolean;
  iterations: number | null;
  change_rounds: number;
  max_change_rounds: number;
  evaluation: {
    overall_pass: boolean | null;
    readability: boolean | null;
    relevance: boolean | null;
    missing_aspects: string[];
    compliance: boolean | null;
    violations: string[];
  };
  client_prices: RfpPriceItem[];
  open_questions: string[];
  conflicts: string[];
  allowed_decisions: RfpDecision[];
}

export interface RfpDepartmentApproval {
  department_id: string;
  approver: string;
  approval_status: "pendiente" | "aprobado" | "rechazado";
  awaiting: boolean;
  approved_at: string | null;
  approval_requested_at: string | null;
  change_rounds: number;
  packet: RfpApprovalPacket;
}

export interface RfpApproval {
  departments: RfpDepartmentApproval[];
  max_change_rounds: number;
  ceo: { required: boolean; approver: string; awaiting: boolean; status: string };
  decisions: {
    department_id: string;
    decision: RfpDecision;
    approver: string;
    decided_by: string | null;
    comments: string | null;
    forced_by_trigger: string | null;
    created_at: string;
  }[];
  arbitrations: { trigger_id: string; arbiter: string; resolution: string; departments: string[]; round: number; created_at: string }[];
  final_document: {
    generated_at: string;
    total_estimated_value: { usd: number | null; cop: number | null; source: string } | null;
    sections: { department_id: string; approver: string | null; approved_at: string | null }[];
    content: string;
    download_url: string;
  } | null;
}

export interface RfpTraceEvent {
  id: number;
  part: number;
  thread_id: string | null;
  node: string;
  agent: string;
  input: Record<string, unknown>;
  output: Record<string, unknown>;
  error: string | null;
  timestamp: string;
}
