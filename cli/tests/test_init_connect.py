"""`verano init` signing in through the browser: finding the server, the code flow, and never blocking the scan."""

import webbrowser
from pathlib import Path

import pytest

from tests.conftest import FakeVerano, Run
from tests.test_init import project
from verano import auth
from verano.config import Credentials, load_credentials, save_credentials


@pytest.fixture
def opened(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    urls: list[str] = []
    monkeypatch.setattr(auth, "SLEEP", lambda seconds: None)
    monkeypatch.setattr(webbrowser, "open", urls.append)
    return urls


def code_folder(tmp_path: Path) -> Path:
    (tmp_path / "code").mkdir()
    return project(tmp_path / "code")


def test_init_finds_the_server_signs_in_through_the_browser_and_writes_the_file(
    server: FakeVerano, run: Run, opened: list[str], tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = code_folder(tmp_path)
    monkeypatch.chdir(tmp_path)
    result = run("init", str(root), "--yes", "--connect")
    assert result.code == 0, result.err
    assert opened == ["http://localhost:8080/cli-auth?code=BCDF-GHJK"]
    saved = load_credentials()
    assert saved is not None
    assert (saved.url, saved.token) == ("http://localhost:8080", "vrn_secret1")
    assert (root / "verano.yaml").exists()


def test_the_server_is_looked_for_at_the_given_address_then_verano_url_then_the_saved_one_then_the_defaults(
    server: FakeVerano, tmp_path: Path
) -> None:
    env = {"XDG_CONFIG_HOME": str(tmp_path / "config"), "VERANO_URL": "http://env.test:9000"}
    save_credentials(Credentials("http://saved.test", "vrn_x"), env)
    assert auth.server_candidates("http://given.test", env) == [
        "http://given.test",
        "http://env.test:9000",
        "http://saved.test",
        "http://localhost:8080",
        "http://127.0.0.1:8080",
    ]
    server.reachable_hosts = {"127.0.0.1:8080"}
    assert auth.find_server(None) == "http://127.0.0.1:8080"


def test_an_expired_code_is_said_plainly_and_the_file_is_still_written(
    server: FakeVerano, run: Run, opened: list[str], tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    server.cli_expired = True
    root = code_folder(tmp_path)
    monkeypatch.chdir(tmp_path)
    result = run("init", str(root), "--yes", "--connect")
    assert result.code == 0, result.err
    assert auth.EXPIRED.message in result.err
    assert (root / "verano.yaml").exists()


def test_init_does_not_sign_in_again_when_already_signed_in(
    server: FakeVerano, run: Run, opened: list[str], tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("VERANO_API_TOKEN", "vrn_ci")
    root = code_folder(tmp_path)
    monkeypatch.chdir(tmp_path)
    result = run("init", str(root), "--yes", "--connect")
    assert result.code == 0, result.err
    assert ("POST", "/auth/cli-requests") not in server.calls
