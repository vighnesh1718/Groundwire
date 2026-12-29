"""Polite, scope-limited web crawling and extraction."""

from groundwire.crawler.backend import FrontierBackend, partition_host
from groundwire.crawler.engine import Crawler, CrawlConfig

__all__ = ["CrawlConfig", "Crawler", "FrontierBackend", "partition_host"]
