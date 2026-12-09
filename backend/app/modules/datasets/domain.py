"""
Pure dataset logic for golden sets: suggesting and checking a column mapping, turning one
golden-set row into an expected output (or into the reasons it can't be one), pairing
those entries with input files, and building the validation report.

- `suggest_mapping` matches answer / rubric / category / tags / input-file-name columns by
  synonym (config/column_synonyms.yaml). Nothing is required: a row with no expected-output
  column is itself the expected output (a JSON answer), minus any mapped columns.
- `mapping_problems` lists everything wrong with a mapping at once: unknown columns and a
  column used for two things.
- `evaluate_row` is the single definition of a valid entry: it has an expected output or a
  rubric.
- `Pairing` pairs entries with input files: by file name where the entry names one, the
  rest in order.
- `clean_header` makes header cells usable as column names: blanks become `column_N`,
  repeats get a suffix, a stray byte-order mark is dropped.
- `ReportBuilder` counts issues with their row numbers (the file's own numbering: the
  spreadsheet row, the JSONL line, the JSON item), listing at most N rows per issue.
- `assign_splits` makes the stratified optimize / validate / test (holdout) split, golden rows in every held-out
  split; `choose_split_mode` falls back to two splits when a held-out split would be smaller than the plan calls for;
  `near_duplicate_groups` and `merge_near_duplicates` keep near-identical cases in one split.
- `case_content_hash` is the stable fingerprint of one case's content (inputs, expected output, rubric, context): it
  is how a test set that copies looked-at cases is recognised, and how bundles identify cases.
- `TableSummary` is what a model sees of a table file (see `processing.attach`).
No I/O.
"""

import hashlib
import json
import math
import random
import re
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from datetime import date, datetime
from typing import Any

import numpy as np
from pydantic import BaseModel

from app.modules.datasets.schemas import (
    ColumnMapping,
    FileFormat,
    InputFileKind,
    IssueKind,
    ItemSource,
    Split,
    SplitMode,
    ValidationIssue,
    ValidationReport,
)

SEPARATORS = re.compile(r"[^0-9a-z]+")
LIST_SPLIT = re.compile(r"\s*[,;]\s*")
MISSING_ANSWER = "No expected output or rubric"
UNPAIRED = "No input file to pair this entry with. Upload the input files first."
UNKNOWN_COLUMN = "Column '{column}' isn't in this file."
COLUMN_TWICE = "Column '{column}' is mapped to more than one target."


class ColumnSynonyms(BaseModel):
    expected_output: list[str]
    rubric: list[str]
    category: list[str]
    tags: list[str]
    input_file: list[str]


@dataclass(frozen=True)
class SourceRow:
    number: int
    values: dict[str, Any] | None
    error: str | None = None


@dataclass(frozen=True)
class ItemDraft:
    inputs: dict[str, Any]
    expected_output: str | None
    rubric: list[str] | None
    category: str
    tags: list[str]
    extra: dict[str, Any]
    source_row: int
    input_file: str | None = None


@dataclass(frozen=True)
class RowIssue:
    kind: IssueKind
    target: str | None
    message: str


def normalize(name: str) -> str:
    return SEPARATORS.sub("_", name.strip().lower()).strip("_")


def _first_match(columns: list[str], candidates: Iterable[str], taken: set[str]) -> str | None:
    by_name = {normalize(column): column for column in columns if column not in taken}
    return next((by_name[normalize(c)] for c in candidates if normalize(c) in by_name), None)


def suggest_mapping(columns: list[str], synonyms: ColumnSynonyms) -> ColumnMapping:
    taken: set[str] = set()
    targets: dict[str, str | None] = {}
    for target in ("expected_output", "rubric", "category", "tags", "input_file"):
        targets[target] = _first_match(columns, getattr(synonyms, target), taken)
        taken.update(column for column in [targets[target]] if column)
    return ColumnMapping(**targets)


def mapping_problems(mapping: ColumnMapping, columns: list[str]) -> list[str]:
    known = set(columns)
    used = [column for _, column in mapping.assigned()] + mapping.ignored
    problems = [UNKNOWN_COLUMN.format(column=column) for column in dict.fromkeys(used) if column not in known]
    problems += [COLUMN_TWICE.format(column=column) for column in dict.fromkeys(used) if used.count(column) > 1]
    return problems


