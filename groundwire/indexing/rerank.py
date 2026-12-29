from __future__ import annotations

import re
from typing import Protocol, Sequence

from groundwire.indexing.hybrid import OllamaEmbedder, cosine_similarity


def _tokens(value: str) -> list[str]:
    return re.findall(r"\w+", (value or "").casefold(), flags=re.UNICODE)


class Reranker(Protocol):
    """Protocol for second-stage top-K rerankers over ranked candidate dicts."""

    def rerank(self, query: str, candidates: list[dict], limit: int) -> list[dict]: ...


def _min_token_span(query_tokens: list[str], doc_tokens: list[str]) -> int | None:
    if len(query_tokens) < 2 or not doc_tokens:
        return None
    wanted = set(query_tokens)
    last_seen: dict[str, int] = {}
    best: int | None = None
    for idx, token in enumerate(doc_tokens):
        if token in wanted:
            last_seen[token] = idx
            if len(last_seen) == len(wanted):
                span = max(last_seen.values()) - min(last_seen.values()) + 1
                if best is None or span < best:
                    best = span
    return best


def _ordered_bigram_ratio(query_tokens: list[str], text_lower: str) -> float:
    if len(query_tokens) < 2:
        return 0.0
    pairs = list(zip(query_tokens, query_tokens[1:]))
    if not pairs:
        return 0.0
    hits = sum(1 for a, b in pairs if f"{a} {b}" in text_lower)
    return hits / len(pairs)


class TermProximityReranker:
    """Zero-dependency second-stage reranker favoring tight term proximity and ordered bigrams."""

    def __init__(self, blend_weight: float = 0.20):
        self.blend_weight = max(0.0, min(0.5, float(blend_weight)))

    def rerank(self, query: str, candidates: list[dict], limit: int) -> list[dict]:
        if not candidates:
            return []
        q_tokens = _tokens(query)
        unique_q = list(dict.fromkeys(q_tokens))
        if len(unique_q) < 2:
            return candidates[: max(1, limit)]

        reranked = []
        for raw in candidates:
            item = dict(raw)
            title = " ".join(_tokens(item.get("title", "")))
            body = " ".join(_tokens(item.get("text", "")))
            combined = f"{title} {body}".strip()
            combined_tokens = combined.split() if combined else []

            span = _min_token_span(unique_q, combined_tokens)
            proximity = (len(unique_q) / span) if span and span > 0 else 0.0
            bigram = _ordered_bigram_ratio(q_tokens, combined)
            bonus = 0.65 * min(1.0, proximity) + 0.35 * bigram

            base = float(item.get("score") or 0.0)
            blended = (1.0 - self.blend_weight) * base + self.blend_weight * bonus
            item["score"] = round(blended, 6)
            signals = dict(item.get("ranking_signals") or {})
            signals["proximity"] = round(proximity, 4)
            signals["ordered_bigram"] = round(bigram, 4)
            item["ranking_signals"] = signals
            reranked.append(item)

        reranked.sort(key=lambda entry: entry["score"], reverse=True)
        return reranked[: max(1, limit)]


class OllamaEmbeddingReranker:
    """Optional async top-K semantic reranker using Ollama /api/embed cosine similarity."""

    def __init__(self, embedder: OllamaEmbedder, blend_weight: float = 0.35):
        self.embedder = embedder
        self.blend_weight = max(0.0, min(1.0, float(blend_weight)))

    async def rerank_async(self, query: str, candidates: Sequence[dict], limit: int) -> list[dict]:
        if not candidates:
            return []
        texts = [query] + [
            f"{item.get('title', '')}\n\n{(item.get('text') or '')[:1500]}"
            for item in candidates
        ]
        vectors = await self.embedder.embed(texts)
        if len(vectors) != len(texts):
            return list(candidates[: max(1, limit)])
        query_vec = vectors[0]
        reranked = []
        for raw, doc_vec in zip(candidates, vectors[1:]):
            item = dict(raw)
            sim = max(0.0, cosine_similarity(query_vec, doc_vec))
            base = float(item.get("score") or 0.0)
            item["score"] = round((1.0 - self.blend_weight) * base + self.blend_weight * sim, 6)
            signals = dict(item.get("ranking_signals") or {})
            signals["semantic_rerank"] = round(sim, 4)
            item["ranking_signals"] = signals
            reranked.append(item)
        reranked.sort(key=lambda entry: entry["score"], reverse=True)
        return reranked[: max(1, limit)]
