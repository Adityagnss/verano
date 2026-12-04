"""`reasoning_effort` reaches each provider in the form it accepts: LiteLLM translates it where it can (Anthropic gets
`output_config.effort`), and Verano forces the raw field only where LiteLLM would otherwise refuse it."""

from types import SimpleNamespace
from typing import Any

import litellm
import pytest

from app.modules.gateway.plugins.litellm_client import LiteLLMClient


def target(model: str) -> Any:
    return SimpleNamespace(
        profile=SimpleNamespace(litellm_model=model), api_key=None, api_base=None, provider_display_name="Provider"
    )


async def sent_kwargs(monkeypatch: pytest.MonkeyPatch, model: str) -> dict[str, Any]:
    seen: dict[str, Any] = {}

    async def fake(**kwargs: Any) -> Any:
        seen.update(kwargs)
        choice = SimpleNamespace(message=SimpleNamespace(content="ok"), finish_reason="stop")
        usage = SimpleNamespace(prompt_tokens=1, completion_tokens=1)
        return SimpleNamespace(choices=[choice], usage=usage, model=model)

    monkeypatch.setattr(litellm, "acompletion", fake)
    await LiteLLMClient().acompletion(target(model), [], {"reasoning_effort": "low"}, 5)
    return seen


async def test_anthropic_gets_effort_through_litellms_mapping_not_raw(monkeypatch: pytest.MonkeyPatch) -> None:
    kwargs = await sent_kwargs(monkeypatch, "anthropic/claude-sonnet-5-5")
    assert kwargs["reasoning_effort"] == "low"
    assert "allowed_openai_params" not in kwargs


async def test_a_model_litellm_does_not_map_still_gets_the_raw_field(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(litellm, "get_supported_openai_params", lambda model: ["temperature"])
    kwargs = await sent_kwargs(monkeypatch, "xai/grok-4")
    assert kwargs["allowed_openai_params"] == ["reasoning_effort"]
