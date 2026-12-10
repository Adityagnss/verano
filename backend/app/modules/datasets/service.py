"""
Dataset use cases: the project's draft dataset version (created on first use), and the
Review & Approve step (DEVELOPMENT.md 2.4).

A project keeps its test cases in one dataset; its newest version is the working draft
until it is approved. `ensure_draft` finds or creates that draft under the project's
advisory lock, so concurrent imports and generations share one draft.
Review: list and filter cases by source, category, review status or split; add, edit and
delete cases; approve drafts in bulk (per category or source) after spot-checking. Golden
rows are trusted; input-file and generated rows are drafts until approved, and editing a
draft counts as reviewing it. Approving checks that every case is reviewed and has an
expected output or rubric and that an evaluator set exists, then assigns the stratified
split and freezes the version. A frozen version accepts no changes, and only an
approved version can be used by an experiment (`approved_version`).
Splits (ROAD_TO_TRUST 4.1): by default three, optimize / validate / test (60/20/20; the test split is stored as
`holdout`). When the data is too small for a validate and a test split of the size the project's analysis plan calls
for, approval uses two splits (70/30) and the version says so (`split_mode`), which every verdict then labels "lower
trust: no separate test set". The split seed is stored, and may be given at approval to reproduce a split. Cases that
are near-identical (the generator's embedding rule, `dedupe_similarity`) are kept in one split, moved toward the test
set; the count is stored and returned. Every case gets its content hash at approval.
Test-set use count (ROAD_TO_TRUST 4.2): every look at a test set is recorded once per experiment, and a session's
final test keeps one look even when it is restarted. The use count is defined by shared test-case content, so a new
version that copies looked-at cases is not fresh (`test_set_uses`).
Latency budget: approving 1,000 cases takes under 3 s with the lexical embedder; with fastembed the embedder
dominates.
An imported bundle's cases become a separate frozen version (`create_frozen_version`), or an existing version that
holds exactly those cases is reused (`version_with_cases`).
Other modules use this service, never the dataset tables.
"""

import asyncio
import math
import random
import uuid
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.errors import Conflict, NotFound, ValidationFailed
from app.core.ids import uuid7
from app.core.pagination import Page, PageParams, to_page
from app.core.security import Principal, utcnow
from app.modules.datasets.domain import (
    SplitCandidate,
    assign_splits,
    case_content_hash,
    choose_split_mode,
    merge_near_duplicates,
    near_duplicate_groups,
)
from app.modules.datasets.models import Dataset, DatasetItem, DatasetVersion, TestSetLook
from app.modules.datasets.repository import DatasetRepository
from app.modules.datasets.schemas import (
    BulkApprove,
    DatasetVersionOut,
    DatasetVersionStatus,
    GroupCount,
    ItemCreate,
    ItemFilter,
    ItemOut,
    ItemSource,
    ItemUpdate,
    LookPurpose,
    ReviewStatus,
    Split,
    SplitMode,
    TestSetLookOut,
)
from app.modules.evaluation.plan import minimum_test_cases
from app.modules.generator.domain import case_text
from app.modules.generator.plugins.embedders import request_embedder
from app.modules.projects.service import resolved_min_effect

