"""
Warm-up scheduling (ADR 0042, part 4): when a shared prompt prefix will be cached, the first real call fills the cache
and the rest of its group wait until it has finished, so they read the cache instead of all missing it together.

Calls are grouped by the prefix the gateway reports for them. A group is warmed up only when the gateway says caching
pays off and the prefix is not warm yet. No extra call is ever made: the first call is one of the group's own cases.
Groups that do not cache, or whose prefix is warm, are not touched.
"""

import asyncio
import inspect
import uuid
from collections import defaultdict
from typing import Any

from app.modules.gateway.schemas import Message
from app.modules.registry.schemas import CallTarget


class Warmups:
    def __init__(self) -> None:
        self._done: dict[uuid.UUID, asyncio.Event] = {}
        self._waiting: dict[uuid.UUID, asyncio.Event] = {}

    def add(self, run_ids: list[uuid.UUID]) -> None:
        """`run_ids[0]` goes first; the others wait for it."""
        event = asyncio.Event()
        self._done[run_ids[0]] = event
        for run_id in run_ids[1:]:
            self._waiting[run_id] = event

    async def before(self, run_id: uuid.UUID) -> None:
        event = self._waiting.get(run_id)
        if event is not None:
            await event.wait()

    def finished(self, run_id: uuid.UUID) -> None:
        event = self._done.get(run_id)
        if event is not None:
            event.set()


async def _maybe_await(value: Any) -> Any:
    return await value if inspect.isawaitable(value) else value


async def plan_warmups(gateway: object, calls: list[tuple[uuid.UUID, CallTarget, list[Message]]]) -> Warmups:
    """Decide, for the chunk's calls, which groups wait for a first call. `calls` is (run id, target, messages)."""
    warmups = Warmups()
    cache_plan = getattr(gateway, "cache_plan", None)
    is_warm = getattr(gateway, "is_warm", None)
    if cache_plan is None or is_warm is None:
        return warmups
    per_target: dict[tuple[uuid.UUID, str], int] = defaultdict(int)
    for _, target, _ in calls:
        per_target[(target.credential_id, target.profile.model_name)] += 1
    groups: dict[tuple[uuid.UUID, str], list[uuid.UUID]] = defaultdict(list)
    for run_id, target, messages in calls:
        planned = per_target[(target.credential_id, target.profile.model_name)]
        plan = await _maybe_await(cache_plan(target, messages, planned))
        if plan.pays_off and not await _maybe_await(is_warm(plan.prefix_key)):
            groups[(target.credential_id, plan.prefix_key)].append(run_id)
    for run_ids in groups.values():
        if len(run_ids) > 1:
            warmups.add(run_ids)
    return warmups
