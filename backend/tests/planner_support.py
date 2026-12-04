"""Builders shared by the planner tests: a model profile, a column, a prompt version, a 5,000-line YAML prompt."""

import uuid
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any

from app.modules.engine.columns import Column
from app.modules.prompts.schemas import PromptShape, PromptSource, PromptVersionOut
from app.modules.registry.schemas import CachingStyle, ModelProfileOut, PriceSource


def profile(
    name: str = "M",
    *,
    window: int | None = 100_000,
    max_output: int | None = None,
    price_in: str | None = "3",
    price_out: str | None = "15",
    style: CachingStyle = CachingStyle.NONE,
    read: str | None = None,
    write: str | None = None,
    min_prefix: int | None = None,
) -> ModelProfileOut:
    return ModelProfileOut(
        id=uuid.uuid4(),
        credential_id=uuid.uuid4(),
        provider="mock",
        model_name=name.lower(),
        display_name=name,
        litellm_model=f"mock/{name.lower()}",
        context_window=window,
        max_output_tokens=max_output,
        parameters={},
        supports_json_mode=False,
        supports_system_prompt=True,
        input_price_per_mtok=None if price_in is None else Decimal(price_in),
        output_price_per_mtok=None if price_out is None else Decimal(price_out),
        price_source=PriceSource.OVERRIDE,
        price_known=price_in is not None and price_out is not None,
        is_selected=True,
        caching_style=style,
        min_cache_prefix_tokens=min_prefix,
        cache_read_price_per_mtok=None if read is None else Decimal(read),
        cache_write_price_per_mtok=None if write is None else Decimal(write),
    )


def column(p: ModelProfileOut, runs: int = 1, **params: Any) -> Column:
    return Column(
        column_id=p.id, profile_id=p.id, set_name=None, runs=runs, params=params, base_params={}, overrides={}
    )


def prompt(system: str | None, user: str | None = None) -> PromptVersionOut:
    return PromptVersionOut(
        id=uuid.uuid4(),
        prompt_id=uuid.uuid4(),
        version=1,
        parent_version_id=None,
        system_template=system,
        user_template=user,
        variables=[],
        default_params={},
        source=PromptSource.MANUAL,
        change_reason=None,
        shape=PromptShape.SYSTEM_AND_USER if system and user else PromptShape.USER_ONLY,
        required_inputs=[],
        created_at=datetime.now(UTC),
    )


def big_yaml(lines: int = 5000) -> str:
    """A system prompt of `lines` lines of YAML rules (about 400,000 characters at 5,000 lines)."""
    return "\n".join(
        f"rule_{i:04d}: {{ id: {i}, severity: {'high' if i % 3 else 'low'}, "
        f"text: 'Treat tickets about topic {i} with care and cite policy {i}.' }}"
        for i in range(lines)
    )
