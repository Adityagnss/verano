"""
Advice shown before Start (ADR 0042 parts 4, 5 and 7). Pure: the service supplies the prompt, a sample case,
the models, the estimate and the answer history. Advice is only ever a suggestion; nothing here rewrites the
prompt, changes a setting or blocks a run.

- Cacheable share: the part of the rendered prompt that comes before the first case variable is the same for every
  case, so a provider can cache it. Variables near the top leave little to cache.
- Suggested `max_tokens`: the longest answer seen for this prompt and model, plus a margin.
- Repeat warning: at temperature 0 the runs after the first are likely to repeat the first.
"""

import math
from decimal import Decimal
from typing import Any

from app.modules.engine.columns import Column
from app.modules.engine.schemas import ModelEstimate
from app.modules.gateway.schemas import Message
from app.modules.planner.counting import count_text_tokens
from app.modules.planner.fit import reserved_output
from app.modules.planner.schemas import CacheShare
from app.modules.prompts.domain import analyze, render, system_is_fixed
from app.modules.registry.schemas import CachingStyle, ModelProfileOut

MARKER = "␟{name}␟"
CACHE_SHARE_MOVE = (
    "{variable} is on line {line} of the {where} prompt, so only about {share}% of it is the same for every case. "
    "Move it to the end to cache about {more}% more. This changes the prompt, so it is your call."
)
CACHE_SHARE_MOVE_OUT = (
    "{variable} is in the system prompt, so {models} cannot cache it: they cache the system prompt only when it is "
    "the same for every case. Move {variable} into the user prompt to cache about {more}% more. This changes the "
    "prompt, so it is your call."
)
REPEAT_WARNING = (
    "{models} runs at temperature 0 with {runs} runs, so runs 2 to {runs} will probably repeat run 1. "
    "Use 1 run, or a temperature above 0, to avoid paying for repeats."
)


def _join(messages: list[Message]) -> str:
    return "\n".join(message.content for message in messages)


def cache_prefix(
    system_template: str | None, user_template: str | None
) -> tuple[str, str | None, str | None, int | None, str]:
    """The text before the first case variable, which variable and where it is, and the same prompt with
    every variable empty. The prefix is the rendered prompt up to the first variable's marker."""
    variables = analyze(system_template, user_template).required_inputs
    marked = render(system_template, user_template, {name: MARKER.format(name=name) for name in variables})
    first: tuple[int, str, int, str] | None = None
    offset = 0
    for message in marked:
        for name in variables:
            at = message.content.find(MARKER.format(name=name))
            if at >= 0 and (first is None or offset + at < first[0]):
                first = (offset + at, name, message.content[:at].count("\n") + 1, message.role)
        offset += len(message.content) + 1
    empty = _join(render(system_template, user_template, dict.fromkeys(variables, "")))
    if first is None:
        return _join(marked), None, None, None, empty
    prefix = _join(marked)[: first[0]]
    return prefix, first[1], first[3], first[2], empty


def cache_share(
    system_template: str | None,
    user_template: str | None,
    sample_inputs: dict[str, Any],
    profiles: list[ModelProfileOut],
    threshold: float,
    chars_per_token: int,
) -> tuple[CacheShare, int]:
    """The share of a typical call that is the same for every case, and its size in tokens (for the estimate)."""
    sample = _join(render(system_template, user_template, sample_inputs))
    prefix, variable, where, line, empty = cache_prefix(system_template, user_template)
    model = profiles[0].litellm_model if profiles else None
    marked = [p for p in profiles if p.caching_style is CachingStyle.MARKED]
    if profiles and len(marked) == len(profiles):
        # Marked caches (Anthropic) get one marker, at the end of the system message: they cache the whole system
        # prompt when it is the same for every case, and nothing when a case variable is in it.
        fixed = system_is_fixed(system_template)
        prefix = (system_template or "") if fixed else ""
        if not fixed and system_template:
            # What could be cached once the case variables leave the system prompt: the system prompt without them.
            blanks = dict.fromkeys(analyze(system_template, "-").required_inputs, "")
            empty = render(system_template, "-", blanks)[0].content
    total = max(count_text_tokens(model, [sample], chars_per_token), 1)
    cached = min(count_text_tokens(model, [prefix], chars_per_token), total)
    share = cached / total
    advice = None
    if variable is not None and share < threshold and any(p.caching_style is not CachingStyle.NONE for p in profiles):
        possible = min(count_text_tokens(model, [empty], chars_per_token), total) / total
        more = round((possible - share) * 100)
        if more > 0 and marked and where == "system":
            names = ", ".join(sorted({p.display_name for p in marked}))
            advice = CACHE_SHARE_MOVE_OUT.format(variable="{{" + variable + "}}", models=names, more=more)
        elif more > 0:
            advice = CACHE_SHARE_MOVE.format(
                variable="{{" + variable + "}}", line=line, where=where, share=round(share * 100), more=more
            )
    return CacheShare(cacheable_fraction=round(share, 4), first_variable_line=line, advice=advice), cached


def suggested_max_tokens(longest_seen: int | None, margin: float, current: int | None) -> int | None:
    """The longest answer seen times the margin, rounded up. None with no history, or when the run already
    reserves no more than that."""
    if not longest_seen:
        return None
    suggestion = math.ceil(longest_seen * margin)
    return suggestion if current is None or suggestion < current else None


def repeat_warning(
    columns: list[Column], estimates: list[ModelEstimate], names: dict[Any, str]
) -> tuple[str | None, Decimal | None]:
    """A warning when a column runs more than once at temperature 0, and what runs 2..N cost (None if unknown)."""
    repeating = [c for c in columns if c.runs > 1 and c.params.get("temperature") == 0]
    if not repeating:
        return None, None
    by_column = {e.model_profile_id: e for e in estimates}
    waste: Decimal | None = Decimal(0)
    for column in repeating:
        entry = by_column.get(column.column_id)
        if waste is None or entry is None or entry.cost is None:
            waste = None
        else:
            waste += entry.cost * (column.runs - 1) / column.runs
    runs = max(c.runs for c in repeating)
    label = ", ".join(sorted({names[c.column_id] for c in repeating}))
    return REPEAT_WARNING.format(models=label, runs=runs), waste


def reserved_for(profile: ModelProfileOut, columns: list[Column], default: int) -> int:
    """The answer room this model keeps: the largest `max_tokens` of its columns, else its own maximum."""
    return max(
        (reserved_output(profile, c.params.get("max_tokens"), default) for c in columns if c.profile_id == profile.id),
        default=reserved_output(profile, None, default),
    )
