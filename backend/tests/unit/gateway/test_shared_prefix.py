"""The Anthropic cache marker goes only on a system message that every call of the job shares."""

import uuid

import pytest

from app.modules.gateway.schemas import CallContext
from app.modules.prompts.domain import system_is_fixed
from tests.unit.gateway.test_cache import LONG, MARKER, convo, gateway
from tests.unit.gateway.test_cost import make_target

pytestmark = [pytest.mark.unit, pytest.mark.gateway]


def test_a_system_prompt_with_a_case_variable_is_not_fixed() -> None:
    assert system_is_fixed("You review prompts.")
    assert not system_is_fixed("Review this prompt: {{ user_message }}")
    assert not system_is_fixed(None)


def test_a_system_message_the_calls_do_not_share_gets_no_marker() -> None:
    target = make_target(min_cache_prefix_tokens=1024)
    assert gateway()._injection_points(target, convo(LONG)) == MARKER
    assert gateway()._injection_points(target, convo(LONG), shared=False) is None


def test_calls_are_shared_unless_the_caller_says_otherwise() -> None:
    assert CallContext(project_id=uuid.uuid4()).shared_prefix is True