VERSION_NOT_FOUND = "This dataset version doesn't exist in this project."
NO_DATASET = "This project has no test cases yet. Upload data or generate test cases first."
ITEM_NOT_FOUND = "This test case doesn't exist in this dataset version."
FROZEN = "Dataset version {version} is approved and frozen. Changes go into a new version."
NOT_APPROVED = "Dataset version {version} isn't approved yet. Review and approve it before running experiments."
GENERATING = "Test cases are still being generated. Wait for generation to finish."
EMPTY = "There are no test cases to approve."
UNREVIEWED = "{count} draft case(s) still need review. Approve them (per category is fine) or edit them."
NO_ANSWER = "{count} case(s) have neither an expected output nor a rubric. Add one or delete the case."
NO_EVALUATORS = "No evaluator set yet. Confirm the Task Spec and run the generator (or 'Use only my golden set')."
MIN_OPTIMIZE = 5
SMALL_OPTIMIZE = (
    "Only {optimize} test cases are used to write improvements. Improve needs at least {minimum} to suggest "
    "anything useful; generate more cases."
)
SMALL_TEST = (
    "The test set has {test} cases; proving a gain of {effect:.0%} needs {minimum}. Until there are more cases, "
    "verdicts say \u201cNot enough data\u201d."
)
TWO_SPLITS = (
    "{count} cases are too few for three splits of the planned size, so approval uses two splits and every verdict "
    "says \u201clower trust: no separate test set\u201d. Three splits need about {needed} cases."
)
SPLIT_RATIOS: dict[SplitMode, Callable[[Settings], dict[Split, float]]] = {
    SplitMode.THREE: lambda s: {Split.HOLDOUT: s.dataset_holdout_ratio, Split.VALIDATE: s.dataset_validate_ratio},
    SplitMode.TWO: lambda s: {Split.HOLDOUT: s.dataset_two_split_holdout_ratio},
}


REVIEW_OF_SOURCE = {ItemSource.GOLDEN: ReviewStatus.TRUSTED}


@dataclass(frozen=True)
class SplitOutcome:
    mode: SplitMode
    ratios: dict[Split, float]
    splits: dict[Any, Split]
    moved: int


def _unanswered(item: DatasetItem) -> bool:
    """An input file or a case from traffic without a golden answer is simply not scored, so it isn't a problem."""
    return (
        item.source not in (ItemSource.INPUT_FILE, ItemSource.TRAFFIC)
        and item.expected_output is None
        and not item.rubric
    )


def item_out(row: DatasetItem) -> ItemOut:
    return ItemOut.model_validate(row)


