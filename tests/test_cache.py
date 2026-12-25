import time

from groundwire.cache import TTLCache


def test_cache_returns_stored_value():
    cache = TTLCache(ttl_seconds=10, max_items=2)
    cache.set("key", {"value": 42})
    assert cache.get("key") == {"value": 42}


def test_cache_expires_entries():
    cache = TTLCache(ttl_seconds=0, max_items=2)
    cache.set("key", "value")
    time.sleep(0.001)
    assert cache.get("key") is None


def test_cache_evicts_least_recently_used_item():
    cache = TTLCache(ttl_seconds=10, max_items=2)
    cache.set("first", 1)
    cache.set("second", 2)
    assert cache.get("first") == 1
    cache.set("third", 3)
    assert cache.get("second") is None
    assert cache.get("first") == 1
    assert cache.get("third") == 3
