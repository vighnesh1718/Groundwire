from __future__ import annotations

import math
import re
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime


def _parse_date(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        try:
            parsed = parsedate_to_datetime(value)
        except (TypeError, ValueError, OverflowError):
            return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def _tokens(value: str) -> list[str]:
    return re.findall(r"\w+", value.casefold(), flags=re.UNICODE)


def rank_candidates(query: str, candidates: list[dict], limit: int = 10) -> list[dict]:
    """Blend BM25 with transparent title, freshness, and content-quality signals."""
    if not candidates:
        return []

    query_tokens = set(_tokens(query))
    max_bm25 = max((max(0.0, item.get("bm25_score", 0.0)) for item in candidates), default=0.0)
    now = datetime.now(timezone.utc)
    ranked = []

    for item in candidates:
        title = item.get("title", "")
        body = item.get("text", "")
        title_tokens = set(_tokens(title))
        title_coverage = (
            len(query_tokens.intersection(title_tokens)) / len(query_tokens)
            if query_tokens else 0.0
        )
        bm25 = max(0.0, float(item.get("bm25_score", 0.0)))
        lexical = bm25 / max_bm25 if max_bm25 else 0.0
        phrase = 1.0 if query.casefold().strip() in title.casefold() else 0.0

        published = _parse_date(item.get("published_at"))
        if published:
            age_days = max(0.0, (now - published).total_seconds() / 86400.0)
            freshness = math.exp(-age_days / 365.0)
        else:
            freshness = 0.35

        content_quality = min(len(body) / 1600.0, 1.0)
        score = (
            0.70 * lexical
            + 0.16 * title_coverage
            + 0.05 * phrase
            + 0.05 * freshness
            + 0.04 * content_quality
        )

        snippet = " ".join((item.get("description") or body).split())
        if len(snippet) > 280:
            snippet = snippet[:277].rsplit(" ", 1)[0] + "..."
        item["snippet"] = snippet
        item["score"] = round(score, 6)
        item["ranking_signals"] = {
            "bm25_normalized": round(lexical, 4),
            "title_coverage": round(title_coverage, 4),
            "title_phrase": phrase,
            "freshness": round(freshness, 4),
            "content_quality": round(content_quality, 4),
        }
        ranked.append(item)

    ranked.sort(key=lambda item: item["score"], reverse=True)
    return ranked[:max(1, limit)]
