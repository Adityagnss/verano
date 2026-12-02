"""
Planner schemas: the API contract for the pre-run preview and the savings shown after a run (ADR 0042).

`PlannerPreview` is everything the Run step shows before Start: whether each model fits the
request, advice the user may follow, the cost range and whether Start is allowed. Advice never
blocks; only a request that cannot fit, or an unknown price with no manual price, does.
Decimals serialize as plain strings, like the registry's prices.
"""

import uuid
from decimal import Decimal
from typing import Annotated

from pydantic import BaseModel, PlainSerializer


def _plain(value: Decimal | None) -> str | None:
    return None if value is None else f"{value.normalize():f}"


# A Decimal sent as a plain string ("0.0025", never "2.5E-3")
Money = Annotated[Decimal | None, PlainSerializer(_plain, return_type=str | None)]


class FitCheck(BaseModel):
    model_profile_id: uuid.UUID
    display_name: str
    tokens_needed: int
    context_window: int | None
    fits: bool | None  # None: the model's window is unknown
    over_by: int | None
    suggested_models: list[str] = []


class CacheShare(BaseModel):
    cacheable_fraction: float | None = None
    first_variable_line: int | None = None
    advice: str | None = None


class Advice(BaseModel):
    suggested_max_tokens: int | None = None
    repeat_warning: str | None = None
    repeat_waste_usd: Money = None
    cache_share: CacheShare | None = None


class EstimateRange(BaseModel):
    low: Money = None
    high: Money = None
    price_version: str | None = None
    cost_known: bool = False
    reserved_budget: Money = None


class PlannerPreview(BaseModel):
    fit: list[FitCheck]
    advice: Advice
    estimate: EstimateRange
    can_start: bool
    blockers: list[str] = []


class SavingsOut(BaseModel):
    calls_avoided: int = 0
    reused_answers: int = 0
    judge_skipped: int = 0
    cached_input_tokens: int = 0
    cache_write_tokens: int = 0
    estimated_cost: Money = None
    actual_cost: Money = None
    saved_usd: Money = None
    caching_used: bool = False


class ShadowDecisionOut(BaseModel):
    kind: str  # "stop_runs" or "drop_candidate"
    subject: str
    would_stop_at: int
    reason: str
