"""FastAPI wiring for bundles: the service, and the size check an import passes before its body is handled."""

from typing import Annotated

from fastapi import Depends, Request

from app.core.container import ContainerDep
from app.core.database import SessionDep
from app.modules.bundles.service import BYTES_PER_MB, TOO_LARGE_IMPORT, BundleService, BundleTooLarge


def get_bundle_service(session: SessionDep, container: ContainerDep) -> BundleService:
    return BundleService.from_container(session, container)


BundleServiceDep = Annotated[BundleService, Depends(get_bundle_service)]


async def limit_bundle_size(request: Request, container: ContainerDep) -> None:
    limit = container.settings.bundle_max_bytes
    sent = request.headers.get("content-length", "")
    if sent.isdigit() and int(sent) > limit:
        raise BundleTooLarge(TOO_LARGE_IMPORT.format(limit=limit // BYTES_PER_MB))
