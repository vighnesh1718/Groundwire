import json
from pathlib import Path

from groundwire.indexing.evaluation import evaluate_search, load_eval_cases
from groundwire.indexing.store import TantivyIndexStore

EXAMPLES_DIR = Path(__file__).resolve().parent.parent / "examples"


def test_curated_benchmark_meets_quality_thresholds(tmp_path):
    corpus_path = EXAMPLES_DIR / "eval_corpus.jsonl"
    queries_path = EXAMPLES_DIR / "eval_queries.jsonl"
    docs = [
        json.loads(line)
        for line in corpus_path.read_text(encoding="utf-8").splitlines()
        if line.strip() and not line.strip().startswith("#")
    ]
    cases = load_eval_cases(queries_path)

    store = TantivyIndexStore(tmp_path / "bench-index")
    store.upsert_documents(docs, commit=True)

    report = evaluate_search(
        lambda q, k: [str(item.url) for item in store.search(q, limit=k)],
        cases,
        k=5,
    )
    assert report["cases"] == 10
    assert report["mrr"] >= 0.85, f"MRR regressed: {report}"
    assert report["ndcg@5"] >= 0.85, f"NDCG@5 regressed: {report}"

    # Verify freshness-aware routing ranks the 2026 release notes above 2023 on 'latest' query.
    release_hits = store.search("latest Groundwire release notes changelog", limit=2)
    assert str(release_hits[0].url) == "https://example.org/docs/release-2026"

    # Verify language filtering isolates Spanish vs English docs cleanly.
    spanish_hits = store.search("Groundwire", limit=10, language="es")
    assert [str(item.url) for item in spanish_hits] == ["https://example.org/docs/guia-buscador-es"]
    english_hits = store.search("Groundwire", limit=20, language="en")
    assert all(str(item.url) != "https://example.org/docs/guia-buscador-es" for item in english_hits)