MESSAGE_COLUMNS = {
    "message", "user_message", "customer_message", "text", "input", "question", "prompt", "query", "content",
    "utterance", "ticket", "body",
}  # fmt: skip


def message_column(columns: list[str]) -> str | None:
    """The column that holds what the prompt receives: a column named like a message, else the only column."""
    named = next((column for column in columns if normalize(column) in MESSAGE_COLUMNS), None)
    return named or (columns[0] if len(columns) == 1 else None)


def row_input(columns: list[str], values: dict[str, Any]) -> str | None:
    """What one row sends to the prompt: its message column's text, else every filled column as `name: value`
    lines. None for a row with nothing in it."""
    column = message_column(columns)
    if column is not None:
        value = values.get(column)
        return None if is_blank(value) else as_text(value).strip()
    lines = [f"{name}: {as_text(value).strip()}" for name, value in values.items() if not is_blank(value)]
    return "\n".join(lines) or None


VARIABLE_NAME = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")
BAD_VARIABLE = (
    "'{name}' can't be used as a variable name: use letters, digits and underscores, not starting with a digit."
)
UNKNOWN_COLUMN = "The file has no column called '{column}'."


def variable_problems(
    variables: dict[str, str], expected_output: str | None, category: str | None, columns: list[str]
) -> list[str]:
    """What is wrong with a column-to-variable mapping, all at once: a variable name that is not a name, and a
    column that the file does not have."""
    problems = [BAD_VARIABLE.format(name=name) for name in variables if not VARIABLE_NAME.match(name)]
    wanted = [*variables.values(), *(c for c in (expected_output, category) if c)]
    problems += [UNKNOWN_COLUMN.format(column=c) for c in dict.fromkeys(wanted) if c not in columns]
    return problems


def row_inputs(variables: dict[str, str], values: dict[str, Any]) -> tuple[dict[str, str], list[str]]:
    """One row's inputs by variable, and the variables whose column is empty in this row (the row is then left
    out, never sent with a blank variable)."""
    found: dict[str, str] = {}
    empty = []
    for name, column in variables.items():
        value = values.get(column)
        if is_blank(value):
            empty.append(name)
        else:
            found[name] = as_text(value).strip()
    return found, empty


CHECK_COLUMNS = {"type", "check", "rule", "assertion", "constraint", "criterion", "criteria"}
CHECK_NAME = re.compile(r"^(must|should|never|always|max|min)_[a-z0-9_]+$")
CHECKS_WARNING = (
    "This looks like a list of checks (for example “{example}”), not messages your prompt will receive. "
    "Checks are set on the Test Cases step. Remove this file if it is not a list of inputs."
)


def checks_warning(columns: list[str], rows: Iterable[dict[str, Any]]) -> list[str]:
    """A warning when most of a column named like a check type holds check names (`must_contain`, `max_word_count`):
    a file of checks was probably dropped where inputs go."""
    sample = list(rows)
    for column in columns:
        if normalize(column) not in CHECK_COLUMNS:
            continue
        values = [as_text(row[column]).strip().lower() for row in sample if not is_blank(row.get(column))]
        hits = [value for value in values if CHECK_NAME.match(value)]
        if len(hits) >= 2 and len(hits) / len(values) >= 0.6:
            return [CHECKS_WARNING.format(example=hits[0])]
    return []


def is_blank(value: Any) -> bool:
    return value is None or (isinstance(value, str) and not value.strip())


def as_text(value: Any) -> str:
    return value if isinstance(value, str) else json.dumps(value, ensure_ascii=False, sort_keys=True, default=str)


def as_list(value: Any, splitter: re.Pattern[str]) -> list[str]:
    if is_blank(value):
        return []
    if isinstance(value, list):
        return [as_text(item).strip() for item in value if not is_blank(item)]
    return [part for part in splitter.split(as_text(value).strip()) if part]


RUBRIC_SPLIT = re.compile(r"\s*(?:\r?\n)+\s*")


