from __future__ import annotations

import argparse
import asyncio
import json
import logging
import sys
import tempfile
from pathlib import Path

from groundwire.config import settings
from groundwire.crawler.engine import CrawlConfig, Crawler
from groundwire.crawler.frontier import SQLiteFrontier
from groundwire.indexing.evaluation import evaluate_search, load_eval_cases
from groundwire.indexing.hybrid import EmbeddingStore, OllamaEmbedder
from groundwire.indexing.sharded import ShardedIndexStore
from groundwire.indexing.store import TantivyIndexStore
from groundwire.local_search import LocalSearchProvider
from groundwire.mcp_server import GroundwireMCPServer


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
    crawl.add_argument("--concurrency", type=int, default=1, help="Concurrent async crawl workers across hosts")
    crawl.add_argument("--recrawl", action="store_true", help="Re-queue all completed URLs for conditional recrawling")
    crawl.add_argument("--recrawl-due", action="store_true", help="Re-queue only completed URLs due for recrawl")
    crawl.add_argument("--use-sitemaps", action="store_true", help="Discover pages via robots.txt Sitemap directives or /sitemap.xml")
    crawl.add_argument("--max-sitemaps", type=int, default=10)
    crawl.add_argument("--max-retries", type=int, default=2, help="Retries with exponential backoff for transient HTTP/network errors")
    crawl.add_argument("--retry-dead", action="store_true", help="Re-queue previously dead-lettered URLs")
    crawl.add_argument("--shards", type=int, default=settings.groundwire_index_shards, help="Number of Tantivy index shards")
    crawl.add_argument("--stem-language", default=settings.groundwire_stem_language, help="Optional Tantivy stemmer language for new indexes (e.g. en, es, fr)")
    crawl.add_argument("--worker-id", type=int, default=0, help="Host-partition worker ID (0..num-workers-1)")
    crawl.add_argument("--num-workers", type=int, default=1, help="Total partitioned crawl workers")
    crawl.add_argument("--index-path", default=settings.groundwire_index_path)
    crawl.add_argument("--state-path", default=settings.groundwire_crawl_db_path)

    search = commands.add_parser("search", help="Search the local Groundwire index")
    search.add_argument("query", nargs="+")
    search.add_argument("--limit", type=int, default=10)
    search.add_argument("--passages", action="store_true", help="Return chunked passages for LLM grounding")
    search.add_argument("--max-chars", type=int, default=600)
    search.add_argument("--token-budget", type=int, default=None)
    search.add_argument("--lang", default=None, help="Filter results by ISO language code (e.g. en, es)")
    search.add_argument("--index-path", default=settings.groundwire_index_path)
    search.add_argument("--state-path", default=settings.groundwire_crawl_db_path)
    search.add_argument("--embed-db-path", default=settings.groundwire_embed_db_path)
    search.add_argument("--embed-model", default=settings.groundwire_embed_model)
    search.add_argument("--ollama-url", default=settings.groundwire_ollama_url)

    stats = commands.add_parser("stats", help="Show index and crawler counts")
    stats.add_argument("--index-path", default=settings.groundwire_index_path)
    stats.add_argument("--state-path", default=settings.groundwire_crawl_db_path)

    mcp = commands.add_parser("mcp", help="Run Groundwire as a stdio MCP server for AI agents")
    mcp.add_argument("--index-path", default=settings.groundwire_index_path)
    mcp.add_argument("--state-path", default=settings.groundwire_crawl_db_path)

    eval_cmd = commands.add_parser("eval", help="Evaluate ranking quality (MRR and NDCG@k) on a JSONL dataset")
    eval_cmd.add_argument("dataset", help="Path to JSONL evaluation file")
    eval_cmd.add_argument("--corpus", default=None, help="Optional JSONL corpus indexed into a temporary Tantivy directory")
    eval_cmd.add_argument("--k", type=int, default=10)
    eval_cmd.add_argument("--index-path", default=settings.groundwire_index_path)
    eval_cmd.add_argument("--state-path", default=settings.groundwire_crawl_db_path)

    embed = commands.add_parser("embed", help="Generate optional Ollama embeddings for hybrid search")
    embed.add_argument("--model", default=settings.groundwire_embed_model or "nomic-embed-text")
    embed.add_argument("--ollama-url", default=settings.groundwire_ollama_url)
    embed.add_argument("--batch-size", type=int, default=16)
    embed.add_argument("--index-path", default=settings.groundwire_index_path)
    embed.add_argument("--embed-db-path", default=settings.groundwire_embed_db_path)

    suggest = commands.add_parser("suggest", help="Suggest autocomplete query completions from the local index")
    suggest.add_argument("prefix", nargs="+")
    suggest.add_argument("--limit", type=int, default=8)
    suggest.add_argument("--index-path", default=settings.groundwire_index_path)

    optimize = commands.add_parser("optimize", help="Merge Tantivy segments and garbage-collect obsolete index files")
    optimize.add_argument("--shards", type=int, default=settings.groundwire_index_shards)
    optimize.add_argument("--index-path", default=settings.groundwire_index_path)

    dead = commands.add_parser("dead-letters", help="List URLs that exhausted crawler retries")
    dead.add_argument("--limit", type=int, default=50)
    dead.add_argument("--state-path", default=settings.groundwire_crawl_db_path)

    return parser


