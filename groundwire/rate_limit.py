import time
from collections import defaultdict, deque


class SlidingWindowRateLimiter:
    """Small process-local sliding-window limiter."""

    def __init__(self, requests_per_minute: int, window_seconds: int = 60):
        self.limit = max(0, requests_per_minute)
        self.window_seconds = max(1, window_seconds)
        self._requests = defaultdict(deque)

    def allow(self, client_key: str, now: float | None = None) -> tuple[bool, int]:
        """Return (allowed, retry_after_seconds). A zero limit disables limiting."""
        if self.limit == 0:
            return True, 0

        current = time.monotonic() if now is None else now
        queue = self._requests[client_key]
        cutoff = current - self.window_seconds
        while queue and queue[0] <= cutoff:
            queue.popleft()

        if len(queue) >= self.limit:
            retry_after = max(1, int(self.window_seconds - (current - queue[0]) + 0.999))
            return False, retry_after

        queue.append(current)
        return True, 0
