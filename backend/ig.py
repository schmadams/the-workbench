"""IG access for the Book page, until the ledger exists (phase 5): one shared client, and short-lived caching.

The website may ask for the same numbers many times a minute; IG's demo allowance is tight (20 requests a minute), so
each answer is kept for CACHE_SECONDS. Read-only: nothing here can place or change an order.
"""

import threading
import time
from collections.abc import Callable
from typing import Any

from fxdesk.functions.client import IGClient

from backend.database import settings

CACHE_SECONDS = 60

_lock = threading.Lock()
_client: IGClient | None = None
_cache: dict[str, tuple[float, Any]] = {}


def client() -> IGClient:
    global _client
    if _client is None:
        _client = IGClient(settings())
    return _client


def cached(key: str, fetch: Callable[[IGClient], Any]) -> Any:
    """fetch(client)'s answer, reused for CACHE_SECONDS. One IG call at a time, since the client keeps session state."""
    with _lock:
        stored = _cache.get(key)
        if stored and time.monotonic() - stored[0] < CACHE_SECONDS:
            return stored[1]
        value = fetch(client())
        _cache[key] = (time.monotonic(), value)
        return value


def clear_cache() -> None:
    with _lock:
        _cache.clear()
