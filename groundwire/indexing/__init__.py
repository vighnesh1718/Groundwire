"""Groundwire's persistent document index and retrieval layer."""

from groundwire.indexing.evaluation import EvaluationCase, evaluate_search, ndcg_at_k, reciprocal_rank
from groundwire.indexing.store import TantivyIndexStore

__all__ = [
    "EvaluationCase",
    "TantivyIndexStore",
    "evaluate_search",
    "ndcg_at_k",
    "reciprocal_rank",
]
