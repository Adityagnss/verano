"""Advice (cacheable share, suggested max_tokens, repeat warning) and the estimate range."""

import uuid
from decimal import Decimal
from typing import Any

import pytest

from app.core.config import Settings
from app.modules.engine.estimate import estimate_experiment
from app.modules.engine.schemas import ExperimentEstimate, ModelEstimate
from app.modules.planner.advice import cache_share, repeat_warning, suggested_max_tokens
from app.modules.planner.schemas import CacheShare
from app.modules.registry.schemas import CachingStyle, ModelProfileOut
from tests.planner_support import column, profile, prompt

pytestmark = pytest.mark.unit

STATIC = "\n".join(f"Policy line {i}: always be precise and polite." for i in range(200))
CFG = Settings(_env_file=None)
CHARS = CFG.token_estimate_chars_per_token


def share(
    system: str | None, user: str | None, caching: CachingStyle = CachingStyle.AUTOMATIC
) -> tuple[CacheShare, int]:
    p = profile("C", style=caching)
    return cache_share(system, user, {"ticket": "my card was charged twice", "user_message": "go"}, [p], 0.5, CHARS)


def test_variable_at_the_top_caches_almost_nothing_and_advises_moving_it() -> None:
    result, cached = share("Ticket: {{ ticket }}\n" + STATIC, None)
    assert result.cacheable_fraction is not None and result.cacheable_fraction <= 0.05
    assert result.first_variable_line == 1
    assert result.advice is not None and "{{ticket}}" in result.advice and "line 1" in result.advice
    assert cached < 20


def test_variable_at_the_end_caches_most_of_the_prompt_and_gives_no_advice() -> None:
    result, cached = share(STATIC + "\nTicket: {{ ticket }}", None)
    assert result.cacheable_fraction is not None and result.cacheable_fraction >= 0.9
    assert result.first_variable_line == 201
    assert result.advice is None
    assert cached > 1000


def test_no_advice_when_the_model_does_not_cache() -> None:
    result, _ = share("Ticket: {{ ticket }}\n" + STATIC, None, CachingStyle.NONE)
    assert result.cacheable_fraction is not None and result.cacheable_fraction < 0.5
    assert result.advice is None


def test_a_marked_cache_counts_the_whole_fixed_system_prompt_but_not_the_user_prompt() -> None:
    result, cached = share(STATIC, "Ticket: {{ ticket }}", CachingStyle.MARKED)
    assert cached > 1000
    assert result.advice is None


def test_a_marked_cache_counts_nothing_when_a_variable_is_in_the_system_prompt() -> None:
    result, cached = share(STATIC + "\nTicket: {{ ticket }}", None, CachingStyle.MARKED)
    assert cached == 0 and result.cacheable_fraction == 0
    assert result.advice is not None and "into the user prompt" in result.advice and "{{ticket}}" in result.advice


def test_a_prompt_without_variables_is_fully_cacheable_and_never_rewritten() -> None:
    system = "Fixed text only. " + STATIC
    before = system
    result, _ = share(system, "ticket: {{ ticket }}")
    assert result.first_variable_line is not None
    assert system == before


def test_suggested_max_tokens_is_the_longest_answer_times_the_margin_only_when_lower() -> None:
    assert suggested_max_tokens(None, 1.25, None) is None
    assert suggested_max_tokens(0, 1.25, None) is None
    assert suggested_max_tokens(200, 1.25, None) == 250
    assert suggested_max_tokens(201, 1.25, None) == 252  # rounded up
    assert suggested_max_tokens(200, 1.25, 1000) == 250
    assert suggested_max_tokens(200, 1.25, 250) is None  # not lower than what is reserved
    assert suggested_max_tokens(200, 1.25, 100) is None


def entry(column_id: uuid.UUID, cost: str | None) -> ModelEstimate:
    return ModelEstimate(
        model_profile_id=column_id,
        display_name="M",
        calls=10,
        input_tokens=1,
        output_tokens=1,
        cost=None if cost is None else Decimal(cost),
    )


