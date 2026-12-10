"""
Experiment bundles: exporting a finished experiment as one file and importing a bundle into a project.

Export reads everything through the services that own it (experiments, results, datasets, prompts, checks, call
history). With `against` the bundle also carries the verdict of comparing the experiment with an earlier one; that
comparison records its test-set look first, so the use count in the bundle includes it, and it is the only thing
export writes. The bundle holds no keys or credential ids, and case data can be left out so only the fingerprints
stay.
Import checks the cases against their fingerprints, then saves the checks, the prompt, the Task Spec and the cases as
new versions of this project (cases that a version of the project already holds are reused). It can then start the
experiment again on this project's own models, with the analysis plan the bundle carries. Nothing is saved when
anything fails: the request is one transaction.
"""

import uuid
from decimal import Decimal
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app import __version__
from app.core.config import Settings
from app.core.container import Container
from app.core.errors import AppError, Conflict, ValidationFailed
from app.core.security import Principal, utcnow
from app.modules.bundles.domain import (
    case_pairs,
    case_result_entries,
    frozen_rows,
    mismatched_cases,
    missing_models,
    remap_models,
    scrub,
)
from app.modules.bundles.schemas import (
    BundleCase,
    BundleDataset,
    BundleEvaluators,
    BundleExperiment,
    BundleImportOut,
    BundleJudge,
    BundleModel,
    BundlePrompt,
    BundleResults,
    BundleSeeds,
    BundleTestSet,
    CaseData,
    ExperimentBundle,
    VeranoInfo,
)
from app.modules.datasets.domain import case_content_hash
from app.modules.datasets.models import DatasetVersion
from app.modules.datasets.service import DatasetService
from app.modules.engine.columns import request_fields
from app.modules.engine.models import Experiment
from app.modules.engine.schemas import ExperimentCreate, ExperimentOrigin, ModelSetting, OptimizationOptions
from app.modules.engine.service import FINISHED, ExperimentService
from app.modules.evaluation.comparisons import case_results
from app.modules.evaluation.plan import build_plan
from app.modules.evaluation.results import ResultsService
from app.modules.evaluation.schemas import AnalysisPlan, EvaluatorConfigIn, JudgeChoice, VerdictEvidence
from app.modules.evaluation.service import EvaluatorSetService
from app.modules.evaluation.significance import seed_for
from app.modules.gateway.history import CallHistoryService
from app.modules.gateway.schemas import CallPurpose
from app.modules.generator.models import TaskSpecRecord
from app.modules.generator.repository import TaskSpecRepository
from app.modules.generator.schemas import TASK_SPEC_SCHEMA_VERSION, TaskSpec, TaskSpecStatus
from app.modules.projects.schemas import ProjectOut
from app.modules.prompts.schemas import PromptCreate
from app.modules.prompts.service import PromptService
from app.modules.registry.service import RegistryService

IMPORT_KIND = "bundle"
IMPORT_NAME = "Imported: {name}"
REPRODUCTION_NAME = "Reproduction: {name}"
IMPORT_REASON = "Imported with the bundle of {name}."
NAME_LIMIT = 200
LISTED_MISMATCHES = 20
BYTES_PER_MB = 1_000_000
NOT_FINISHED = "Wait until this experiment has finished before exporting it."
TOO_LARGE_EXPORT = (
    "This bundle is {size} MB, over the {limit} MB limit (VERANO_BUNDLE_MAX_BYTES). "
    "Export it without the case data (include_cases=false)."
)
TOO_LARGE_IMPORT = "This bundle is larger than the {limit} MB limit (VERANO_BUNDLE_MAX_BYTES)."
HASH_MISMATCH = (
    "{count} case(s) in this bundle don't match their fingerprint, so the bundle was changed after it was exported."
)
NO_CASE_DATA = (
    "This bundle holds only fingerprints of its cases, and no dataset version in this project has exactly these "
    "cases. Export it again with the case data (include_cases=true)."
)
MISSING_MODELS = "Add these models to this project first (Connect models): {models}."
MISSING_JUDGE = "Add the judge model {model} to this project first (Connect models)."
SAMPLED = (
    "This experiment tested a sample of the cases. A rerun here would pick other cases, so import it without "
    "running it."
)


