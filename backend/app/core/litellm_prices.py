"""
LiteLLM price list policy (ADR 0042).

LiteLLM downloads a fresh price list at import unless told not to, so a cost could change with the network. With
`litellm_use_builtin_prices` on (the default) the copy bundled with the installed version is always used, which
makes a cost repeatable offline. Import this module (or call `use_builtin_prices`) before `import litellm`.
"""

import os
from importlib import metadata

from app.core.config import get_settings


def use_builtin_prices() -> None:
    if get_settings().litellm_use_builtin_prices:
        os.environ["LITELLM_LOCAL_MODEL_COST_MAP"] = "True"


def price_version() -> str:
    """Names the price list a cost came from, for example `litellm-1.111.1-builtin`."""
    try:
        version = metadata.version("litellm")
    except metadata.PackageNotFoundError:
        version = "unknown"
    builtin = os.environ.get("LITELLM_LOCAL_MODEL_COST_MAP", "").lower() == "true"
    return f"litellm-{version}-{'builtin' if builtin else 'live'}"


use_builtin_prices()
