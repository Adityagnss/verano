"""Unit tests for Improve's pure rules: failure tags, the best candidate, the verdict words and the writer history."""

import pytest

from app.core.config import Settings
from app.modules.assistant.domain import (
    HISTORY_WORDS,
    LABEL_NAMES,
    VERDICT_TEXT,
    best,
    history_outcome,
    prompt_diff,
    rule_tag,
    verdict_message,
)
from app.modules.assistant.proposals import keeps_inputs
from app.modules.assistant.schemas import CandidateOutcome, Reason
from app.modules.evaluation.plan import build_plan
from app.modules.evaluation.schemas import VerdictEvidence, VerdictLabel
from app.modules.evaluation.significance import CaseResult, compare
from app.modules.evaluation.verdicts import LOWER_TRUST, decide
from app.modules.prompts.domain import analyze

pytestmark = pytest.mark.unit


def test_rule_tags_best_candidate_and_diff() -> None:
    assert rule_tag(None, {"call_error"}) == "call_error"
    assert rule_tag("  ", {"exact_match"}) == "empty"
    assert rule_tag("I'm sorry, I can't help", {"exact_match"}) == "refusal"
    assert rule_tag("Billing!", {"allowed_values", "exact_match"}) == "format_broken"
    assert rule_tag("shipping", {"exact_match"}) == "wrong_label"
    assert best({"a": 0.4, "b": 0.7, "c": None}) == "b"
    assert "+[system]" not in prompt_diff(("Be brief.", None), ("Be brief.", None))
    assert "+Reply with one word." in prompt_diff(("Be brief.", None), ("Be brief.\nReply with one word.", None))


def cases(qualities: list[float]) -> dict[str, CaseResult]:
    return {f"c{i}": CaseResult(q, q >= 0.5) for i, q in enumerate(qualities)}


def evidence(label: VerdictLabel, lower_trust: bool = False) -> VerdictEvidence:
    plan = build_plan(Settings(), 0.05)
    found = compare(cases([0.9] * 40), cases([0.6] * 40), seed=1)
    base = decide(found, plan, 0, lower_trust)
    return base.model_copy(update={"label": label, "more_cases_needed": 12, "test_set_uses_before": 3})


EXPECTED_REASONS = {
    VerdictLabel.PROVEN_BETTER: Reason.PROVEN,
    VerdictLabel.BETTER_REUSED: Reason.NOT_PROVEN,
    VerdictLabel.BETTER_SMALL: Reason.NOT_PROVEN,
    VerdictLabel.NO_CLEAR_DIFFERENCE: Reason.NOT_PROVEN,
    VerdictLabel.WORSE: Reason.WORSE,
    VerdictLabel.NOT_ENOUGH_DATA: Reason.TOO_FEW_CASES,
}


@pytest.mark.parametrize("label", list(VerdictLabel))
def test_each_verdict_label_has_its_reason_and_plain_words(label: VerdictLabel) -> None:
    reason, message = verdict_message(evidence(label))
    assert reason is EXPECTED_REASONS[label]
    assert message.startswith(LABEL_NAMES[label])
    assert LOWER_TRUST not in message
    _, trusted = verdict_message(evidence(label, lower_trust=True))
    assert trusted == f"{message} ({LOWER_TRUST})."
    assert set(VERDICT_TEXT) == set(VerdictLabel)


def test_history_words_never_carry_numbers() -> None:
    words = [*HISTORY_WORDS.values(), history_outcome(CandidateOutcome.REJECTED, None)]
    assert not any(character.isdigit() for word in words for character in word)
    assert history_outcome(CandidateOutcome.BETTER, Reason.SELECTED) == "accepted"
    assert history_outcome(CandidateOutcome.NOT_BETTER, Reason.NOT_SELECTED) == "not better on validation"
    assert history_outcome(CandidateOutcome.NOT_BETTER, None) == "rejected"
    assert history_outcome(CandidateOutcome.ACCEPTED, Reason.SELECTED) == "accepted"


def test_a_candidate_must_keep_the_prompts_inputs_and_shape() -> None:
    system_only = analyze("You are Aria. Help the customer.", None)
    with_vars = analyze("Reply about {{ topic }}.", "{{ user_message }}")
    assert keeps_inputs(system_only, "You are Aria. Be brief.", None)
    # a user message added to a system-only prompt: same required inputs, but the case's attachment can't fill it
    assert not keeps_inputs(system_only, "You are Aria.", "{{ user_message }}")
    assert not keeps_inputs(with_vars, "Reply about {{ topic }}.", None)  # shape changed
    assert not keeps_inputs(with_vars, "Reply about {{ other }}.", "{{ user_message }}")  # inputs changed
    assert not keeps_inputs(system_only, None, None)
