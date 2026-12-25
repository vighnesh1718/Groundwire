from groundwire.indexing.ranking import rank_candidates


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


def test_ranking_returns_empty_for_no_candidates():
    assert rank_candidates("anything", []) == []
