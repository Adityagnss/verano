"""
The browser sign-in for the command line, an OAuth device-code style flow kept in Valkey with the request's TTL.

`verano init` asks for a request and shows a short code; the person opens the approval page, signs in there, checks
the code and approves. The device code is 256 random bits and only its SHA-256 is a key. The token waits encrypted
with the master keys and is handed out once, to whoever polls with the device code. Nothing is stored in Postgres
except the API token itself, which the existing token rules create (so the limit, the audit log and the
"not from another API token" rule all apply).
"""

import json
import os
import secrets
import uuid
from typing import Any

from redis.asyncio import Redis

from app.core.config import Settings
from app.core.errors import Conflict, NotFound, TooManyRequests
from app.core.security import Principal, SecretBox, digest_token
from app.core.throttle import FixedWindowLimiter
from app.modules.auth.domain import USER_CODE_ALPHABET, USER_CODE_LENGTH, format_user_code, normalize_user_code
from app.modules.auth.schemas import (
    ApiTokenCreate,
    CliApprovalOut,
    CliRequestCreate,
    CliRequestOut,
    CliTokenOut,
    CliTokenRequest,
)
from app.modules.auth.service import THROTTLED, AuthService

KEY_DEVICE = "cli-auth:device:{digest}"
KEY_USER = "cli-auth:user:{code}"
KEY_LOCK = "cli-auth:approving:{digest}"
LOCK_TTL_S = 30
PAGE_PATH = "/cli-auth"
PENDING = "pending"
APPROVED = "approved"
REQUEST_GONE = "This sign-in code doesn't exist or has expired. Run the command again to get a new one."
REQUEST_USED = "This sign-in code was already approved."
THROTTLE_KEY = "cli-request:{ip}"


class CliRequestService:
    def __init__(
        self,
        valkey: Redis,
        secret_box: SecretBox,
        settings: Settings,
        auth: AuthService,
        throttle: FixedWindowLimiter,
    ) -> None:
        self._valkey = valkey
        self._secret_box = secret_box
        self._settings = settings
        self._auth = auth
        self._throttle = throttle

    async def start(self, body: CliRequestCreate, client_ip: str) -> CliRequestOut:
        settings = self._settings
        retry_after = await self._throttle.hit(
            THROTTLE_KEY.format(ip=client_ip), settings.auth_rate_limit_per_ip, settings.auth_rate_window_s
        )
        if retry_after is not None:
            raise TooManyRequests(THROTTLED.format(seconds=int(retry_after)), retry_after_s=retry_after)
        ttl = settings.cli_auth_request_ttl_s
        device_code, user_code, digest = await self._reserve_codes(ttl)
        record = {"user_code": user_code, "token_name": body.token_name, "status": PENDING}
        await self._valkey.set(KEY_DEVICE.format(digest=digest), json.dumps(record), ex=ttl)
        return CliRequestOut(
            device_code=device_code,
            user_code=user_code,
            verification_url=f"{settings.public_url.rstrip('/')}{PAGE_PATH}?code={user_code}",
            interval=settings.cli_auth_poll_interval_s,
            expires_in=ttl,
        )

    async def approve(self, principal: Principal, raw_code: str) -> CliApprovalOut:
        code = normalize_user_code(raw_code)
        if code is None:
            raise NotFound(REQUEST_GONE)
        user_key = KEY_USER.format(code=code.replace("-", ""))
        digest_raw = await self._valkey.get(user_key)
        if digest_raw is None:
            raise NotFound(REQUEST_GONE)
        digest = os.fsdecode(digest_raw)
        record = await self._record(KEY_DEVICE.format(digest=digest))
        if record["status"] != PENDING:
            raise Conflict(REQUEST_USED)
        lock = KEY_LOCK.format(digest=digest)
        if not await self._valkey.set(lock, "1", nx=True, ex=LOCK_TTL_S):
            raise Conflict(REQUEST_USED)
        try:
            created = await self._auth.create_api_token(principal, ApiTokenCreate(name=record["token_name"]))
            email = (await self._auth.me(principal)).user.email
        except BaseException:
            await self._valkey.delete(lock)
            raise
        approved = record | {
            "status": APPROVED,
            "token": self._secret_box.encrypt(created.token).decode(),
            "token_id": str(created.id),
            "email": email,
        }
        await self._valkey.set(KEY_DEVICE.format(digest=digest), json.dumps(approved), keepttl=True)
        await self._valkey.delete(user_key, lock)
        return CliApprovalOut(token_name=created.name, expires_at=created.expires_at)

    async def poll(self, body: CliTokenRequest) -> CliTokenOut:
        key = KEY_DEVICE.format(digest=digest_token(body.device_code))
        record = await self._record(key)
        if record["status"] == PENDING:
            return CliTokenOut(status=PENDING)
        raw = await self._valkey.getdel(key)
        if raw is None:
            raise NotFound(REQUEST_GONE)
        final: dict[str, Any] = json.loads(raw)
        return CliTokenOut(
            status=APPROVED,
            token=self._secret_box.decrypt(final["token"].encode()),
            token_id=uuid.UUID(final["token_id"]),
            email=final["email"],
        )

    async def _reserve_codes(self, ttl: int) -> tuple[str, str, str]:
        """A fresh device code and user code, with the user code already pointing at the device code's digest. A user
        code that is taken is drawn again."""
        while True:
            device_code = secrets.token_urlsafe(32)
            user_code = format_user_code("".join(secrets.choice(USER_CODE_ALPHABET) for _ in range(USER_CODE_LENGTH)))
            digest = digest_token(device_code)
            if await self._valkey.set(KEY_USER.format(code=user_code.replace("-", "")), digest, nx=True, ex=ttl):
                return device_code, user_code, digest

    async def _record(self, key: str) -> dict[str, Any]:
        raw = await self._valkey.get(key)
        if raw is None:
            raise NotFound(REQUEST_GONE)
        record: dict[str, Any] = json.loads(raw)
        return record
