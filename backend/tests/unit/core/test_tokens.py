"""Token counting: the tokenizer path, the cautious fallback and the pinned price list."""

import os
import re

import pytest

from app.core import litellm_prices
from app.core.tokens import TOKENIZER_MARGIN, count_tokens, estimate_tokens

pytestmark = pytest.mark.unit

TEXT = ["You are a careful assistant. " * 40]


def test_a_known_model_is_counted_by_its_tokenizer() -> None:
    counted = count_tokens("openai/gpt-4o", TEXT, 4)
    assert counted > 0
    assert counted != estimate_tokens(TEXT, None, 4)


def test_a_tokenizer_count_is_rounded_up_by_the_safety_margin(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("app.core.tokens.litellm.token_counter", lambda **_: 1000)
    assert count_tokens("some/model", TEXT, 4) == round(1000 * TOKENIZER_MARGIN)


def test_the_fallback_is_at_least_the_plain_estimate_and_an_unknown_model_never_raises(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def broken(**_: object) -> int:
        raise RuntimeError("no tokenizer")

    monkeypatch.setattr("app.core.tokens.litellm.token_counter", broken)
    assert count_tokens("nope/unknown", TEXT, 4) >= estimate_tokens(TEXT, None, 4)
    assert count_tokens(None, TEXT, 4) >= estimate_tokens(TEXT, None, 4)
    assert count_tokens("nope/unknown", [""], 4) == 0


def test_price_list_is_pinned_to_the_bundled_copy_and_versioned() -> None:
    assert os.environ["LITELLM_LOCAL_MODEL_COST_MAP"] == "True"
    assert re.fullmatch(r"litellm-[\w.]+-builtin", litellm_prices.price_version())


def test_a_live_price_list_is_named_live(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("LITELLM_LOCAL_MODEL_COST_MAP", "False")
    assert litellm_prices.price_version().endswith("-live")
