"""Index the Brasaland knowledge base into Qdrant (collection brasaland_knowledge).

Reads docs/company-knowledge-base/, chunks it, embeds every chunk with the
4Geeks embedding model and recreates the collection. Safe to run again: it
cleans and reloads, so points are never duplicated.

    docker compose up -d qdrant
    uv run python scripts/rag_setup.py

Needs LLM_API_KEY and LLM_EMBEDDING_MODEL in .env (QDRANT_URL defaults to
http://localhost:6333).
"""

from __future__ import annotations

import sys
from pathlib import Path

REPOSITORY_ROOT = Path(__file__).resolve().parents[1]
if str(REPOSITORY_ROOT) not in sys.path:
    sys.path.insert(0, str(REPOSITORY_ROOT))

from data.process import rag  # noqa: E402


def main() -> int:
    report = rag.setup()
    print(f"Colección {report.collection}: {report.points} chunks, vectores de {report.vector_size} dimensiones")
    for document, count in report.chunks_per_document.items():
        print(f"  {document:20s} {count} chunks")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