async def _run_crawl(args) -> None:
    if args.shards > 1:
        index = ShardedIndexStore(args.index_path, num_shards=args.shards, stem_language=args.stem_language)
    else:
        index = TantivyIndexStore(args.index_path, stem_language=args.stem_language)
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
        concurrency=max(1, args.concurrency),
        recrawl=args.recrawl,
        recrawl_due_only=args.recrawl_due,
        use_sitemaps=args.use_sitemaps,
        max_sitemaps=max(1, args.max_sitemaps),
        max_retries=max(0, args.max_retries),
        retry_dead=args.retry_dead,
        worker_id=max(0, args.worker_id),
        num_workers=max(1, args.num_workers),
    )
    try:
        crawler = Crawler(index, frontier, config)
        print(json.dumps(await crawler.crawl(args.seeds), indent=2))
    finally:
        frontier.close()


async def _run_embed(args) -> dict:
    index = TantivyIndexStore(args.index_path)
    store = EmbeddingStore(args.embed_db_path)
    embedder = OllamaEmbedder(args.model, base_url=args.ollama_url)
    try:
        docs = index.iter_documents()
        pending = [
            doc for doc in docs
            if doc["url"] and doc["content_hash"] != store.get_content_hash(doc["url"], args.model)
        ]
        batch_size = max(1, int(args.batch_size))
        embedded = 0
        for offset in range(0, len(pending), batch_size):
            batch = pending[offset : offset + batch_size]
            inputs = [f"{doc['title']}\n\n{doc['text'][:4000]}" for doc in batch]
            vectors = await embedder.embed(inputs)
            rows = [
                (doc["url"], args.model, doc["content_hash"], vec)
                for doc, vec in zip(batch, vectors)
            ]
            embedded += store.upsert_many(rows)
        return {
            "model": args.model,
            "total_documents": len(docs),
            "embedded": embedded,
            "skipped_unchanged": len(docs) - len(pending),
            "stored_embeddings": store.count(args.model),
            "embed_db_path": str(args.embed_db_path),
        }
    finally:
        store.close()


def main() -> None:
    logging.basicConfig(level=logging.INFO)
    logging.getLogger("httpx").setLevel(logging.WARNING)
    logging.getLogger("httpcore").setLevel(logging.WARNING)
    args = _parser().parse_args()
    if args.command == "crawl":
        asyncio.run(_run_crawl(args))
    elif args.command == "search":
        provider = LocalSearchProvider(
            args.index_path,
            state_path=args.state_path,
            embed_db_path=args.embed_db_path,
            embed_model=args.embed_model,
            ollama_url=args.ollama_url,
        )
        query_text = " ".join(args.query)
        clamped_limit = max(1, min(args.limit, 50))
        if args.passages:
            results = asyncio.run(
                provider.search_passages(
                    query_text,
                    limit=clamped_limit,
                    max_chars=max(120, args.max_chars),
                    token_budget=args.token_budget,
                    language=args.lang,
                )
            )
        else:
            results = asyncio.run(
                provider.search(query_text, limit=clamped_limit, language=args.lang)
            )
        print(json.dumps([item.model_dump(mode="json") for item in results], indent=2))
    elif args.command == "stats":
        provider = LocalSearchProvider(args.index_path, state_path=args.state_path)
        frontier = SQLiteFrontier(args.state_path)
        try:
            print(json.dumps({"index": provider.stats(), "crawler": frontier.stats()}, indent=2))
        finally:
            frontier.close()
    elif args.command == "mcp":
        # Keep stdout strictly reserved for JSON-RPC messages.
        logging.getLogger().handlers.clear()
        logging.basicConfig(level=logging.WARNING, stream=sys.stderr)
        server = GroundwireMCPServer(args.index_path, args.state_path)
        server.serve_stdio()
    elif args.command == "eval":
        cases = load_eval_cases(args.dataset)
        if args.corpus:
            docs = [
                json.loads(line)
                for line in Path(args.corpus).read_text(encoding="utf-8").splitlines()
                if line.strip() and not line.strip().startswith("#")
            ]
            with tempfile.TemporaryDirectory() as tmpdir:
                temp_store = TantivyIndexStore(Path(tmpdir) / "index")
                temp_store.upsert_documents(docs, commit=True)
                report = evaluate_search(
                    lambda q, k: [str(item.url) for item in temp_store.search(q, limit=k)],
                    cases,
                    k=max(1, args.k),
                )
        else:
            provider = LocalSearchProvider(args.index_path, state_path=args.state_path)
            report = evaluate_search(
                lambda q, k: [
                    str(item.url)
                    for item in provider.index.search(
                        q,
                        limit=k,
                        authority_scores=provider._load_authority_scores(),
                    )
                ],
                cases,
                k=max(1, args.k),
            )
        print(json.dumps(report, indent=2))
    elif args.command == "embed":
        print(json.dumps(asyncio.run(_run_embed(args)), indent=2))
    elif args.command == "suggest":
        provider = LocalSearchProvider(args.index_path)
        print(json.dumps(provider.suggest(" ".join(args.prefix), limit=max(1, min(args.limit, 20))), indent=2))
    elif args.command == "optimize":
        store = (
            ShardedIndexStore(args.index_path, num_shards=args.shards)
            if args.shards > 1
            else TantivyIndexStore(args.index_path)
        )
        print(json.dumps(store.optimize(), indent=2))
    elif args.command == "dead-letters":
        frontier = SQLiteFrontier(args.state_path)
        try:
            print(json.dumps(frontier.dead_letters(limit=max(1, args.limit)), indent=2))
        finally:
            frontier.close()


if __name__ == "__main__":
    main()
