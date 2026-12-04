"""
Answer reuse (ADR 0042, part 6): an exact repeat of a model call is answered from storage, with no model call.

The key is a SHA-256 over everything that shapes the answer: the project, the model and its deployment, the exact
parameters sent (response format, tools and seed are among them), the rendered messages, the test case and its inputs,
the run number and the seed. The run number is part of the key, so run 1 is never reused as run 2. This cache is
separate from the judge cache (ADR 0021): a reused answer is scored like any other, so changed criteria re-judge it.
A reused call is recorded with `attempts = 0` (a real call has at least one), cost 0 and 0 tokens.
"""

import hashlib
import json
import uuid
from typing import Any

from app.core.config import Settings
from app.core.errors import AppError
from app.modules.engine.models import Experiment
from app.modules.engine.schemas import OptimizationOptions
from app.modules.gateway.domain import PASSTHROUGH_PARAMETERS, allowed_parameters, filter_params
from app.modules.gateway.schemas import Message
from app.modules.registry.schemas import CallTarget, ParameterRange


def reuse_enabled(experiment: Experiment, settings: Settings) -> bool:
    """Both the workspace setting and this experiment's opt-in must be on."""
    if not settings.answer_cache_enabled:
        return False
    return OptimizationOptions.model_validate(experiment.optimization or {}).reuse_answers


def sent_params(target: CallTarget, params: dict[str, Any], json_mode_parameter: str) -> dict[str, Any]:
    """The parameters the gateway will send (after its filter); the stored ones when the filter refuses them, so the
    gateway reports that refusal itself. The engine and the estimate both key answers on this."""
    allowed = allowed_parameters(target.profile, json_mode_parameter)
    allowed.update({name: ParameterRange() for name in params if name in PASSTHROUGH_PARAMETERS})
    try:
        return dict(filter_params(params, allowed).sent)
    except AppError:
        return dict(params)


def answer_key(
    project_id: uuid.UUID,
    target: CallTarget,
    sent_params: dict[str, Any],
    messages: list[Message],
    dataset_item_id: uuid.UUID,
    inputs: dict[str, Any],
    run_number: int,
) -> str:
    profile = target.profile
    payload = {
        "project": str(project_id),
        "model": profile.litellm_model,
        "model_name": profile.model_name,
        "provider": profile.provider,
        "api_base": target.api_base,
        "params": sent_params,
        "response_format": sent_params.get("response_format"),
        "tools": sent_params.get("tools"),
        "messages": [[m.role, m.content] for m in messages],
        "item": str(dataset_item_id),
        "inputs": hashlib.sha256(_canonical(inputs).encode()).hexdigest(),
        "run": run_number,
        "seed": sent_params.get("seed"),
    }
    return hashlib.sha256(_canonical(payload).encode()).hexdigest()


def _canonical(value: Any) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), default=str, ensure_ascii=False)
