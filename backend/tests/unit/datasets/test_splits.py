"""Unit tests for the three-way split, the fallback to two splits and keeping near-duplicates together."""

import uuid

import pytest

from app.modules.datasets.domain import (
    SplitCandidate,
    assign_splits,
    choose_split_mode,
    merge_near_duplicates,
    near_duplicate_groups,
)
from app.modules.datasets.schemas import ItemSource, Split, SplitMode
from app.modules.generator.plugins.embedders import LexicalEmbedder

pytestmark = pytest.mark.unit

THREE = {Split.HOLDOUT: 0.2, Split.VALIDATE: 0.2}
THRESHOLD = 0.92


def candidates() -> list[SplitCandidate]:
    items = [SplitCandidate(uuid.uuid4(), "happy_path", ItemSource.GENERATED) for _ in range(67)]
    items += [SplitCandidate(uuid.uuid4(), "edge_case", ItemSource.GENERATED) for _ in range(30)]
    items += [SplitCandidate(uuid.uuid4(), "happy_path", ItemSource.GOLDEN) for _ in range(3)]
    return items


def test_three_way_split_is_stratified_and_puts_golden_rows_in_every_held_out_split() -> None:
    items = candidates()
    splits = assign_splits(items, THREE, seed=7)
    assert sum(split is Split.HOLDOUT for split in splits.values()) == 20
    assert sum(split is Split.VALIDATE for split in splits.values()) == 20
    golden = {splits[i.id] for i in items if i.source is ItemSource.GOLDEN}
    assert {Split.HOLDOUT, Split.VALIDATE} <= golden
    assert assign_splits(items, THREE, seed=7) == splits


def test_a_two_way_split_matches_the_old_rule() -> None:
    items = candidates()
    splits = assign_splits(items, {Split.HOLDOUT: 0.3}, seed=7)
    assert sum(split is Split.HOLDOUT for split in splits.values()) == 30
    assert Split.VALIDATE not in splits.values()
    edge = [splits[i.id] for i in items if i.category == "edge_case"]
    assert edge.count(Split.HOLDOUT) == 9


def test_the_split_mode_falls_back_to_two_when_a_held_out_split_would_be_smaller_than_planned() -> None:
    assert choose_split_mode(100, THREE, planned_cases=20) is SplitMode.THREE
    assert choose_split_mode(90, THREE, planned_cases=20) is SplitMode.TWO
    assert choose_split_mode(100, {Split.HOLDOUT: 0.2, Split.VALIDATE: 0.1}, planned_cases=20) is SplitMode.TWO


def test_near_duplicates_land_in_one_split_and_are_counted() -> None:
    texts = ["My card was charged twice", "my card was charged twice!", "Where is my parcel?"]
    ids = ["a", "b", "c"]
    groups = near_duplicate_groups(LexicalEmbedder().embed(texts), THRESHOLD)
    assert groups[0] == groups[1] != groups[2]
    splits = {"a": Split.OPTIMIZE, "b": Split.HOLDOUT, "c": Split.OPTIMIZE}
    merged, moved = merge_near_duplicates(ids, splits, groups)
    assert merged == {"a": Split.HOLDOUT, "b": Split.HOLDOUT, "c": Split.OPTIMIZE}
    assert moved == 1
    assert near_duplicate_groups([], THRESHOLD) == []
