"""Unit tests of the Brasaland RAG (Hito 7). No live Qdrant and no LLM calls:
retrieve() runs against a stub client, query() with retrieve() and the
generation model mocked, and setup() against Qdrant's in-memory client.

    uv run --group test python -m pytest tests/pipelines/test_rag.py
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from qdrant_client import QdrantClient

from data.pipelines import rag as pipeline
from data.process import rag as knowledge

REPOSITORY_ROOT = Path(__file__).resolve().parents[2]
VECTOR = [0.1, 0.2, 0.3]


class StubQdrant:
    """Answers query_points with fixed hits, like Qdrant sorted by similarity."""

    def __init__(self, scores: list[float]):
        self.hits = [
            SimpleNamespace(
                score=score,
                payload={
                    "company": "brasaland",
                    "source_document": "loyalty-program",
                    "section": "Niveles del programa",
                    "language": "es",
                    "chunk_index": index,
                    "text": f"chunk {index}",
                },
            )
            for index, score in enumerate(scores)
        ]
        self.calls: list[dict] = []

    def query_points(self, collection_name, *, query, limit, with_payload):
        self.calls.append({"collection": collection_name, "query": query, "limit": limit})
        return SimpleNamespace(points=self.hits[:limit])


@pytest.fixture(autouse=True)
def fake_embedding(monkeypatch):
    monkeypatch.setattr(knowledge, "embed", lambda text: VECTOR)


# --------------------------------------------------------------- retrieve

def test_retrieve_excludes_results_below_min_score():
    client = StubQdrant([0.91, 0.74, 0.62, 0.41, 0.30])
    results = pipeline.retrieve("¿Cuántos puntos para Oro?", k=5, min_score=0.6, client=client)
    assert [round(result["score"], 2) for result in results] == [0.91, 0.74, 0.62]
    assert all(result["score"] >= 0.6 for result in results)


def test_retrieve_can_return_fewer_than_k_or_none():
    assert len(pipeline.retrieve("pregunta", k=5, min_score=0.8, client=StubQdrant([0.85, 0.5]))) == 1
    assert pipeline.retrieve("pregunta", k=5, min_score=0.8, client=StubQdrant([0.4, 0.3, 0.2])) == []


def test_retrieve_returns_payload_dicts_from_the_brasaland_collection():
    client = StubQdrant([0.9, 0.8])
    results = pipeline.retrieve("pregunta", k=2, min_score=0.0, client=client)

    assert client.calls == [{"collection": "brasaland_knowledge", "query": VECTOR, "limit": 2}]
    assert all(type(result) is dict for result in results)  # never Qdrant SDK objects
    assert results[0]["source_document"] == "loyalty-program" and results[0]["text"] == "chunk 0"


def test_retrieve_rejects_an_empty_question():
    with pytest.raises(ValueError):
        pipeline.retrieve("   ", client=StubQdrant([0.9]))


# ------------------------------------------------------------------ query

CHUNK = {
    "company": "brasaland",
    "source_document": "loyalty-program",
    "section": "Niveles del programa",
    "document_title": 'Programa de Lealtad "Brasa Points"',
    "language": "es",
    "chunk_index": 1,
    "text": "- Oro (50+ puntos): 15% de descuento permanente.",
    "score": 0.83,
}


def test_query_returns_the_generation_model_output(monkeypatch):
    prompts = []
    monkeypatch.setattr(pipeline, "retrieve", lambda question: [CHUNK])
    monkeypatch.setattr(pipeline, "_chat", lambda messages: prompts.append(messages) or "Con 50 puntos ya eres Oro.")

    answer = pipeline.query("¿Cuántos puntos necesito para el nivel Oro?")

    assert answer == "Con 50 puntos ya eres Oro."
    assert CHUNK["text"] in prompts[0][-1]["content"]  # the retrieved chunk reached the model
    assert "¿Cuántos puntos necesito para el nivel Oro?" in prompts[0][-1]["content"]


def test_query_never_returns_raw_chunk_text(monkeypatch):
    monkeypatch.setattr(pipeline, "retrieve", lambda question: [CHUNK])
    monkeypatch.setattr(pipeline, "_chat", lambda messages: "Respuesta redactada por el modelo.")
    answer = pipeline.query("¿Nivel Oro?")
    assert CHUNK["text"] not in answer and "score" not in answer


def test_query_without_context_still_asks_the_model_to_say_there_is_no_information(monkeypatch):
    prompts = []
    monkeypatch.setattr(pipeline, "retrieve", lambda question: [])
    monkeypatch.setattr(pipeline, "_chat", lambda messages: prompts.append(messages) or pipeline.NO_INFORMATION_ANSWER)

    assert pipeline.query("¿Cuál es el horario de Miami?") == pipeline.NO_INFORMATION_ANSWER
    assert "No se encontró ningún fragmento relevante" in prompts[0][-1]["content"]


def test_generate_answer_fails_instead_of_falling_back_to_chunks(monkeypatch):
    monkeypatch.setattr(pipeline, "_chat", lambda messages: "  ")
    with pytest.raises(RuntimeError):
        pipeline.generate_answer("¿Nivel Oro?", [CHUNK])


def test_prompt_sets_the_briefing_voice_and_rules():
    system = pipeline.build_messages("¿?", [])[0]["content"]
    assert "vendedor entrenado" in system and "gerentes de local" in system
    assert "SOLO la información" in system
    assert '"sin riesgo"' in system and "cero riesgo de contaminación cruzada" in system
    assert "nunca conviertas monedas" in system
    assert pipeline.NO_INFORMATION_ANSWER in system


def test_unsupported_numbers_flags_figures_missing_from_the_context():
    assert pipeline.unsupported_numbers("Con 50 puntos tienes 15% de descuento.", [CHUNK]) == []
    assert pipeline.unsupported_numbers("Con 60 puntos tienes 20% de descuento.", [CHUNK]) == ["60", "20"]


RIBS_CONTEXT = [
    {"text": "No existe versión sin gluten certificada de la Costilla BBQ debido a la salsa importada."},
    {"text": "- Costillas BBQ Brasaland: contiene soya (salsa) y puede contener trazas de maní."},
]


def test_allergen_check_flags_only_claims_the_guide_does_not_make():
    invented = "No hay versión sin gluten porque la salsa importada contiene gluten."
    assert pipeline.unsupported_allergen_claims(invented, RIBS_CONTEXT) == ["gluten"]
    assert pipeline.unsupported_allergen_claims("La Costilla BBQ contiene soya y puede contener trazas de maní.", RIBS_CONTEXT) == []
    assert pipeline.unsupported_allergen_claims("El Lomo no contiene gluten.", RIBS_CONTEXT) == []


def test_generate_answer_asks_the_model_to_correct_an_unsupported_claim(monkeypatch):
    replies = iter(["La salsa importada contiene gluten.", "No existe versión sin gluten certificada por la salsa importada."])
    calls = []
    monkeypatch.setattr(pipeline, "_chat", lambda messages: calls.append(messages) or next(replies))

    answer = pipeline.generate_answer("¿Hay Costilla BBQ sin gluten?", RIBS_CONTEXT)

    assert answer == "No existe versión sin gluten certificada por la salsa importada."
    assert len(calls) == 2 and "contiene gluten" in calls[1][-1]["content"]


def test_generate_answer_never_returns_an_unsupported_claim(monkeypatch):
    monkeypatch.setattr(pipeline, "_chat", lambda messages: "Con 60 puntos eres Oro y la salsa contiene gluten.")
    assert pipeline.generate_answer("¿Oro?", [CHUNK]) == pipeline.SAFE_FALLBACK_ANSWER


# --------------------------------------------------------------- chunking

def test_every_source_document_gives_at_least_three_semantic_chunks():
    chunks = knowledge.load_chunks()
    per_document: dict[str, int] = {}
    for chunk in chunks:
        per_document[chunk.source_document] = per_document.get(chunk.source_document, 0) + 1
    assert set(per_document) == {"loyalty-program", "waste-protocol", "menu-allergens", "supplier-ordering"}
    assert all(count >= 3 for count in per_document.values())


def test_chunks_never_cut_a_sentence_nor_separate_a_list_from_its_intro():
    for chunk in knowledge.load_chunks():
        assert chunk.text.endswith((".", ":", ")")), chunk.text[-40:]  # whole sentences only
        lines = chunk.text.splitlines()
        if any(knowledge.LIST_ITEM.match(line) for line in lines):
            assert lines[0].endswith(":") and chunk.section == lines[0][:-1]


def test_chunk_payload_has_the_briefing_fields():
    payload = knowledge.load_chunks()[0].payload()
    assert payload["company"] == "brasaland" and payload["language"] == "es"
    for field in ("source_document", "section", "chunk_index", "text"):
        assert field in payload


def _hash_embedding(text: str) -> list[float]:
    digest = hashlib.sha256(text.encode("utf-8")).digest()
    return [byte / 255 for byte in digest[:16]]


def test_setup_is_idempotent_with_deterministic_ids():
    client = QdrantClient(":memory:")
    first = knowledge.setup(client=client, embed_fn=_hash_embedding)
    ids_first = sorted(str(point.id) for point in client.scroll("brasaland_knowledge", limit=100)[0])
    second = knowledge.setup(client=client, embed_fn=_hash_embedding)
    ids_second = sorted(str(point.id) for point in client.scroll("brasaland_knowledge", limit=100)[0])

    assert first.collection == "brasaland_knowledge"
    assert first.points == second.points == len(knowledge.load_chunks())
    assert ids_first == ids_second
    point = client.scroll("brasaland_knowledge", limit=1, with_payload=True)[0][0]
    assert {"company", "source_document", "section", "language", "chunk_index", "text"} <= set(point.payload)


def test_retrieve_ranks_the_matching_chunk_first_in_an_in_memory_qdrant(monkeypatch):
    client = QdrantClient(":memory:")
    knowledge.setup(client=client, embed_fn=_hash_embedding)
    target = knowledge.load_chunks()[1]
    monkeypatch.setattr(knowledge, "embed", lambda text: _hash_embedding(target.embedding_text()))

    results = pipeline.retrieve("cualquier texto", k=3, min_score=0.99, client=client)
    assert len(results) == 1  # only the identical vector passes such a high floor
    assert (results[0]["source_document"], results[0]["chunk_index"]) == (target.source_document, 1)


def test_embedding_and_generation_models_must_differ(monkeypatch):
    monkeypatch.setenv("LLM_API_KEY", "test-key")
    monkeypatch.setenv("LLM_EMBEDDING_MODEL", "same-model")
    monkeypatch.setenv("LLM_GENERATION_MODEL", "same-model")
    with pytest.raises(RuntimeError, match="no puede ser el mismo"):
        knowledge.llm_settings()


# ------------------------------------------------------------- test queries

def test_test_queries_cover_every_source_document_and_point_to_real_chunks():
    data = json.loads((REPOSITORY_ROOT / "data" / "eval" / "test-queries.json").read_text(encoding="utf-8"))
    assert data["collection"] == "brasaland_knowledge"
    assert len(data["queries"]) >= 8
    assert {item["expected_source_document"] for item in data["queries"]} == set(knowledge.SOURCE_DOCUMENTS.values())
    chunks = {(chunk.source_document, chunk.chunk_index): chunk.text for chunk in knowledge.load_chunks()}
    for item in data["queries"]:
        assert item["expected_text_contains"] in chunks[(item["expected_source_document"], item["expected_chunk_index"])]


# --------------------------------------------------------------- endpoint

@pytest.fixture
def api(monkeypatch):
    import services.api.tests  # noqa: F401  sets the fake JWT_SECRET_KEY the API needs to import
    from services.api.auth_security import get_current_user
    from services.api.routes import knowledge as route

    app = FastAPI()
    app.include_router(route.router)
    app.dependency_overrides[get_current_user] = lambda: SimpleNamespace(id=1)
    return TestClient(app), route, monkeypatch


def test_endpoint_returns_only_the_generated_answer(api):
    client, route, monkeypatch = api
    monkeypatch.setattr(route, "query", lambda question: "Con 50 puntos ya eres Oro.")
    response = client.post("/knowledge/query", json={"question": "¿Cuántos puntos para Oro?"})
    assert response.status_code == 200
    assert response.json() == {"answer": "Con 50 puntos ya eres Oro."}


def test_endpoint_reports_an_unavailable_assistant_instead_of_an_empty_answer(api):
    client, route, monkeypatch = api

    def broken(question):
        raise ConnectionError("qdrant down")

    monkeypatch.setattr(route, "query", broken)
    response = client.post("/knowledge/query", json={"question": "¿Cuántos puntos para Oro?"})
    assert response.status_code == 503
    assert "answer" not in response.json()


def test_endpoint_rejects_a_blank_question(api):
    client, _, _ = api
    assert client.post("/knowledge/query", json={"question": "   "}).status_code == 422
