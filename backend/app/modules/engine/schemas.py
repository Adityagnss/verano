"""
Engine schemas: experiment lifecycle states, per-call run states and split scope, and the
run configuration (models, runs per model, one parameter set per model, budget cap), the
cost preview, live progress per model, and the full record of each call.
"""

import uuid
from datetime import datetime
from decimal import Decimal
from enum import StrEnum
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.modules.engine.sampling import MAX_RUNS, normalize_params
from app.modules.evaluation.schemas import JudgeChoice


class ExperimentStatus(StrEnum):
    DRAFT = "draft"
    PLANNED = "planned"
    RUNNING = "running"
    PAUSED = "paused"
    EVALUATING = "evaluating"
    COMPLETED = "completed"
    CANCELLED = "cancelled"
    FAILED = "failed"


class RunStatus(StrEnum):
    PENDING = "pending"
    RUNNING = "running"
    SUCCEEDED = "succeeded"
    FAILED = "failed"
    SKIPPED = "skipped"


class SplitScope(StrEnum):
    ALL = "all"
    OPTIMIZE = "optimize"
    VALIDATE = "validate"
    HOLDOUT = "holdout"


class ExperimentOrigin(StrEnum):
    MANUAL = "manual"
    OPTIMIZATION = "optimization"


class ResponseFormatKind(StrEnum):
    """How the answer is asked for: free text, any JSON object, or JSON that fits the task's output schema."""

    TEXT = "text"
    JSON_OBJECT = "json_object"
    JSON_SCHEMA = "json_schema"


class ParamSet(BaseModel):
    """A named group of settings (for example "creative" and "strict") applied to every model of the run."""

    name: str = Field(min_length=1, max_length=60)
    params: dict[str, Any] = {}

    @field_validator("name")
    @classmethod
    def _trimmed(cls, name: str) -> str:
        if not name.strip():
            raise ValueError("A parameter set needs a name.")
        return name.strip()

    @field_validator("params")
    @classmethod
    def _sampling(cls, params: dict[str, Any]) -> dict[str, Any]:
        return normalize_params(params)


class ModelRun(BaseModel):
    model_profile_id: uuid.UUID
    runs: int = Field(default=1, ge=1, le=MAX_RUNS)
    params: dict[str, Any] = {}
    # Settings of this model only, by parameter set name: they win over the set's own value
    overrides: dict[str, dict[str, Any]] = {}

    @field_validator("params")
    @classmethod
    def _sampling(cls, params: dict[str, Any]) -> dict[str, Any]:
        return normalize_params(params)

    @field_validator("overrides")
    @classmethod
    def _override_sampling(cls, overrides: dict[str, dict[str, Any]]) -> dict[str, dict[str, Any]]:
        return {name: normalize_params(params) for name, params in overrides.items()}


class ReservationStatus(StrEnum):
    HELD = "held"
    SETTLED = "settled"
    RELEASED = "released"
    AMBIGUOUS = "ambiguous"


class StopKind(StrEnum):
    STOP_RUNS = "stop_runs"
    DROP_CANDIDATE = "drop_candidate"


class EarlyStopMode(StrEnum):
    OFF = "off"
    SHADOW = "shadow"
    ON = "on"


class OptimizationOptions(BaseModel):
    """Cost and time savings an experiment opts into (ADR 0042). None of them changes what is asked."""

    reuse_answers: bool = False
    skip_judge_on_hard_fail: bool = False
    early_stopping: EarlyStopMode = EarlyStopMode.SHADOW
    drop_weak_candidates: bool = False


class ExperimentCreate(BaseModel):
    name: str | None = Field(default=None, max_length=200)
    dataset_version_id: uuid.UUID | None = None
    split_scope: SplitScope = SplitScope.ALL
    models: list[ModelRun] = Field(min_length=1)
    # Run every model once per set below (none: each model runs with its own `params`)
    param_sets: list[ParamSet] = []
    response_format: ResponseFormatKind = ResponseFormatKind.TEXT
    budget_cap: Decimal | None = Field(default=None, gt=0)
    judge: JudgeChoice | None = None
    evaluator_set_version_id: uuid.UUID | None = None
    # Which saved prompt version to test; left out, the latest version of `prompt_id`, else of the first prompt
    prompt_version_id: uuid.UUID | None = None
    prompt_id: uuid.UUID | None = None
    # test only this many of the cases (the same ones every time); used by Improve's quick check
    sample_size: int | None = Field(default=None, ge=1)
    optimization: OptimizationOptions = OptimizationOptions()


