from groundwire.rate_limit import SlidingWindowRateLimiter


def test_rate_limiter_allows_up_to_limit():
    limiter = SlidingWindowRateLimiter(requests_per_minute=2)
    assert limiter.allow("client", now=100) == (True, 0)
    assert limiter.allow("client", now=101) == (True, 0)
    allowed, retry_after = limiter.allow("client", now=102)
    assert allowed is False
    assert retry_after > 0


def test_rate_limiter_releases_capacity_after_window():
    limiter = SlidingWindowRateLimiter(requests_per_minute=1, window_seconds=10)
    assert limiter.allow("client", now=100) == (True, 0)
    assert limiter.allow("client", now=111) == (True, 0)


def test_zero_rate_limit_disables_limiting():
    limiter = SlidingWindowRateLimiter(requests_per_minute=0)
    assert limiter.allow("client", now=100) == (True, 0)
