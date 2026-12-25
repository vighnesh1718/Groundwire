from __future__ import annotations

import asyncio
import ipaddress
import socket
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit


TRACKING_KEYS = {"fbclid", "gclid", "dclid", "mc_cid", "mc_eid"}


def normalize_url(url: str) -> str | None:
    """Normalize an HTTP(S) URL and strip fragments and common tracking parameters."""
    try:
        parts = urlsplit(url.strip())
        if parts.scheme.lower() not in {"http", "https"}:
            return None
        if not parts.hostname or parts.username or parts.password:
            return None
        host = parts.hostname.encode("idna").decode("ascii").lower()
        port = parts.port
    except (ValueError, UnicodeError):
        return None

    host_clean = host.rstrip(".")
    if host_clean in {"localhost", "localhost.localdomain"} or host_clean.endswith(".localhost"):
        return None

    netloc = f"[{host}]" if ":" in host else host
    if port and not ((parts.scheme.lower() == "http" and port == 80) or
                     (parts.scheme.lower() == "https" and port == 443)):
        netloc = f"{netloc}:{port}"

    query_pairs = []
    for key, value in parse_qsl(parts.query, keep_blank_values=True):
        if key.casefold().startswith("utm_") or key.casefold() in TRACKING_KEYS:
            continue
        query_pairs.append((key, value))
    query = urlencode(sorted(query_pairs))
    return urlunsplit((parts.scheme.lower(), netloc, parts.path or "/", query, ""))


async def is_public_http_url(url: str) -> bool:
    """Reject loopback/private/reserved destinations before the crawler connects."""
    normalized = normalize_url(url)
    if not normalized:
        return False

    parts = urlsplit(normalized)
    host = parts.hostname or ""
    try:
        return ipaddress.ip_address(host).is_global
    except ValueError:
        pass

    if host.rstrip(".").endswith((".local", ".internal", ".home", ".lan")):
        return False

    port = parts.port or (443 if parts.scheme == "https" else 80)
    try:
        records = await asyncio.to_thread(
            socket.getaddrinfo, host, port, type=socket.SOCK_STREAM
        )
    except OSError:
        return False

    addresses = {record[4][0].split("%", 1)[0] for record in records}
    if not addresses:
        return False
    try:
        return all(ipaddress.ip_address(address).is_global for address in addresses)
    except ValueError:
        return False


def host_is_allowed(host: str, allowed_domains: set[str], include_subdomains: bool = True) -> bool:
    candidate = host.casefold().rstrip(".")
    for allowed in allowed_domains:
        domain = allowed.casefold().rstrip(".")
        if candidate == domain:
            return True
        if include_subdomains and candidate.endswith("." + domain):
            return True
    return False
