"""
Integration tests for answer reuse (ADR 0042, part 6) on the mock provider: an identical second experiment makes no
provider call, the reused calls are recorded as attempts 0 / cost 0 and still scored, nothing is read or stored when
reuse is off, and a changed judge or criteria re-judges the reused answers without any model call.
"""

from typing import Any

import httpx
import pytest
from sqlalchemy import func, select

from app.core.container import Container
from app.core.jobs import InlineJobQueue
from app.modules.engine.models import AnswerCache, TestCaseRun
from app.modules.gateway.models import LLMCall
from app.modules.gateway.plugins.mock_provider import MockLLM
from app.modules.gateway.schemas import CallPurpose
from tests.helpers import JUDGED, Session, base, judged_project

pytestmark = [pytest.mark.integration]


@pytest.fixture
def provider_calls(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """Every call that reaches the mock provider, by model name."""
    seen: list[str] = []
    real = MockLLM.acompletion

    async def counting(self: MockLLM, model: str, *args: Any, **kwargs: Any) -> Any:
        seen.append(model)
        return await real(self, model, *args, **kwargs)

    monkeypatch.setattr(MockLLM, "acompletion", counting)
    return seen


async def experiment(
    client: httpx.AsyncClient, session: Session, jobs: InlineJobQueue, models: dict[str, str], reuse: bool
) -> str:
    body = {
        "models": [{"model_profile_id": models["good"], "runs": 2, "params": {"temperature": 0}}],
        "optimization": {"reuse_answers": reuse},
    }
    response = await client.post(f"{base(session)}/experiments", json=body, headers=session.headers)
    assert response.status_code == 201, response.text
    await jobs.drain()
    done = (await client.get(f"{base(session)}/experiments/{response.json()['id']}", headers=session.headers)).json()
    assert done["status"] == "completed", done
    experiment_id: str = done["id"]
    return experiment_id


async def runs_of(container: Container, experiment_id: str) -> list[TestCaseRun]:
    async with container.database.sessions() as db:
        rows = await db.scalars(select(TestCaseRun).where(TestCaseRun.experiment_id == experiment_id))
        return list(rows.all())


async def stored(container: Container) -> int:
    async with container.database.sessions() as db:
        return int(await db.scalar(select(func.count()).select_from(AnswerCache)) or 0)


async def test_a_second_identical_experiment_makes_no_provider_call_and_is_still_scored(
    client: httpx.AsyncClient,
    session: Session,
    jobs: InlineJobQueue,
    container: Container,
    provider_calls: list[str],
) -> None:
    models = await judged_project(client, session, jobs, set_judge="scripted")
    first = await experiment(client, session, jobs, models, reuse=True)
    assert await stored(container) == 6  # 3 cases x 2 runs: run 1 and run 2 have their own keys
    first_runs = await runs_of(container, first)
    assert all(r.attempts >= 1 and r.cost for r in first_runs)

    provider_calls.clear()
    second = await experiment(client, session, jobs, models, reuse=True)
    assert provider_calls == []  # no answer call, and the judge's results came from the judge cache
    reused = await runs_of(container, second)
    assert len(reused) == 6
    assert all(r.attempts == 0 and r.cost == 0 and r.input_tokens == 0 for r in reused)
    assert {r.raw_output for r in reused} == {r.raw_output for r in first_runs}
    cases = (await client.get(f"{base(session)}/experiments/{second}/cases", headers=session.headers)).json()
    assert cases and all(o["judged"] for case in cases for o in case["outputs"])  # scored like any other answer
    async with container.database.sessions() as db:
        made = await db.scalar(
            select(func.count())
            .select_from(LLMCall)
            .where(LLMCall.experiment_id == second, LLMCall.test_case_run_id.is_not(None))
        )
    assert made == 0


async def test_with_reuse_off_nothing_is_read_or_stored(
    client: httpx.AsyncClient,
    session: Session,
    jobs: InlineJobQueue,
    container: Container,
    provider_calls: list[str],
) -> None:
    models = await judged_project(client, session, jobs, set_judge="scripted")
    await experiment(client, session, jobs, models, reuse=False)
    assert await stored(container) == 0
    answering = [m for m in provider_calls if m == "good"]
    assert len(answering) == 6
    provider_calls.clear()
    second = await experiment(client, session, jobs, models, reuse=False)
    assert provider_calls.count("good") == 6  # asked again: nothing was reused
    assert await stored(container) == 0
    assert all(r.attempts >= 1 for r in await runs_of(container, second))


async def test_reuse_on_a_second_experiment_after_an_off_first_one_still_calls_the_model(
    client: httpx.AsyncClient,
    session: Session,
    jobs: InlineJobQueue,
    container: Container,
    provider_calls: list[str],
) -> None:
    models = await judged_project(client, session, jobs, set_judge="scripted")
    await experiment(client, session, jobs, models, reuse=False)  # stored nothing
    provider_calls.clear()
    await experiment(client, session, jobs, models, reuse=True)
    assert provider_calls.count("good") == 6
    assert await stored(container) == 6


async def test_a_changed_judge_criteria_re_judges_reused_answers_without_a_model_call(
    client: httpx.AsyncClient,
    session: Session,
    jobs: InlineJobQueue,
    container: Container,
    provider_calls: list[str],
) -> None:
    models = await judged_project(client, session, jobs, set_judge="scripted")
    await experiment(client, session, jobs, models, reuse=True)
    second = await experiment(client, session, jobs, models, reuse=True)
    version = models["_dataset_version"]
    current = (
        await client.get(f"{base(session)}/dataset-versions/{version}/evaluators", headers=session.headers)
    ).json()
    evaluators = [{k: e[k] for k in JUDGED} for e in current["evaluators"]]
    evaluators[-1] = {**evaluators[-1], "config": {**evaluators[-1]["config"], "criteria": "The label is allowed."}}

    provider_calls.clear()
    rescored = await client.post(
        f"{base(session)}/experiments/{second}/rescore", json={"evaluators": evaluators}, headers=session.headers
    )
    assert rescored.status_code == 202, rescored.text
    await jobs.drain()
    assert provider_calls and set(provider_calls) == {"scripted"}  # only the judge was asked, never the answering model
    async with container.database.sessions() as db:
        judged = await db.scalar(
            select(func.count())
            .select_from(LLMCall)
            .where(LLMCall.purpose == CallPurpose.JUDGE, LLMCall.experiment_id == second)
        )
    assert judged and judged > 0
