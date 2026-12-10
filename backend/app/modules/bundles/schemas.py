"""
Bundle schemas: one experiment captured completely in one JSON file (`bundle_version` 1), and what importing one
gives back. A bundle holds the dataset version with a content hash and a split for every case, the prompt, the
models with their settings and the model each provider reported, the checks and the judge, the seeds, the analysis
plan, the test-set use count, Verano's version and commit, and the results. It never holds keys or credential ids:
a bundle is rerun on whatever models the importing project has. Case data may be left out, and only the hashes stay.
The dataset also carries the Task Spec the cases were made for, because scoring a rerun needs it.
"""

import uuid
from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, Field

from app.modules.datasets.schemas import ItemSource, Split, SplitMode
from app.modules.engine.schemas import ExperimentOrigin, ExperimentStatus, SplitScope
from app.modules.evaluation.schemas import AnalysisPlan, EvaluatorConfigIn, ModelMetricsOut, VerdictEvidence
from app.modules.generator.schemas import TaskSpec


class VeranoInfo(BaseModel):
    version: str
    commit: str | None


class BundleExperiment(BaseModel):
    id: uuid.UUID
    name: str
    origin: ExperimentOrigin
    status: ExperimentStatus
    split_scope: SplitScope
    config_hash: str
    config: dict[str, Any]
    optimization: dict[str, Any]
    started_at: datetime | None
    completed_at: datetime | None


class CaseData(BaseModel):
    inputs: dict[str, Any]
    expected_output: str | None
    rubric: list[Any] | None
    context: list[Any]


class BundleCase(BaseModel):
    id: uuid.UUID
    content_hash: str = Field(pattern="^[0-9a-f]{64}$")
    split: Split
    category: str
    source: ItemSource
    data: CaseData | None


class BundleDataset(BaseModel):
    dataset_version_id: uuid.UUID
    version: int
    split_mode: SplitMode | None
    split_seed: int | None
    holdout_ratio: float | None
    validate_ratio: float | None
    cases_included: bool
    cases: list[BundleCase]
    task_spec: TaskSpec | None = None


class BundlePrompt(BaseModel):
    prompt_version_id: uuid.UUID
    version: int
    system_template: str | None
    user_template: str | None


class BundleModel(BaseModel):
    model_profile_id: uuid.UUID
    provider: str
    model: str
    params: dict[str, Any]
    runs: int
    param_set: str | None
    price_version: str | None
    reported_models: list[str]


class BundleJudge(BaseModel):
    model: str
    version: str | None


class BundleEvaluators(BaseModel):
    evaluator_set_version_id: uuid.UUID
    checks: list[EvaluatorConfigIn]
    judge: BundleJudge | None


class BundleSeeds(BaseModel):
    split_seed: int | None
    sample_seed: int | None
    significance_seed: int | None


class BundleTestSet(BaseModel):
    uses_before: int
    reused: bool


class BundleCaseResult(BaseModel):
    case_id: uuid.UUID
    model_profile_id: uuid.UUID
    quality: float
    passed: bool


class BundleResults(BaseModel):
    evaluation_run_id: uuid.UUID | None
    models: list[ModelMetricsOut]
    cases: list[BundleCaseResult]
    verdict: VerdictEvidence | None
    against_experiment_id: uuid.UUID | None


class ExperimentBundle(BaseModel):
    bundle_version: Literal[1] = 1
    kind: Literal["verano.experiment"] = "verano.experiment"
    created_at: datetime
    verano: VeranoInfo
    experiment: BundleExperiment
    dataset: BundleDataset
    prompt: BundlePrompt
    models: list[BundleModel]
    evaluators: BundleEvaluators
    seeds: BundleSeeds
    analysis_plan: AnalysisPlan
    test_set: BundleTestSet
    results: BundleResults


class BundleImportOut(BaseModel):
    dataset_version_id: uuid.UUID
    prompt_version_id: uuid.UUID
    evaluator_set_version_id: uuid.UUID
    experiment_id: uuid.UUID | None
    cases_matched: bool
