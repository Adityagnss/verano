"""
How a round's finalists are compared with the round's starting prompt before one is chosen (ROAD_TO_TRUST 4.5).

`selection_entries` reads each finalist's scored run and the starting prompt's scored run on the selection split
(validation in a three-split dataset, optimize in a two-split one), pairs the cases both have, and gives every finalist
its difference and a bootstrap p-value. A finalist whose scores cannot be compared (a different judge, or a case that
could not be judged) is not usable: it carries no difference and a p-value of 1, so it can never be chosen but still
counts in the correction. The choice itself is `search.select_on_validation`; `pipeline.py` calls both.
"""

from dataclasses import dataclass

from app.core.config import Settings
from app.modules.assistant.models import PromptCandidate
from app.modules.assistant.quality import split_results
from app.modules.datasets.schemas import Split
from app.modules.datasets.service import DatasetService
from app.modules.engine.models import Experiment
from app.modules.evaluation.results import ResultsService
from app.modules.evaluation.significance import bootstrap_p_value, compare, paired_differences, seed_for

NO_EVIDENCE = 1.0


@dataclass(frozen=True)
class SelectionEntry:
    candidate_id: str
    difference: float | None
    p_value: float
    usable: bool


async def selection_entries(
    results: ResultsService,
    datasets: DatasetService,
    finalists: list[tuple[PromptCandidate, Experiment]],
    base: Experiment,
    split: Split,
    settings: Settings,
) -> list[SelectionEntry]:
    base_cases, base_judged = await split_results(results, datasets, base, split)
    entries = []
    for candidate, experiment in finalists:
        cases, judged = await split_results(results, datasets, experiment, split)
        if not (judged and base_judged and await results.same_scoring(experiment, base)):
            entries.append(SelectionEntry(str(candidate.id), None, NO_EVIDENCE, False))
            continue
        seed = seed_for(experiment.id, base.id)
        found = compare(cases, base_cases, seed=seed, min_cases=settings.analysis_min_cases)
        enough = found.cases >= settings.analysis_min_cases
        p_value = bootstrap_p_value(paired_differences(cases, base_cases), seed) if enough else NO_EVIDENCE
        entries.append(SelectionEntry(str(candidate.id), found.difference, p_value, True))
    return entries
