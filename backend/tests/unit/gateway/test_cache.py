"""Prompt-cache marking, the cache plan and warmth bookkeeping (ADR 0042)."""

import uuid
from typing import Any

import pytest

from app.modules.gateway.plugins.cache_warmth import MemoryCacheWarmth
from app.modules.gateway.schemas import Message, ProviderResponse
from app.modules.gateway.service import GatewayService
from app.modules.registry.schemas import CachingStyle
from tests.unit.gateway.test_cost import make_gateway, make_target

pytestmark = [pytest.mark.unit, pytest.mark.gateway]

LONG = "shared instructions " * 600  # about 3000 tokens, over every default minimum
SHORT = "tiny"
MARKER = [{"location": "message", "role": "system"}]


def convo(system: str) -> list[Message]:
    return [Message(role="system", content=system), Message(role="user", content="case 1")]


def gateway() -> Any:
    return make_gateway(GatewayService)


@pytest.mark.parametrize(
    ("style", "system", "expected"),
    [
        (CachingStyle.MARKED, LONG, MARKER),
        (CachingStyle.AUTOMATIC, LONG, None),
        (CachingStyle.NONE, LONG, None),
        (CachingStyle.MARKED, SHORT, None),
    ],
)
def test_only_marked_models_with_a_long_enough_system_prefix_get_the_marker(
    style: CachingStyle, system: str, expected: Any
) -> None:
    target = make_target(caching_style=style, min_cache_prefix_tokens=1024)
    assert gateway()._injection_points(target, convo(system)) == expected


def test_a_prompt_without_a_leading_system_message_gets_no_marker_and_messages_are_untouched() -> None:
    target = make_target(min_cache_prefix_tokens=1)
    messages = [Message(role="user", content=LONG)]
    before = [m.model_copy() for m in messages]
    assert gateway()._injection_points(target, messages) is None
    assert messages == before


async def test_plan_pays_off_only_when_caching_exists_the_prefix_is_long_enough_and_calls_repay_the_write() -> None:
    gw = gateway()
    ok = make_target(min_cache_prefix_tokens=1024)
    assert (await gw.cache_plan(ok, convo(LONG), 10)).pays_off
    cases = {
        "style none": (make_target(caching_style=CachingStyle.NONE), convo(LONG), 10),
        "short prefix": (ok, convo(SHORT), 10),
        "too few calls": (ok, convo(LONG), 2),
        "no read price": (make_target(cache_read_price_per_mtok=None, min_cache_prefix_tokens=1024), convo(LONG), 10),
        "no system message": (ok, [Message(role="user", content=LONG)], 10),
    }
    for name, (target, messages, calls) in cases.items():
        assert not (await gw.cache_plan(target, messages, calls)).pays_off, name


async def test_prefix_key_is_stable_and_differs_by_credential_model_and_prefix_text() -> None:
    gw = gateway()
    target = make_target(min_cache_prefix_tokens=1)
    key = (await gw.cache_plan(target, convo(LONG), 10)).prefix_key
    assert key == (await gw.cache_plan(target, convo(LONG), 10)).prefix_key
    other_credential = target.model_copy(update={"credential_id": uuid.uuid4()})
    other_model = target.model_copy(update={"profile": target.profile.model_copy(update={"litellm_model": "p/other"})})
    keys = {
        (await gw.cache_plan(t, convo(text), 10)).prefix_key
        for t, text in [(other_credential, LONG), (other_model, LONG), (target, LONG + "!")]
    }
    assert len(keys | {key}) == 4


async def test_a_call_showing_cache_activity_marks_the_prefix_warm_and_plain_calls_do_not() -> None:
    gw = gateway()
    target = make_target(min_cache_prefix_tokens=1)
    plan = await gw.cache_plan(target, convo(LONG), 10)
    assert not await gw.is_warm(plan.prefix_key)
    call = type("C", (), {"target": target, "messages": convo(LONG)})()
    await gw._note_warmth(call, ProviderResponse(text="", finish_reason=None, input_tokens=1, output_tokens=1))
    assert not await gw.is_warm(plan.prefix_key)
    await gw._note_warmth(
        call, ProviderResponse(text="", finish_reason=None, input_tokens=1, output_tokens=1, cache_write_tokens=5)
    )
    assert await gw.is_warm(plan.prefix_key)
    assert not await gw.is_warm("")


async def test_automatic_models_are_marked_warm_by_a_cache_read() -> None:
    gw = gateway()
    target = make_target(caching_style=CachingStyle.AUTOMATIC)
    call = type("C", (), {"target": target, "messages": convo(LONG)})()
    await gw._note_warmth(
        call, ProviderResponse(text="", finish_reason=None, input_tokens=9, output_tokens=1, cached_input_tokens=4)
    )
    assert await gw.is_warm((await gw.cache_plan(target, convo(LONG), 10)).prefix_key)


async def test_warmth_expires_after_its_ttl(monkeypatch: pytest.MonkeyPatch) -> None:
    now = [100.0]
    monkeypatch.setattr("app.modules.gateway.plugins.cache_warmth.time.monotonic", lambda: now[0])
    warmth = MemoryCacheWarmth()
    await warmth.mark("k", 300)
    now[0] += 299
    assert await warmth.is_warm("k")
    now[0] += 2
    assert not await warmth.is_warm("k")
