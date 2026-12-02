"""Planner HTTP route: the pre-run preview, with no side effects and no model calls."""

from fastapi import APIRouter

from app.modules.engine.dependencies import ExperimentServiceDep
from app.modules.engine.schemas import ExperimentCreate
from app.modules.planner.schemas import PlannerPreview
from app.modules.projects.dependencies import ProjectScope

router = APIRouter(prefix="/projects/{project_id}/planner", tags=["planner"])


@router.post("/preview")
async def preview(body: ExperimentCreate, project: ProjectScope, service: ExperimentServiceDep) -> PlannerPreview:
    """Everything the Run step shows before Start: fit per model, advice, the cost range and whether Start is
    allowed. Nothing is saved and no model is called."""
    return await service.planner_preview(project, body)
