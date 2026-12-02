"""Catalog metadata -> caching and price fields on a model profile (ADR 0042)."""

from decimal import Decimal

import pytest

from app.core import litellm_prices
from app.modules.registry.domain import CACHE_DEFAULTS, OTHER_CACHE_DEFAULTS, ProfileDraft, build_profile
from app.modules.registry.plugins.litellm_metadata import lookup_metadata
from app.modules.registry.schemas import CachingStyle, ModelMetadata, ModelOverride, RawModel
from tests.unit.registry.test_domain import CATALOG, spec

pytestmark = [pytest.mark.unit, pytest.mark.registry]

D = Decimal


def profile(prefix: str, metadata: ModelMetadata | None, override: ModelOverride | None = None) -> ProfileDraft:
    return build_profile(CATALOG, spec(litellm_prefix=prefix), RawModel(id="m"), metadata, override)


def test_catalog_styles_and_prices_flow_into_the_profile() -> None:
    meta = ModelMetadata(
        caching_style=CachingStyle.MARKED,
        cache_read_price_per_mtok=D("0.3"),
        cache_write_price_per_mtok=D("3.75"),
        batch_input_price_per_mtok=D("1.5"),
        batch_output_price_per_mtok=D("7.5"),
        price_version="litellm-1-builtin",
    )
    built = profile("anthropic", meta)
    assert built.caching_style is CachingStyle.MARKED
    assert (built.cache_read_price_per_mtok, built.cache_write_price_per_mtok) == (D("0.3"), D("3.75"))
    assert (built.batch_input_price_per_mtok, built.batch_output_price_per_mtok) == (D("1.5"), D("7.5"))
    assert built.price_version == "litellm-1-builtin"
    assert (
        profile("openai", ModelMetadata(caching_style=CachingStyle.AUTOMATIC)).caching_style is CachingStyle.AUTOMATIC
    )


def test_cache_defaults_apply_per_provider_and_only_to_caching_models() -> None:
    marked = profile("anthropic", ModelMetadata(caching_style=CachingStyle.MARKED))
    assert (marked.min_cache_prefix_tokens, marked.cache_ttl_seconds) == CACHE_DEFAULTS["anthropic"]
    other = profile("unlisted", ModelMetadata(caching_style=CachingStyle.AUTOMATIC))
    assert (other.min_cache_prefix_tokens, other.cache_ttl_seconds) == OTHER_CACHE_DEFAULTS
    plain = profile("anthropic", ModelMetadata(caching_style=CachingStyle.NONE))
    assert (plain.min_cache_prefix_tokens, plain.cache_ttl_seconds) == (None, None)


def test_a_user_override_beats_the_catalog() -> None:
    meta = ModelMetadata(caching_style=CachingStyle.MARKED, cache_read_price_per_mtok=D("0.3"))
    override = ModelOverride(
        caching_style=CachingStyle.NONE,
        cache_read_price_per_mtok=D("9"),
        min_cache_prefix_tokens=7,
        price_version="mine",
    )
    built = profile("anthropic", meta, override)
    assert (built.caching_style, built.cache_read_price_per_mtok, built.price_version) == (
        CachingStyle.NONE,
        D(9),
        "mine",
    )
    kept = profile("anthropic", meta, ModelOverride(min_cache_prefix_tokens=7, cache_ttl_seconds=60))
    assert (kept.min_cache_prefix_tokens, kept.cache_ttl_seconds) == (7, 60)


def test_unknown_cache_and_batch_prices_stay_null_never_zero() -> None:
    built = profile("p", None)
    assert built.caching_style is CachingStyle.NONE
    assert built.cache_read_price_per_mtok is None
    assert built.cache_write_price_per_mtok is None
    assert built.batch_input_price_per_mtok is None
    assert built.batch_output_price_per_mtok is None
    assert built.price_version is None


def test_builtin_catalog_classifies_anthropic_as_marked_and_openai_as_automatic() -> None:
    marked = lookup_metadata("anthropic/claude-sonnet-4-5")
    auto = lookup_metadata("openai/gpt-4o")
    assert marked is not None and auto is not None
    assert (marked.caching_style, auto.caching_style) == (CachingStyle.MARKED, CachingStyle.AUTOMATIC)
    assert marked.cache_read_price_per_mtok is not None and marked.cache_read_price_per_mtok > 0
    assert marked.price_version == litellm_prices.price_version()
