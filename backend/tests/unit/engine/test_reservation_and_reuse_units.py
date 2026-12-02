"""Unit tests for the pure parts of the optimization engine: the largest cost of one call, the answer key and the
warm-up scheduling (ADR 0042). No database, no network."""

import asyncio
import uuid
from decimal import Decimal
from types import SimpleNamespace
from typing import Any

from app.modules.engine.answer_cache import answer_key
from app.modules.engine.reservation import max_call_cost
from app.modules.engine.warmup import Warmups, plan_warmups
from app.modules.gateway.domain import CachePlan
from app.modules.gateway.schemas import Message
from app.modules.registry.schemas import CallTarget, ModelProfileOut

CREDENTIAL = uuid.UUID(int=7)


def profile(**over: Any) -> ModelProfileOut:
    values: dict[str, Any] = {
        "id": uuid.UUID(int=1),
        "credential_id": CREDENTIAL,
        "provider": "mock",
        "model_name": "m",
        "display_name": "M",
        "litellm_model": "mock/m",
        "context_window": None,
        "max_output_tokens": None,
        "parameters": {},
        "supports_json_mode": False,
        "supports_system_prompt": True,
        "input_price_per_mtok": Decimal(2),
        "output_price_per_mtok": Decimal(8),
        "price_source": "override",
        "price_known": True,
        "is_selected": True,
    }
    return ModelProfileOut.model_validate(values | over)


def target(credential: uuid.UUID = CREDENTIAL, **over: Any) -> CallTarget:
    return CallTarget.model_validate(
        {
            "credential_id": credential,
            "provider": "mock",
            "provider_display_name": "Mock",
            "api_key": None,
            "api_base": None,
            "profile": profile(**over),
            "default_limits": {"rpm": 60, "tpm": 1000},
            "override_rpm": None,
            "override_tpm": None,
        }
    )


def test_max_call_cost_is_full_price_input_plus_the_largest_answer() -> None:
    # 1000 tokens in at $2/M, 500 out at $8/M
    assert max_call_cost(profile(), 1000, 500, 4096) == Decimal("0.006")


def test_max_tokens_precedence_is_call_then_profile_then_default() -> None:
    capped = profile(max_output_tokens=2000)
    assert max_call_cost(capped, 0, 100, 4096) == Decimal(100 * 8) / 1_000_000
    assert max_call_cost(capped, 0, None, 4096) == Decimal(2000 * 8) / 1_000_000
    assert max_call_cost(profile(), 0, None, 4096) == Decimal(4096 * 8) / 1_000_000


def test_an_unknown_price_gives_none() -> None:
    assert max_call_cost(profile(input_price_per_mtok=None), 10, 10, 10) is None
    assert max_call_cost(profile(output_price_per_mtok=None), 10, 10, 10) is None


PROJECT = uuid.UUID(int=100)
ITEM = uuid.UUID(int=200)
MESSAGES = [Message(role="system", content="Be brief"), Message(role="user", content="hi")]
PARAMS: dict[str, Any] = {"temperature": 0.0, "seed": 1}


def key(**over: Any) -> str:
    args: dict[str, Any] = {
        "project_id": PROJECT,
        "target": target(),
        "sent_params": PARAMS,
        "messages": MESSAGES,
        "dataset_item_id": ITEM,
        "inputs": {"ticket": "a"},
        "run_number": 1,
    }
    return answer_key(**(args | over))


def test_answer_key_is_stable_and_changes_with_everything_that_shapes_the_answer() -> None:
    assert key() == key()
    assert key(inputs={"ticket": "a"}) == key()
    changed = {
        "model": key(target=target(litellm_model="mock/other", model_name="other")),
        "params": key(sent_params={**PARAMS, "temperature": 0.5}),
        "seed": key(sent_params={**PARAMS, "seed": 2}),
        "format": key(sent_params={**PARAMS, "response_format": {"type": "json_object"}}),
        "messages": key(messages=[MESSAGES[0], Message(role="user", content="hello")]),
        "case": key(dataset_item_id=uuid.UUID(int=201)),
        "inputs": key(inputs={"ticket": "b"}),
        "run": key(run_number=2),
        "project": key(project_id=uuid.UUID(int=101)),
    }
    assert len({key(), *changed.values()}) == len(changed) + 1


