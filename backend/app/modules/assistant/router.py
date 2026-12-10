"""
Improve HTTP routes: start an improvement session from a scored experiment, the latest
session for an experiment, one session (clusters, candidates, holdout verdict), and
stopping or continuing one, and accepting the winning candidate as the prompt's new version.
"""

import uuid
from pathlib import Path
from typing import Annotated

from fastapi import APIRouter, Query, status
from pydantic import BaseModel

from app.core.security import CurrentPrincipal
from app.modules.assistant.dependencies import ImprovementServiceDep
from app.modules.assistant.schemas import (
    CandidateRef,
    ImprovementOut,
    ImprovementSummary,
    ImproveRequest,
    ReadinessOut,
)
from app.modules.projects.dependencies import ProjectScope

router = APIRouter(prefix="/projects/{project_id}/improvements", tags=["improve"])
notes_router = APIRouter(prefix="/prompt-notes", tags=["improve"])
GUIDE = Path(__file__).parent / "prompts" / "prompt_guide.md"


class PromptNotes(BaseModel):
    markdown: str


@notes_router.get("")
async def prompt_notes(principal: CurrentPrincipal) -> PromptNotes:
    """The Prompt guide page: the full prompting reference (a superset of the notes Improve reads)."""
    return PromptNotes(markdown=GUIDE.read_text(encoding="utf-8"))


@router.post("", status_code=status.HTTP_202_ACCEPTED)
async def start_improvement(
    body: ImproveRequest, project: ProjectScope, service: ImprovementServiceDep
) -> ImprovementOut:
    return await service.start(
        project,
        body.experiment_id,
        body.writer,
        rounds=body.rounds,
        population=body.population,
        quick_check=body.quick_check,
        budget_cap=body.budget_cap,
        target_effect=body.target_effect,
        reuse_test_set=body.reuse_test_set,
    )


@router.get("")
async def improvement_history(project: ProjectScope, service: ImprovementServiceDep) -> list[ImprovementSummary]:
    """Earlier improvements of this project, newest first."""
    return await service.history(project)


@router.get("/readiness")
async def improvement_readiness(
    project: ProjectScope, service: ImprovementServiceDep, experiment_id: Annotated[uuid.UUID, Query()]
) -> ReadinessOut:
    """Whether Improve can change what this experiment tests (an app must take the prompt in its request)."""
    return await service.readiness(project, experiment_id)


@router.get("/candidate-for/{experiment_id}")
async def candidate_for_experiment(
    experiment_id: uuid.UUID, project: ProjectScope, service: ImprovementServiceDep
) -> CandidateRef | None:
    """The candidate an experiment was testing, if it was one of Improve's tests."""
    return await service.candidate_for(project, experiment_id)


@router.get("/latest")
async def latest_improvement(
    project: ProjectScope, service: ImprovementServiceDep, experiment_id: Annotated[uuid.UUID, Query()]
) -> ImprovementOut | None:
    return await service.latest(project, experiment_id)


@router.get("/{session_id}")
async def get_improvement(
    session_id: uuid.UUID, project: ProjectScope, service: ImprovementServiceDep
) -> ImprovementOut:
    return await service.get(project.id, session_id)


@router.post("/{session_id}/stop")
async def stop_improvement(
    session_id: uuid.UUID, project: ProjectScope, service: ImprovementServiceDep
) -> ImprovementOut:
    """Stop a running improvement where it is; nothing is deleted."""
    return await service.stop(project, session_id)


@router.post("/{session_id}/continue", status_code=status.HTTP_202_ACCEPTED)
async def continue_improvement(
    session_id: uuid.UUID, project: ProjectScope, service: ImprovementServiceDep
) -> ImprovementOut:
    """Carry on from where a stopped or failed improvement left off."""
    return await service.resume(project, session_id)


@router.post("/{session_id}/candidates/{candidate_id}/accept")
async def accept_candidate(
    session_id: uuid.UUID,
    candidate_id: uuid.UUID,
    project: ProjectScope,
    principal: CurrentPrincipal,
    service: ImprovementServiceDep,
    run: Annotated[bool, Query()] = False,
) -> ImprovementOut:
    """Accept a proven candidate as the new version; with `run`, test it on all test cases right away."""
    return await service.accept(project, principal, session_id, candidate_id, run)


@router.post("/{session_id}/candidates/{candidate_id}/save")
async def save_candidate(
    session_id: uuid.UUID,
    candidate_id: uuid.UUID,
    project: ProjectScope,
    principal: CurrentPrincipal,
    service: ImprovementServiceDep,
    run: Annotated[bool, Query()] = False,
) -> ImprovementOut:
    """Save a candidate as a normal prompt version to test it, whether or not it was proven better; with `run`,
    test it on all test cases right away."""
    return await service.save_candidate(project, principal, session_id, candidate_id, run)
