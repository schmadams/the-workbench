"""Sliding-window rate limiter for IG requests.

IG enforces per-minute allowances per API key and per account, and demo limits
are lower than live, so the defaults sit well under the published live figures.
"""

import time
from collections import deque
from collections.abc import Callable


class SlidingWindowLimiter:
    def __init__(self, max_requests: int, window_seconds: float = 60.0, clock: Callable[[], float] = time.monotonic, sleep: Callable[[float], None] = time.sleep):
        self.max_requests = max_requests
        self.window_seconds = window_seconds
        self.clock = clock
        self.sleep = sleep
        self.request_times: deque[float] = deque()

    def acquire(self) -> None:
        while True:
            now = self.clock()
            # forget requests that have left the window
            while self.request_times and now - self.request_times[0] >= self.window_seconds:
                self.request_times.popleft()
            if len(self.request_times) < self.max_requests:
                self.request_times.append(now)
                return
            self.sleep(max(self.window_seconds - (now - self.request_times[0]), 0.05))


class IGRateLimits:
    """Separate budgets for order requests and everything else."""

    def __init__(self, trading_per_minute: int = 20, non_trading_per_minute: int = 20, clock: Callable[[], float] = time.monotonic, sleep: Callable[[float], None] = time.sleep):
        self.trading = SlidingWindowLimiter(trading_per_minute, clock=clock, sleep=sleep)
        self.non_trading = SlidingWindowLimiter(non_trading_per_minute, clock=clock, sleep=sleep)