class FakeGateway:
    """cache_plan / is_warm like the real gateway; `plans` maps a system text to (pays_off, prefix_key)."""

    def __init__(self, plans: dict[str, tuple[bool, str]], warm: set[str] | None = None) -> None:
        self.plans = plans
        self.warm = warm or set()

    async def cache_plan(self, target: CallTarget, messages: list[Message], planned: int) -> CachePlan:
        pays, prefix = self.plans[messages[0].content]
        return CachePlan(pays, prefix, 10, "")

    async def is_warm(self, prefix_key: str) -> bool:
        return prefix_key in self.warm


def call(n: int, system: str = "s", credential: uuid.UUID = CREDENTIAL) -> tuple[uuid.UUID, CallTarget, list[Message]]:
    messages = [Message(role="system", content=system), Message(role="user", content=str(n))]
    return uuid.UUID(int=n), target(credential), messages


async def run_order(plan: Warmups, ids: list[int]) -> list[tuple[str, int]]:
    """Start every call at once, each taking a moment. Returns the begin/end events in order."""
    events: list[tuple[str, int]] = []

    async def one(n: int) -> None:
        await plan.before(uuid.UUID(int=n))
        events.append(("begin", n))
        await asyncio.sleep(0.02)
        events.append(("end", n))
        plan.finished(uuid.UUID(int=n))

    await asyncio.gather(*(one(n) for n in ids))
    return events


async def test_a_paying_cold_group_runs_one_call_first_and_the_rest_after_it_finished() -> None:
    plan = await plan_warmups(FakeGateway({"s": (True, "k")}), [call(1), call(2), call(3)])
    events = await run_order(plan, [3, 2, 1])
    assert events[:2] == [("begin", 1), ("end", 1)]  # the first call finishes before any other begins
    assert set(events[2:4]) == {("begin", 2), ("begin", 3)}  # then the rest go in parallel


async def test_warm_or_non_caching_groups_are_all_dispatched_in_parallel() -> None:
    warm = await plan_warmups(FakeGateway({"s": (True, "k")}, warm={"k"}), [call(1), call(2)])
    cold = await plan_warmups(FakeGateway({"s": (False, "k")}), [call(1), call(2)])
    for plan in (warm, cold):
        events = await run_order(plan, [1, 2])
        assert [kind for kind, _ in events[:2]] == ["begin", "begin"]


async def test_a_failed_first_call_still_releases_the_rest() -> None:
    plan = await plan_warmups(FakeGateway({"s": (True, "k")}), [call(1), call(2), call(3)])
    began: list[int] = []

    async def one(n: int) -> None:
        await plan.before(uuid.UUID(int=n))
        began.append(n)
        try:
            if n == 1:
                raise RuntimeError("provider failed")
        finally:
            plan.finished(uuid.UUID(int=n))

    await asyncio.wait_for(asyncio.gather(*(one(n) for n in (1, 2, 3)), return_exceptions=True), timeout=2)
    assert sorted(began) == [1, 2, 3]


async def test_groups_are_per_target_and_prefix() -> None:
    gateway = FakeGateway({"a": (True, "ka"), "b": (True, "kb")})
    other, third = uuid.UUID(int=8), uuid.UUID(int=9)
    calls = [
        call(1, "a"),
        call(2, "a"),  # group (CREDENTIAL, ka)
        call(3, "b"),
        call(4, "b"),  # group (CREDENTIAL, kb)
        call(5, "a", other),
        call(6, "a", other),  # same prefix, other credential: its own group
        call(7, "a", third),  # alone: nothing to wait for
    ]
    plan = await plan_warmups(gateway, calls)
    firsts = {n for n in range(1, 8) if uuid.UUID(int=n) in plan._done}
    assert firsts == {1, 3, 5}
    assert uuid.UUID(int=7) not in plan._waiting


async def test_a_gateway_without_a_cache_plan_schedules_nothing() -> None:
    plan = await plan_warmups(SimpleNamespace(), [call(1), call(2)])
    assert not plan._waiting
