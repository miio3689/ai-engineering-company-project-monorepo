"""Brasaland knowledge base: data preparation and indexing for the RAG (Hito 7).

Two entry points live here:

* ``embed(text)``  turns a text into a vector with the DEDICATED embedding model
  (``LLM_EMBEDDING_MODEL``). It is the same function for the chunks at indexing
  time and for the user's question at query time (data/pipelines/rag.py).
* ``setup()``      reads the source documents of docs/company-knowledge-base/,
  splits them into semantic chunks, embeds them and (re)creates the Qdrant
  collection ``brasaland_knowledge`` with one point per chunk.

Chunking (see docs/rag/rag-design.md): the documents are short manuals whose
semantic unit is the paragraph. A paragraph is either a rule written as prose
or an introductory line ending in ":" plus the list that depends on it (the
levels of Brasa Points, the dishes and their allergens, the supplier
categories...). One chunk = one paragraph, so a list is never separated from
the sentence that gives it meaning and no rule is cut in half. Hard-wrapped
lines are rejoined; list items stay one per line.

Idempotence: clean and reload. ``setup()`` deletes and recreates the collection
and upserts every chunk with a deterministic id (uuid5 of company, document and
chunk index), so running it twice leaves exactly the same points, and a chunk
removed from a document does not survive as a stale point.
"""

from __future__ import annotations

import os
import re
import unicodedata
import uuid
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path
from typing import Any, Callable

from dotenv import load_dotenv

REPOSITORY_ROOT = Path(__file__).resolve().parents[2]
# Root .env (Docker Compose) and services/api/.env (the API run locally); the
# first value found wins and real environment variables always take precedence.
load_dotenv(REPOSITORY_ROOT / ".env")
load_dotenv(REPOSITORY_ROOT / "services" / "api" / ".env")

COMPANY = "brasaland"
COLLECTION = "brasaland_knowledge"  # exact name of the BRIEFING
LANGUAGE = "es"
KNOWLEDGE_BASE_DIR = REPOSITORY_ROOT / "docs" / "company-knowledge-base"
# File of the BRIEFING -> value of payload.source_document.
SOURCE_DOCUMENTS = {
    "brasaland-loyalty-program.es.md": "loyalty-program",
    "brasaland-waste-protocol.es.md": "waste-protocol",
    "brasaland-menu-allergens.es.md": "menu-allergens",
    "brasaland-supplier-ordering.es.md": "supplier-ordering",
}
MAX_CHUNK_CHARS = 1500  # a paragraph longer than this is split by list items
POINT_NAMESPACE = uuid.UUID("6f1c2a4e-8b7d-4c1e-9a53-2d0b6e7f4a10")

DEFAULT_LLM_API_URL = "https://llm.4geeks.ai"
DEFAULT_GENERATION_MODEL = "madrid-spain/openrouter/deepseek/deepseek-v4-flash"

LIST_ITEM = re.compile(r"^(?:[-*]|\d+\.)\s+")
# A prose paragraph that opens with a short label: "Meta operativa: mantener...".
INLINE_LABEL = re.compile(r"^([A-ZÁÉÍÓÚÑ][^:.]{2,40}):\s")

Embedder = Callable[[str], list[float]]


# --------------------------------------------------------------- settings

@dataclass(frozen=True)
class LLMSettings:
    api_url: str
    api_key: str
    embedding_model: str
    generation_model: str


