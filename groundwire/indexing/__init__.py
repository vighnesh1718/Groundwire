"""Groundwire's persistent document index and retrieval layer."""

from groundwire.indexing.evaluation import (
    EvaluationCase,
    evaluate_search,
    load_eval_cases,
    ndcg_at_k,
    reciprocal_rank,
)
from groundwire.indexing.hybrid import EmbeddingStore, OllamaEmbedder, reciprocal_rank_fusion
from groundwire.indexing.language import (
    detect_language,
    query_wants_freshness,
    stemmer_tokenizer_for_language,
)
from groundwire.indexing.passages import extract_best_passages, split_into_passages
from groundwire.indexing.rerank import OllamaEmbeddingReranker, TermProximityReranker
from groundwire.indexing.sharded import ShardedIndexStore, shard_for_url
from groundwire.indexing.store import TantivyIndexStore

__all__ = [
    "EmbeddingStore",
    "EvaluationCase",
    "OllamaEmbedder",
    "OllamaEmbeddingReranker",
    "ShardedIndexStore",
    "TantivyIndexStore",
    "TermProximityReranker",
    "detect_language",
    "evaluate_search",
    "extract_best_passages",
    "load_eval_cases",
    "ndcg_at_k",
    "query_wants_freshness",
    "reciprocal_rank",
    "reciprocal_rank_fusion",
    "shard_for_url",
    "split_into_passages",
    "stemmer_tokenizer_for_language",
]
