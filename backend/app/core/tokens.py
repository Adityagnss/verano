"""
Token estimation.

`estimate_tokens` is a deliberately simple characters-per-token estimate (the ratio is a setting). It is used where
an upper-bound guess is enough and speed matters: sizing a request for the rate limiter's token bucket and checking
that a rendered prompt fits a model's context window.
`count_tokens` is the careful version for sizing a whole request: the model's own tokenizer where LiteLLM has one,
else a cautious estimate that is higher than the plain one. Billing never uses either; costs come from the
provider's reported token counts.
"""

import math
from collections.abc import Iterable

from app.core import litellm_prices  # noqa: F401  (sets the price list policy before litellm is imported)

import litellm  # isort: skip


def estimate_tokens(texts: Iterable[str], max_output: int | None, chars_per_token: int) -> int:
    return sum(len(text) for text in texts) // chars_per_token + 1 + (max_output or 0)


def cautious_estimate(texts: Iterable[str], chars_per_token: int) -> int:
    """Characters divided by one less than the usual ratio (at least 1), rounded up: YAML and code tokenize denser."""
    divisor = max(chars_per_token - 1, 1)
    return math.ceil(sum(len(text) for text in texts) / divisor)


# LiteLLM falls back to a generic tokenizer for models it has no tokenizer for, which can count fewer tokens than the
# provider will; a fit check or a reserved cost that is too low is the costly mistake, so counts are rounded up by this.
TOKENIZER_MARGIN = 1.1


def count_tokens(model: str | None, texts: Iterable[str], chars_per_token: int) -> int:
    """Tokens in `texts` by the model's tokenizer plus a safety margin, else a cautious estimate. Never raises."""
    items = list(texts)
    if model:
        try:
            counted = litellm.token_counter(model=model, text=items)
        except Exception:
            counted = None
        if isinstance(counted, int) and counted > 0:
            return math.ceil(counted * TOKENIZER_MARGIN)
    return cautious_estimate(items, chars_per_token)
