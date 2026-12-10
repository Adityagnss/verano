"""
API router assembly: mounts every module router under the versioned prefix (/api/v1).
Adding a module's routes to the API is one line here.
"""

from fastapi import APIRouter, Depends

from app.modules.activity.router import router as activity_router
from app.modules.apps.router import router as apps_router
from app.modules.assistant.router import notes_router
from app.modules.assistant.router import router as improve_router
from app.modules.audit.router import router as audit_router
from app.modules.auth.members_router import router as members_router
from app.modules.auth.router import router as auth_router
from app.modules.bundles.router import router as bundles_router
from app.modules.datasets.review_router import router as review_router
from app.modules.datasets.router import router as datasets_router
from app.modules.documents.router import router as documents_router
from app.modules.engine.router import router as engine_router
from app.modules.evaluation.checks_router import router as checks_router
from app.modules.evaluation.judging_router import router as judging_router
from app.modules.evaluation.queue_router import router as review_queue_router
from app.modules.evaluation.router import project_router as evaluators_router
from app.modules.evaluation.router import router as results_router
from app.modules.external_results.router import router as external_results_router
from app.modules.gateway.router import health_router as provider_health_router
from app.modules.gateway.router import router as gateway_router
from app.modules.generator.defaults_router import router as defaults_router
from app.modules.generator.router import router as generator_router
from app.modules.logbook.router import router as logbook_router
from app.modules.organizations.router import router as organizations_router
from app.modules.planner.router import router as planner_router
from app.modules.projects.access import enforce_permissions
from app.modules.projects.router import router as projects_router
from app.modules.prompts.label_router import router as labels_router
from app.modules.prompts.router import router as prompts_router
from app.modules.registry.router import router as registry_router
from app.modules.security.router import router as security_router
from app.modules.traffic.router import otlp_router
from app.modules.traffic.router import router as traffic_router

api_router = APIRouter()
for module_router in (
    auth_router,
    members_router,
    organizations_router,
    audit_router,
    projects_router,
    registry_router,
    apps_router,
    gateway_router,
    provider_health_router,
    activity_router,
    prompts_router,
    labels_router,
    external_results_router,
    datasets_router,
    documents_router,
    defaults_router,
    generator_router,
    review_router,
    engine_router,
    planner_router,
    results_router,
    bundles_router,
    evaluators_router,
    checks_router,
    judging_router,
    review_queue_router,
    improve_router,
    notes_router,
    logbook_router,
    traffic_router,
    security_router,
):
    # every route passes the one permission check (app/core/permissions.py) before its handler runs
    api_router.include_router(module_router, dependencies=[Depends(enforce_permissions)])
api_router.include_router(otlp_router, prefix="/otlp")
