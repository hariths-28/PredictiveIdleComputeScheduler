"""gridctl without a coordinator: settings, exit codes and what is sent."""

import json
import os
import stat
import sys

import pytest
import requests

from idlegrid.cli import config, gridctl
from idlegrid.cli.config import ClientConfig, load_client_config, save_client_config


@pytest.fixture(autouse=True)
def own_settings(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "CLIENT_FILE", tmp_path / "client.toml")
    monkeypatch.delenv("IDLEGRID_URL", raising=False)
    monkeypatch.delenv("IDLEGRID_TOKEN", raising=False)


@pytest.fixture
def api(monkeypatch):
    """api[(method, path)] = (status, data). Records the calls in api["calls"]."""
    answers = {"calls": []}

    def request(self, method, url, **kwargs):
        path = url.split("/api/v1")[1]
        answers["calls"].append((method, path, kwargs, self.headers["Authorization"]))
        status, data = answers[(method, path)]
        response = requests.Response()
        response.status_code, response._content = status, json.dumps(data).encode()
        return response

    monkeypatch.setattr(requests.Session, "request", request)
    return answers


def test_settings_order(monkeypatch):
    save_client_config(ClientConfig(url="http://file", token="t1"))
    assert load_client_config().url == "http://file"
    monkeypatch.setenv("IDLEGRID_URL", "http://env/")
    assert load_client_config().url == "http://env"
    assert load_client_config(url="http://arg").url == "http://arg"
    assert "t1" not in repr(load_client_config())


def test_login_checks_the_token_before_saving_it(api):
    api[("GET", "/me")] = (401, {"error": "invalid_token", "message": "no"})
    assert gridctl.cli_main(["login", "--url", "http://x", "--token", "bad"]) == 2
    assert not config.CLIENT_FILE.exists()
    api[("GET", "/me")] = (200, {"display_name": "Harith"})
    assert gridctl.cli_main(["login", "--url", "http://x", "--token", "good"]) == 0
    assert load_client_config().token == "good"
    if sys.platform != "win32":
        assert stat.S_IMODE(os.stat(config.CLIENT_FILE).st_mode) == 0o600


def test_exit_codes(api, capsys):
    api[("GET", "/jobs/j1")] = (404, {"error": "not_found", "message": "Job not found"})
    assert gridctl.cli_main(["status", "j1"]) == 2
    assert "Job not found" in capsys.readouterr().out
    assert gridctl.cli_main(["submit", "no_such_file.py"]) == 1
    with pytest.raises(SystemExit) as wrong:
        gridctl.cli_main(["submit"])
    assert wrong.value.code == 1


def test_no_connection():
    assert gridctl.cli_main(["--url", "http://127.0.0.1:9", "nodes"]) == 3


@pytest.mark.parametrize(
    "words", [["--json", "admin", "policy", "random"], ["admin", "policy", "random", "--json"]]
)
def test_options_work_before_and_after_the_command(api, capsys, words):
    api[("POST", "/admin/policy")] = (200, {"policy": "random"})
    assert gridctl.cli_main(["--token", "abc", *words]) == 0
    assert json.loads(capsys.readouterr().out) == {"policy": "random"}
    assert api["calls"][0][3] == "Bearer abc"


def test_a_local_run_needs_no_coordinator(tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    (tmp_path / "ok.py").write_text("print('hello')")
    (tmp_path / "bad.py").write_text("raise SystemExit(4)")
    assert gridctl.cli_main(["submit", "ok.py", "--local", "--follow"]) == 0
    assert "hello" in capsys.readouterr().out
    assert gridctl.cli_main(["submit", "bad.py", "--local"]) == 2


def test_an_impossible_study_is_refused_before_uploading(tmp_path, api):
    (tmp_path / "objective.py").write_text("")
    space = tmp_path / "space.json"
    for text in ("not json", '{"x": {"type": "colour"}}'):
        space.write_text(text)
        assert gridctl.cli_main(["hpo", "create", str(tmp_path / "objective.py"), "--space", str(space)]) == 1
    assert not api["calls"]
