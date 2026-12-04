"""
Pure Prompt Studio logic: prompt shape, variables, rendering and the pre-run checks.

- `analyze` reads both templates' syntax trees once: which shape the prompt has, which
  `{{variables}}` it reads, and which inputs a test case must therefore provide (a
  system-only prompt also needs the "User message input"). A template that doesn't parse
  is reported with the template and line number.
- `render` turns one case's inputs into chat messages for any of the three shapes. All
  missing inputs are reported together; nothing is ever rendered as an empty string.
- `context_fits` counts (with the planner's counter, the same one the engine uses at Start) whether a rendered
  prompt plus the reply budget fits each model's context window; an unknown window is reported as unknown,
  not as fitting.
No I/O: the service supplies templates, inputs and model profiles.
"""

import re
import uuid
from dataclasses import dataclass
from typing import Any

from jinja2.exceptions import UndefinedError

from app.core.errors import ValidationFailed
from app.core.templates import TemplateSyntaxError, render_string, template_variables
from app.modules.gateway.schemas import Message
from app.modules.planner.counting import count_text_tokens
from app.modules.planner.fit import fits_window, reserved_output
from app.modules.prompts.schemas import ATTACHMENT_INPUT, USER_MESSAGE_INPUT, ContextFit, PromptShape
from app.modules.registry.schemas import ModelProfileOut

SHAPES: dict[tuple[bool, bool], PromptShape] = {
    (True, True): PromptShape.SYSTEM_AND_USER,
    (True, False): PromptShape.SYSTEM_ONLY,
    (False, True): PromptShape.USER_ONLY,
}
EXTRA_INPUTS: dict[PromptShape, tuple[str, ...]] = {PromptShape.SYSTEM_ONLY: (USER_MESSAGE_INPUT,)}


@dataclass(frozen=True)
class TemplateInfo:
    shape: PromptShape
    variables: list[str]
    required_inputs: list[str]


def shape_of(system_template: str | None, user_template: str | None) -> PromptShape:
    return SHAPES[(system_template is not None, user_template is not None)]


def _variables(label: str, template: str | None) -> set[str]:
    if template is None:
        return set()
    try:
        return template_variables(template)
    except TemplateSyntaxError as exc:
        message = f"The {label} prompt has a template error on line {exc.lineno}: {exc.message}"
        raise ValidationFailed(message, {"template": label, "line": exc.lineno}) from exc


def system_is_fixed(system_template: str | None) -> bool:
    """True when the system prompt has no case variables, so every case sends the same system message."""
    return bool(system_template) and not _variables("system", system_template)


def analyze(system_template: str | None, user_template: str | None) -> TemplateInfo:
    shape = shape_of(system_template, user_template)
    variables = sorted(_variables("system", system_template) | _variables("user", user_template))
    required = sorted({*variables, *EXTRA_INPUTS.get(shape, ())})
    return TemplateInfo(shape=shape, variables=variables, required_inputs=required)


TOOL_MENTION = re.compile(
    r"\b(?:tools?|function[ -]call(?:s|ing)?|lookup_[a-z_]+|[a-z]+_(?:order|lookup|search|api)"
    r"|call(?:s|ing)? (?:the )?[`'\"]?[a-z_]+[`'\"]? (?:tool|function|api))\b",
    re.I,
)
TOOLS_WARNING = (
    "Your prompt mentions tools. Verano does not run tools yet, so the model can only describe what it would do. "
    "Test cases and checks should not depend on a tool call; add the tool's result to the test case, or take tool "
    "rules out of scoring."
)


def tool_warnings(system_template: str | None, user_template: str | None) -> list[str]:
    """A warning when the prompt talks about tools, which a test here cannot run."""
    text = f"{system_template or ''}\n{user_template or ''}"
    return [TOOLS_WARNING] if TOOL_MENTION.search(text) else []


def missing_inputs(required: list[str], available: list[str]) -> list[str]:
    return sorted(set(required) - set(available))


def _render(template: str, inputs: dict[str, Any]) -> str:
    try:
        return render_string(template, **inputs)
    except UndefinedError as exc:
        raise ValidationFailed(f"The prompt uses a value this case doesn't have: {exc.message}") from exc


def render(system_template: str | None, user_template: str | None, inputs: dict[str, Any]) -> list[Message]:
    info = analyze(system_template, user_template)
    attachment = inputs.get(ATTACHMENT_INPUT)
    if attachment is not None and info.shape is PromptShape.SYSTEM_ONLY:
        inputs = {USER_MESSAGE_INPUT: attachment, **inputs}
    missing = missing_inputs(info.required_inputs, list(inputs))
    if missing:
        raise ValidationFailed(f"This case is missing: {', '.join(missing)}.", {"missing_inputs": missing})
    values = {name: "" if value is None else value for name, value in inputs.items()}
    messages = [Message(role="system", content=_render(system_template, values))] if system_template else []
    user = _render(user_template, values) if user_template else str(values[USER_MESSAGE_INPUT])
    if attachment is not None and user_template and ATTACHMENT_INPUT not in info.variables:
        user = f"{user}\n\n{attachment}"
    return [*messages, Message(role="user", content=user)]


def context_fits(
    messages: list[Message],
    profiles: list[ModelProfileOut],
    max_tokens: int | None,
    chars_per_token: int,
    default_output: int = 0,
    ceiling: int = 4_000_000,
) -> list[ContextFit]:
    """Counted per model with the planner's counter and the same reserved answer room the engine uses at Start."""
    texts = [message.content for message in messages]
    fits = []
    for profile in profiles:
        tokens = count_text_tokens(profile.litellm_model, texts, chars_per_token) + (
            reserved_output(profile, max_tokens, default_output) if default_output or max_tokens else 0
        )
        fits.append(
            ContextFit(
                model_profile_id=profile.id,
                display_name=profile.display_name,
                context_window=profile.context_window,
                estimated_tokens=tokens,
                fits=fits_window(tokens, profile.context_window, ceiling),
            )
        )
    return fits


def rollback_target(history: list[tuple[uuid.UUID | None, uuid.UUID | None]], current: uuid.UUID) -> uuid.UUID | None:
    """Where a label should go back to. `history` is a label's moves, newest first, as (from, to) version ids.
    The target is the version the newest move that arrived at `current` came from; None when there is nothing
    to go back to (the label was only ever set once)."""
    for before, after in history:
        if after == current:
            return before
    return None
