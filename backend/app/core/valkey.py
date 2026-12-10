"""
Valkey client factory.

Valkey is the BSD-licensed, protocol-compatible fork of Redis (ADR 0001), so the standard
`redis` client library talks to it unchanged. One pooled async client is created per
process and shared by the rate limiter, progress counters and locks. A command that meets
a dropped connection (Valkey restarted) reconnects and is retried `valkey_retry_attempts` times.
"""

from redis.asyncio import Redis
from redis.asyncio.retry import Retry
from redis.backoff import ExponentialBackoff
from redis.exceptions import ConnectionError, TimeoutError

from app.core.config import Settings


def create_valkey(settings: Settings) -> Redis:
    return Redis.from_url(
        settings.valkey_url,
        decode_responses=False,
        retry=Retry(ExponentialBackoff(), settings.valkey_retry_attempts),
        retry_on_error=[ConnectionError, TimeoutError],
    )
