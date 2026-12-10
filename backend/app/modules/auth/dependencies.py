"""
FastAPI wiring for the auth service.

Builds an `AuthService` per request from the process container and the request's
database session. Other modules' routers and dependencies use `AuthServiceDep` when they
need membership checks; they never touch the auth repository or tables.
"""

from typing import Annotated

from fastapi import Depends

from app.core.container import ContainerDep
from app.core.database import SessionDep
from app.core.throttle import FixedWindowLimiter
from app.modules.auth.cli_requests import CliRequestService
from app.modules.auth.oidc import OidcService
from app.modules.auth.service import AuthService


def get_auth_service(session: SessionDep, container: ContainerDep) -> AuthService:
    throttle = FixedWindowLimiter(container.valkey)
    return AuthService(session, container.passwords, container.access_tokens, container.settings, throttle)


AuthServiceDep = Annotated[AuthService, Depends(get_auth_service)]


def get_oidc_service(session: SessionDep, container: ContainerDep, auth: AuthServiceDep) -> OidcService:
    return OidcService(session, auth, container)


OidcServiceDep = Annotated[OidcService, Depends(get_oidc_service)]


def get_cli_request_service(container: ContainerDep, auth: AuthServiceDep) -> CliRequestService:
    return CliRequestService(
        container.valkey, container.secret_box, container.settings, auth, FixedWindowLimiter(container.valkey)
    )


CliRequestServiceDep = Annotated[CliRequestService, Depends(get_cli_request_service)]