def evaluate_row(row: SourceRow, mapping: ColumnMapping, default_category: str) -> ItemDraft | list[RowIssue]:
    if row.values is None:
        return [RowIssue(IssueKind.INVALID_ROW, None, row.error or "This row can't be read")]
    values = row.values
    used = {column for _, column in mapping.assigned()} | set(mapping.ignored)
    rubric = as_list(values.get(mapping.rubric), RUBRIC_SPLIT) if mapping.rubric else []
    if mapping.expected_output:
        expected = values.get(mapping.expected_output)
    elif rubric:
        expected = None
    else:
        rest = {column: value for column, value in values.items() if column not in used and not is_blank(value)}
        expected = json.dumps(rest, ensure_ascii=False, default=str) if rest else None
    if is_blank(expected) and not rubric:
        return [RowIssue(IssueKind.MISSING_ANSWER, None, MISSING_ANSWER)]
    category = values.get(mapping.category) if mapping.category else None
    name = values.get(mapping.input_file) if mapping.input_file else None
    return ItemDraft(
        inputs={},
        expected_output=None if is_blank(expected) else as_text(expected).strip(),
        rubric=rubric or None,
        category=default_category if is_blank(category) else as_text(category).strip(),
        tags=as_list(values.get(mapping.tags), LIST_SPLIT) if mapping.tags else [],
        extra={},
        source_row=row.number,
        input_file=None if is_blank(name) else as_text(name).strip(),
    )


class Pairing:
    """Pairs golden entries with input files as the entries stream past, holding at most one
    entry per input file: an entry naming a file takes it, the others take the files left,
    in order, once all entries are seen."""

    def __init__(self, filenames: list[str]) -> None:
        self._filenames = filenames
        self._taken: set[int] = set()
        self._pending: list[ItemDraft] = []
        self._pairs: list[tuple[ItemDraft, int]] = []
        self._unpaired: list[int] = []

    def add(self, entry: ItemDraft) -> None:
        if entry.input_file is not None:
            at = next(
                (i for i, name in enumerate(self._filenames) if name == entry.input_file and i not in self._taken), None
            )
            if at is None:
                self._unpaired.append(entry.source_row)
            else:
                self._taken.add(at)
                self._pairs.append((entry, at))
        elif len(self._pending) < len(self._filenames):
            self._pending.append(entry)
        else:
            self._unpaired.append(entry.source_row)

    def finish(self) -> tuple[list[tuple[ItemDraft, int]], list[int]]:
        free = [i for i in range(len(self._filenames)) if i not in self._taken]
        for entry, at in zip(self._pending, free, strict=False):
            self._pairs.append((entry, at))
        self._unpaired += [entry.source_row for entry in self._pending[len(free) :]]
        return self._pairs, sorted(self._unpaired)


def case_content_hash(
    inputs: dict[str, Any], expected_output: str | None, rubric: list[Any] | None, context: list[Any] | None
) -> str:
    content = {"inputs": inputs, "expected_output": expected_output, "rubric": rubric, "context": context}
    text = json.dumps(content, sort_keys=True, separators=(",", ":"), ensure_ascii=False, default=str)
    return hashlib.sha256(text.encode()).hexdigest()


def clean_header(cells: list[Any]) -> list[str]:
    names: list[str] = []
    for index, cell in enumerate(cells, start=1):
        base = f"column_{index}" if is_blank(cell) else as_text(cell).strip().lstrip("\ufeff")
        name, suffix = base, 2
        while name in names:
            name, suffix = f"{base}_{suffix}", suffix + 1
        names.append(name)
    return names


@dataclass
class _IssueTally:
    kind: IssueKind
    target: str | None
    message: str
    count: int = 0
    rows: list[int] = field(default_factory=list)


@dataclass
class ReportBuilder:
    max_listed: int
    total_rows: int = 0
    valid_rows: int = 0
    skipped_rows: int = 0
    _issues: dict[tuple[IssueKind, str | None], _IssueTally] = field(default_factory=dict)

    def _note(self, kind: IssueKind, target: str | None, message: str, row: int) -> None:
        tally = self._issues.setdefault((kind, target), _IssueTally(kind, target, message))
        tally.count += 1
        if len(tally.rows) < self.max_listed:
            tally.rows.append(row)

    def reject(self, row: int, issues: list[RowIssue]) -> None:
        self.total_rows += 1
        self.skipped_rows += 1
        for issue in issues:
            self._note(issue.kind, issue.target, issue.message, row)

    def unpaired(self, row: int) -> None:
        self.valid_rows -= 1
        self.skipped_rows += 1
        self._note(IssueKind.UNPAIRED, None, UNPAIRED, row)

    def accept(self) -> None:
        self.total_rows += 1
        self.valid_rows += 1

    def build(
        self, kind: InputFileKind, file_format: FileFormat, encoding: str | None, sheet: str | None, warnings: list[str]
    ) -> ValidationReport:
        return ValidationReport(
            kind=kind,
            format=file_format,
            encoding=encoding,
            sheet=sheet,
            total_rows=self.total_rows,
            valid_rows=self.valid_rows,
            skipped_rows=self.skipped_rows,
            issues=[
                ValidationIssue(kind=t.kind, field=t.target, message=t.message, count=t.count, rows=t.rows)
                for t in self._issues.values()
            ],
            warnings=warnings,
        )


