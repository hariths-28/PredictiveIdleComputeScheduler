"""gridctl against a running grid."""

import json

import pytest
from rich.console import Console

from idlegrid.cli import config, gridctl
from idlegrid.common.paths import EXAMPLE_JOBS_DIR

pytestmark = pytest.mark.mysql


@pytest.fixture
def grid(server, people, tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(config, "CLIENT_FILE", tmp_path / "client.toml")
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(gridctl, "console", Console(width=200))

    def run(*words, who="member", expect=0):
        code = gridctl.cli_main(["--url", server.url, "--token", people[who], *words])
        out = capsys.readouterr().out
        assert code == expect, out
        return json.loads(out) if "--json" in words else out

    return run


def test_submit_follow_status_and_download(grid, fleet, tmp_path):
    fleet(1)
    out = grid("submit", str(EXAMPLE_JOBS_DIR / "monte_carlo_pi.py"), "--follow", "--ram", "64")
    assert "attempt 1 on Simulated laptop 1" in out and "COMPLETED" in out
    job_id = grid("jobs", "--mine", "--status", "completed", "--json")[0]["job_id"]
    assert "Simulated laptop 1" in grid("status", job_id)
    assert "attempt 1" in grid("logs", job_id)
    grid("download", job_id)
    assert (tmp_path / "results" / job_id / "job_result.json").exists()
    assert "Simulated laptop 1" in grid("cluster")


def test_a_failed_job_gives_a_failing_exit_code(grid, fleet, tmp_path):
    fleet(1)
    (tmp_path / "bad.py").write_text("raise SystemExit(4)")
    assert "FAILED" in grid("submit", "bad.py", "--follow", "--ram", "64", expect=2)


def test_admin_commands(grid, fleet):
    fleet(1)
    grid("nodes")
    assert "predictive" in grid("admin", "policy", "predictive", who="admin")
    assert "predictive" in grid("admin", "policy", who="admin")
    assert "60 s" in grid("admin", "runtime", "--migrate-after", "60", "--resume-after", "20", who="admin")
    assert "none available" in grid("admin", "oracle-reload", who="admin")
    assert "admin" in grid("admin", "policy", "random", expect=2)
    run = grid("experiment", "start", "pilot", "--policy", "random", "--json", who="admin")
    assert "0 of 0" in grid("experiment", "summary", run["run_id"], who="admin")
    assert "finished" in grid("experiment", "finish", run["run_id"], who="admin")
    assert "Studies" in grid("hpo", "list")
