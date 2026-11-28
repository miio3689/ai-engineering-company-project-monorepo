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

const { askKnowledgeBase, KNOWLEDGE_UNAVAILABLE_MESSAGE } = await import("../services/knowledge.ts");
const { INVALID_API_RESPONSE_MESSAGE } = await import("../services/api-errors.ts");

const originalFetch = globalThis.fetch;
const originalBaseUrl = process.env.NEXT_PUBLIC_API_BASE_URL;
let fetchCalls;
let payload;
let status;

beforeEach(() => {
  process.env.NEXT_PUBLIC_API_BASE_URL = "http://api.test";
  fetchCalls = [];
  payload = { answer: "Con 50 puntos ya eres nivel Oro." };
  status = 200;
  globalThis.fetch = async (url, options) => {
    fetchCalls.push({ url, options });
    return new Response(JSON.stringify(payload), {
      status,
      headers: { "content-type": "application/json" },
    });
  };
});

afterEach(() => {
  globalThis.fetch = originalFetch;
  if (originalBaseUrl === undefined) delete process.env.NEXT_PUBLIC_API_BASE_URL;
  else process.env.NEXT_PUBLIC_API_BASE_URL = originalBaseUrl;
});

test("envía la pregunta a POST /knowledge/query y devuelve la respuesta generada", async () => {
  assert.deepEqual(await askKnowledgeBase("  ¿Cuántos puntos para Oro?  "), payload);
  assert.equal(fetchCalls[0].url, "http://api.test/knowledge/query");
  assert.equal(fetchCalls[0].options.method, "POST");
  assert.deepEqual(JSON.parse(fetchCalls[0].options.body), { question: "¿Cuántos puntos para Oro?" });
});

test("no llama a la API con una pregunta demasiado corta", async () => {
  await assert.rejects(askKnowledgeBase("  a "), /al menos 3 caracteres/);
  assert.equal(fetchCalls.length, 0);
});

test("un 503 se muestra como asistente no disponible, no como respuesta vacía", async () => {
  status = 503;
  payload = { detail: "El asistente de conocimiento no está disponible." };
  await assert.rejects(askKnowledgeBase("¿Nivel Oro?"), new Error(KNOWLEDGE_UNAVAILABLE_MESSAGE));
});

test("un 422 muestra el mensaje de validación de la API", async () => {
  status = 422;
  payload = { detail: [{ msg: "Escribe una pregunta de al menos 3 caracteres." }] };
  await assert.rejects(askKnowledgeBase("¿Nivel Oro?"), /al menos 3 caracteres/);
});

test("una respuesta vacía o sin answer es un error, nunca una respuesta en blanco", async () => {
  payload = { answer: "   " };
  await assert.rejects(askKnowledgeBase("¿Nivel Oro?"), new Error(INVALID_API_RESPONSE_MESSAGE));
  payload = { chunks: ["texto crudo"] };
  await assert.rejects(askKnowledgeBase("¿Nivel Oro?"), new Error(INVALID_API_RESPONSE_MESSAGE));
});
