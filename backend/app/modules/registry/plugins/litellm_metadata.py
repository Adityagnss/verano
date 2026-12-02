"""
LiteLLM metadata adapter.

The only place the registry touches LiteLLM: reads its bundled model metadata (context
window, output limit, per-token prices, cache and batch prices, whether prompts can be cached, mode) and its
per-provider list of supported
OpenAI-style parameters, converting both into a `ModelMetadata`. Unknown models return
None instead of raising, so discovery never fails because upstream metadata is missing.
"""

from decimal import Decimal

from app.core import litellm_prices

import litellm  # isort: skip

from app.modules.registry.schemas import CachingStyle, ModelMetadata

PER_MILLION = Decimal(1_000_000)


def _per_mtok(value: object) -> Decimal | None:
    return Decimal(str(value)) * PER_MILLION if isinstance(value, int | float) else None


def _positive_per_mtok(value: object) -> Decimal | None:
    """A price per million tokens, or None when absent or zero: a zero cache or batch price in a table is a gap."""
    price = _per_mtok(value)
    return price if price is not None and price > 0 else None


def _caching_style(info: dict[str, object]) -> CachingStyle | None:
    """None: LiteLLM says nothing about this model. Anthropic-family models (direct, Bedrock, Vertex) need explicit
    markers; others that support caching do it by themselves."""
    if "supports_prompt_caching" not in info:
        return None
    if not info.get("supports_prompt_caching"):
        return CachingStyle.NONE
    provider = str(info.get("litellm_provider") or "").lower()
    if provider == "anthropic" or (
        provider.startswith(("bedrock", "vertex_ai")) and "claude" in str(info.get("key", "")).lower()
    ):
        return CachingStyle.MARKED
    return CachingStyle.AUTOMATIC


def lookup_metadata(litellm_model: str) -> ModelMetadata | None:
    prefix, _, model = litellm_model.partition("/")
    try:
        info: dict[str, object] | None = dict(litellm.get_model_info(litellm_model))
    except Exception:
        info = None
    try:
        supported = litellm.get_supported_openai_params(model=model, custom_llm_provider=prefix)
    except Exception:
        supported = None
    if info is None and supported is None:
        return None
    info = info or {}
    max_input = info.get("max_input_tokens")
    max_output = info.get("max_output_tokens")
    system = info.get("supports_system_messages")
    return ModelMetadata(
        mode=str(info["mode"]) if info.get("mode") else None,
        context_window=max_input if isinstance(max_input, int) else None,
        max_output_tokens=max_output if isinstance(max_output, int) else None,
        input_price_per_mtok=_per_mtok(info.get("input_cost_per_token")),
        output_price_per_mtok=_per_mtok(info.get("output_cost_per_token")),
        supported_parameters=list(supported) if supported else None,
        supports_system_messages=system if isinstance(system, bool) else None,
        caching_style=_caching_style(info),
        cache_read_price_per_mtok=_positive_per_mtok(info.get("cache_read_input_token_cost")),
        cache_write_price_per_mtok=_positive_per_mtok(info.get("cache_creation_input_token_cost")),
        batch_input_price_per_mtok=_positive_per_mtok(info.get("input_cost_per_token_batches")),
        batch_output_price_per_mtok=_positive_per_mtok(info.get("output_cost_per_token_batches")),
        price_version=litellm_prices.price_version() if info else None,
    )
