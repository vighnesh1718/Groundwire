from groundwire.indexing.ranking import build_snippet, rank_candidates


def test_ranking_prefers_title_match_when_bm25_is_close():
    candidates = [
        {
            "title": "How a web crawler works",
            "text": "A long article about discovering and downloading pages. " * 20,
            "bm25_score": 10.0,
            "published_at": "",
        },
        {
            "title": "Web crawler architecture and design",
            "text": "A long article about discovering and downloading pages. " * 20,
            "bm25_score": 9.8,
            "published_at": "",
        },
    ]
    ranked = rank_candidates("web crawler architecture", candidates)
    assert ranked[0]["title"] == "Web crawler architecture and design"
    assert 0 < ranked[0]["score"] <= 1.0
    assert "score" not in candidates[0]


def test_ranking_returns_empty_for_no_candidates():
    assert rank_candidates("anything", []) == []


def test_build_snippet_centers_on_query_passage():
    intro = "Introductory background paragraph with unrelated setup details. " * 10
    target = "Groundwire stores inverted postings lists inside Tantivy segments for fast retrieval."
    outro = " Concluding remarks about deployment and documentation." * 6
    snippet = build_snippet("Tantivy segments retrieval", intro + target + outro, description="Generic summary.")
    assert "Tantivy segments" in snippet
    assert snippet.startswith("...")
    assert len(snippet) <= 280


def test_build_snippet_falls_back_to_description_when_no_body_match():
    snippet = build_snippet("quantum", "Completely unrelated text body.", description="A concise page description.")
    assert snippet == "A concise page description."


def test_ranking_collapses_phrase_whitespace_and_guards_empty_query():
    candidate = {
        "title": "Asyncio Task Groups",
        "text": "Python documentation for structured concurrency.",
        "bm25_score": 5.0,
        "published_at": "invalid-date",
    }
    matched = rank_candidates("asyncio   task  groups", [candidate])
    assert matched[0]["ranking_signals"]["title_phrase"] == 1.0

    empty = rank_candidates("   ", [candidate])
    assert empty[0]["ranking_signals"]["title_phrase"] == 0.0
