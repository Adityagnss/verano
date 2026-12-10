"""Guards the rule that the backend's version in code equals the one in pyproject.toml."""

import tomllib
from pathlib import Path

import pytest

from app import __version__

pytestmark = pytest.mark.unit

PYPROJECT = Path(__file__).resolve().parents[3] / "pyproject.toml"


def test_the_backend_version_matches_pyproject() -> None:
    assert tomllib.loads(PYPROJECT.read_text())["project"]["version"] == __version__
