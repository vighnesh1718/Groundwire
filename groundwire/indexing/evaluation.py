from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Callable, Iterable, Sequence


@dataclass(frozen=True)
class EvaluationCase:
    """A single labeled query with graded relevance judgments (url -> grade > 0)."""

    query: str
    relevant_urls: dict[str, int]


def reciprocal_rank(retrieved_urls: Sequence[str], relevant_urls: dict[str, int]) -> float:
    """Return 1 / rank of the first relevant URL, or 0.0 if none appear."""
    for rank, url in enumerate(retrieved_urls, start=1):
        if relevant_urls.get(url, 0) > 0:
            return 1.0 / rank
    return 0.0


def ndcg_at_k(
    retrieved_urls: Sequence[str],
    relevant_urls: dict[str, int],
    k: int = 10,
) -> float:
    """Compute normalized discounted cumulative gain at cutoff k."""
    if k <= 0 or not relevant_urls:
        return 0.0

    def dcg(grades: Iterable[int]) -> float:
        return sum(
            (2.0 ** grade - 1.0) / math.log2(rank + 1)
            for rank, grade in enumerate(grades, start=1)
            if grade > 0
        )

    actual_grades = [relevant_urls.get(url, 0) for url in retrieved_urls[:k]]
    ideal_grades = sorted(
        (grade for grade in relevant_urls.values() if grade > 0),
        reverse=True,
    )[:k]
    ideal_dcg = dcg(ideal_grades)
    if ideal_dcg == 0.0:
        return 0.0
    return dcg(actual_grades) / ideal_dcg


def evaluate_search(
    search_fn: Callable[[str, int], Sequence[str]],
    cases: Sequence[EvaluationCase],
    k: int = 10,
) -> dict:
    """Evaluate a search function returning ordered URLs using MRR and NDCG@k."""
    if not cases:
        return {"cases": 0, "mrr": 0.0, f"ndcg@{k}": 0.0, "per_query": []}

    per_query = []
    rr_total = 0.0
    ndcg_total = 0.0
    for case in cases:
        retrieved = list(search_fn(case.query, k))
        rr = reciprocal_rank(retrieved, case.relevant_urls)
        ndcg = ndcg_at_k(retrieved, case.relevant_urls, k=k)
        rr_total += rr
        ndcg_total += ndcg
        per_query.append({
            "query": case.query,
            "mrr": round(rr, 4),
            f"ndcg@{k}": round(ndcg, 4),
        })

    count = len(cases)
    return {
        "cases": count,
        "mrr": round(rr_total / count, 4),
        f"ndcg@{k}": round(ndcg_total / count, 4),
        "per_query": per_query,
    }
