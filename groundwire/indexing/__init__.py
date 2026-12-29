"""Groundwire's persistent document index and retrieval layer."""

from groundwire.indexing.evaluation import (
    EvaluationCase,
    evaluate_search,
    load_eval_cases,
    ndcg_at_k,
    reciprocal_rank,
)
from groundwire.indexing.hybrid import EmbeddingStore, OllamaEmbedder, reciprocal_rank_fusion
from groundwire.indexing.passages import extract_best_passages, split_into_passages
from groundwire.indexing.store import TantivyIndexStore

__all__ = [
    "EmbeddingStore",
    "EvaluationCase",
    "OllamaEmbedder",
    "TantivyIndexStore",
    "evaluate_search",
    "extract_best_passages",
    "load_eval_cases",
    "ndcg_at_k",
    "reciprocal_rank",
    "reciprocal_rank_fusion",
    "split_into_passages",
]