@dataclass(frozen=True)
class SplitCandidate:
    id: Any
    category: str
    source: ItemSource


HELD_OUT: tuple[Split, ...] = (Split.HOLDOUT, Split.VALIDATE)
SPLIT_PRIORITY = {Split.HOLDOUT: 2, Split.VALIDATE: 1, Split.OPTIMIZE: 0}
NEAR_DUPLICATE_BLOCK = 512

Stratum = tuple[str, ItemSource]


def _share(
    strata: dict[Stratum, list[SplitCandidate]], taken: dict[Stratum, int], ratio: float, total: int
) -> dict[Stratum, int]:
    """How many cases of each stratum go to one held-out split: its share rounded down, then the remainder up to
    round(total x ratio) to the strata with the largest fractional parts, never beyond what a stratum has left."""
    exact = {key: len(members) * ratio for key, members in strata.items()}
    room = {key: len(members) - taken[key] for key, members in strata.items()}
    counts = {key: min(math.floor(value), room[key]) for key, value in exact.items()}
    remainder = round(total * ratio) - sum(counts.values())
    open_strata = [key for key in strata if counts[key] < room[key]]
    for key in sorted(open_strata, key=lambda k: (counts[k] - exact[k], k[0], k[1]))[:remainder]:
        counts[key] += 1
    golden = [key for key in strata if key[1] is ItemSource.GOLDEN]
    if golden and not any(counts[key] for key in golden):
        key = max(golden, key=lambda k: room[k] - counts[k])
        if room[key] - counts[key] > 0:
            counts[key] += 1
    return counts


def assign_splits(items: list[SplitCandidate], ratios: dict[Split, float], seed: int) -> dict[Any, Split]:
    """
    Stratified split (ROAD_TO_TRUST 4.1): `ratios` gives the share of every held-out split (HOLDOUT is the test
    set, VALIDATE chooses between candidates); the rest is OPTIMIZE. Each (category, source) stratum gets its share
    of each held-out split; the rounding remainders go to the strata with the largest fractional parts, so a split
    holds round(N x ratio) cases. If golden rows exist, at least one lands in every held-out split. Deterministic
    for a given seed.
    """
    strata: dict[Stratum, list[SplitCandidate]] = {}
    for item in sorted(items, key=lambda i: str(i.id)):
        strata.setdefault((item.category, item.source), []).append(item)
    rng = random.Random(seed)
    for members in strata.values():
        rng.shuffle(members)
    taken = dict.fromkeys(strata, 0)
    counts: dict[Split, dict[Stratum, int]] = {}
    for split in (split for split in HELD_OUT if split in ratios):
        counts[split] = _share(strata, taken, ratios[split], len(items))
        for key, count in counts[split].items():
            taken[key] += count
    assigned: dict[Any, Split] = {}
    for key, members in strata.items():
        edges: list[tuple[Split, int]] = []
        for split, per_stratum in counts.items():
            edges.append((split, (edges[-1][1] if edges else 0) + per_stratum[key]))
        for index, item in enumerate(members):
            assigned[item.id] = next((split for split, end in edges if index < end), Split.OPTIMIZE)
    return assigned


def choose_split_mode(n: int, settings_ratios: dict[Split, float], planned_cases: int) -> SplitMode:
    """Three splits only when every held-out split would hold at least the planned number of cases."""
    large_enough = all(round(n * ratio) >= planned_cases for ratio in settings_ratios.values())
    return SplitMode.THREE if large_enough else SplitMode.TWO


