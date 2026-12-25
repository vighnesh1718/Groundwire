from groundwire.providers.google import GoogleProvider
from groundwire.providers.tavily import TavilyProvider


def test_google_provider_normalizes_results_and_caps_at_ten():
    payload = {
        "items": [
            {
                "title": f"Result {index}",
                "link": f"https://example.com/{index}",
                "snippet": "A useful snippet",
                "displayLink": "example.com",
            }
            for index in range(1, 13)
        ]
    }
    results = GoogleProvider.parse_results(payload, 20)

    assert len(results) == 10
    assert results[0].rank == 1
    assert results[0].source == "example.com"
    assert str(results[0].url) == "https://example.com/1"


def test_google_provider_skips_incomplete_items():
    results = GoogleProvider.parse_results(
        {"items": [{"title": "Missing URL"}, {"link": "https://example.com"}]},
        5,
    )
    assert results == []


def test_tavily_provider_normalizes_score_and_date():
    results = TavilyProvider.parse_results(
        {
            "results": [
                {
                    "title": "Tavily result",
                    "url": "https://example.com/article",
                    "content": "Relevant content",
                    "score": 0.91,
                    "published_date": "2026-12-20",
                }
            ]
        },
        5,
    )

    assert len(results) == 1
    assert results[0].score == 0.91
    assert results[0].published_at is not None
    assert results[0].source == "example.com"
