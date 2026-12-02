"""
One token count for the whole planner, the prompt check screen and the engine (ADR 0042 part 3).

The count comes from the gateway's `count_tokens` (the model's own tokenizer where LiteLLM has one,
else a cautious estimate above characters / 4). Until that function exists the plain characters-per-token
estimate is used, so the planner never breaks.
"""

from collections.abc import Iterable

from app.core import tokens
from app.core.tokens import estimate_tokens


def count_text_tokens(model: str | None, texts: Iterable[str], chars_per_token: int) -> int:
    counter = getattr(tokens, "count_tokens", None)
    if counter is not None:
        return int(counter(model, texts, chars_per_token))
    return estimate_tokens(texts, 0, chars_per_token)
