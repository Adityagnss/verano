"""
LLM Gateway: the single path every LLM call in the platform takes.

`complete` runs the six steps from DEVELOPMENT.md 1.4 for one logical call:
filter parameters against the model profile → acquire a rate-limit slot → call LiteLLM →
retry 429s / 5xx / timeouts / connection errors with backoff and jitter (never 400, 401 or
content-policy blocks) → compute tokens and cost → record one `LLMCall` row.
`complete_json` adds structured output on top: JSON mode when the profile supports it,
fence/prose stripping, Pydantic validation, one repair attempt with the validation error,
then a clear `StructuredOutputError` that points at the recorded raw output. No other
module parses model JSON.
Records are written in their own session so spend is never lost with a caller's rollback.
Each logical call opens one `llm.call` span (a retry is an event on it) and emits its metrics in one batch.
"""

import asyncio
import hashlib
import json
import random
import secrets
import time
import uuid
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any, TypeVar

from opentelemetry.trace import Span, SpanKind, StatusCode
from pydantic import BaseModel, ValidationError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.config import Settings
from app.core.errors import AppError, CircuitOpen, ProviderError, RateLimited, StructuredOutputError
from app.core.litellm_prices import price_version
from app.core.metrics import (
    BREAKER_OPEN,
    BREAKER_OPENED,
    GATEWAY_OVERHEAD,
    LLM_CALLS,
    LLM_COST,
    LLM_RATE_LIMITED,
    LLM_RETRIES,
    RATE_LIMIT_WAIT,
    MetricsSink,
    NullMetricsSink,
    Sample,
    sample,
)
from app.core.security import utcnow
from app.core.templates import render_system_prompt
from app.core.tokens import count_tokens, estimate_tokens
from app.core.tracing import tracer
from app.modules.gateway.breaker import CircuitBreaker, CircuitState
from app.modules.gateway.domain import (
    PASSTHROUGH_PARAMETERS,
    PER_MILLION,
    AdaptivePolicy,
    CachePlan,
    CallTiming,
    FilteredParams,
    PendingCall,
    allowed_parameters,
    backoff_delay,
    compute_call_cost,
    filter_params,
    parse_json,
    parse_rate_headers,
    should_retry,
    with_instruction,
)
from app.modules.gateway.plugins.cache_warmth import CacheWarmth, MemoryCacheWarmth
from app.modules.gateway.plugins.litellm_client import LiteLLMClient, configure_litellm
from app.modules.gateway.plugins.mock_provider import install_mock_provider
from app.modules.gateway.plugins.rate_limiter import ValkeyRateLimiter
from app.modules.gateway.repository import LLMCallRepository
from app.modules.gateway.schemas import (
    CallContext,
    CallPurpose,
    CallStatus,
    LLMResult,
    Message,
    ProviderResponse,
)
from app.modules.gateway.spend import SpendGuard
from app.modules.registry.schemas import CachingStyle, CallTarget, ParameterRange
from app.modules.registry.service import RegistryService

M = TypeVar("M", bound=BaseModel)
PROMPTS_DIR = Path(__file__).parent / "prompts"
CIRCUIT_OPEN = (
    "{provider} has been failing, so calls to it are paused for about {seconds} seconds. "
    "Other providers are not affected. Resume or retry once it answers again."
)
_BREAKER: CircuitBreaker | None = None
_MEMORY_WARMTH = MemoryCacheWarmth()
DEFAULT_CACHE_TTL_S = 300
DEFAULT_MIN_CACHE_PREFIX_TOKENS = 1024
# A cache plan needs enough calls to repay the one that fills the cache
MIN_CALLS_FOR_CACHE = 3
CALL_SPAN = "llm.call"
MS_PER_S = 1000


@dataclass
class CallObservation:
    """What one logical call reports about itself: its time split, its metric samples and its span."""

    timing: CallTiming
    span: Span
    samples: list[Sample] = field(default_factory=list)


def breaker_for(settings: Settings) -> CircuitBreaker:
    """One circuit breaker per process (a gateway is built per request or job; the provider's health is not)."""
    global _BREAKER
    if _BREAKER is None:
        _BREAKER = CircuitBreaker(settings.breaker_failure_threshold, settings.breaker_open_seconds)
    return _BREAKER


def configure_llm_runtime(settings: Settings) -> None:
    configure_litellm()
    if settings.mock_provider_enabled:
        install_mock_provider(settings)


