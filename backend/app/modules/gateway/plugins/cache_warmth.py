"""
Cache-warmth markers (ADR 0042): "this prompt prefix is in the provider's cache until about now + TTL".

`ValkeyCacheWarmth` keeps one marker per prefix key in Valkey with an expiry equal to the cache lifetime, so every
worker and request sees the same marker and it disappears when the provider's cache does. `MemoryCacheWarmth` is the
same contract inside one process, for a gateway built without Valkey (it cannot be shared between workers).
"""

import time
from typing import Protocol

from redis.asyncio import Redis

KEY_PREFIX = "gateway:cache-warm:"


class CacheWarmth(Protocol):
    async def mark(self, prefix_key: str, ttl_s: int) -> None: ...

    async def is_warm(self, prefix_key: str) -> bool: ...


class ValkeyCacheWarmth:
    def __init__(self, valkey: Redis) -> None:
        self._valkey = valkey

    async def mark(self, prefix_key: str, ttl_s: int) -> None:
        await self._valkey.set(KEY_PREFIX + prefix_key, "1", ex=max(ttl_s, 1))

    async def is_warm(self, prefix_key: str) -> bool:
        return bool(await self._valkey.exists(KEY_PREFIX + prefix_key))


class MemoryCacheWarmth:
    def __init__(self) -> None:
        self._until: dict[str, float] = {}

    async def mark(self, prefix_key: str, ttl_s: int) -> None:
        self._until[prefix_key] = time.monotonic() + max(ttl_s, 1)

    async def is_warm(self, prefix_key: str) -> bool:
        return self._until.get(prefix_key, 0.0) > time.monotonic()
