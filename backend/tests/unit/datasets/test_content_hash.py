"""Unit test for the content hash that recognises a copied case."""

import pytest

from app.modules.datasets.domain import case_content_hash

pytestmark = pytest.mark.unit


def test_the_content_hash_ignores_key_order_and_changes_with_the_answer() -> None:
    first = case_content_hash({"a": 1, "b": "x"}, "yes", ["be brief"], [])
    assert first == case_content_hash({"b": "x", "a": 1}, "yes", ["be brief"], [])
    assert first != case_content_hash({"a": 1, "b": "x"}, "no", ["be brief"], [])
