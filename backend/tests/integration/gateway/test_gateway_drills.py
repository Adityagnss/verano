"""
Failure drill for the gateway: a 429 storm cuts the adaptive rate of a credential, and answered calls raise it
step by step back to its ceiling. Waits run on a fake clock, so the drill never really sleeps.
"""

import math
import uuid
from dataclasses import dataclass, field

import httpx
import pytest

from app.core.config import Settings
from app.core.container import Container
from app.core.errors import RateLimited
from app.modules.gateway.plugins.rate_limiter import ValkeyRateLimiter
from app.modules.gateway.schemas import CallContext, CallPurpose, Message
from app.modules.gateway.service import GatewayService, adaptive_policy
from app.modules.registry.service import RegistryService
from tests.helpers import Session, add_credential

pytestmark = [pytest.mark.integration, pytest.mark.gateway]


@dataclass
class FakeClock:
    now_s: float = 1_000_000.0
    sleeps: list[float] = field(default_factory=list)

    async def sleep(self, seconds: float) -> None:
        self.sleeps.append(round(seconds, 3))
        self.now_s += seconds

    def now_ms(self) -> float:
        return self.now_s * 1000


async def test_a_429_storm_cuts_the_rate_and_answered_calls_bring_it_back_to_the_ceiling(
    client: httpx.AsyncClient, session: Session, container: Container, settings: Settings
) -> None:
    credential_id = uuid.UUID((await add_credential(client, session, "mock"))["id"])
    clock = FakeClock()
    limiter = ValkeyRateLimiter(
        container.valkey,
        adaptive_policy(settings),
        settings.rate_limit_acquire_timeout_s,
        settings.rate_limit_state_ttl_s,
        sleep=clock.sleep,
        now_ms=clock.now_ms,
    )
    context = CallContext(project_id=session.project_id)
    messages = [Message(role="user", content="everyone at once")]
    async with container.database.sessions() as db:
        registry = RegistryService(db, container)
        gateway = GatewayService(
            registry, limiter, container.database.sessions, settings, sleep=clock.sleep, jitter=lambda: 0.0
        )
        with pytest.raises(RateLimited):
            await gateway.complete("storm", messages, {}, credential_id, CallPurpose.TEST_RUN, context)
        target = await registry.call_target(session.project_id, credential_id, "echo")
        cut = (await limiter.limits(target)).rpm
        assert cut.current < cut.ceiling

        previous = cut.current
        for _ in range(math.ceil(1 / settings.rate_limit_increase_fraction)):
            await gateway.complete("echo", messages, {}, credential_id, CallPurpose.TEST_RUN, context)
            current = (await limiter.limits(target)).rpm.current
            assert current >= previous
            previous = current

        assert previous == cut.ceiling
