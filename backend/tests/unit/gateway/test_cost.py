"""Usage-based cost: cache reads and writes, price fallbacks, and what a recorded call stores."""

import uuid
from decimal import Decimal
from types import SimpleNamespace
from typing import Any

import pytest

from app.core.security import utcnow
from app.modules.gateway.breaker import CircuitBreaker
from app.modules.gateway.domain import FilteredParams, PendingCall, compute_call_cost
from app.modules.gateway.plugins.litellm_client import LiteLLMClient
from app.modules.gateway.schemas import CallContext, CallPurpose, Message, ProviderResponse
from app.modules.gateway.service import GatewayService
from app.modules.registry.schemas import (
    CachingStyle,
    CallTarget,
    ModelProfileOut,
    PriceSource,
    RateLimitHeaders,
    RateLimits,
)

pytestmark = [pytest.mark.unit, pytest.mark.gateway]

D = Decimal


def test_plain_cost_is_input_and_output_at_their_prices() -> None:
    assert compute_call_cost(1000, 500, 0, 0, D(2), D(10)) == D("0.007")


def test_cache_reads_and_writes_use_their_own_prices_and_the_rest_is_plain_input() -> None:
    cost = compute_call_cost(1000, 1000, 300, 100, D(3), D(15), D("0.3"), D("3.75"))
    assert cost == (600 * D(3) + 300 * D("0.3") + 100 * D("3.75") + 1000 * D(15)) / 1_000_000


def test_unknown_cache_prices_fall_back_to_the_input_price_never_zero() -> None:
    assert compute_call_cost(1000, 0, 400, 200, D(2), D(10)) == D("0.002")


def test_unknown_input_or_output_price_is_no_cost_never_zero() -> None:
    assert compute_call_cost(10, 10, 0, 0, None, D(1)) is None
    assert compute_call_cost(10, 10, 0, 0, D(1), None) is None


def test_cached_parts_larger_than_the_input_never_make_the_cost_negative() -> None:
    cost = compute_call_cost(100, 0, 90, 90, D(1), D(1), D("0.1"), D(2))
    assert cost == (90 * D("0.1") + 10 * D(2)) / 1_000_000


def usage_response(usage: object, hidden: dict[str, Any] | None = None) -> SimpleNamespace:
    choice = SimpleNamespace(message=SimpleNamespace(content="ok"), finish_reason="stop")
    return SimpleNamespace(choices=[choice], usage=usage, model="m", _hidden_params=hidden or {})


def test_response_reads_cache_reads_anthropic_style_cache_writes_and_reported_cost() -> None:
    usage = SimpleNamespace(
        prompt_tokens=100,
        completion_tokens=5,
        prompt_tokens_details=SimpleNamespace(cached_tokens=40),
        cache_creation_input_tokens=30,
    )
    parsed = LiteLLMClient._to_response(usage_response(usage, {"response_cost": 0.0012}))
    assert (parsed.cached_input_tokens, parsed.cache_write_tokens, parsed.cost_reported) == (40, 30, D("0.0012"))


def test_response_with_missing_fields_reports_none_not_zero() -> None:
    parsed = LiteLLMClient._to_response(usage_response(SimpleNamespace(prompt_tokens=5, completion_tokens=1)))
    assert (parsed.cached_input_tokens, parsed.cache_write_tokens, parsed.cost_reported) == (None, None, None)


def make_target(**profile: Any) -> CallTarget:
    base: dict[str, Any] = {
        "id": uuid.uuid4(),
        "credential_id": uuid.uuid4(),
        "provider": "p",
        "model_name": "m",
        "display_name": "M",
        "litellm_model": "p/m",
        "context_window": None,
        "max_output_tokens": None,
        "parameters": {},
        "supports_json_mode": False,
        "supports_system_prompt": True,
        "input_price_per_mtok": D(3),
        "output_price_per_mtok": D(15),
        "price_source": PriceSource.LITELLM,
        "price_known": True,
        "is_selected": True,
        "caching_style": CachingStyle.MARKED,
        "cache_read_price_per_mtok": D("0.3"),
        "cache_write_price_per_mtok": D("3.75"),
        "price_version": "litellm-x-builtin",
    }
    return CallTarget(
        credential_id=uuid.uuid4(),
        provider="p",
        provider_display_name="P",
        api_key=None,
        api_base=None,
        profile=ModelProfileOut(**{**base, **profile}),
        default_limits=RateLimits(rpm=1, tpm=1),
        override_rpm=None,
        override_tpm=None,
    )


class Limiter:
    async def record_success(self, *args: Any) -> None: ...


class Registry:
    def rate_limit_headers(self) -> RateLimitHeaders:
        return RateLimitHeaders()


class Recorder(GatewayService):
    saved: dict[str, Any]

    async def _record(self, values: dict[str, Any]) -> uuid.UUID:
        self.saved = values
        return uuid.uuid4()


def make_gateway(cls: type[GatewayService] = Recorder) -> Any:
    settings = SimpleNamespace(token_estimate_chars_per_token=4)
    return cls(Registry(), Limiter(), None, settings, breaker=CircuitBreaker(5, 30))  # type: ignore[arg-type]


async def test_a_successful_call_records_cost_reported_cost_cache_writes_and_price_version() -> None:
    gateway = make_gateway()
    call = PendingCall(
        make_target(),
        [Message(role="user", content="hi")],
        FilteredParams({}, []),
        CallPurpose.TEST_RUN,
        CallContext(project_id=uuid.uuid4()),
        utcnow(),
        "t",
        "s",
        1,
    )
    response = ProviderResponse(
        text="ok",
        finish_reason="stop",
        input_tokens=1000,
        output_tokens=100,
        cached_input_tokens=300,
        cache_write_tokens=100,
        cost_reported=D("0.0099"),
    )
    result = await gateway._record_success(call, response, 5)
    expected = (600 * D(3) + 300 * D("0.3") + 100 * D("3.75") + 100 * D(15)) / 1_000_000
    assert (gateway.saved["cost"], result.cost) == (expected, expected)
    assert gateway.saved["cost_reported"] == D("0.0099")
    assert (gateway.saved["cache_write_tokens"], gateway.saved["cached_input_tokens"]) == (100, 300)
    assert gateway.saved["price_version"] == "litellm-x-builtin"
