"""
Full-request validation (ADR 0042 part 3): can every chosen model take the largest request of this run?

The request counted is the rendered system and user prompt of the largest case (YAML and attachments included),
the JSON output schema when one is asked for, and the room kept for the answer (which also holds a reasoning
model's thinking). The largest case is the one whose rendered text is longest; every other case is smaller.
Verano does not run tools yet, so there are no tool definitions to count. Pure: the service supplies the data.
"""

import json
import uuid
from typing import Any

from app.core.config import Settings
from app.modules.engine.columns import Column
from app.modules.gateway.schemas import Message
from app.modules.planner.advice import reserved_for
from app.modules.planner.counting import count_text_tokens
from app.modules.planner.fit import fits_window, over_by
from app.modules.planner.schemas import FitCheck
from app.modules.prompts.domain import render
from app.modules.registry.schemas import ModelProfileOut

DOES_NOT_FIT = (
    "{model} can't take this request: it needs about {needed:,} tokens (the largest test case plus {reserved:,} "
    "kept for the answer) but its limit is {limit:,}, so it is {over:,} tokens too big."
)
FITTING = " Models that would fit: {names}."
NO_FITTING = " None of your other models would fit; shorten the prompt or the test case."
UNKNOWN_PRICE = "The price of {model} is unknown; set a price to use a budget cap."


def unique(profiles: list[ModelProfileOut]) -> list[ModelProfileOut]:
    return list({profile.id: profile for profile in profiles}.values())


def largest_request(
    system_template: str | None, user_template: str | None, items: list[tuple[uuid.UUID, dict[str, Any]]]
) -> list[Message]:
    """The rendered messages of the case with the most text."""
    rendered = (render(system_template, user_template, inputs) for _, inputs in items)
    return max(rendered, key=lambda messages: sum(len(m.content) for m in messages))


def fit_checks(
    settings: Settings,
    messages: list[Message],
    response_format: dict[str, Any] | None,
    profiles: list[ModelProfileOut],
    columns: list[Column],
    project_profiles: list[ModelProfileOut],
) -> list[FitCheck]:
    texts = [message.content for message in messages]
    if response_format:
        texts.append(json.dumps(response_format, default=str))
    checks = []
    for profile in unique(profiles):
        prompt_tokens = count_text_tokens(profile.litellm_model, texts, settings.token_estimate_chars_per_token)
        reserved = reserved_for(profile, columns, settings.engine_reservation_default_output_tokens)
        needed = prompt_tokens + reserved
        fits = fits_window(needed, profile.context_window, settings.fit_abuse_ceiling_tokens)
        suggested = []
        if fits is False:
            suggested = [
                p.display_name
                for p in project_profiles
                if p.context_window is not None
                and p.context_window >= needed
                and needed <= settings.fit_abuse_ceiling_tokens
            ]
        checks.append(
            FitCheck(
                model_profile_id=profile.id,
                display_name=profile.display_name,
                tokens_needed=needed,
                context_window=profile.context_window,
                fits=fits,
                over_by=over_by(needed, profile.context_window, settings.fit_abuse_ceiling_tokens),
                suggested_models=suggested,
            )
        )
    return checks


def blockers(
    settings: Settings,
    checks: list[FitCheck],
    profiles: list[ModelProfileOut],
    columns: list[Column],
    budget_cap: Any,
) -> list[str]:
    """Plain reasons the run cannot start: a model that cannot fit, or an unknown price under a budget cap."""
    reasons = []
    by_id = {profile.id: profile for profile in profiles}
    for check in checks:
        if check.fits is not False:
            continue
        limit = min(limit for limit in (check.context_window, settings.fit_abuse_ceiling_tokens) if limit is not None)
        reserved = reserved_for(
            by_id[check.model_profile_id], columns, settings.engine_reservation_default_output_tokens
        )
        text = DOES_NOT_FIT.format(
            model=check.display_name,
            needed=check.tokens_needed,
            reserved=reserved,
            limit=limit,
            over=check.over_by or 0,
        )
        text += FITTING.format(names=", ".join(check.suggested_models)) if check.suggested_models else NO_FITTING
        reasons.append(text)
    if budget_cap is not None:
        for profile in unique(profiles):
            if profile.input_price_per_mtok is None or profile.output_price_per_mtok is None:
                reasons.append(UNKNOWN_PRICE.format(model=profile.display_name))
    return reasons