def llm_settings() -> LLMSettings:
    """Models of the 4Geeks gateway (OpenAI compatible), read from .env.

    The embedding model and the generation model are separate settings and
    must be different model ids: embeddings are for searching, the chat model
    for writing the answer.
    """
    settings = LLMSettings(
        api_url=os.getenv("LLM_API_URL", DEFAULT_LLM_API_URL).rstrip("/"),
        api_key=os.getenv("LLM_API_KEY", ""),
        embedding_model=os.getenv("LLM_EMBEDDING_MODEL", ""),
        generation_model=os.getenv("LLM_GENERATION_MODEL", DEFAULT_GENERATION_MODEL),
    )
    if not settings.api_key:
        raise RuntimeError("Falta LLM_API_KEY en .env (clave del acceso LLM de 4Geeks).")
    if not settings.embedding_model:
        raise RuntimeError("Falta LLM_EMBEDDING_MODEL en .env (modelo de embeddings de 4Geeks).")
    if settings.embedding_model == settings.generation_model:
        raise RuntimeError("El modelo de embeddings no puede ser el mismo que el de generación.")
    return settings


@lru_cache(maxsize=1)
def llm_client():
    from openai import OpenAI

    settings = llm_settings()
    return OpenAI(base_url=settings.api_url, api_key=settings.api_key, timeout=60, max_retries=2)


@lru_cache(maxsize=1)
def qdrant_client():
    from qdrant_client import QdrantClient

    return QdrantClient(
        url=os.getenv("QDRANT_URL", "http://localhost:6333"),
        api_key=os.getenv("QDRANT_API_KEY") or None,  # only for Qdrant Cloud
        timeout=30,
    )


# ------------------------------------------------------------------ embed

def normalize(text: str) -> str:
    """Unicode NFC and single spaces: the same text always gives the same vector."""
    return re.sub(r"[ \t]+", " ", unicodedata.normalize("NFC", text)).strip()


def embed(text: str) -> list[float]:
    """Vector of `text` with the dedicated embedding model (never the chat model)."""
    text = normalize(text)
    if not text:
        raise ValueError("No se puede generar el embedding de un texto vacío.")
    response = llm_client().embeddings.create(model=llm_settings().embedding_model, input=text)
    return list(response.data[0].embedding)


# --------------------------------------------------------------- chunking

@dataclass
class Chunk:
    source_document: str
    section: str
    chunk_index: int
    text: str
    title: str
    language: str = LANGUAGE
    company: str = COMPANY

    @property
    def point_id(self) -> str:
        return str(uuid.uuid5(POINT_NAMESPACE, f"{self.company}/{self.source_document}/{self.chunk_index}"))

    def payload(self) -> dict[str, Any]:
        return {
            "company": self.company,
            "source_document": self.source_document,
            "section": self.section,
            "language": self.language,
            "chunk_index": self.chunk_index,
            "text": self.text,
            "document_title": self.title,
        }

    def embedding_text(self) -> str:
        """What is embedded: the chunk with its document title and section, so a
        short paragraph still carries what it is about ("Brasa Points", "alérgenos")."""
        header = self.title if self.section == self.title else f"{self.title} — {self.section}"
        return f"{header}\n{self.text}"


def _paragraphs(body: str) -> list[list[str]]:
    """Blocks of non-empty lines separated by blank lines."""
    blocks, current = [], []
    for line in body.splitlines():
        if line.strip():
            current.append(line.rstrip())
        elif current:
            blocks.append(current)
            current = []
    if current:
        blocks.append(current)
    return blocks


def _rejoin(lines: list[str]) -> list[str]:
    """Undo the hard wrap: continuation lines join the line (or list item) they belong to."""
    joined: list[str] = []
    for line in lines:
        stripped = line.strip()
        starts_item = bool(LIST_ITEM.match(stripped))
        if joined and not starts_item and not joined[-1].endswith(":"):
            joined[-1] = f"{joined[-1]} {stripped}"
        else:
            joined.append(stripped)
    return [normalize(line) for line in joined]


def _split_long(lines: list[str], max_chars: int) -> list[list[str]]:
    """A paragraph over max_chars is split between list items, repeating its intro line."""
    if len("\n".join(lines)) <= max_chars or len(lines) < 3:
        return [lines]
    intro, items = ([lines[0]], lines[1:]) if lines[0].endswith(":") else ([], lines)
    parts, current = [], list(intro)
    for item in items:
        if len(current) > len(intro) and len("\n".join([*current, item])) > max_chars:
            parts.append(current)
            current = list(intro)
        current.append(item)
    parts.append(current)
    return parts