class DatasetService:
    def __init__(self, session: AsyncSession, settings: Settings) -> None:
        self._session = session
        self._repo = DatasetRepository(session)
        self._settings = settings

    async def ensure_draft(self, project_id: uuid.UUID) -> DatasetVersion:
        await self._repo.lock_project(project_id)
        draft = await self._repo.draft_version(project_id)
        if draft is not None:
            return draft
        dataset = await self._repo.latest_dataset(project_id)
        if dataset is None:
            dataset = Dataset(project_id=project_id, name=self._settings.dataset_default_name)
            await self._repo.add(dataset)
        version = DatasetVersion(
            dataset_id=dataset.id,
            version=await self._repo.next_version_number(dataset.id),
            status=DatasetVersionStatus.DRAFT,
        )
        await self._repo.add(version)
        return version

    async def inherit_evaluators(self, project_id: uuid.UUID, version: DatasetVersion) -> None:
        """A draft made outside the generator (for example from traffic) starts with the checks of the project's
        newest test set, so it can be approved without running the generator again."""
        if version.evaluator_set_version_id is None:
            inherited = await self._repo.latest_evaluator_set_version(project_id)
            if inherited is not None:
                await self._repo.update_version(version.id, {"evaluator_set_version_id": inherited})
                version.evaluator_set_version_id = inherited

    async def find_draft(self, project_id: uuid.UUID) -> DatasetVersion | None:
        return await self._repo.draft_version(project_id)

    async def current(self, project_id: uuid.UUID) -> DatasetVersionOut:
        version = await self._repo.latest_version(project_id)
        if version is None:
            raise NotFound(NO_DATASET)
        return await self.summary(version)

    async def get_version(self, project_id: uuid.UUID, version_id: uuid.UUID) -> DatasetVersionOut:
        return await self.summary(await self._version(project_id, version_id))

    async def approved_version(self, project_id: uuid.UUID, version_id: uuid.UUID) -> DatasetVersion:
        version = await self._version(project_id, version_id)
        if version.status is not DatasetVersionStatus.APPROVED:
            raise Conflict(NOT_APPROVED.format(version=version.version))
        return version

    async def draft_for_edit(self, project_id: uuid.UUID, version_id: uuid.UUID) -> DatasetVersion:
        version = await self._version(project_id, version_id, lock=True)
        if version.status is DatasetVersionStatus.APPROVED:
            raise Conflict(FROZEN.format(version=version.version))
        return version

    async def summary(self, version: DatasetVersion) -> DatasetVersionOut:
        items = await self._repo.items(version.id)
        by_source: dict[str, GroupCount] = {}
        by_category: dict[str, GroupCount] = {}
        by_split: dict[str, int] = {}
        for item in items:
            for groups, key in ((by_source, item.source.value), (by_category, item.category)):
                group = groups.setdefault(key, GroupCount())
                group.total += 1
                group.draft += item.review_status is ReviewStatus.DRAFT
                group.without_answer += _unanswered(item)
            if item.split is not None:
                by_split[item.split.value] = by_split.get(item.split.value, 0) + 1
        minimum, min_effect = await self._planned(await self._repo.project_id_of_version(version.id))
        warnings = []
        if version.status is DatasetVersionStatus.APPROVED:
            test = by_split.get(Split.HOLDOUT.value, 0)
            held = sum(count for name, count in by_split.items() if name != Split.OPTIMIZE.value)
        else:
            three = SPLIT_RATIOS[SplitMode.THREE](self._settings)
            mode = choose_split_mode(len(items), three, minimum)
            if items and mode is SplitMode.TWO:
                needed = math.ceil(minimum / min(three.values()))
                warnings.append(TWO_SPLITS.format(count=len(items), needed=needed))
            ratios = SPLIT_RATIOS[mode](self._settings)
            test = round(len(items) * ratios[Split.HOLDOUT])
            held = sum(round(len(items) * ratio) for ratio in ratios.values())
        if items and test < minimum:
            warnings.append(SMALL_TEST.format(test=test, effect=min_effect, minimum=minimum))
        optimize = by_split.get(Split.OPTIMIZE.value, len(items) - held)
        if items and optimize < MIN_OPTIMIZE:
            warnings.append(SMALL_OPTIMIZE.format(optimize=optimize, minimum=MIN_OPTIMIZE))
        return DatasetVersionOut(
            id=version.id,
            dataset_id=version.dataset_id,
            version=version.version,
            status=version.status,
            task_spec_id=version.task_spec_id,
            evaluator_set_version_id=version.evaluator_set_version_id,
            generation=version.generation,
            holdout_ratio=version.holdout_ratio,
            split_seed=version.split_seed,
            validate_ratio=version.validate_ratio,
            split_mode=version.split_mode,
            near_duplicates_moved=version.near_duplicates_moved,
            approved_at=version.approved_at,
            item_count=len(items),
            by_source=by_source,
            by_category=by_category,
            by_split=by_split,
            warnings=warnings,
        )

    async def list_items(
        self, project_id: uuid.UUID, version_id: uuid.UUID, where: ItemFilter, page: PageParams
    ) -> Page[ItemOut]:
        version = await self._version(project_id, version_id)
        rows = await self._repo.items_page(version.id, where, page)
        return to_page([item_out(row) for row in rows], page, lambda item: item.id)

    async def add_item(self, project_id: uuid.UUID, version_id: uuid.UUID, body: ItemCreate) -> ItemOut:
        version = await self.draft_for_edit(project_id, version_id)
        row = {
            "id": uuid7(),
            "dataset_version_id": version.id,
            **body.model_dump(),
            "source": ItemSource.GOLDEN,
            "review_status": ReviewStatus.TRUSTED,
            "context": [],
            "extra": {},
            "position": await self._repo.next_position(version.id),
        }
        await self._repo.insert_items([row])
        return await self._item(version.id, row["id"])

    async def edit_item(
        self, project_id: uuid.UUID, version_id: uuid.UUID, item_id: uuid.UUID, body: ItemUpdate
    ) -> ItemOut:
        version = await self.draft_for_edit(project_id, version_id)
        item = await self._item_row(version.id, item_id)
        values: dict[str, Any] = body.model_dump(exclude_unset=True)
        if item.review_status is ReviewStatus.DRAFT:
            values["review_status"] = ReviewStatus.APPROVED
        await self._repo.update_items(version.id, values, ids=[item.id])
        return await self._item(version.id, item.id)

    async def delete_item(self, project_id: uuid.UUID, version_id: uuid.UUID, item_id: uuid.UUID) -> None:
        version = await self.draft_for_edit(project_id, version_id)
        await self._item_row(version.id, item_id)
        await self._repo.delete_items(version.id, ids=[item_id])

    async def approve_drafts(
        self, project_id: uuid.UUID, version_id: uuid.UUID, body: BulkApprove
    ) -> DatasetVersionOut:
        version = await self.draft_for_edit(project_id, version_id)
        where = ItemFilter(source=body.source, category=body.category, review_status=ReviewStatus.DRAFT)
        await self._repo.update_items(version.id, {"review_status": ReviewStatus.APPROVED}, where)
        return await self.summary(version)

    async def approve(
        self, project_id: uuid.UUID, version_id: uuid.UUID, principal: Principal, split_seed: int | None = None
    ) -> DatasetVersionOut:
        version = await self.draft_for_edit(project_id, version_id)
        if (version.generation or {}).get("status") == "running":
            raise Conflict(GENERATING)
        items = await self._repo.items(version.id)
        problems = []
        if not items:
            problems.append(EMPTY)
        drafts = sum(item.review_status is ReviewStatus.DRAFT for item in items)
        if drafts:
            problems.append(UNREVIEWED.format(count=drafts))
        unanswered = sum(_unanswered(item) for item in items)
        if unanswered:
            problems.append(NO_ANSWER.format(count=unanswered))
        if version.evaluator_set_version_id is None:
            problems.append(NO_EVALUATORS)
        if problems:
            raise ValidationFailed(" ".join(problems), {"problems": problems})
        seed = split_seed if split_seed is not None else random.SystemRandom().randrange(2**31)
        candidates = [SplitCandidate(item.id, item.category, item.source) for item in items]
        outcome = await self._split(project_id, candidates, [case_text(item.inputs) for item in items], seed)
        hashes = {
            item.id: case_content_hash(item.inputs, item.expected_output, item.rubric, item.context) for item in items
        }
        await self._repo.set_splits(outcome.splits, hashes)
        await self._repo.update_version(
            version.id,
            {
                "status": DatasetVersionStatus.APPROVED,
                "holdout_ratio": outcome.ratios[Split.HOLDOUT],
                "validate_ratio": outcome.ratios.get(Split.VALIDATE),
                "split_mode": outcome.mode,
                "split_seed": seed,
                "near_duplicates_moved": outcome.moved,
                "approved_at": utcnow(),
                "approved_by": principal.user_id,
            },
        )
        return await self.summary(await self._version(project_id, version.id))

    # Used by the Eval Generator.
    async def items(
        self, version_id: uuid.UUID, where: ItemFilter | None = None, ids: list[uuid.UUID] | None = None
    ) -> list[DatasetItem]:
        return await self._repo.items(version_id, where, ids)

    async def add_items(self, version_id: uuid.UUID, rows: list[dict[str, Any]]) -> None:
        position = await self._repo.next_position(version_id)
        await self._repo.insert_items(
            [
                {"id": uuid7(), "dataset_version_id": version_id, **row, "position": position + i}
                for i, row in enumerate(rows)
            ]
        )

    async def set_answer(
        self, version_id: uuid.UUID, item_id: uuid.UUID, expected_output: str | None, rubric: list[str] | None
    ) -> None:
        values = {"expected_output": expected_output, "rubric": rubric}
        await self._repo.update_items(version_id, values, ItemFilter(review_status=ReviewStatus.DRAFT), ids=[item_id])

    async def delete_generated(self, version_id: uuid.UUID, category: str | None = None) -> None:
        await self._repo.delete_items(version_id, ItemFilter(source=ItemSource.GENERATED, category=category))

    async def update_version(self, version_id: uuid.UUID, values: dict[str, Any]) -> None:
        await self._repo.update_version(version_id, values)

    async def create_approved_set(
        self,
        project_id: uuid.UUID,
        name: str,
        kind: str,
        rows: list[dict[str, Any]],
        task_spec_id: uuid.UUID | None,
        evaluator_set_version_id: uuid.UUID,
        principal: Principal | None,
    ) -> DatasetVersion:
        """A separate, already-approved dataset (the security pack's cases) with its own split. It never becomes the
        project's working draft: the quality test cases and this set do not mix (ADR 0035)."""
        dataset = Dataset(project_id=project_id, name=name, kind=kind)
        await self._repo.add(dataset)
        seed = random.SystemRandom().randrange(2**31)
        ids = [uuid7() for _ in rows]
        candidates = [
            SplitCandidate(i, row["category"], ItemSource.GENERATED) for i, row in zip(ids, rows, strict=True)
        ]
        outcome = await self._split(project_id, candidates, [case_text(row["inputs"]) for row in rows], seed)
        version = DatasetVersion(
            dataset_id=dataset.id,
            version=1,
            status=DatasetVersionStatus.APPROVED,
            task_spec_id=task_spec_id,
            holdout_ratio=outcome.ratios[Split.HOLDOUT],
            validate_ratio=outcome.ratios.get(Split.VALIDATE),
            split_mode=outcome.mode,
            split_seed=seed,
            near_duplicates_moved=outcome.moved,
            evaluator_set_version_id=evaluator_set_version_id,
            approved_at=utcnow(),
            approved_by=principal.user_id if principal else None,
        )
        await self._repo.add(version)
        items = [
            {
                "id": item_id,
                "dataset_version_id": version.id,
                "source": ItemSource.GENERATED,
                "review_status": ReviewStatus.APPROVED,
                "split": outcome.splits[item_id],
                "tags": [],
                "context": [],
                "extra": {},
                "position": position,
                **row,
            }
            for position, (item_id, row) in enumerate(zip(ids, rows, strict=True))
        ]
        for item in items:
            item["content_hash"] = case_content_hash(
                item["inputs"], item["expected_output"], item["rubric"], item["context"]
            )
        await self._repo.insert_items(items)
        return version

    async def version_with_cases(self, project_id: uuid.UUID, cases: list[tuple[str, Split]]) -> DatasetVersion | None:
        """An approved version of the project that holds exactly these cases (content hash and split), if any."""
        if not cases:
            return None
        wanted = sorted(cases)
        for version_id in await self._repo.versions_with_hash(project_id, cases[0][0]):
            held = await self._repo.hashes_and_splits(version_id)
            pairs = sorted((h, s) for h, s in held if h is not None and s is not None)
            if len(pairs) == len(held) and pairs == wanted:
                return await self._version(project_id, version_id)
        return None

    async def create_frozen_version(
        self,
        project_id: uuid.UUID,
        name: str,
        kind: str,
        rows: list[dict[str, Any]],
        split_mode: SplitMode | None,
        split_seed: int | None,
        holdout_ratio: float | None,
        validate_ratio: float | None,
        evaluator_set_version_id: uuid.UUID,
        principal: Principal | None,
        task_spec_id: uuid.UUID | None = None,
    ) -> DatasetVersion:
        """A separate, approved dataset whose rows already carry their split and content hash (an imported bundle).
        It never becomes the project's working draft."""
        dataset = Dataset(project_id=project_id, name=name, kind=kind)
        await self._repo.add(dataset)
        version = DatasetVersion(
            dataset_id=dataset.id,
            version=1,
            status=DatasetVersionStatus.APPROVED,
            holdout_ratio=holdout_ratio,
            validate_ratio=validate_ratio,
            split_mode=split_mode,
            split_seed=split_seed,
            task_spec_id=task_spec_id,
            evaluator_set_version_id=evaluator_set_version_id,
            approved_at=utcnow(),
            approved_by=principal.user_id if principal else None,
        )
        await self._repo.add(version)
        await self._repo.insert_items(
            [
                {
                    "id": uuid7(),
                    "dataset_version_id": version.id,
                    "review_status": REVIEW_OF_SOURCE.get(row["source"], ReviewStatus.APPROVED),
                    "tags": [],
                    "extra": {},
                    "position": position,
                    **row,
                }
                for position, row in enumerate(rows)
            ]
        )
        return version

    async def test_set_uses(self, project_id: uuid.UUID, dataset_version_id: uuid.UUID) -> int:
        return await self._repo.count_overlapping_looks(project_id, dataset_version_id)

    async def record_test_look(
        self,
        project_id: uuid.UUID,
        dataset_version_id: uuid.UUID,
        experiment_id: uuid.UUID,
        session_id: uuid.UUID | None,
        purpose: LookPurpose,
        reused: bool,
    ) -> TestSetLookOut:
        """Records one look at a test set and returns it; the caller commits."""
        existing = await self._repo.look_by_experiment(experiment_id)
        if existing is not None:
            return TestSetLookOut.model_validate(existing)
        if session_id is not None:
            earlier = await self._repo.look_by_session(session_id)
            if earlier is not None:
                await self._repo.move_look(earlier.id, experiment_id)
                return TestSetLookOut.model_validate(earlier).model_copy(update={"experiment_id": experiment_id})
        await self._repo.lock_project(project_id)
        uses = await self.test_set_uses(project_id, dataset_version_id)
        row = TestSetLook(
            project_id=project_id,
            dataset_version_id=dataset_version_id,
            experiment_id=experiment_id,
            session_id=session_id,
            purpose=purpose.value,
            uses_before=uses,
            reused=reused,
        )
        await self._repo.add_look(row)
        return TestSetLookOut.model_validate(row)

    async def look_for_experiment(self, experiment_id: uuid.UUID) -> TestSetLookOut | None:
        row = await self._repo.look_by_experiment(experiment_id)
        return None if row is None else TestSetLookOut.model_validate(row)

    async def _planned(self, project_id: uuid.UUID) -> tuple[int, float]:
        min_effect = await resolved_min_effect(self._session, self._settings, project_id)
        return minimum_test_cases(self._settings, min_effect), min_effect

    async def _split(
        self, project_id: uuid.UUID, candidates: list[SplitCandidate], texts: list[str], seed: int
    ) -> SplitOutcome:
        planned, _ = await self._planned(project_id)
        mode = choose_split_mode(len(candidates), SPLIT_RATIOS[SplitMode.THREE](self._settings), planned)
        ratios = SPLIT_RATIOS[mode](self._settings)
        splits = assign_splits(candidates, ratios, seed)
        vectors = await asyncio.to_thread(request_embedder(self._settings).embed, texts) if texts else []
        groups = near_duplicate_groups(vectors, self._settings.dedupe_similarity)
        merged, moved = merge_near_duplicates([c.id for c in candidates], splits, groups) if groups else (splits, 0)
        return SplitOutcome(mode, ratios, merged, moved)

    async def _version(self, project_id: uuid.UUID, version_id: uuid.UUID, lock: bool = False) -> DatasetVersion:
        version = await self._repo.version(project_id, version_id, lock=lock)
        if version is None:
            raise NotFound(VERSION_NOT_FOUND)
        return version

    async def _item_row(self, version_id: uuid.UUID, item_id: uuid.UUID) -> DatasetItem:
        item = await self._repo.item(version_id, item_id)
        if item is None:
            raise NotFound(ITEM_NOT_FOUND)
        return item

    async def _item(self, version_id: uuid.UUID, item_id: uuid.UUID) -> ItemOut:
        return item_out(await self._item_row(version_id, item_id))
