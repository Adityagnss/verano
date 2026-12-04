"""
The cost preview shown before an experiment starts (DEVELOPMENT.md 3.1): calls, estimated
tokens, generation cost per model and the judge cost of scoring. Prompt tokens come from
rendering every case and counting with the planner's counter; reply tokens from the model's max_tokens, or a typical
reply size when none is set. The result is a range: high is no caching, low prices the part of the prompt that is
the same for every case at the model's cache read price (never a discount when a cache price is unknown). A model
with an unknown price makes the total unknown, never $0.
Pure: the service supplies the prompt, cases and model profiles.
"""

import uuid
from decimal import Decimal
from typing import Any

from app.core.config import Settings
from app.modules.engine.columns import Column, column_name
from app.modules.engine.schemas import ExperimentEstimate, ModelEstimate
from app.modules.gateway.domain import PER_MILLION, compute_cost
from app.modules.planner.advice import cache_share, reserved_for
from app.modules.planner.counting import count_text_tokens
from app.modules.prompts.domain import render
from app.modules.prompts.schemas import PromptVersionOut
from app.modules.registry.schemas import CachingStyle, ModelProfileOut

TYPICAL_REPLY_TOKENS = 200
JUDGE_OVERHEAD_TOKENS = 600
JUDGE_REPLY_TOKENS = 120


def _sum(values: list[Decimal | None]) -> Decimal | None:
    return None if any(value is None for value in values) else sum((v or Decimal(0) for v in values), Decimal(0))


def estimate_experiment(
    settings: Settings,
    prompt: PromptVersionOut,
    items: list[tuple[uuid.UUID, dict[str, Any]]],
    profiles: list[ModelProfileOut],
    columns: list[Column],
    judge: ModelProfileOut | None,
    judge_metrics: int,
    judge_checks: int | None = None,
    reused: dict[uuid.UUID, int] | None = None,
) -> ExperimentEstimate:
    """`judge_metrics` is judge calls per answer; `judge_checks` the judged checks per answer (they differ when fast
    scoring shares one call between checks: fewer calls, the same instructions to read). `reused` is, per column,
    how many of its calls already have a stored answer (answer reuse on): those make no model call and cost
    nothing. Their judging is still counted, so the estimate never comes in under a run whose criteria changed."""
    units = judge_metrics if judge_checks is None else judge_checks
    chars = settings.token_estimate_chars_per_token
    rendered = [
        [m.content for m in render(prompt.system_template, prompt.user_template, inputs)] for _, inputs in items
    ]
    by_id = {profile.id: profile for profile in profiles}
    share_for = {}
    if items:
        for profile in profiles:
            share_for[profile.id] = cache_share(
                prompt.system_template, prompt.user_template, items[0][1], [profile], 1.0, chars
            )[1]
    models, judge_in, judge_out, calls_total, judged = [], 0, 0, 0, 0
    lows: list[Decimal | None] = []
    reserved: list[Decimal | None] = []
    for model in columns:
        profile = by_id[model.profile_id]
        prompt_tokens = sum(count_text_tokens(profile.litellm_model, texts, chars) for texts in rendered)
        reply = int(model.params.get("max_tokens") or TYPICAL_REPLY_TOKENS)
        planned = len(items) * model.runs
        calls = max(planned - (reused or {}).get(model.column_id, 0), 0)
        input_tokens = prompt_tokens * model.runs * calls // planned if planned else 0
        output_tokens = reply * calls
        cost = compute_cost(input_tokens, output_tokens, profile.input_price_per_mtok, profile.output_price_per_mtok)
        low = _cached_cost(profile, cost, calls, share_for.get(profile.id, 0), input_tokens)
        lows.append(low)
        most = reserved_for(profile, [model], settings.engine_reservation_default_output_tokens)
        reserved.append(
            compute_cost(input_tokens, most * calls, profile.input_price_per_mtok, profile.output_price_per_mtok)
        )
        models.append(
            ModelEstimate(
                model_profile_id=model.column_id,
                display_name=column_name(profile.display_name, model.set_name),
                calls=calls,
                input_tokens=input_tokens,
                output_tokens=output_tokens,
                cost=cost,
                cost_low=low,
            )
        )
        calls_total += calls
        answers_in = prompt_tokens * model.runs + reply * planned
        judge_in += answers_in * judge_metrics + JUDGE_OVERHEAD_TOKENS * planned * units
        judge_out += JUDGE_REPLY_TOKENS * planned * judge_metrics
        judged += planned
    generation = _sum([m.cost for m in models])
    judge_cost: Decimal | None = Decimal(0)
    if judge_metrics:
        judge_cost = (
            compute_cost(judge_in, judge_out, judge.input_price_per_mtok, judge.output_price_per_mtok)
            if judge
            else None
        )
    total = _sum([generation, judge_cost])
    low_total = _sum([_sum(lows), judge_cost])
    versions = sorted({p.price_version for p in profiles if p.price_version})
    return ExperimentEstimate(
        cases=len(items),
        calls=calls_total,
        input_tokens=sum(m.input_tokens for m in models),
        output_tokens=sum(m.output_tokens for m in models),
        generation_cost=generation,
        judge_calls=judged * judge_metrics,
        judge_cost=judge_cost,
        total_cost=total,
        price_known=total is not None,
        models=models,
        cost_low=low_total,
        cost_high=total,
        cost_known=total is not None,
        price_version=", ".join(versions) or None,
        reserved_budget=_sum(reserved),
    )


def _cached_cost(
    profile: ModelProfileOut,
    high: Decimal | None,
    calls: int,
    cached_tokens: int,
    input_tokens: int,
) -> Decimal | None:
    """The cost if the shared start of every prompt is cached: the first call writes it (at the write price, else
    full price) and the others read it. Equal to `high` when the model does not cache, the shared part is below the
    cache's minimum, or a price it needs is unknown: a discount is never invented."""
    read, price = profile.cache_read_price_per_mtok, profile.input_price_per_mtok
    if high is None or price is None or read is None or profile.caching_style is CachingStyle.NONE:
        return high
    if calls < 2 or cached_tokens <= 0 or cached_tokens < (profile.min_cache_prefix_tokens or 0):
        return high
    per_call = input_tokens // calls
    cached = min(cached_tokens, per_call)
    write = profile.cache_write_price_per_mtok or price
    if profile.caching_style is CachingStyle.AUTOMATIC:
        write = price
    saving_per_call = cached * (price - read) / PER_MILLION
    extra_write = cached * (write - price) / PER_MILLION
    return max(high - saving_per_call * (calls - 1) + extra_write, Decimal(0))


def estimate_judging(
    judge: ModelProfileOut | None, answers: list[tuple[int, int]], judge_metrics: int, judge_checks: int | None = None
) -> tuple[int, Decimal | None]:
    """Judge calls and cost to score answers that already exist: one call per answer per judged check, each
    reading the stored input and output tokens of the answer plus the judge's own instructions."""
    calls = len(answers) * judge_metrics
    if calls == 0:
        return 0, Decimal(0)
    if judge is None:
        return calls, None
    units = judge_metrics if judge_checks is None else judge_checks
    tokens_in = sum((i + o) * judge_metrics + JUDGE_OVERHEAD_TOKENS * units for i, o in answers)
    tokens_out = JUDGE_REPLY_TOKENS * calls
    return calls, compute_cost(tokens_in, tokens_out, judge.input_price_per_mtok, judge.output_price_per_mtok)
