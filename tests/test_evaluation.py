import math

from groundwire.indexing.evaluation import EvaluationCase, evaluate_search, ndcg_at_k, reciprocal_rank


def test_reciprocal_rank_scores_first_relevant_position():
    relevant = {"https://example.com/a": 2, "https://example.com/b": 1}
    assert reciprocal_rank(["https://example.com/x", "https://example.com/b"], relevant) == 0.5
    assert reciprocal_rank(["https://example.com/x"], relevant) == 0.0


def test_ndcg_at_k_rewards_higher_graded_results_first():
    relevant = {"https://example.com/best": 3, "https://example.com/good": 1}
    ideal = ndcg_at_k(["https://example.com/best", "https://example.com/good"], relevant, k=10)
    reversed_order = ndcg_at_k(["https://example.com/good", "https://example.com/best"], relevant, k=10)
    assert math.isclose(ideal, 1.0)
    assert 0.0 < reversed_order < 1.0
    assert ndcg_at_k([], {}, k=10) == 0.0


def test_evaluate_search_aggregates_metrics():
    cases = [
        EvaluationCase(query="alpha", relevant_urls={"https://example.com/a": 1}),
        EvaluationCase(query="beta", relevant_urls={"https://example.com/b": 1}),
    ]
    fake_index = {
        "alpha": ["https://example.com/a"],
        "beta": ["https://example.com/miss", "https://example.com/b"],
    }
    report = evaluate_search(lambda q, k: fake_index[q][:k], cases, k=5)
    assert report["cases"] == 2
    assert report["mrr"] == 0.75
    assert 0.7 < report["ndcg@5"] < 0.9


def test_load_eval_cases_from_jsonl(tmp_path):
    from groundwire.indexing.evaluation import load_eval_cases

    dataset = tmp_path / "eval.jsonl"
    dataset.write_text(
        "# sample comment\n"
        '{"query": "asyncio", "relevant_urls": {"https://example.com/a": 3}}\n'
        '{"query": "tantivy", "relevant_urls": ["https://example.com/b"]}\n',
        encoding="utf-8",
    )
    cases = load_eval_cases(dataset)
    assert len(cases) == 2
    assert cases[0].relevant_urls == {"https://example.com/a": 3}
    assert cases[1].relevant_urls == {"https://example.com/b": 1}
