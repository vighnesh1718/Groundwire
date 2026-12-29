from __future__ import annotations

import math
import re
from datetime import datetime, timezone

from groundwire.indexing.language import detect_language, query_wants_freshness
from groundwire.providers.dates import parse_published_date


def _parse_utc_date(value: str | None) -> datetime | None:
    parsed = parse_published_date(value)
    if parsed is None:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def _tokens(value: str) -> list[str]:
    return re.findall(r"\w+", value.casefold(), flags=re.UNICODE)


def _truncate_text(text: str, max_length: int) -> str:
    if len(text) <= max_length:
        return text
    cutoff = max(1, max_length - 3)
    trimmed = text[:cutoff]
    if " " in trimmed:
        trimmed = trimmed.rsplit(" ", 1)[0]
    return trimmed.rstrip(" ,;:-") + "..."


def build_snippet(
    query: str,
    body: str,
    description: str = "",
    max_length: int = 280,
) -> str:
    """Build a concise snippet centered on the strongest query-token passage."""
    clean_body = " ".join((body or "").split())
    clean_description = " ".join((description or "").split())
    query_tokens = set(_tokens(query))

    if clean_body and query_tokens:
        matches: list[tuple[int, int, str]] = []
        for match in re.finditer(r"\w+", clean_body, flags=re.UNICODE):
            token = match.group(0).casefold()
            if token in query_tokens:
                matches.append((match.start(), match.end(), token))

        if matches:
            budget = max(40, max_length - 6)
            best_score: tuple[int, int, int] | None = None
            best_span = (0, min(len(clean_body), budget))

            for idx, (start_pos, _, _) in enumerate(matches):
                window_end_limit = start_pos + budget
                distinct: set[str] = set()
                count = 0
                end_pos = start_pos
                for j in range(idx, len(matches)):
                    m_start, m_end, m_token = matches[j]
                    if m_end > window_end_limit:
                        break
                    distinct.add(m_token)
                    count += 1
                    end_pos = m_end

                score = (len(distinct), count, -start_pos)
                if best_score is None or score > best_score:
                    best_score = score
                    best_span = (start_pos, end_pos)

            match_start, match_end = best_span
            span_len = max(0, match_end - match_start)
            padding = max(0, (budget - span_len) // 2)
            raw_start = max(0, match_start - padding)
            raw_end = min(len(clean_body), raw_start + budget)
            if raw_end == len(clean_body):
                raw_start = max(0, raw_end - budget)

            if raw_start > 0:
                space_idx = clean_body.find(" ", raw_start, match_start)
                if space_idx != -1:
                    raw_start = space_idx + 1
            if raw_end < len(clean_body):
                space_idx = clean_body.rfind(" ", match_end, raw_end)
                if space_idx != -1:
                    raw_end = space_idx

            excerpt = clean_body[raw_start:raw_end].strip()
            prefix = "..." if raw_start > 0 else ""
            suffix = "..." if raw_end < len(clean_body) else ""
            return f"{prefix}{excerpt}{suffix}"

    fallback = clean_description or clean_body
    return _truncate_text(fallback, max_length)


def rank_candidates(
    query: str,
    candidates: list[dict],
    limit: int = 10,
    *,
    authority_scores: dict[str, float] | None = None,
    language: str | None = None,
) -> list[dict]:
    """Blend BM25 with title, freshness-routed recency, content-quality, and authority signals."""
    if not candidates:
        return []

    normalized_query = " ".join(query.casefold().split())
    query_tokens = set(_tokens(normalized_query))
    lang_filter = (language or "").strip().casefold() or None
    wants_freshness = query_wants_freshness(normalized_query)

    filtered_candidates = []
    for raw_item in candidates:
        doc_lang = str(raw_item.get("language") or "").strip().casefold() or detect_language(
            raw_item.get("text", "")
        )
        if lang_filter and doc_lang != lang_filter:
            continue
        filtered_candidates.append((raw_item, doc_lang))

    if not filtered_candidates:
        return []

    max_bm25 = max(
        (max(0.0, float(raw_item.get("bm25_score", 0.0))) for raw_item, _ in filtered_candidates),
        default=0.0,
    )
    use_authority = bool(
        authority_scores
        and any(
            float(authority_scores.get(raw_item.get("url", ""), 0.0)) > 0.0
            for raw_item, _ in filtered_candidates
        )
    )
    now = datetime.now(timezone.utc)
    ranked = []

    for raw_item, doc_lang in filtered_candidates:
        item = dict(raw_item)
        title = item.get("title", "")
        body = item.get("text", "")
        normalized_title = " ".join(title.casefold().split())
        title_tokens = set(_tokens(normalized_title))
        title_coverage = (
            len(query_tokens.intersection(title_tokens)) / len(query_tokens)
            if query_tokens else 0.0
        )
        bm25 = max(0.0, float(item.get("bm25_score", 0.0)))
        lexical = bm25 / max_bm25 if max_bm25 else 0.0
        phrase = 1.0 if normalized_query and normalized_query in normalized_title else 0.0

        published = _parse_utc_date(item.get("published_at"))
        if published:
            age_days = max(0.0, (now - published).total_seconds() / 86400.0)
            freshness = math.exp(-age_days / 365.0)
        else:
            freshness = 0.35

        content_quality = min(len(body) / 1600.0, 1.0)
        authority = min(1.0, max(0.0, float((authority_scores or {}).get(item.get("url", ""), 0.0))))
        if use_authority and wants_freshness:
            score = (
                0.54 * lexical
                + 0.13 * title_coverage
                + 0.04 * phrase
                + 0.16 * freshness
                + 0.03 * content_quality
                + 0.10 * authority
            )
        elif use_authority:
            score = (
                0.64 * lexical
                + 0.14 * title_coverage
                + 0.05 * phrase
                + 0.04 * freshness
                + 0.03 * content_quality
                + 0.10 * authority
            )
        elif wants_freshness:
            score = (
                0.59 * lexical
                + 0.15 * title_coverage
                + 0.05 * phrase
                + 0.18 * freshness
                + 0.03 * content_quality
            )
        else:
            score = (
                0.70 * lexical
                + 0.16 * title_coverage
                + 0.05 * phrase
                + 0.05 * freshness
                + 0.04 * content_quality
            )

        item["language"] = doc_lang
        item["snippet"] = build_snippet(query, body, item.get("description") or "")
        item["score"] = round(score, 6)
        item["ranking_signals"] = {
            "bm25_normalized": round(lexical, 4),
            "title_coverage": round(title_coverage, 4),
            "title_phrase": phrase,
            "freshness": round(freshness, 4),
            "freshness_boosted": wants_freshness,
            "content_quality": round(content_quality, 4),
            "authority": round(authority, 4),
        }
        ranked.append(item)

    ranked.sort(key=lambda item: item["score"], reverse=True)
    return ranked[:max(1, limit)]
