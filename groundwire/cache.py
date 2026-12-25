import time
from collections import OrderedDict
from typing import Any


class TTLCache:
    """Small process-local LRU cache with time-to-live expiration."""

    def __init__(self, ttl_seconds: int = 60, max_items: int = 256):
        self.ttl_seconds = max(0, ttl_seconds)
        self.max_items = max(1, max_items)
        self._items: OrderedDict[str, tuple[float, Any]] = OrderedDict()

    def get(self, key: str):
        item = self._items.get(key)
        if item is None:
            return None
        expires_at, value = item
        if expires_at <= time.monotonic():
            self._items.pop(key, None)
            return None
        self._items.move_to_end(key)
        return value

    def set(self, key: str, value: Any):
        self._items[key] = (time.monotonic() + self.ttl_seconds, value)
        self._items.move_to_end(key)
        while len(self._items) > self.max_items:
            self._items.popitem(last=False)

    def clear(self) -> None:
        self._items.clear()