def _shared_prefix(messages: list[Message]) -> str | None:
    """The part of a prompt every case shares: the leading system message. A prompt with only a user message has no
    separable shared part."""
    return messages[0].content if messages and messages[0].role == "system" else None


def _prefix_key(target: CallTarget, prefix: str) -> str:
    material = f"{target.credential_id}\x1f{target.profile.litellm_model}\x1f{prefix}"
    return hashlib.sha256(material.encode()).hexdigest()


def adaptive_policy(settings: Settings) -> AdaptivePolicy:
    return AdaptivePolicy(
        decrease_factor=settings.rate_limit_decrease_factor,
        increase_fraction=settings.rate_limit_increase_fraction,
        floor_fraction=settings.rate_limit_floor_fraction,
    )


class GatewayService:
    def __init__(
        self,
        registry: RegistryService,
        limiter: ValkeyRateLimiter,
        sessions: async_sessionmaker[AsyncSession],
        settings: Settings,
        client: LiteLLMClient | None = None,
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
        jitter: Callable[[], float] = random.random,
        clock: Callable[[], datetime] = utcnow,
        spend: SpendGuard | None = None,
        breaker: CircuitBreaker | None = None,
        warmth: CacheWarmth | None = None,
        metrics: MetricsSink | None = None,
    ) -> None:
        # Without a shared store the markers live in this process only (workers would not see each other's)
        self._warmth = warmth or _MEMORY_WARMTH
        self._spend = spend or SpendGuard(sessions)
        self._registry = registry
        self._limiter = limiter
        self._sessions = sessions
        self._settings = settings
        self._client = client or LiteLLMClient()
        self._sleep = sleep
        self._jitter = jitter
        self._clock = clock
        self._breaker = breaker or breaker_for(settings)
        self._metrics = metrics or NullMetricsSink()

    async def cache_plan(self, target: CallTarget, messages: list[Message], planned_calls: int) -> CachePlan:
        """Would sharing the leading system message across `planned_calls` calls pay off for this model?"""
        profile = target.profile
        prefix = _shared_prefix(messages)
        if prefix is None:
            return CachePlan(False, "", 0, "The prompt has no leading system message, so no shared part can be cached.")
        key = _prefix_key(target, prefix)
        tokens = count_tokens(profile.litellm_model, [prefix], self._settings.token_estimate_chars_per_token)
        if profile.caching_style is CachingStyle.NONE:
            return CachePlan(False, key, tokens, f"{profile.display_name} does not cache prompts.")
        minimum = profile.min_cache_prefix_tokens or DEFAULT_MIN_CACHE_PREFIX_TOKENS
        if tokens < minimum:
            return CachePlan(
                False, key, tokens, f"The shared part (about {tokens} tokens) is under the {minimum} minimum."
            )
        if planned_calls < MIN_CALLS_FOR_CACHE:
            return CachePlan(
                False, key, tokens, f"Only {planned_calls} calls are planned; caching needs {MIN_CALLS_FOR_CACHE}."
            )
        price, read = profile.input_price_per_mtok, profile.cache_read_price_per_mtok
        if price is None or read is None:
            return CachePlan(False, key, tokens, "The cache price is unknown, so a saving cannot be shown.")
        # Automatic caches charge the normal price for the first call; marked ones charge a write price
        write = (
            price if profile.caching_style is CachingStyle.AUTOMATIC else (profile.cache_write_price_per_mtok or price)
        )
        plain = planned_calls * price
        cached = write + (planned_calls - 1) * read
        if cached >= plain:
            return CachePlan(
                False, key, tokens, "Cache reads are not cheaper than normal input here, so nothing is saved."
            )
        saved = (plain - cached) * tokens / PER_MILLION
        return CachePlan(
            True, key, tokens, f"About {tokens} shared tokens over {planned_calls} calls save roughly ${saved:.4f}."
        )

    async def is_warm(self, prefix_key: str) -> bool:
        return bool(prefix_key) and await self._warmth.is_warm(prefix_key)

    def _injection_points(
        self, target: CallTarget, messages: list[Message], shared: bool = True
    ) -> list[dict[str, Any]] | None:
        """The Anthropic cache marker on the leading system message, only for `marked` models and only when that
        message reaches the provider's minimum, and only when the job's calls share it (`shared`; a system message with
        a case variable would pay the write price on every call and never be read). Never for automatic or
        non-caching models."""
        profile = target.profile
        prefix = _shared_prefix(messages)
        if not shared or profile.caching_style is not CachingStyle.MARKED or prefix is None:
            return None
        minimum = profile.min_cache_prefix_tokens or DEFAULT_MIN_CACHE_PREFIX_TOKENS
        if count_tokens(profile.litellm_model, [prefix], self._settings.token_estimate_chars_per_token) < minimum:
            return None
        return [{"location": "message", "role": "system"}]

    async def _note_warmth(self, call: PendingCall, response: ProviderResponse) -> None:
        profile = call.target.profile
        prefix = _shared_prefix(call.messages)
        if prefix is None or profile.caching_style is CachingStyle.NONE:
            return
        if (response.cache_write_tokens or 0) > 0 or (response.cached_input_tokens or 0) > 0:
            await self._warmth.mark(_prefix_key(call.target, prefix), profile.cache_ttl_seconds or DEFAULT_CACHE_TTL_S)

    async def complete(
        self,
        model_id: str,
        messages: list[Message],
        params: dict[str, Any],
        credential_id: uuid.UUID,
        purpose: CallPurpose,
        context: CallContext,
    ) -> LLMResult:
        target = await self._registry.call_target(context.project_id, credential_id, model_id)
        return await self.complete_target(target, messages, params, purpose, context)

    async def complete_target(
        self,
        target: CallTarget,
        messages: list[Message],
        params: dict[str, Any],
        purpose: CallPurpose,
        context: CallContext,
    ) -> LLMResult:
        """`complete` for a target resolved beforehand, so no database transaction stays open during the call."""
        json_param = self._registry.catalog.json_mode_parameter
        allowed = allowed_parameters(target.profile, json_param)
        # Settings checked when the experiment was set up (a reasoning effort) pass through, never dropped here.
        allowed.update({name: ParameterRange() for name in params if name in PASSTHROUGH_PARAMETERS})
        filtered = filter_params(params, allowed)
        return await self._run(target, messages, filtered, purpose, context)

    async def complete_json(
        self,
        model_id: str,
        messages: list[Message],
        schema: type[M],
        credential_id: uuid.UUID,
        purpose: CallPurpose,
        context: CallContext,
        params: dict[str, Any] | None = None,
    ) -> M:
        target = await self._registry.call_target(context.project_id, credential_id, model_id)
        return await self.complete_json_target(target, messages, schema, purpose, context, params)

    async def complete_json_target(
        self,
        target: CallTarget,
        messages: list[Message],
        schema: type[M],
        purpose: CallPurpose,
        context: CallContext,
        params: dict[str, Any] | None = None,
    ) -> M:
        """`complete_json` for a target resolved beforehand (no transaction open during the call)."""
        return (await self.complete_json_target_with_calls(target, messages, schema, purpose, context, params))[0]

    async def complete_json_target_with_calls(
        self,
        target: CallTarget,
        messages: list[Message],
        schema: type[M],
        purpose: CallPurpose,
        context: CallContext,
        params: dict[str, Any] | None = None,
    ) -> tuple[M, list[LLMResult]]:
        """`complete_json_target` that also returns every call it made (a repair makes a second), so a caller
        can account for their tokens and cost."""
        json_param = self._registry.catalog.json_mode_parameter
        request_params = dict(params or {})
        if target.profile.supports_json_mode:
            request_params[json_param] = {"type": "json_object"}
        filtered = filter_params(request_params, allowed_parameters(target.profile, json_param))
        instruction = render_system_prompt(
            PROMPTS_DIR, "json_instruction.jinja", schema=json.dumps(schema.model_json_schema())
        )
        conversation = with_instruction(messages, instruction, target.profile.supports_system_prompt)
        call_ids: list[uuid.UUID] = []
        results: list[LLMResult] = []
        error = ""
        for _ in range(1 + self._settings.json_repair_attempts):
            result = await self._run(target, conversation, filtered, purpose, context)
            call_ids.append(result.call_id)
            results.append(result)
            try:
                return schema.model_validate(parse_json(result.text)), results
            except (ValueError, ValidationError) as exc:
                error = str(exc)[:1000]
                repair = render_system_prompt(PROMPTS_DIR, "json_repair.jinja", error=error)
                conversation = [
                    *conversation,
                    Message(role="assistant", content=result.text),
                    Message(role="user", content=repair),
                ]
        raise StructuredOutputError(
            f"{target.profile.display_name} did not return valid JSON for {schema.__name__}, "
            "even after a repair attempt.",
            {"llm_call_ids": [str(call_id) for call_id in call_ids], "last_error": error, "raw_output": result.text},
        )

    async def _run(
        self,
        target: CallTarget,
        messages: list[Message],
        filtered: FilteredParams,
        purpose: CallPurpose,
        context: CallContext,
    ) -> LLMResult:
        await self._spend.check(context.project_id)
        call = self._pending(target, messages, filtered, purpose, context)
        timing = CallTiming(began=time.perf_counter())
        samples: list[Sample] = []
        attributes = {
            "verano.provider": target.provider,
            "verano.model": target.profile.model_name,
            "verano.purpose": purpose.value,
        }
        try:
            with tracer().start_as_current_span(CALL_SPAN, kind=SpanKind.CLIENT, attributes=attributes) as span:
                return await self._attempts(call, CallObservation(timing, span, samples))
        finally:
            overhead = timing.overhead(time.perf_counter())
            samples.append(sample(GATEWAY_OVERHEAD, overhead, provider=target.provider))
            await self._metrics.emit(*samples)

    def _pending(
        self,
        target: CallTarget,
        messages: list[Message],
        filtered: FilteredParams,
        purpose: CallPurpose,
        context: CallContext,
    ) -> PendingCall:
        return PendingCall(
            target=target,
            messages=messages,
            filtered=filtered,
            purpose=purpose,
            context=context,
            started_at=self._clock(),
            trace_id=context.trace_id or secrets.token_hex(16),
            span_id=secrets.token_hex(8),
            estimated_tokens=estimate_tokens(
                (message.content for message in messages),
                filtered.sent.get("max_tokens"),
                self._settings.token_estimate_chars_per_token,
            ),
        )

    async def _attempts(self, call: PendingCall, seen: CallObservation) -> LLMResult:
        provider = call.target.provider
        while True:
            call.attempts += 1
            self._admit(call, seen)
            try:
                response, latency_ms, waited_ms = await self._attempt(call)
            except ProviderError as error:
                await self._after_error(call, error, seen)
                continue
            except BaseException:
                self._breaker.release(provider)
                raise
            seen.timing.provider_s += latency_ms / MS_PER_S
            seen.timing.waited_s += waited_ms / MS_PER_S
            seen.samples.append(sample(RATE_LIMIT_WAIT, waited_ms / MS_PER_S, provider=provider))
            before = self._breaker.state(provider)
            self._breaker.success(provider)
            await self._note_breaker(provider, before, seen.samples)
            result = await self._record_success(call, response, latency_ms)
            self._note_success(call, result, seen)
            return result

    def _admit(self, call: PendingCall, seen: CallObservation) -> None:
        """Refuse the attempt at once while this provider's circuit is open."""
        provider = call.target.provider
        if self._breaker.allow(provider):
            return
        seen.samples.append(sample(LLM_CALLS, provider=provider, purpose=call.purpose.value, outcome="circuit_open"))
        seen.span.add_event("circuit_open")
        raise CircuitOpen(
            CIRCUIT_OPEN.format(
                provider=call.target.provider_display_name, seconds=round(self._breaker.retry_after(provider)) or 1
            ),
            retry_after_s=self._breaker.retry_after(provider),
        )

    async def _after_error(self, call: PendingCall, error: ProviderError, seen: CallObservation) -> None:
        """Count the failed attempt, then either wait out the backoff (the caller tries again) or raise."""
        provider = call.target.provider
        before = self._breaker.state(provider)
        if isinstance(error, RateLimited):
            seen.samples.append(sample(LLM_RATE_LIMITED, provider=provider))
            await self._limiter.record_throttle(call.target, error.retry_after_s)
            self._breaker.release(provider)
        elif error.retryable:
            self._breaker.failure(provider)
        else:
            self._breaker.release(provider)
        await self._note_breaker(provider, before, seen.samples)
        if not should_retry(error, call.attempts, self._settings.llm_max_attempts):
            await self._record_failure(call, error)
            seen.samples.append(sample(LLM_CALLS, provider=provider, purpose=call.purpose.value, outcome="failed"))
            seen.span.set_status(StatusCode.ERROR, error.code)
            raise error
        delay = self._backoff(call.attempts, error)
        seen.timing.backoff_s += delay
        seen.samples.append(sample(LLM_RETRIES, provider=provider, error=error.code))
        seen.span.add_event(
            "retry", {"verano.attempt": call.attempts, "verano.error": error.code, "verano.backoff_s": delay}
        )
        await self._sleep(delay)

    async def _note_breaker(self, provider: str, before: CircuitState, samples: list[Sample]) -> None:
        now = self._breaker.state(provider)
        if now is CircuitState.OPEN and before is not CircuitState.OPEN:
            samples.append(sample(BREAKER_OPENED, provider=provider))
            await self._metrics.flag(BREAKER_OPEN, self._settings.breaker_open_seconds, provider=provider)
        elif now is CircuitState.CLOSED and before is not CircuitState.CLOSED:
            await self._metrics.unflag(BREAKER_OPEN, provider=provider)

    def _note_success(self, call: PendingCall, result: LLMResult, seen: CallObservation) -> None:
        provider, purpose = call.target.provider, call.purpose.value
        seen.samples.append(sample(LLM_CALLS, provider=provider, purpose=purpose, outcome="succeeded"))
        attributes: dict[str, str | int | float] = {
            "verano.attempts": call.attempts,
            "verano.llm_call_id": str(result.call_id),
            "verano.rate_limit_wait_ms": seen.timing.waited_s * MS_PER_S,
        }
        if result.response_model is not None:
            attributes["verano.response_model"] = result.response_model
        if result.cost is not None:
            seen.samples.append(sample(LLM_COST, float(result.cost), provider=provider, purpose=purpose))
            attributes["verano.cost"] = float(result.cost)
        seen.span.set_attributes(attributes)

    async def _attempt(self, call: PendingCall) -> tuple[ProviderResponse, int, float]:
        waited_ms = await self._limiter.acquire(call.target, call.estimated_tokens)
        began = time.perf_counter()
        response = await self._client.acompletion(
            call.target,
            call.messages,
            call.filtered.sent,
            self._settings.assistant_timeout_s
            if call.purpose is CallPurpose.ASSISTANT
            else self._settings.llm_timeout_s,
            self._injection_points(call.target, call.messages, call.context.shared_prefix),
        )
        return response, int((time.perf_counter() - began) * MS_PER_S), waited_ms

    def _backoff(self, attempt: int, error: ProviderError) -> float:
        return backoff_delay(
            attempt,
            error.retry_after_s,
            self._settings.llm_backoff_base_s,
            self._settings.llm_backoff_max_s,
            self._jitter(),
        )

    async def _record_success(self, call: PendingCall, response: ProviderResponse, latency_ms: int) -> LLMResult:
        target, profile = call.target, call.target.profile
        headers = parse_rate_headers(response.headers, self._registry.rate_limit_headers())
        await self._limiter.record_success(
            target, headers, call.estimated_tokens, response.input_tokens + response.output_tokens
        )
        cost = compute_call_cost(
            response.input_tokens,
            response.output_tokens,
            response.cached_input_tokens or 0,
            response.cache_write_tokens or 0,
            profile.input_price_per_mtok,
            profile.output_price_per_mtok,
            profile.cache_read_price_per_mtok,
            profile.cache_write_price_per_mtok,
        )
        await self._note_warmth(call, response)
        outcome = {
            "status": CallStatus.SUCCEEDED,
            "response_model": response.model,
            "output_text": response.text,
            "finish_reason": response.finish_reason,
            "input_tokens": response.input_tokens,
            "output_tokens": response.output_tokens,
            "cached_input_tokens": response.cached_input_tokens,
            "cache_write_tokens": response.cache_write_tokens,
            "reasoning_tokens": response.reasoning_tokens,
            "cost": cost,
            "cost_reported": response.cost_reported,
            "price_version": profile.price_version or price_version(),
            "latency_ms": latency_ms,
        }
        call_id = await self._record(call.record(self._clock()) | outcome)
        return LLMResult(
            call_id=call_id,
            text=response.text,
            finish_reason=response.finish_reason,
            input_tokens=response.input_tokens,
            output_tokens=response.output_tokens,
            cost=cost,
            latency_ms=latency_ms,
            attempts=call.attempts,
            model=profile.litellm_model,
            response_model=response.model,
            provider=target.provider,
            params=call.filtered.sent,
            trace_id=call.trace_id,
            span_id=call.span_id,
        )

    async def _record_failure(self, call: PendingCall, error: AppError) -> None:
        outcome = {"status": CallStatus.FAILED, "error_type": error.code, "error_message": error.message}
        call_id = await self._record(call.record(self._clock()) | outcome)
        error.details["llm_call_id"] = str(call_id)

    async def _record(self, values: dict[str, Any]) -> uuid.UUID:
        async with self._sessions() as session:
            call_id = await LLMCallRepository(session).add(values)
            await session.commit()
        return call_id
