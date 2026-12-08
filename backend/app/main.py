"""
FastAPI application factory.

`create_app` wires the process: the background-job registry (the API enqueues jobs by
name, so it must know them), structured logging, the LiteLLM runtime (including the
mock provider when enabled), the infrastructure container (DB engine, Valkey pool, HTTP
client, security primitives, storage, progress hub, job queue) created once in the
lifespan and closed on shutdown; tests pass their own job queue, the
single error-to-HTTP mapping, CORS for the frontend, and the /api/v1 routers.
The Prometheus metrics page sits at the root (`metrics_path`), not under the API prefix and not in the OpenAPI
schema, with a middleware that times every request by route template; when `otel_traces_endpoint` is set, a
second middleware also exports one trace span per request.
Run with `uvicorn --factory app.main:create_app`.
"""

import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app import __version__
from app.api import api_router
from app.core.config import Settings, get_settings
from app.core.container import Container
from app.core.errors import install_error_handlers
from app.core.jobs import JobQueue, load_all_jobs
from app.core.logging import configure_logging
from app.core.metrics import MetricsMiddleware, metrics_router
from app.core.tracing import TracingMiddleware, configure_tracing, shutdown_tracing
from app.modules.auth.api_tokens import ApiTokenAuthenticator
from app.modules.gateway.service import configure_llm_runtime
from app.modules.projects.access import check_permission_coverage
from app.modules.registry.service import RegistryService
from app.modules.traffic.router import otlp_router
from app.workers.queue import CeleryJobQueue

log = logging.getLogger(__name__)

HEALTH_PATH = "/health"


async def reprice_stale_profiles(container: Container) -> None:
    """Profiles priced by older code carry a $0 placeholder; fix them once per start. A failure only logs: the app
    still starts, and refreshing the models fixes the prices too."""
    try:
        async with container.database.sessions() as session:
            count = await RegistryService(session, container).reprice_stale_profiles()
            await session.commit()
    except Exception:
        log.warning("could not re-price model profiles from older versions", exc_info=True)
        return
    if count:
        log.info("re-priced %d model profiles from older versions", count)


def create_app(settings: Settings | None = None, jobs: JobQueue | None = None) -> FastAPI:
    settings = settings or get_settings()
    load_all_jobs()

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        configure_logging(settings)
        configure_tracing(settings)
        configure_llm_runtime(settings)
        app.state.container = Container.build(settings, jobs=jobs or CeleryJobQueue())
        app.state.container.api_tokens = ApiTokenAuthenticator(app.state.container.database)
        await reprice_stale_profiles(app.state.container)
        yield
        await app.state.container.close()
        shutdown_tracing()

    app = FastAPI(title=settings.app_name, version=__version__, lifespan=lifespan)
    install_error_handlers(app)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )
    if settings.metrics_enabled:
        app.include_router(metrics_router(settings))
        app.add_middleware(MetricsMiddleware, skip=frozenset({settings.metrics_path, HEALTH_PATH}))
    if settings.otel_traces_endpoint:
        app.add_middleware(TracingMiddleware)
    app.include_router(api_router, prefix=settings.api_prefix)
    app.include_router(otlp_router)
    app.state.permission_gaps = check_permission_coverage(app, settings.api_prefix)

    @app.get(HEALTH_PATH, include_in_schema=False)
    async def health() -> dict[str, str]:
        return {"status": "ok"}

    return app
