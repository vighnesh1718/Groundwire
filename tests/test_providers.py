from groundwire.providers.exa import ExaProvider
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



def test_exa_provider_normalizes_highlights_and_publication_date():
    results = ExaProvider.parse_results(
        {
            "results": [
                {
                    "title": "Exa result",
                    "url": "https://example.com/exa",
                    "highlights": ["First useful passage.", "Second passage."],
                    "publishedDate": "2026-12-22T00:00:00.000Z",
                }
            ]
        },
        5,
    )

    assert len(results) == 1
    assert results[0].snippet == "First useful passage. Second passage."
    assert results[0].published_at is not None
    assert results[0].source == "example.com"



def test_tavily_provider_parses_rfc_style_publication_date():
    results = TavilyProvider.parse_results(
        {
            "results": [
                {
                    "title": "Dated result",
                    "url": "https://example.com/date",
                    "content": "A dated result",
                    "published_date": "Tue, 11 Mar 2025 17:00:00 GMT",
                }
            ]
        },
        1,
    )
    assert results[0].published_at.year == 2025
    assert results[0].published_at.month == 3
