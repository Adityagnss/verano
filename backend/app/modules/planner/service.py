"""
The planner's use case: look at a request before any call is made and say whether it can start, what it will
cost (as a range) and what could make it cheaper (ADR 0042).

`preview` has no side effects and calls no model. `enforce` is the same check at Start, in the backend, so a
request that cannot fit is refused whatever the screen showed.
"""

import uuid
from decimal import Decimal
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.errors import ValidationFailed
from app.modules.engine.columns import Column, column_name
from app.modules.engine.schemas import ExperimentEstimate
from app.modules.planner.advice import cache_share, repeat_warning, suggested_max_tokens
from app.modules.planner.repository import PlannerRepository
from app.modules.planner.schemas import Advice, EstimateRange, PlannerPreview
from app.modules.planner.validate import blockers, fit_checks, largest_request, unique
from app.modules.prompts.schemas import PromptVersionOut
from app.modules.registry.schemas import ModelProfileOut
from app.modules.registry.service import RegistryService


class PlannerService:
    def __init__(self, session: AsyncSession, settings: Settings, registry: RegistryService) -> None:
        self._settings = settings
        self._registry = registry
        self._repo = PlannerRepository(session)

    async def preview(
        self,
        project_id: uuid.UUID,
        prompt: PromptVersionOut,
        items: list[tuple[uuid.UUID, dict[str, Any]]],
        profiles: list[ModelProfileOut],
        columns: list[Column],
        response_format: dict[str, Any] | None,
        budget_cap: Decimal | None,
        estimate: ExperimentEstimate,
    ) -> PlannerPreview:
        settings = self._settings
        messages = largest_request(prompt.system_template, prompt.user_template, items)
        checks = fit_checks(
            settings, messages, response_format, profiles, columns, await self._registry.profiles(project_id)
        )
        reasons = blockers(settings, checks, profiles, columns, budget_cap)
        share, _ = cache_share(
            prompt.system_template,
            prompt.user_template,
            items[0][1],
            profiles,
            settings.cache_share_advice_threshold,
            settings.token_estimate_chars_per_token,
        )
        names = {
            c.column_id: column_name(next(p.display_name for p in profiles if p.id == c.profile_id), c.set_name)
            for c in columns
        }
        warning, waste = repeat_warning(columns, estimate.models, names)
        advice = Advice(
            suggested_max_tokens=await self._suggest(project_id, prompt, profiles, columns),
            repeat_warning=warning,
            repeat_waste_usd=waste,
            cache_share=share,
        )
        return PlannerPreview(
            fit=checks,
            advice=advice,
            estimate=EstimateRange(
                low=estimate.cost_low,
                high=estimate.cost_high,
                price_version=estimate.price_version,
                cost_known=estimate.cost_known,
                reserved_budget=estimate.reserved_budget,
            ),
            can_start=not reasons,
            blockers=reasons,
        )

    async def enforce(
        self,
        project_id: uuid.UUID,
        prompt: PromptVersionOut,
        items: list[tuple[uuid.UUID, dict[str, Any]]],
        profiles: list[ModelProfileOut],
        columns: list[Column],
        response_format: dict[str, Any] | None,
        budget_cap: Decimal | None,
    ) -> None:
        """Refuse, with a plain reason, a request that cannot run. Nothing has been written or called yet."""
        settings = self._settings
        messages = largest_request(prompt.system_template, prompt.user_template, items)
        checks = fit_checks(
            settings, messages, response_format, profiles, columns, await self._registry.profiles(project_id)
        )
        reasons = blockers(settings, checks, profiles, columns, budget_cap)
        if reasons:
            raise ValidationFailed(" ".join(reasons), {"blockers": reasons})

    async def _suggest(
        self, project_id: uuid.UUID, prompt: PromptVersionOut, profiles: list[ModelProfileOut], columns: list[Column]
    ) -> int | None:
        """One `max_tokens` that covers the longest answer seen from any chosen model (None without history)."""
        longest = []
        for profile in unique(profiles):
            seen = await self._repo.longest_answer(project_id, prompt.prompt_id, profile.model_name)
            if seen:
                longest.append(seen)
        if not longest:
            return None
        set_caps = [int(c.params["max_tokens"]) for c in columns if c.params.get("max_tokens")]
        current = max(set_caps) if len(set_caps) == len(columns) else None
        return suggested_max_tokens(max(longest), self._settings.max_tokens_suggestion_margin, current)
