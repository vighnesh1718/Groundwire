from groundwire.crawler.url_policy import host_is_allowed, is_public_http_url, normalize_url


def test_normalize_url_removes_fragment_and_tracking_parameters():
    normalized = normalize_url(
        "HTTPS://Example.COM:443/docs/page?utm_source=newsletter&b=2&a=1#section"
    )
    assert normalized == "https://example.com/docs/page?a=1&b=2"


def test_normalize_url_rejects_unsafe_schemes_and_credentials():
    assert normalize_url("file:///etc/passwd") is None
    assert normalize_url("https://user:pass@example.com/") is None
    assert normalize_url("http://localhost/admin") is None
    assert normalize_url("http://localhost./admin") is None


def test_host_scope_does_not_match_lookalike_domains():
    allowed = {"example.com"}
    assert host_is_allowed("docs.example.com", allowed)
    assert host_is_allowed("example.com", allowed)
    assert not host_is_allowed("example.com.attacker.test", allowed)


def test_private_ip_urls_are_rejected():
    import asyncio
    assert asyncio.run(is_public_http_url("http://127.0.0.1/")) is False
    assert asyncio.run(is_public_http_url("http://169.254.169.254/latest/")) is False
