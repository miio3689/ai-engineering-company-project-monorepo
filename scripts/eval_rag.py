"""Retrieval eval of the Brasaland RAG: Recall@3 on data/eval/test-queries.json.

    uv run python scripts/eval_rag.py              # Recall@3 + similarity scores
    uv run python scripts/eval_rag.py --generate   # also generates every answer
                                                   # and checks faithfulness

* Recall@3: share of questions whose expected chunk (source_document +
  chunk_index) is among the 3 first results. Target of the BRIEFING: >= 80 %.
  Measured with min_score=0 so the threshold does not hide ranking errors.
* Similarity of the expected chunk vs best score of the out-of-scope
  questions: the gap between both is where min_score must sit.
* --generate: answers with the configured min_score, and lists every number
  of an answer that is not in its retrieved chunks (faithfulness KPI).

Writes data/eval/rag_eval_results.json. Needs Qdrant indexed (scripts/rag_setup.py).
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

REPOSITORY_ROOT = Path(__file__).resolve().parents[1]
if str(REPOSITORY_ROOT) not in sys.path:
    sys.path.insert(0, str(REPOSITORY_ROOT))

from data.pipelines import rag as pipeline  # noqa: E402
from data.process import rag as knowledge  # noqa: E402

QUERIES_FILE = REPOSITORY_ROOT / "data" / "eval" / "test-queries.json"
RESULTS_FILE = REPOSITORY_ROOT / "data" / "eval" / "rag_eval_results.json"


def load_test_queries(path: Path = QUERIES_FILE) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def check_expected_chunks(test_queries: dict) -> None:
    """Every expected chunk exists and contains its key phrase (guards against stale indexes)."""
    chunks = {(chunk.source_document, chunk.chunk_index): chunk for chunk in knowledge.load_chunks()}
    for item in test_queries["queries"]:
        chunk = chunks.get((item["expected_source_document"], item["expected_chunk_index"]))
        if chunk is None or item["expected_text_contains"] not in chunk.text:
            raise ValueError(f"{item['id']}: el chunk esperado no existe o no contiene la frase clave.")


def evaluate_retrieval(test_queries: dict, k: int) -> dict:
    rows = []
    for item in test_queries["queries"]:
        hits = pipeline.retrieve(item["question"], k=k, min_score=0.0)
        keys = [(hit["source_document"], hit["chunk_index"]) for hit in hits]
        expected = (item["expected_source_document"], item["expected_chunk_index"])
        rank = keys.index(expected) + 1 if expected in keys else None
        rows.append(
            {
                "id": item["id"],
                "hit": rank is not None,
                "rank": rank,
                "expected_score": hits[rank - 1]["score"] if rank else None,
                "top": [f"{source}#{index}:{hit['score']:.3f}" for (source, index), hit in zip(keys, hits)],
            }
        )
    out_of_scope = []
    for question in test_queries.get("out_of_scope", []):
        best = pipeline.retrieve(question, k=1, min_score=0.0)
        out_of_scope.append({"question": question, "best_score": best[0]["score"] if best else None,
                             "best": f"{best[0]['source_document']}#{best[0]['chunk_index']}" if best else None})

    expected_scores = [row["expected_score"] for row in rows if row["expected_score"] is not None]
    oos_scores = [row["best_score"] for row in out_of_scope if row["best_score"] is not None]
    documents = {item["expected_source_document"] for item in test_queries["queries"]}
    return {
        "recall_at_k": sum(row["hit"] for row in rows) / len(rows),
        "k": k,
        "questions": len(rows),
        "documents_covered": sorted(documents),
        "mrr": sum(1 / row["rank"] for row in rows if row["rank"]) / len(rows),
        "min_expected_chunk_score": min(expected_scores) if expected_scores else None,
        "max_out_of_scope_score": max(oos_scores) if oos_scores else None,
        "rows": rows,
        "out_of_scope": out_of_scope,
    }


def evaluate_generation(test_queries: dict) -> list[dict]:
    rows = []
    questions = [(item["id"], item["question"]) for item in test_queries["queries"]]
    questions += [(f"out-of-scope-{n}", q) for n, q in enumerate(test_queries.get("out_of_scope", []), 1)]
    for identifier, question in questions:
        context = pipeline.retrieve(question)
        answer = pipeline.generate_answer(question, context)
        rows.append(
            {
                "id": identifier,
                "question": question,
                "chunks_used": [f"{c['source_document']}#{c['chunk_index']}" for c in context],
                "answer": answer,
                "unsupported_numbers": pipeline.unsupported_numbers(answer, context),
            }
        )
    return rows


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Eval de recuperación del RAG de Brasaland.")
    parser.add_argument("--generate", action="store_true", help="genera también las respuestas")
    args = parser.parse_args(argv)

    test_queries = load_test_queries()
    check_expected_chunks(test_queries)
    report = {"retrieval": evaluate_retrieval(test_queries, k=test_queries.get("recall_at", 3))}
    retrieval = report["retrieval"]

    print(f"Recall@{retrieval['k']}: {retrieval['recall_at_k']:.0%} ({retrieval['questions']} preguntas, "
          f"documentos {', '.join(retrieval['documents_covered'])})  MRR {retrieval['mrr']:.2f}")
    for row in retrieval["rows"]:
        print(f"  {'OK ' if row['hit'] else 'MISS'} {row['id']:32s} rank={row['rank']}  {row['top']}")
    print(f"Similitud mínima del chunk esperado: {retrieval['min_expected_chunk_score']:.3f}")
    print(f"Similitud máxima fuera de alcance:   {retrieval['max_out_of_scope_score']:.3f}")
    for row in retrieval["out_of_scope"]:
        print(f"  {row['best_score']:.3f} {row['best']:22s} {row['question']}")

    if args.generate:
        report["generation"] = generation = evaluate_generation(test_queries)
        unfaithful = [row for row in generation if row["unsupported_numbers"]]
        print(f"\nmin_score={pipeline.DEFAULT_MIN_SCORE}  respuestas con cifras fuera del contexto: {len(unfaithful)}")
        for row in generation:
            flag = f"  ⚠ cifras sin soporte: {row['unsupported_numbers']}" if row["unsupported_numbers"] else ""
            print(f"\n[{row['id']}] {row['question']}\n  chunks: {row['chunks_used']}\n  {row['answer']}{flag}")

    RESULTS_FILE.write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"\nResultados en {RESULTS_FILE.relative_to(REPOSITORY_ROOT).as_posix()}")
    target = test_queries.get("target_recall", 0.8)
    return 0 if retrieval["recall_at_k"] >= target else 1


if __name__ == "__main__":
    raise SystemExit(main())
