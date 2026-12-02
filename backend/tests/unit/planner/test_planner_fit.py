"""Full-request validation: a 5,000-line YAML prompt, the model's window, and one verdict for screen and engine."""

import uuid

import pytest

from app.core.config import Settings
from app.core.errors import ValidationFailed
from app.modules.planner.fit import fits_window, over_by
from app.modules.planner.validate import blockers, fit_checks, largest_request
from app.modules.prompts.domain import context_fits, render
from tests.planner_support import big_yaml, column, profile

pytestmark = pytest.mark.unit

CASE = uuid.uuid4()


def settings(**over: int) -> Settings:
    return Settings(_env_file=None, **over)  # type: ignore[arg-type]


def test_a_5000_line_yaml_prompt_is_big_and_rendered_uncut() -> None:
    system = big_yaml()
    assert len(system) > 200_000
    messages = render(system, None, {"user_message": "hello"})
    assert messages[0].content == system  # nothing truncated, nothing rewritten
    assert messages[0].content.count("\n") == 4999


def test_large_window_fits_small_window_refused_with_a_plain_message() -> None:
    cfg = settings()
    messages = render(big_yaml(), None, {"user_message": "hi"})
    big = profile("Big", window=2_000_000)
    small = profile("Small", window=8_000)
    columns = [column(big), column(small)]
    checks = fit_checks(cfg, messages, None, [big, small], columns, [big, small])
    by_name = {c.display_name: c for c in checks}
    assert by_name["Big"].fits is True and by_name["Big"].over_by is None
    refused = by_name["Small"]
    assert refused.fits is False
    assert refused.tokens_needed > 100_000
    assert refused.over_by == refused.tokens_needed - 8_000
    assert refused.suggested_models == ["Big"]
    reasons = blockers(cfg, checks, [big, small], columns, None)
    assert len(reasons) == 1
    text = reasons[0]
    assert "Small" in text and f"{refused.tokens_needed:,}" in text and "8,000" in text
    assert f"{refused.over_by:,}" in text and "Models that would fit: Big" in text


def test_no_other_model_fits_is_said_plainly() -> None:
    cfg = settings()
    messages = render(big_yaml(), None, {"user_message": "hi"})
    small = profile("Small", window=8_000)
    checks = fit_checks(cfg, messages, None, [small], [column(small)], [small])
    assert "None of your other models would fit" in blockers(cfg, checks, [small], [column(small)], None)[0]


def test_screen_and_engine_give_the_same_verdict() -> None:
    cfg = settings()
    messages = render(big_yaml(2000), None, {"user_message": "hi"})
    for window in (5_000, 60_000, 90_000, 2_000_000, None):
        p = profile("M", window=window, max_output=1_000)
        screen = context_fits(
            messages,
            [p],
            None,
            cfg.token_estimate_chars_per_token,
            cfg.engine_reservation_default_output_tokens,
            cfg.fit_abuse_ceiling_tokens,
        )[0]
        engine = fit_checks(cfg, messages, None, [p], [column(p)], [p])[0]
        assert (screen.fits, screen.estimated_tokens) == (engine.fits, engine.tokens_needed), window


def test_unknown_window_is_unknown_and_allowed() -> None:
    cfg = settings()
    messages = render(big_yaml(), None, {"user_message": "hi"})
    p = profile("Mystery", window=None)
    checks = fit_checks(cfg, messages, None, [p], [column(p)], [p])
    assert checks[0].fits is None and checks[0].over_by is None
    assert blockers(cfg, checks, [p], [column(p)], None) == []


def test_the_abuse_ceiling_refuses_an_absurd_request_whatever_the_window() -> None:
    assert fits_window(5_000_001, 10_000_000, 4_000_000) is False
    assert fits_window(5_000_001, None, 4_000_000) is False
    assert over_by(5_000_001, 10_000_000, 4_000_000) == 1_000_001
    cfg = settings(fit_abuse_ceiling_tokens=1_000)
    messages = render("x " * 20_000, None, {"user_message": "hi"})
    p = profile("Huge", window=10_000_000)
    checks = fit_checks(cfg, messages, None, [p], [column(p)], [p])
    assert checks[0].fits is False
    assert "Huge" in blockers(cfg, checks, [p], [column(p)], None)[0]


def test_reserved_output_counts_towards_the_window_and_the_largest_case_wins() -> None:
    cfg = settings()
    p = profile("M", window=10_000, max_output=9_000)
    short = render("hi", None, {"user_message": "a"})
    assert fit_checks(cfg, short, None, [p], [column(p)], [p])[0].fits is True
    assert fit_checks(cfg, short, None, [p], [column(p, max_tokens=9_999)], [p])[0].fits is False
    small, large = {"user_message": "a"}, {"user_message": "b" * 50}
    messages = largest_request("sys", None, [(CASE, small), (uuid.uuid4(), large)])
    assert messages[-1].content == large["user_message"]


def test_unknown_price_with_a_cap_is_refused_without_one_it_is_allowed() -> None:
    cfg = settings()
    messages = render("hi", None, {"user_message": "a"})
    unpriced = profile("Unpriced", price_in=None, price_out=None)
    columns = [column(unpriced)]
    checks = fit_checks(cfg, messages, None, [unpriced], columns, [unpriced])
    reasons = blockers(cfg, checks, [unpriced], columns, budget_cap=5)
    assert reasons == ["The price of Unpriced is unknown; set a price to use a budget cap."]
    assert blockers(cfg, checks, [unpriced], columns, budget_cap=None) == []
    priced = profile("Priced")
    assert blockers(cfg, checks, [priced], [column(priced)], budget_cap=5) == []


def test_validation_failed_carries_the_reasons() -> None:
    error = ValidationFailed("a b", {"blockers": ["a", "b"]})
    assert error.details == {"blockers": ["a", "b"]}
