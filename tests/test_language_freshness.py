from groundwire.indexing.language import detect_language, query_wants_freshness
from groundwire.indexing.ranking import rank_candidates


def test_detect_language_covers_scripts_and_latin_stopwords():
    assert detect_language("This is a guide to the search engine and the local index for developers.") == "en"
    assert detect_language("Esta es una guía en español para el motor de búsqueda con índice local.") == "es"
    assert detect_language("Ceci est un guide pour le moteur de recherche avec des documents locaux.") == "fr"
    assert detect_language("यह एक स्थानीय खोज इंजन के लिए हिंदी मार्गदर्शिका है।") == "hi"
    assert detect_language("これはローカル検索エンジンの日本語ガイドです。") == "ja"
    assert detect_language("ok") == "unknown"


def test_query_wants_freshness_matches_recency_terms():
    assert query_wants_freshness("latest python release notes") is True
    assert query_wants_freshness("Groundwire updates 2026") is True
    assert query_wants_freshness("inverted index architecture") is False
    assert query_wants_freshness("renew subscription") is False


def test_freshness_routing_promotes_recent_doc_when_query_is_time_sensitive():
    candidates = [
        {
            "url": "https://example.com/old",
            "title": "Groundwire Release Notes",
            "text": "Groundwire release notes covering prototype search endpoints.",
            "bm25_score": 10.0,
            "published_at": "2023-01-01T00:00:00Z",
        },
        {
            "url": "https://example.com/new",
            "title": "Groundwire Release Notes",
            "text": "Groundwire release notes covering MCP server and hybrid search.",
            "bm25_score": 9.8,
            "published_at": "2026-12-28T00:00:00Z",
        },
    ]
    ranked = rank_candidates("latest Groundwire release notes", candidates)
    assert ranked[0]["url"] == "https://example.com/new"
    assert ranked[0]["ranking_signals"]["freshness_boosted"] is True

    filtered = rank_candidates(
        "search",
        [
            {
                "url": "https://example.com/en",
                "title": "Search",
                "text": "This is the English guide for local search engines.",
                "bm25_score": 5.0,
            },
            {
                "url": "https://example.com/es",
                "title": "Búsqueda",
                "text": "Esta es la guía en español para el motor de búsqueda.",
                "bm25_score": 5.0,
            },
        ],
        language="es",
    )
    assert [item["url"] for item in filtered] == ["https://example.com/es"]
