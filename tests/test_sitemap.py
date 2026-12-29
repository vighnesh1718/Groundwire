import asyncio

import httpx

from groundwire.crawler import sitemap as sitemap_mod
from groundwire.crawler.sitemap import (
    discover_sitemap_urls,
    extract_robots_sitemaps,
    parse_sitemap_xml,
)


def test_extract_robots_sitemaps_parses_directives():
    robots = """
    User-agent: *
    Disallow: /private/
    Sitemap: https://example.com/sitemap.xml # main
    sitemap: https://example.com/docs-sitemap.xml
    Sitemap: ftp://invalid.example.com/ignored.xml
    """
    assert extract_robots_sitemaps(robots) == [
        "https://example.com/sitemap.xml",
        "https://example.com/docs-sitemap.xml",
    ]


def test_parse_sitemap_xml_handles_namespaces_and_blocks_entities():
    urlset = """<?xml version="1.0" encoding="UTF-8"?>
    <urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">
      <url><loc>https://example.com/a</loc></url>
      <url><loc>/relative</loc></url>
    </urlset>"""
    pages, children = parse_sitemap_xml(urlset, base_url="https://example.com/sitemap.xml")
    assert pages == ["https://example.com/a", "https://example.com/relative"]
    assert children == []

    index_xml = """<sitemapindex xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">
      <sitemap><loc>https://example.com/child.xml</loc></sitemap>
    </sitemapindex>"""
    pages, children = parse_sitemap_xml(index_xml)
    assert pages == []
    assert children == ["https://example.com/child.xml"]

    malicious = """<!DOCTYPE foo [<!ENTITY xxe "boom">]><urlset><url><loc>&xxe;</loc></url></urlset>"""
    assert parse_sitemap_xml(malicious) == ([], [])


def test_discover_sitemap_urls_expands_index_and_filters_scope(monkeypatch):
    async def always_public(_url: str) -> bool:
        return True

    monkeypatch.setattr(sitemap_mod, "is_public_http_url", always_public)

    def handler(request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        if url == "https://example.com/sitemap.xml":
            return httpx.Response(
                200,
                headers={"content-type": "application/xml"},
                text="<sitemapindex><sitemap><loc>https://example.com/sub.xml</loc></sitemap></sitemapindex>",
            )
        if url == "https://example.com/sub.xml":
            return httpx.Response(
                200,
                headers={"content-type": "text/xml"},
                text=(
                    "<urlset>"
                    "<url><loc>https://example.com/docs/intro</loc></url>"
                    "<url><loc>https://other.test/ignored</loc></url>"
                    "<url><loc>https://docs.example.com/guide</loc></url>"
                    "</urlset>"
                ),
            )
        return httpx.Response(404)

    async def run():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            return await discover_sitemap_urls(
                client,
                ["https://example.com/sitemap.xml"],
                {"example.com"},
                include_subdomains=True,
                max_sitemaps=5,
                max_urls=10,
            )

    discovered = asyncio.run(run())
    assert discovered == [
        "https://example.com/docs/intro",
        "https://docs.example.com/guide",
    ]
