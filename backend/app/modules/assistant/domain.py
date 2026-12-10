"""
Pure improvement logic (DEVELOPMENT.md 5.2-5.4, base level). No I/O.

- `rule_tag` gives a failed case a free, rule-based tag from its output and the evaluators
  it failed: call_error, empty, refusal, format_broken, wrong_label, too_long, or
  low_quality when only a judge marked it down.
- `prompt_diff` is the unified diff between two prompt versions, shown on each candidate.
- `best` picks the candidate with the highest optimize-split quality.
- `VERDICT_TEXT` and `verdict_message` put the final test's `VerdictEvidence` (ROAD_TO_TRUST 4.4) in plain words: the
  label decides the reason and the sentence, and a two-split dataset adds that it is lower trust.
- `SELECTED_TEXT`, `NOT_SELECTED_TEXT`, `HISTORY_WORDS` and `history_outcome` word a round's choice on validation.
  The history the writer reads is the strategy and one of these words, never a number or a score.
"""

import difflib
import re

from app.modules.assistant.schemas import CandidateOutcome, Reason
from app.modules.evaluation.schemas import VerdictEvidence, VerdictLabel
from app.modules.evaluation.verdicts import LOWER_TRUST

CALL_ERROR = "call_error"
REFUSAL = re.compile(r"\b(i can(?:no|')t|i'm sorry|i am sorry|as an ai|i won't|unable to help)\b", re.I)
FORMAT_EVALUATORS = {"json_valid", "json_schema", "allowed_values", "constraints"}
LABEL_EVALUATORS = {"exact_match", "field_match"}
DIFFERENT_JUDGE = (
    "The candidate and the current prompt were scored with different checks or a different judge, "
    "so their scores can't be compared. Score both the same way and try again."
)
UNJUDGED = (
    "Some of the cases could not be judged, so there is no fair comparison to prove an improvement with. "
    "Use Score again on the experiments, then improve again."
)
VERDICT_TEXT: dict[VerdictLabel, tuple[Reason, str]] = {
    VerdictLabel.PROVEN_BETTER: (
        Reason.PROVEN,
        "Proven better: on {cases} fresh test cases the final prompt beat the original by {delta:+.1%} quality "
        "(the {level:.0%} interval is {low:+.1%} to {high:+.1%}, above the smallest gain worth proving, "
        "{min_effect:.1%}).",
    ),
    VerdictLabel.BETTER_REUSED: (
        Reason.NOT_PROVEN,
        "Better on a reused test set: {delta:+.1%} on {cases} cases (interval {low:+.1%} to {high:+.1%}). "
        "This test set was looked at {uses} times before, so this is not an independent check.",
    ),
    VerdictLabel.BETTER_SMALL: (
        Reason.NOT_PROVEN,
        "Better, but small: {delta:+.1%} on {cases} test cases. The interval ({low:+.1%} to {high:+.1%}) is above "
        "zero, but its lower end is below the smallest gain worth proving ({min_effect:.1%}).",
    ),
    VerdictLabel.NO_CLEAR_DIFFERENCE: (
        Reason.NOT_PROVEN,
        "No clear difference: {delta:+.1%} on {cases} test cases, within chance (interval {low:+.1%} to "
        "{high:+.1%}). Keep the original prompt, or add test cases and try again.",
    ),
    VerdictLabel.WORSE: (
        Reason.WORSE,
        "Worse: the final prompt scored {delta:+.1%} against the original on {cases} test cases (interval "
        "{low:+.1%} to {high:+.1%}). Keep the original prompt.",
    ),
    VerdictLabel.NOT_ENOUGH_DATA: (
        Reason.TOO_FEW_CASES,
        "Not enough data: {cases} test cases were judged and the plan needs {planned}. Add about {more} more cases "
        "to detect a gain of {min_effect:.1%}.",
    ),
}
LABEL_NAMES: dict[VerdictLabel, str] = {
    VerdictLabel.PROVEN_BETTER: "Proven better",
    VerdictLabel.BETTER_REUSED: "Better on a reused test set",
    VerdictLabel.BETTER_SMALL: "Better, but small",
    VerdictLabel.NO_CLEAR_DIFFERENCE: "No clear difference",
    VerdictLabel.WORSE: "Worse",
    VerdictLabel.NOT_ENOUGH_DATA: "Not enough data",
}
SELECTED_TEXT = (
    "Chosen on validation: better than the round's starting prompt after the correction for {count} candidate(s) "
    "compared."
)
NOT_SELECTED_TEXT = "Not better on validation."
REJECTED_WORD = "rejected"
HISTORY_WORDS: dict[tuple[CandidateOutcome, Reason | None], str] = {
    (CandidateOutcome.BETTER, Reason.SELECTED): "accepted",
    (CandidateOutcome.NOT_BETTER, Reason.NOT_SELECTED): "not better on validation",
    (CandidateOutcome.ACCEPTED, None): "accepted",
}


def rule_tag(output: str | None, failed: set[str]) -> str:
    if CALL_ERROR in failed:
        return CALL_ERROR
    if not (output or "").strip():
        return "empty"
    if REFUSAL.search(output or ""):
        return "refusal"
    if failed & FORMAT_EVALUATORS:
        return "format_broken"
    if failed & LABEL_EVALUATORS:
        return "wrong_label"
    if "length" in failed:
        return "too_long"
    return "low_quality"


def render_prompt(system_template: str | None, user_template: str | None) -> list[str]:
    lines = []
    if system_template:
        lines += ["[system]", *system_template.splitlines()]
    if user_template:
        lines += ["[user]", *user_template.splitlines()]
    return lines


def prompt_diff(old: tuple[str | None, str | None], new: tuple[str | None, str | None]) -> str:
    diff = difflib.unified_diff(render_prompt(*old), render_prompt(*new), "current", "candidate", lineterm="")
    return "\n".join(diff)


def best(qualities: dict[str, float | None]) -> str | None:
    scored = {key: value for key, value in qualities.items() if value is not None}
    return max(scored, key=lambda key: scored[key]) if scored else None


def verdict_message(evidence: VerdictEvidence) -> tuple[Reason, str]:
    """The reason and the plain words for a verdict; a two-split dataset says it is lower trust."""
    reason, text = VERDICT_TEXT[evidence.label]
    message = text.format(
        cases=evidence.cases,
        delta=evidence.difference,
        level=evidence.level,
        low=evidence.low,
        high=evidence.high,
        min_effect=evidence.min_effect,
        uses=evidence.test_set_uses_before,
        planned=evidence.planned_cases,
        more=evidence.more_cases_needed,
    )
    return reason, f"{message} ({LOWER_TRUST})." if evidence.lower_trust else message


def history_outcome(outcome: CandidateOutcome, reason: Reason | None) -> str:
    """How an earlier candidate ended, in one fixed phrase the writer can read without learning any score."""
    return HISTORY_WORDS.get((outcome, reason)) or HISTORY_WORDS.get((outcome, None), REJECTED_WORD)