def test_repeat_warning_only_at_temperature_zero_with_more_than_one_run() -> None:
    p = profile("Cold")
    names = {p.id: "Cold"}
    est = [entry(p.id, "10")]
    warning, waste = repeat_warning([column(p, runs=5, temperature=0)], est, names)
    assert warning is not None and "Cold" in warning and "runs 2 to 5" in warning
    assert waste == Decimal(8)  # runs 2..5 are four fifths of 10
    assert repeat_warning([column(p, runs=5, temperature=0.7)], est, names) == (None, None)
    assert repeat_warning([column(p, runs=1, temperature=0)], est, names) == (None, None)
    assert repeat_warning([column(p, runs=5)], est, names) == (None, None)


def test_repeat_warning_cost_is_none_when_the_price_is_unknown() -> None:
    p = profile("Cold", price_in=None, price_out=None)
    warning, waste = repeat_warning([column(p, runs=3, temperature=0)], [entry(p.id, None)], {p.id: "Cold"})
    assert warning is not None and waste is None


def estimate(
    p: ModelProfileOut, runs: int = 3, system: str = STATIC, user: str = "Ticket: {{ ticket }}", **params: Any
) -> ExperimentEstimate:
    items = [(uuid.uuid4(), {"ticket": f"case {i}"}) for i in range(4)]
    return estimate_experiment(CFG, prompt(system, user), items, [p], [column(p, runs, **params)], None, 0)


def test_estimate_is_a_range_and_low_equals_high_without_a_cache_discount() -> None:
    for p in (
        profile("NoCache", read="0.3"),  # does not cache
        profile("NoReadPrice", style=CachingStyle.MARKED),  # cache price unknown
        profile("TooShort", style=CachingStyle.MARKED, read="0.3", write="3.75", min_prefix=1_000_000),
    ):
        result = estimate(p)
        assert result.cost_low == result.cost_high == result.total_cost, p.display_name
        assert result.cost_known


def test_caching_lowers_the_low_end_only() -> None:
    p = profile("Cacher", style=CachingStyle.MARKED, read="0.3", write="3.75", min_prefix=10)
    result = estimate(p)
    assert result.cost_low is not None and result.cost_high is not None
    assert result.cost_low < result.cost_high
    assert result.cost_high == result.total_cost
    assert result.models[0].cost_low == result.cost_low  # no judge: the model's low is the total low


def test_unknown_price_stays_unknown_never_zero_while_known_models_still_show() -> None:
    known, unknown = profile("Known"), profile("Unknown", price_in=None, price_out=None)
    items = [(uuid.uuid4(), {"ticket": "a"})]
    result = estimate_experiment(
        CFG, prompt("sys", "T: {{ ticket }}"), items, [known, unknown], [column(known), column(unknown)], None, 0
    )
    by_name = {m.display_name: m for m in result.models}
    assert by_name["Known"].cost is not None and by_name["Known"].cost > 0
    assert by_name["Unknown"].cost is None
    assert result.total_cost is None and result.cost_high is None and result.cost_low is None
    assert result.reserved_budget is None
    assert result.price_known is False and result.cost_known is False


def test_reserved_budget_uses_full_input_price_and_the_maximum_output() -> None:
    p = profile("Cacher", style=CachingStyle.MARKED, read="0.3", write="3.75", min_prefix=10, max_output=4000)
    result = estimate(p, runs=2)
    assert result.reserved_budget is not None and result.cost_high is not None
    calls = result.calls
    expected = (Decimal(result.input_tokens) * Decimal(3) + Decimal(4000 * calls) * Decimal(15)) / Decimal(1_000_000)
    assert result.reserved_budget == expected
    assert result.reserved_budget > result.cost_high  # max output beats the typical reply
    capped = estimate(p, runs=2, max_tokens=100)
    assert capped.models[0].output_tokens == 100 * capped.calls  # the estimate uses max_tokens, the reservation too


def test_existing_estimate_fields_are_unchanged() -> None:
    p = profile("Plain")
    result = estimate(p, runs=2)
    assert (result.cases, result.calls) == (4, 8)
    assert result.total_cost == result.generation_cost  # no judge
    assert result.judge_cost == Decimal(0) and result.judge_calls == 0
    assert result.price_known is True
    assert set(ExperimentFields) <= set(result.model_dump())


ExperimentFields = (
    "cases", "calls", "input_tokens", "output_tokens", "generation_cost", "judge_calls", "judge_cost",
    "total_cost", "price_known", "judge_model", "judge_source", "models",
)  # fmt: skip
