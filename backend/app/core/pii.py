"""
Personal data: removing emails, phone numbers, card-like numbers and the owner's own patterns from text (pure, no I/O).

Card-like numbers are replaced only when they pass the Luhn check, so order numbers stay. The owner's own patterns
are refused when they could run for very long. Used by traffic ingest and by test-case import.
"""

import re
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any, Final

EMAIL: Final = re.compile(r"[A-Za-z0-9._%+\-]+@[A-Za-z0-9\-]+(?:\.[A-Za-z0-9\-]+)*\.[A-Za-z]{2,}")
CARD_CANDIDATE: Final = re.compile(r"(?<![\w-])\d(?:[ -]?\d){12,18}(?![\w-])")
PHONE_CANDIDATE: Final = re.compile(r"(?<![\w.])\+?\d[\d\s().\-]{7,20}\d(?![\w])")
NESTED_QUANTIFIER: Final = re.compile(r"\([^)]*[+*][^)]*\)\s*[+*{]")
MAX_PATTERNS: Final = 10
MAX_PATTERN_CHARS: Final = 200


@dataclass(frozen=True)
class ScrubConfig:
    enabled: bool = True
    emails: bool = True
    phones: bool = True
    cards: bool = True
    patterns: tuple[str, ...] = ()


def luhn_ok(digits: str) -> bool:
    total = 0
    for index, char in enumerate(reversed(digits)):
        number = int(char)
        if index % 2 == 1:
            number *= 2
            if number > 9:
                number -= 9
        total += number
    return total % 10 == 0


def pattern_problem(pattern: str) -> str | None:
    """A reason the owner's own pattern is refused, or None. Patterns that could run for very long are refused."""
    if not pattern.strip():
        return "A pattern can't be empty."
    if len(pattern) > MAX_PATTERN_CHARS:
        return f"A pattern can be at most {MAX_PATTERN_CHARS} characters."
    if NESTED_QUANTIFIER.search(pattern):
        return "This pattern repeats a repeated group, which can make scrubbing very slow. Simplify it."
    try:
        re.compile(pattern)
    except re.error as error:
        return f"This pattern is not valid: {error}."
    return None


def _card(match: re.Match[str]) -> str:
    digits = re.sub(r"\D", "", match.group(0))
    return "[card]" if 13 <= len(digits) <= 19 and luhn_ok(digits) else match.group(0)


def _phone(match: re.Match[str]) -> str:
    text = match.group(0)
    digits = re.sub(r"\D", "", text)
    plausible = 9 <= len(digits) <= 15 and (text.startswith("+") or re.search(r"[\s().\-]", text) is not None)
    only_date = re.fullmatch(r"\d{4}-\d{2}-\d{2}", text) is not None
    return "[phone]" if plausible and not only_date else text


def scrub_text(text: str, config: ScrubConfig) -> tuple[str, int]:
    """The text with personal data replaced by a label such as [email], and how many were replaced."""
    if not config.enabled or not text:
        return text, 0
    total = 0
    steps: list[tuple[re.Pattern[str], Callable[[re.Match[str]], str]]] = []
    if config.cards:
        steps.append((CARD_CANDIDATE, _card))
    if config.emails:
        steps.append((EMAIL, lambda _m: "[email]"))
    if config.phones:
        steps.append((PHONE_CANDIDATE, _phone))
    for pattern in config.patterns:
        if pattern_problem(pattern) is None:
            steps.append((re.compile(pattern), lambda _m: "[hidden]"))
    for regex, replace in steps:
        found = 0

        def counted(match: re.Match[str], replace: Callable[[re.Match[str]], str] = replace) -> str:
            nonlocal found
            new = replace(match)
            if new != match.group(0):
                found += 1
            return new

        text = regex.sub(counted, text)
        total += found
    return text, total


def scrub_value(value: Any, config: ScrubConfig) -> tuple[Any, int]:
    """The same for every text inside a nested value (object keys are kept)."""
    if isinstance(value, str):
        return scrub_text(value, config)
    if isinstance(value, dict):
        total = 0
        out: dict[str, Any] = {}
        for key, item in value.items():
            out[key], count = scrub_value(item, config)
            total += count
        return out, total
    if isinstance(value, list):
        total = 0
        items = []
        for item in value:
            new, count = scrub_value(item, config)
            items.append(new)
            total += count
        return items, total
    return value, 0
