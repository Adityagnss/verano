"""Planner data access: what earlier answers of the same prompt and model looked like."""

import uuid

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.engine.models import Experiment, TestCaseRun
from app.modules.engine.schemas import RunStatus
from app.modules.prompts.models import PromptVersion


class PlannerRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def longest_answer(self, project_id: uuid.UUID, prompt_id: uuid.UUID, model_name: str) -> int | None:
        """The most output tokens any finished answer used, across every version of this prompt and every earlier
        experiment of the project that ran this model. None when there is no history."""
        row = await self._session.execute(
            select(func.max(TestCaseRun.output_tokens))
            .join(Experiment, Experiment.id == TestCaseRun.experiment_id)
            .join(PromptVersion, PromptVersion.id == TestCaseRun.prompt_version_id)
            .where(
                Experiment.project_id == project_id,
                PromptVersion.prompt_id == prompt_id,
                TestCaseRun.model == model_name,
                TestCaseRun.status == RunStatus.SUCCEEDED,
                TestCaseRun.output_tokens.is_not(None),
            )
        )
        return row.scalar_one_or_none()