class BundleTooLarge(AppError):
    status_code = 413
    code = "bundle_too_large"


def megabytes(size: int) -> int:
    return size // BYTES_PER_MB


class BundleService:
    def __init__(
        self,
        session: AsyncSession,
        settings: Settings,
        experiments: ExperimentService,
        results: ResultsService,
        datasets: DatasetService,
        registry: RegistryService,
        prompts: PromptService,
        evaluators: EvaluatorSetService,
        history: CallHistoryService,
    ) -> None:
        self._session = session
        self._settings = settings
        self._experiments = experiments
        self._results = results
        self._datasets = datasets
        self._registry = registry
        self._prompts = prompts
        self._evaluators = evaluators
        self._history = history
        self._specs = TaskSpecRepository(session)

    @classmethod
    def from_container(cls, session: AsyncSession, container: Container) -> "BundleService":
        settings = container.settings
        registry = RegistryService(session, container)
        return cls(
            session,
            settings,
            ExperimentService.from_container(session, container),
            ResultsService.from_container(session, container),
            DatasetService(session, settings),
            registry,
            PromptService(session, registry, settings),
            EvaluatorSetService(session),
            CallHistoryService(session),
        )

    async def export(
        self, project: ProjectOut, experiment_id: uuid.UUID, include_cases: bool, against: uuid.UUID | None
    ) -> bytes:
        row = await self._experiments.experiment_row(project.id, experiment_id)
        if row.status not in FINISHED:
            raise Conflict(NOT_FINISHED)
        out = await self._experiments.get(project.id, experiment_id)
        verdict: VerdictEvidence | None = None
        significance_seed: int | None = None
        if against is not None:
            comparison = await self._results.compare_versions(project.id, experiment_id, against)
            if len(comparison.models) == 1:
                only = comparison.models[0]
                verdict = only.evidence
                significance_seed = seed_for(row.id, against, only.model_profile_id)
        version = await self._datasets.approved_version(project.id, row.dataset_version_id)
        prompt = await self._prompts.get_version(project.id, row.prompt_version_id)
        look = await self._datasets.look_for_experiment(row.id)
        plan = (
            AnalysisPlan.model_validate(row.config["analysis_plan"])
            if "analysis_plan" in row.config
            else build_plan(self._settings, project.min_effect)
        )
        reported = {v.model_profile_id: [r.id for r in v.returned if r.id] for v in out.model_versions}
        prices = {str(p["id"]): p.get("price_version") for p in row.snapshot.get("profiles", [])}
        bundle = ExperimentBundle(
            created_at=utcnow(),
            verano=VeranoInfo(version=__version__, commit=self._settings.build_commit or None),
            experiment=BundleExperiment(
                id=row.id,
                name=row.name,
                origin=row.origin,
                status=row.status,
                split_scope=row.split_scope,
                config_hash=out.configuration.hash,
                config=scrub(row.config),
                optimization=row.optimization,
                started_at=row.started_at,
                completed_at=row.completed_at,
            ),
            dataset=await self._dataset(project.id, version, include_cases),
            prompt=BundlePrompt(
                prompt_version_id=prompt.id,
                version=prompt.version,
                system_template=prompt.system_template,
                user_template=prompt.user_template,
            ),
            models=[self._model(m, reported, prices) for m in out.configuration.models],
            evaluators=await self._checks(project.id, row),
            seeds=BundleSeeds(split_seed=version.split_seed, sample_seed=None, significance_seed=significance_seed),
            analysis_plan=plan,
            test_set=BundleTestSet(uses_before=look.uses_before if look else 0, reused=look.reused if look else False),
            results=await self._outcomes(project.id, row, verdict, against),
        )
        raw = bundle.model_dump_json().encode()
        if len(raw) > self._settings.bundle_max_bytes:
            raise BundleTooLarge(
                TOO_LARGE_EXPORT.format(
                    size=f"{len(raw) / BYTES_PER_MB:.1f}", limit=megabytes(self._settings.bundle_max_bytes)
                )
            )
        return raw

    async def _dataset(self, project_id: uuid.UUID, version: DatasetVersion, include_cases: bool) -> BundleDataset:
        record = await self._specs.get(project_id, version.task_spec_id) if version.task_spec_id else None
        cases = [
            BundleCase(
                id=item.id,
                content_hash=item.content_hash
                or case_content_hash(item.inputs, item.expected_output, item.rubric, item.context),
                split=item.split,
                category=item.category,
                source=item.source,
                data=CaseData(
                    inputs=item.inputs, expected_output=item.expected_output, rubric=item.rubric, context=item.context
                )
                if include_cases
                else None,
            )
            for item in await self._datasets.items(version.id)
        ]
        return BundleDataset(
            dataset_version_id=version.id,
            version=version.version,
            split_mode=version.split_mode,
            split_seed=version.split_seed,
            holdout_ratio=version.holdout_ratio,
            validate_ratio=version.validate_ratio,
            cases_included=include_cases,
            cases=cases,
            task_spec=TaskSpec.model_validate(record.spec) if record else None,
        )

    async def _checks(self, project_id: uuid.UUID, row: Experiment) -> BundleEvaluators:
        scored_with = await self._results.scored_with(row) or row.evaluator_set_version_id
        version = await self._evaluators.get_version(project_id, scored_with)
        reported = await self._history.reported_models(row.id, CallPurpose.JUDGE)
        return BundleEvaluators(
            evaluator_set_version_id=version.id,
            checks=[
                EvaluatorConfigIn.model_validate(e.model_dump(exclude={"id", "position"})) for e in version.evaluators
            ],
            judge=None
            if version.judge is None
            else BundleJudge(model=version.judge.model, version=", ".join(reported) or None),
        )

    async def _outcomes(
        self, project_id: uuid.UUID, row: Experiment, verdict: VerdictEvidence | None, against: uuid.UUID | None
    ) -> BundleResults:
        results = await self._results.results(project_id, row.id, None)
        outcomes = await self._results.outcomes(row)
        per_model = {
            m.model_profile_id: case_results(o for o in outcomes if o.model_profile_id == m.model_profile_id)
            for m in results.models
        }
        return BundleResults(
            evaluation_run_id=results.evaluation_run.id if results.evaluation_run else None,
            models=results.models,
            cases=case_result_entries(per_model),
            verdict=verdict,
            against_experiment_id=against,
        )

    async def import_bundle(
        self,
        project: ProjectOut,
        principal: Principal,
        bundle: ExperimentBundle,
        run: bool,
        budget_cap: Decimal | None,
    ) -> BundleImportOut:
        cases = bundle.dataset.cases
        wrong = mismatched_cases(cases)
        if wrong:
            raise ValidationFailed(
                HASH_MISMATCH.format(count=len(wrong)), {"cases": [str(i) for i in wrong[:LISTED_MISMATCHES]]}
            )
        if run and "sample_size" in bundle.experiment.config:
            raise ValidationFailed(SAMPLED)
        profiles = await self._registry.profiles(project.id)
        targets = {(p.provider, p.model_name): p.id for p in profiles}
        judge_choice = None
        if bundle.evaluators.judge is not None:
            wanted = bundle.evaluators.judge.model
            found = next((p for p in profiles if p.model_name == wanted), None)
            if found is None:
                raise ValidationFailed(MISSING_JUDGE.format(model=wanted))
            judge_choice = JudgeChoice(credential_id=found.credential_id, model=wanted)
        if run:
            missing = missing_models(bundle.models, set(targets))
            if missing:
                raise ValidationFailed(MISSING_MODELS.format(models=", ".join(missing)), {"models": missing})
        held = await self._datasets.version_with_cases(project.id, case_pairs(cases))
        if held is None and any(case.data is None for case in cases):
            raise ValidationFailed(NO_CASE_DATA)
        name = bundle.experiment.name
        evaluator_version = await self._evaluators.create_version(
            project.id, bundle.evaluators.checks, IMPORT_REASON.format(name=name), principal, judge_choice
        )
        prompt = await self._prompts.create(
            project,
            principal,
            PromptCreate(
                name=IMPORT_NAME.format(name=name)[:NAME_LIMIT],
                system_template=bundle.prompt.system_template,
                user_template=bundle.prompt.user_template,
            ),
        )
        dataset_version_id = (
            held.id
            if held is not None
            else await self._freeze(project.id, bundle, evaluator_version.id, prompt.latest_version.id, principal)
        )
        experiment_id = None
        if run:
            body = ExperimentCreate(
                name=REPRODUCTION_NAME.format(name=name)[:NAME_LIMIT],
                dataset_version_id=dataset_version_id,
                split_scope=bundle.experiment.split_scope,
                evaluator_set_version_id=evaluator_version.id,
                judge=judge_choice,
                budget_cap=budget_cap,
                optimization=OptimizationOptions.model_validate(bundle.experiment.optimization).model_copy(
                    update={"reuse_answers": False}
                ),
                **request_fields(remap_models(bundle.experiment.config, bundle.models, targets)),
            )
            started = await self._experiments.start(
                project.id,
                principal,
                body,
                ExperimentOrigin.MANUAL,
                prompt.latest_version.id,
                analysis_plan=bundle.analysis_plan,
            )
            experiment_id = started.id
        return BundleImportOut(
            dataset_version_id=dataset_version_id,
            prompt_version_id=prompt.latest_version.id,
            evaluator_set_version_id=evaluator_version.id,
            experiment_id=experiment_id,
            cases_matched=held is not None,
        )

    async def _freeze(
        self,
        project_id: uuid.UUID,
        bundle: ExperimentBundle,
        evaluator_set_version_id: uuid.UUID,
        prompt_version_id: uuid.UUID,
        principal: Principal,
    ) -> uuid.UUID:
        spec = bundle.dataset.task_spec
        record = None
        if spec is not None:
            record = TaskSpecRecord(
                project_id=project_id,
                prompt_version_id=prompt_version_id,
                spec=spec.model_dump(mode="json"),
                schema_version=TASK_SPEC_SCHEMA_VERSION,
                status=TaskSpecStatus.CONFIRMED,
                confirmed_at=utcnow(),
            )
            await self._specs.add(record)
        dataset = bundle.dataset
        cases = dataset.cases
        version = await self._datasets.create_frozen_version(
            project_id,
            IMPORT_NAME.format(name=bundle.experiment.name)[:NAME_LIMIT],
            IMPORT_KIND,
            frozen_rows(cases),
            dataset.split_mode,
            dataset.split_seed,
            dataset.holdout_ratio,
            dataset.validate_ratio,
            evaluator_set_version_id,
            principal,
            record.id if record else None,
        )
        return version.id

    @staticmethod
    def _model(setting: ModelSetting, reported: dict[uuid.UUID, list[str]], prices: dict[str, Any]) -> BundleModel:
        return BundleModel(
            model_profile_id=setting.model_profile_id,
            provider=setting.provider,
            model=setting.model,
            params=setting.params,
            runs=setting.runs,
            param_set=setting.param_set,
            price_version=prices.get(str(setting.profile_id or setting.model_profile_id)),
            reported_models=reported.get(setting.model_profile_id, []),
        )
