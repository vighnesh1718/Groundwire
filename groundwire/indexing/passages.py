from __future__ import annotations

import math
import re


def _tokens(value: str) -> list[str]:
    return re.findall(r"\w+", value.casefold(), flags=re.UNICODE)


def estimate_tokens(text: str) -> int:
    """Lightweight token estimate (~4 chars/token) for LLM context-budgeting."""
    clean = text.strip()
    if not clean:
        return 0
    return max(1, (len(clean) + 3) // 4)


def split_into_passages(
    text: str,
    *,
    max_chars: int = 600,
    overlap_chars: int = 100,
) -> list[str]:
    """Split text into overlapping word-aligned passages suitable for LLM grounding."""
    clean = " ".join((text or "").split())
    if not clean:
        return []
    max_chars = max(100, int(max_chars))
    overlap_chars = max(0, min(int(overlap_chars), max_chars // 2))
    if len(clean) <= max_chars:
        return [clean]

    passages: list[str] = []
    start = 0
    length = len(clean)
    while start < length:
        end = min(length, start + max_chars)
        if end < length:
            sentence_end = max(
                clean.rfind(". ", start + max_chars // 2, end),
                clean.rfind("? ", start + max_chars // 2, end),
                clean.rfind("! ", start + max_chars // 2, end),
            )
            if sentence_end != -1:
                end = sentence_end + 1
            else:
                space = clean.rfind(" ", start + max_chars // 2, end)
                if space != -1:
                    end = space

        chunk = clean[start:end].strip()
        if chunk:
            passages.append(chunk)
        if end >= length:
            break

        next_start = max(start + 1, end - overlap_chars)
        if next_start > 0 and clean[next_start - 1] != " ":
            next_space = clean.find(" ", next_start, end)
            if next_space != -1:
                next_start = next_space + 1
        start = next_start

    return passages


def score_passage(query_tokens: set[str], query_phrase: str, passage: str) -> float:
    """Score how well a single passage answers the query."""
    if not query_tokens:
        return 0.0
    tokens = _tokens(passage)
    if not tokens:
        return 0.0
    token_set = set(tokens)
    matched = query_tokens.intersection(token_set)
    if not matched:
        return 0.0

    coverage = len(matched) / len(query_tokens)
    tf_hits = sum(1 for token in tokens if token in query_tokens)
    tf_signal = min(1.0, math.log1p(tf_hits) / math.log1p(len(query_tokens) * 3))
    normalized_passage = " ".join(passage.casefold().split())
    phrase = 1.0 if query_phrase and query_phrase in normalized_passage else 0.0
    return 0.65 * coverage + 0.20 * tf_signal + 0.15 * phrase


def extract_best_passages(
    query: str,
    documents: list[dict],
    *,
    limit: int = 8,
    max_chars: int = 600,
    max_per_doc: int = 2,
    token_budget: int | None = None,
) -> list[dict]:
    """Select the highest-scoring grounded passages across ranked candidate documents."""
    normalized_query = " ".join((query or "").casefold().split())
    query_tokens = set(_tokens(normalized_query))
    if not documents or not query_tokens:
        return []

    scored: list[dict] = []
    for doc in documents:
        doc_score = float(doc.get("score") or 0.0)
        body = doc.get("text") or ""
        chunks = split_into_passages(body, max_chars=max_chars)
        doc_candidates: list[tuple[float, str]] = []
        for chunk in chunks:
            p_score = score_passage(query_tokens, normalized_query, chunk)
            if p_score <= 0.0:
                continue
            blended = 0.65 * p_score + 0.35 * min(1.0, max(0.0, doc_score))
            doc_candidates.append((blended, chunk))

        doc_candidates.sort(key=lambda pair: pair[0], reverse=True)
        for blended, chunk in doc_candidates[: max(1, max_per_doc)]:
            scored.append({
                "title": doc.get("title", ""),
                "url": doc.get("url", ""),
                "passage": chunk,
                "source": doc.get("domain", ""),
                "published_at": doc.get("published_at") or "",
                "score": round(blended, 6),
                "approx_tokens": estimate_tokens(chunk),
            })

    scored.sort(key=lambda item: item["score"], reverse=True)

    selected: list[dict] = []
    used_tokens = 0
    for item in scored:
        if len(selected) >= max(1, limit):
            break
        cost = item["approx_tokens"]
        if token_budget is not None and selected and used_tokens + cost > token_budget:
            continue
        selected.append(item)
        used_tokens += cost
    return selected
