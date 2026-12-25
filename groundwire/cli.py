from __future__ import annotations

import argparse
import asyncio
import json
import logging

from groundwire.config import settings
from groundwire.crawler.engine import Crawler, CrawlConfig
from groundwire.crawler.frontier import SQLiteFrontier
from groundwire.indexing.store import TantivyIndexStore
from groundwire.local_search import LocalSearchProvider


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="groundwire",
        description="Crawl public websites, build your own local index, and search it.",
    )
    commands = parser.add_subparsers(dest="command", required=True)
    crawl = commands.add_parser("crawl", help="Crawl seed websites into the local index")
    crawl.add_argument("seeds", nargs="+")
    crawl.add_argument("--max-pages", type=int, default=100)
    crawl.add_argument("--max-depth", type=int, default=2)
    crawl.add_argument("--delay", type=float, default=2.0)
    crawl.add_argument("--timeout", type=float, default=settings.groundwire_request_timeout)
    crawl.add_argument("--max-bytes", type=int, default=2_000_000)
    crawl.add_argument("--exact-hosts-only", action="store_true")
    crawl.add_argument("--commit-every", type=int, default=25)
    crawl.add_argument("--recrawl", action="store_true", help="Re-queue completed URLs for conditional recrawling")
    crawl.add_argument("--index-path", default=settings.groundwire_index_path)
    crawl.add_argument("--state-path", default=settings.groundwire_crawl_db_path)

    search = commands.add_parser("search", help="Search the local Groundwire index")
    search.add_argument("query", nargs="+")
    search.add_argument("--limit", type=int, default=10)
    search.add_argument("--index-path", default=settings.groundwire_index_path)

    stats = commands.add_parser("stats", help="Show index and crawler counts")
    stats.add_argument("--index-path", default=settings.groundwire_index_path)
    stats.add_argument("--state-path", default=settings.groundwire_crawl_db_path)
    return parser


async def _run_crawl(args) -> None:
    index = TantivyIndexStore(args.index_path)
    frontier = SQLiteFrontier(args.state_path)
    config = CrawlConfig(
        max_pages=max(1, args.max_pages),
        max_depth=max(0, args.max_depth),
        delay_seconds=max(0.0, args.delay),
        request_timeout=args.timeout,
        max_bytes_per_page=max(1024, args.max_bytes),
        user_agent=settings.groundwire_crawler_user_agent,
        include_subdomains=not args.exact_hosts_only,
        commit_every=max(1, args.commit_every),
        recrawl=args.recrawl,
    )
    try:
        crawler = Crawler(index, frontier, config)
        print(json.dumps(await crawler.crawl(args.seeds), indent=2))
    finally:
        frontier.close()


def main() -> None:
    logging.basicConfig(level=logging.INFO)
    logging.getLogger("httpx").setLevel(logging.WARNING)
    logging.getLogger("httpcore").setLevel(logging.WARNING)
    args = _parser().parse_args()
    if args.command == "crawl":
        asyncio.run(_run_crawl(args))
    elif args.command == "search":
        provider = LocalSearchProvider(args.index_path)
        results = provider.index.search(" ".join(args.query), limit=max(1, min(args.limit, 50)))
        print(json.dumps([item.model_dump(mode="json") for item in results], indent=2))
    elif args.command == "stats":
        provider = LocalSearchProvider(args.index_path)
        frontier = SQLiteFrontier(args.state_path)
        try:
            print(json.dumps({"index": provider.stats(), "crawler": frontier.stats()}, indent=2))
        finally:
            frontier.close()


if __name__ == "__main__":
    main()
