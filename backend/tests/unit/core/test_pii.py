"""Personal-data scrubbing: labels for emails, phones and real cards, the owner's own patterns and nested values."""

import time

import pytest

from app.core.pii import ScrubConfig, luhn_ok, pattern_problem, scrub_text, scrub_value

pytestmark = pytest.mark.unit


def test_emails_phone_numbers_and_real_card_numbers_are_replaced_with_labels() -> None:
    text = "Mail ada@example.co.uk or call +44 20 7946 0958; card 4111 1111 1111 1111 thanks"
    cleaned, count = scrub_text(text, ScrubConfig())
    assert cleaned == "Mail [email] or call [phone]; card [card] thanks"
    assert count == 3


def test_a_number_that_fails_the_card_check_or_is_a_plain_date_or_order_number_is_kept() -> None:
    text = "Order 4471, shipped 2025-11-03, ref 4111 1111 1111 1112."
    cleaned, count = scrub_text(text, ScrubConfig())
    assert cleaned == text
    assert count == 0
    assert luhn_ok("4111111111111111")
    assert not luhn_ok("4111111111111112")


def test_the_owners_own_pattern_hides_matches_and_each_switch_turns_one_kind_off() -> None:
    config = ScrubConfig(patterns=(r"ACME-\d{6}",), emails=False)
    cleaned, count = scrub_text("id ACME-123456 mail a@b.io", config)
    assert cleaned == "id [hidden] mail a@b.io"
    assert count == 1
    assert scrub_text("a@b.io", ScrubConfig(enabled=False)) == ("a@b.io", 0)


@pytest.mark.parametrize("pattern", ["(a+)+$", "(.*a)*b", "", "x" * 201, "([unclosed"])
def test_a_pattern_that_could_run_forever_or_is_broken_is_refused(pattern: str) -> None:
    assert pattern_problem(pattern) is not None


@pytest.mark.timing
def test_a_refused_pattern_in_a_stored_config_is_skipped_so_scrubbing_stays_fast() -> None:
    started = time.perf_counter()
    cleaned, _ = scrub_text("a" * 5_000 + "!", ScrubConfig(patterns=("(a+)+$",)))
    assert cleaned.startswith("aaa")
    assert time.perf_counter() - started < 1


def test_scrubbing_reaches_nested_metadata_text_and_leaves_keys_and_numbers() -> None:
    value = {"user": {"email": "x@y.com", "age": 41}, "notes": ["call +1 415 555 0100", 3]}
    cleaned, count = scrub_value(value, ScrubConfig())
    assert cleaned == {"user": {"email": "[email]", "age": 41}, "notes": ["call [phone]", 3]}
    assert count == 2