class ResumeRequest(BaseModel):
    # a new, higher budget cap for a run that paused at its cap; left out, the cap stays as it is
    budget_cap: Decimal | None = Field(default=None, gt=0)


class ModelEstimate(BaseModel):
    model_profile_id: uuid.UUID
    display_name: str
    calls: int
    input_tokens: int
    output_tokens: int
    cost: Decimal | None
    # the same cost when the cached share of the prompt is read from the provider's cache; equals `cost` when
    # the model does not cache or a cache price is unknown (additive, ADR 0042)
    cost_low: Decimal | None = None


class ExperimentEstimate(BaseModel):
    cases: int
    calls: int
    input_tokens: int
    output_tokens: int
    generation_cost: Decimal | None
    judge_calls: int
    judge_cost: Decimal | None
    total_cost: Decimal | None
    price_known: bool
    judge_model: str | None = None
    judge_source: str | None = None
    models: list[ModelEstimate]
    # the estimate as a range (ADR 0042): high is no caching, low prices the cached share at the cache read price
    cost_low: Decimal | None = None
    cost_high: Decimal | None = None
    cost_known: bool = False
    price_version: str | None = None
    # the most the generation calls can cost: every call's input at full price plus its maximum answer
    reserved_budget: Decimal | None = None


class ScoringProgress(BaseModel):
    """How far the judges have got: answers scored out of answers to score."""

    done: int
    total: int


class ModelProgress(BaseModel):
    model_profile_id: uuid.UUID
    model: str
    total: int = 0
    succeeded: int = 0
    failed: int = 0
    skipped: int = 0
    cost: Decimal = Decimal(0)


class ReturnedModelOut(BaseModel):
    """A model id the provider reported, and how many calls it answered (`id` is null when none was reported)."""

    id: str | None
    calls: int


class ModelVersions(BaseModel):
    model_profile_id: uuid.UUID
    display_name: str
    returned: list[ReturnedModelOut]
    changed: bool


class ModelSetting(BaseModel):
    """One model as the run was configured; `params` are the settings that reach the model."""

    model_profile_id: uuid.UUID
    display_name: str
    provider: str
    model: str
    runs: int
    params: dict[str, Any]
    ignored_params: list[str]
    # The model itself and the parameter set this column ran (a column is a model, or a model with one set)
    profile_id: uuid.UUID | None = None
    param_set: str | None = None


class RunConfiguration(BaseModel):
    """What an experiment was set up with. `hash` is the same for the same configuration."""

    hash: str
    prompt_version_id: uuid.UUID
    prompt_version: int | None
    dataset_version_id: uuid.UUID
    evaluator_set_version_id: uuid.UUID
    split_scope: SplitScope
    judge_model: str | None
    response_format: ResponseFormatKind = ResponseFormatKind.TEXT
    models: list[ModelSetting]
    libraries: dict[str, str | None]


class ExperimentOut(BaseModel):
    id: uuid.UUID
    project_id: uuid.UUID
    name: str
    status: ExperimentStatus
    origin: ExperimentOrigin
    prompt_version_id: uuid.UUID
    prompt_id: uuid.UUID | None = None
    prompt_name: str | None = None
    dataset_version_id: uuid.UUID
    evaluator_set_version_id: uuid.UUID
    split_scope: SplitScope
    config: dict[str, Any]
    estimate: dict[str, Any] | None
    budget_cap: Decimal | None
    optimization: OptimizationOptions = OptimizationOptions()
    total_calls: int
    stop_reason: str | None
    progress: list[ModelProgress]
    scoring: ScoringProgress | None = None
    configuration: RunConfiguration
    model_versions: list[ModelVersions]
    created_at: datetime
    started_at: datetime | None
    completed_at: datetime | None
    # seconds left at the speed measured so far (only while running)
    eta_seconds: int | None = None


class TestCaseRunOut(BaseModel):
    __test__ = False
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    experiment_id: uuid.UUID
    dataset_item_id: uuid.UUID
    prompt_version_id: uuid.UUID
    model_profile_id: uuid.UUID
    provider: str
    model: str
    response_model: str | None
    param_set_key: str
    params: dict[str, Any]
    run_number: int
    status: RunStatus
    rendered_system_prompt: str | None
    rendered_user_prompt: str | None
    raw_output: str | None
    parsed_output: dict[str, Any] | None
    finish_reason: str | None
    error_type: str | None
    error_message: str | None
    attempts: int
    input_tokens: int | None
    output_tokens: int | None
    cost: Decimal | None
    latency_ms: int | None
    ttft_ms: int | None
    llm_call_id: uuid.UUID | None
    started_at: datetime | None
    completed_at: datetime | None
    trace_id: str | None
    span_id: str | None
