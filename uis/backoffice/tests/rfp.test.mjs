import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { registerHooks } from "node:module";
import { afterEach, beforeEach, test } from "node:test";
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

const { uploadRfp, validateRfpFile, listRfpTickets, isTicketInProgress, generateRfpProposal, submitRfpDecision, RFP_UNAVAILABLE_MESSAGE, MAX_RFP_BYTES } =
  await import("../services/rfp.ts");
const { INVALID_API_RESPONSE_MESSAGE } = await import("../services/api-errors.ts");

const originalFetch = globalThis.fetch;
const originalBaseUrl = process.env.NEXT_PUBLIC_API_BASE_URL;
let fetchCalls;
let payload;
let status;

const pdf = (size = 10, name = "rfp.pdf", type = "application/pdf") => new File([new Uint8Array(size)], name, { type });

beforeEach(() => {
  process.env.NEXT_PUBLIC_API_BASE_URL = "http://api.test";
  fetchCalls = [];
  payload = { ticket_id: "TCK-0123456789ab", rfp_id: "RFP-0123456789ab", status: "analizando", status_url: "/rfp/tickets/TCK-0123456789ab" };
  status = 202;
  globalThis.fetch = async (url, options) => {
    fetchCalls.push({ url, options });
    return new Response(JSON.stringify(payload), { status, headers: { "content-type": "application/json" } });
  };
});

afterEach(() => {
  globalThis.fetch = originalFetch;
  if (originalBaseUrl === undefined) delete process.env.NEXT_PUBLIC_API_BASE_URL;
  else process.env.NEXT_PUBLIC_API_BASE_URL = originalBaseUrl;
});

test("sube el PDF como multipart a POST /rfp/tickets y devuelve el ticket en analizando", async () => {
  const accepted = await uploadRfp(pdf());
  assert.equal(accepted.ticket_id, "TCK-0123456789ab");
  assert.equal(accepted.status, "analizando");
  assert.equal(fetchCalls[0].url, "http://api.test/rfp/tickets");
  assert.equal(fetchCalls[0].options.method, "POST");
  assert.ok(fetchCalls[0].options.body instanceof FormData);
  assert.ok(fetchCalls[0].options.body.get("file") instanceof File);
});

test("rechaza en el navegador lo que no es PDF, vacío o demasiado grande, sin llamar a la API", async () => {
  assert.match(validateRfpFile(null), /Selecciona/);
  assert.match(validateRfpFile(pdf(10, "rfp.docx", "application/msword")), /Solo se aceptan RFPs en PDF/);
  assert.match(validateRfpFile(pdf(0)), /vacío/);
  assert.match(validateRfpFile(pdf(MAX_RFP_BYTES + 1)), /15 MB/);
  assert.equal(validateRfpFile(pdf()), null);
  await assert.rejects(uploadRfp(pdf(0)), /vacío/);
  assert.equal(fetchCalls.length, 0);
});

test("un 400 muestra el motivo de la API y un 503 el servicio no disponible", async () => {
  status = 400;
  payload = { detail: "Solo se aceptan RFPs en PDF." };
  await assert.rejects(uploadRfp(pdf()), /Solo se aceptan RFPs en PDF/);
  status = 503;
  await assert.rejects(uploadRfp(pdf()), new Error(RFP_UNAVAILABLE_MESSAGE));
});

test("una respuesta 202 sin ticket_id es un error", async () => {
  payload = { status: "analizando" };
  await assert.rejects(uploadRfp(pdf()), new Error(INVALID_API_RESPONSE_MESSAGE));
});

test("lista los tickets y valida su forma", async () => {
  status = 200;
  payload = [{ ticket_id: "TCK-1", rfp_id: "RFP-1", status: "descartado", stage: "descartado", original_filename: "x.pdf", departments_needed: [] }];
  assert.equal((await listRfpTickets()).length, 1);
  payload = [{ ticket_id: "TCK-1" }];
  await assert.rejects(listRfpTickets(), new Error(INVALID_API_RESPONSE_MESSAGE));
});

test("solo un ticket analizando sin error se considera en curso", () => {
  assert.equal(isTicketInProgress({ status: "analizando", error: null }), true);
  assert.equal(isTicketInProgress({ status: "analizando", error: "Fallo" }), false);
  assert.equal(isTicketInProgress({ status: "analisis_completo", error: null }), false);
  assert.equal(isTicketInProgress({ status: "descartado", error: null }), false);
});

test("Parte 2: los estados de redacción y evaluación siguen en curso hasta quedar listos para aprobación", () => {
  assert.equal(isTicketInProgress({ status: "generando_borrador", error: null, stage: "generando_borradores" }), true);
  assert.equal(isTicketInProgress({ status: "en_evaluación", error: null, stage: "evaluando" }), true);
  assert.equal(isTicketInProgress({ status: "en_evaluación", error: null, stage: "listo_para_aprobacion" }), false);
  assert.equal(isTicketInProgress({ status: "needs_human_review", error: null, stage: "revision_humana" }), false);
});

test("Parte 2: generar la propuesta encola con POST y un 409 explica que no hay análisis pendiente", async () => {
  const accepted = await generateRfpProposal("TCK-0123456789ab");
  assert.equal(accepted.ticket_id, "TCK-0123456789ab");
  assert.equal(fetchCalls[0].url, "http://api.test/rfp/tickets/TCK-0123456789ab/proposal");
  assert.equal(fetchCalls[0].options.method, "POST");
  status = 409;
  payload = { detail: "conflict" };
  await assert.rejects(generateRfpProposal("TCK-0123456789ab"), /no tiene un análisis pendiente/);
});

test("Parte 3: la decisión se envía a la rama del departamento y la API la valida", async () => {
  await submitRfpDecision("TCK-0123456789ab", "operaciones", { decision: "aprobar", approver: "Felipe Guerrero" });
  assert.equal(fetchCalls[0].url, "http://api.test/rfp/tickets/TCK-0123456789ab/approvals/operaciones");
  assert.deepEqual(JSON.parse(fetchCalls[0].options.body), { decision: "aprobar", approver: "Felipe Guerrero", comments: null });
  status = 422;
  payload = { detail: "Esta aprobación corresponde a Felipe Guerrero, no a «Camila Ospina»." };
  await assert.rejects(
    submitRfpDecision("TCK-0123456789ab", "operaciones", { decision: "aprobar", approver: "Camila Ospina" }),
    /corresponde a Felipe Guerrero/,
  );
});

test("Parte 3: pedir cambios o rechazar exige comentarios antes de llamar a la API", async () => {
  await assert.rejects(
    submitRfpDecision("TCK-0123456789ab", "procurement", { decision: "rechazar", approver: "Lucía Fernández", comments: "no" }),
    /comentarios/,
  );
  assert.equal(fetchCalls.length, 0);
});

test("Parte 3: esperar a los humanos no se muestra como trabajo en curso", () => {
  assert.equal(isTicketInProgress({ status: "esperando_aprobación", error: null, stage: "esperando_aprobacion" }), false);
  assert.equal(isTicketInProgress({ status: "esperando_aprobación", error: null, stage: "regenerando_secciones" }), true);
  assert.equal(isTicketInProgress({ status: "terminado", error: null, stage: "documento_final" }), false);
});