def near_duplicate_groups(vectors: Sequence[Sequence[float]], threshold: float) -> list[int]:
    """The group of every vector: two vectors whose cosine similarity is above `threshold` share a group (and so do
    chains of them). The vectors are unit length, so similarity is the dot product. Done in blocks of rows, so memory
    stays at block x n floats."""
    if not len(vectors):
        return []
    matrix = np.asarray(vectors, dtype=np.float32)
    parent = list(range(len(matrix)))

    def find(index: int) -> int:
        while parent[index] != index:
            parent[index] = parent[parent[index]]
            index = parent[index]
        return index

    for start in range(0, len(matrix), NEAR_DUPLICATE_BLOCK):
        similarity = matrix[start : start + NEAR_DUPLICATE_BLOCK] @ matrix.T
        rows, columns = np.nonzero(similarity > threshold)
        for row, column in zip((rows + start).tolist(), columns.tolist(), strict=True):
            if column > row:
                parent[find(column)] = find(row)
    return [find(index) for index in range(len(matrix))]


def merge_near_duplicates(
    ids: Sequence[Any], splits: dict[Any, Split], groups: Sequence[int]
) -> tuple[dict[Any, Split], int]:
    """Every member of a near-duplicate group takes the group's split with the highest priority, so pairs move toward
    the test set and the test set never shrinks. Returns the new mapping and how many cases changed split."""
    members: dict[int, list[Any]] = {}
    for item_id, group in zip(ids, groups, strict=True):
        members.setdefault(group, []).append(item_id)
    merged = dict(splits)
    for together in members.values():
        target = max((splits[item_id] for item_id in together), key=SPLIT_PRIORITY.__getitem__)
        for item_id in together:
            merged[item_id] = target
    moved = sum(merged[item_id] is not splits[item_id] for item_id in merged)
    return merged, moved


class TableSummary:
    """What a model needs to see of a table file, built in one streaming pass: for every
    column its type and statistics over the whole file, then the first rows as samples."""

    def __init__(self, filename: str, columns: list[str], sample_rows: int, max_distinct: int, examples: int) -> None:
        self._filename = filename
        self._columns = dict.fromkeys(columns)
        self._distinct: dict[str, set[str]] = {column: set() for column in columns}
        self._types: dict[str, set[str]] = {column: set() for column in columns}
        self._capped: set[str] = set()
        self._samples: list[dict[str, Any]] = []
        self._sample_rows = sample_rows
        self._max_distinct = max_distinct
        self._examples = examples
        self.count = 0

    def add(self, values: dict[str, Any]) -> None:
        self.count += 1
        if len(self._samples) < self._sample_rows:
            self._samples.append(values)
        for column, value in values.items():
            if column not in self._distinct:
                self._columns[column] = None
                self._distinct[column], self._types[column] = set(), set()
            if is_blank(value):
                continue
            self._types[column].add(_type_name(value))
            seen = self._distinct[column]
            if len(seen) < self._max_distinct:
                seen.add(as_text(value))
            else:
                self._capped.add(column)

    def render(self) -> str:
        lines = [f"FILE: {self._filename}", f"ROWS: {self.count}", "", "===== COLUMN TYPES ====="]
        for column in self._columns:
            seen = self._distinct[column]
            info: dict[str, Any] = {
                "column": column,
                "type": _column_type(self._types[column]),
                "distinct_count": len(seen),
                "all_null": not seen,
            }
            if column in self._capped:
                info["distinct_count_note"] = f"at least {self._max_distinct}"
            if 0 < len(seen) <= self._examples:
                info["example_values"] = sorted(seen)
            lines.append(json.dumps(info, ensure_ascii=False))
        rows = [[row.get(column) for column in self._columns] for row in self._samples]
        lines += ["", "===== SAMPLE ROWS =====", "Values are positionally aligned to these columns:"]
        lines.append(json.dumps(list(self._columns), ensure_ascii=False))
        lines += [json.dumps(row, ensure_ascii=False, default=str) for row in rows]
        return "\n".join(lines)


def _type_name(value: Any) -> str:
    if isinstance(value, bool):
        return "BOOLEAN"
    if isinstance(value, int):
        return "BIGINT"
    if isinstance(value, float):
        return "DOUBLE"
    if isinstance(value, (datetime, date)):
        return "DATE"
    return "VARCHAR"


def _column_type(types: set[str]) -> str:
    if not types:
        return "EMPTY"
    if types == {"BIGINT", "DOUBLE"}:
        return "DOUBLE"
    return next(iter(types)) if len(types) == 1 else "VARCHAR"