def chunk_document(markdown: str, source_document: str, max_chars: int = MAX_CHUNK_CHARS) -> list[Chunk]:
    """Semantic chunks of one source document (one per paragraph, see module docstring).

    section = the introductory line of the paragraph when it has one ("Niveles
    del programa"), or its inline label ("Meta operativa"), otherwise the
    document title: the manuals have no subheadings, so that is their real
    section structure.
    """
    lines = markdown.strip().splitlines()
    if not lines or not lines[0].startswith("# "):
        raise ValueError(f"{source_document}: el documento debe empezar con un título '# '.")
    title = normalize(lines[0][2:])

    chunks: list[Chunk] = []
    for block in _paragraphs("\n".join(lines[1:])):
        for part in _split_long(_rejoin(block), max_chars):
            label = INLINE_LABEL.match(part[0])
            if part[0].endswith(":"):
                section = part[0][:-1]  # "Niveles del programa:" + its list
            elif label:
                section = label.group(1)  # "Regla de stock mínimo: ningún local..."
            else:
                section = title
            chunks.append(
                Chunk(
                    source_document=source_document,
                    section=section,
                    chunk_index=len(chunks),
                    text="\n".join(part),
                    title=title,
                )
            )
    return chunks


def load_chunks(knowledge_base_dir: Path = KNOWLEDGE_BASE_DIR) -> list[Chunk]:
    """Chunks of the four source documents of the BRIEFING; fails if one is missing."""
    missing = [name for name in SOURCE_DOCUMENTS if not (knowledge_base_dir / name).is_file()]
    if missing:
        raise FileNotFoundError(f"Faltan documentos fuente en {knowledge_base_dir}: {missing}")
    chunks: list[Chunk] = []
    for file_name, source_document in SOURCE_DOCUMENTS.items():
        text = (knowledge_base_dir / file_name).read_text(encoding="utf-8")
        chunks.extend(chunk_document(text, source_document))
    return chunks


# ------------------------------------------------------------------ setup

@dataclass
class SetupReport:
    collection: str
    points: int
    vector_size: int
    chunks_per_document: dict[str, int] = field(default_factory=dict)


def setup(
    knowledge_base_dir: Path = KNOWLEDGE_BASE_DIR,
    *,
    client: Any = None,
    embed_fn: Embedder = embed,
) -> SetupReport:
    """Index docs/company-knowledge-base/ into the Qdrant collection brasaland_knowledge.

    Clean and reload: the collection is recreated on every run and each point
    has a deterministic id, so re-running never duplicates points.
    """
    from qdrant_client.models import Distance, PointStruct, VectorParams

    client = client or qdrant_client()
    chunks = load_chunks(knowledge_base_dir)
    vectors = [embed_fn(chunk.embedding_text()) for chunk in chunks]
    vector_size = len(vectors[0])
    if any(len(vector) != vector_size for vector in vectors):
        raise RuntimeError("El modelo de embeddings devolvió vectores de distinta dimensión.")

    if client.collection_exists(COLLECTION):
        client.delete_collection(COLLECTION)
    client.create_collection(
        COLLECTION, vectors_config=VectorParams(size=vector_size, distance=Distance.COSINE)
    )
    client.upsert(
        COLLECTION,
        points=[
            PointStruct(id=chunk.point_id, vector=vector, payload=chunk.payload())
            for chunk, vector in zip(chunks, vectors)
        ],
        wait=True,
    )

    per_document: dict[str, int] = {}
    for chunk in chunks:
        per_document[chunk.source_document] = per_document.get(chunk.source_document, 0) + 1
    return SetupReport(
        collection=COLLECTION,
        points=client.count(COLLECTION, exact=True).count,
        vector_size=vector_size,
        chunks_per_document=per_document,
    )
