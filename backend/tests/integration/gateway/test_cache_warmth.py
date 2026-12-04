"""The Valkey warmth marker is shared by every instance and expires with the provider's cache."""

import asyncio

import pytest

from app.core.container import Container
from app.modules.gateway.plugins.cache_warmth import ValkeyCacheWarmth

pytestmark = [pytest.mark.integration, pytest.mark.gateway]


async def test_two_instances_share_one_marker_that_expires(container: Container) -> None:
    first, second = ValkeyCacheWarmth(container.valkey), ValkeyCacheWarmth(container.valkey)
    assert not await second.is_warm("prefix")
    await first.mark("prefix", 1)
    assert await second.is_warm("prefix")
    await asyncio.sleep(1.2)
    assert not await second.is_warm("prefix")
