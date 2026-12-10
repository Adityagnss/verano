"""
Bundle HTTP routes: download a finished experiment as one JSON file (optionally without its case data, optionally with
the verdict against an earlier experiment), and import a bundle into a project, optionally running it again.
"""

import uuid
from decimal import Decimal
from typing import Annotated

from fastapi import APIRouter, Depends, Query, Response, status

from app.core.security import CurrentPrincipal
from app.modules.bundles.dependencies import BundleServiceDep, limit_bundle_size
from app.modules.bundles.schemas import BundleImportOut, ExperimentBundle
from app.modules.projects.dependencies import ProjectScope

router = APIRouter(prefix="/projects/{project_id}", tags=["bundles"])


@router.get("/experiments/{experiment_id}/bundle", response_model=ExperimentBundle)
async def export_bundle(
    experiment_id: uuid.UUID,
    project: ProjectScope,
    service: BundleServiceDep,
    include_cases: Annotated[bool, Query()] = True,
    against: Annotated[uuid.UUID | None, Query()] = None,
) -> Response:
    content = await service.export(project, experiment_id, include_cases, against)
    return Response(
        content,
        media_type="application/json",
        headers={"Content-Disposition": f'attachment; filename="verano-experiment-{experiment_id}.json"'},
    )


@router.post("/bundles", status_code=status.HTTP_201_CREATED, dependencies=[Depends(limit_bundle_size)])
async def import_bundle(
    body: ExperimentBundle,
    project: ProjectScope,
    principal: CurrentPrincipal,
    service: BundleServiceDep,
    run: Annotated[bool, Query()] = False,
    budget_cap: Annotated[Decimal | None, Query(gt=0)] = None,
) -> BundleImportOut:
    return await service.import_bundle(project, principal, body, run, budget_cap)
