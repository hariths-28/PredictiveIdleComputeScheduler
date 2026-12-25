"""
Regression tests for the Phase 0 bug fixes (N-P0-1, N-P0-2):
R1: demo-run executes the job once.
R2: paused time does not count towards the job's time limit.
R3: a job over its limit ends as TIMED_OUT, not FAILED or CANCELLED.
R5: format_status and format_node_status handle Enum values and every contract status.
"""

import sys
import tempfile
import time
from pathlib import Path
from types import SimpleNamespace

import pytest

from idlegrid.cli import gridctl
from idlegrid.cli.gridctl import demo_run_cmd, format_node_status, format_status
from idlegrid.common.models import JobStatus, NodeStatus
from idlegrid.executor.process_controller import ProcessController
from idlegrid.executor.runner import JobRunner
from idlegrid.packager.bundle import JobPackager


def test_r5_format_status_enum_and_string_values():
    """Bug R5 regression: format_status and format_node_status handle Enum objects and string inputs cleanly."""
    # Test Enum inputs
    st_running = format_status(JobStatus.RUNNING)
    assert "RUNNING" in st_running.plain
    assert "JOBSTATUS" not in st_running.plain

    st_timed_out = format_status(JobStatus.TIMED_OUT)
    assert "TIMED_OUT" in st_timed_out.plain
    assert "JOBSTATUS" not in st_timed_out.plain

    st_completed = format_status(JobStatus.COMPLETED)
    assert "COMPLETED" in st_completed.plain

    st_paused = format_status(JobStatus.PAUSED)
    assert "PAUSED" in st_paused.plain

    # Test NodeStatus Enum inputs
    node_running = format_node_status(NodeStatus.RUNNING_JOB)
    assert "RUNNING JOB" in node_running.plain
    assert "NODESTATUS" not in node_running.plain

    node_host_busy = format_node_status(NodeStatus.HOST_BUSY)
    assert "HOST BUSY" in node_host_busy.plain

    node_idle_risky = format_node_status(NodeStatus.IDLE_RISKY)
    assert "IDLE (RISKY)" in node_idle_risky.plain

    # Test String inputs
    assert "COMPLETED" in format_status("COMPLETED").plain
    assert "TIMED_OUT" in format_status("TIMED_OUT").plain
    assert "RUNNING JOB" in format_node_status("RUNNING_JOB").plain


def test_r2_active_timeout_ignores_paused_time():
    """Bug R2 regression: Paused time must NOT count towards the job's active execution timeout."""
    with tempfile.TemporaryDirectory() as tmpdir:
        tmp_path = Path(tmpdir)
        script_file = tmp_path / "pause_test.py"
        # Script sleeps in small increments for ~0.5s active compute
        script_file.write_text(
            "import time, sys\n"
            "for _ in range(5):\n"
            "    time.sleep(0.1)\n"
            "print('Script finished successfully')\n",
            encoding="utf-8",
        )

        controller = ProcessController(command=[sys.executable, str(script_file)], cwd=tmp_path)

        started = controller.start()
        assert started is True

        time.sleep(0.2)
        # Pause the process for 2.0 seconds
        controller.pause()
        assert controller.is_paused

        time.sleep(2.0)

        # Resume the process
        controller.resume()
        assert not controller.is_paused

        # Timeout is 2.0s of ACTIVE compute.
        # Total wall clock elapsed is ~0.2 + 2.0 (pause) + 0.5 = ~2.7s (> 2.0s).
        # Under the old wall-clock logic, this job would have timed out and failed.
        # Under the new active-time logic, active compute is ~0.8s (< 2.0s), so it completes.
        exit_code = controller.wait(timeout=2.0)

        assert exit_code == 0
        assert controller.status == JobStatus.COMPLETED
        assert controller.metrics.total_pause_duration_sec >= 1.9
        assert controller.metrics.duration_seconds >= 2.2
        assert controller.metrics.active_seconds < 2.0


def test_r3_active_timeout_triggers_timed_out_status():
    """Bug R3 regression: When active execution time exceeds timeout, job terminates with TIMED_OUT."""
    with tempfile.TemporaryDirectory() as tmpdir:
        tmp_path = Path(tmpdir)
        script_file = tmp_path / "infinite_loop.py"
        script_file.write_text("import time\nwhile True:\n    time.sleep(0.05)\n", encoding="utf-8")

        controller = ProcessController(command=[sys.executable, str(script_file)], cwd=tmp_path)

        controller.start()
        # Set a short timeout of 0.4 seconds
        controller.wait(timeout=0.4)

        assert controller.status == JobStatus.TIMED_OUT
        assert controller.active_seconds() >= 0.4


@pytest.mark.parametrize("status", list(JobStatus) + list(NodeStatus))
def test_r5_every_contract_status_has_a_style(status):
    formatter = format_status if isinstance(status, JobStatus) else format_node_status
    text = formatter(status)
    assert "STATUS." not in text.plain
    if status != NodeStatus.OFFLINE:
        assert text.style not in ("white", "dim")


def test_r3_runner_reports_timed_out(tmp_path):
    script = tmp_path / "forever.py"
    script.write_text("import time\nwhile True:\n    time.sleep(0.05)\n", encoding="utf-8")
    bundle = JobPackager.create_bundle(entrypoint_file=script, job_name="forever", timeout_seconds=1)
    result = JobRunner(base_workspace_dir=tmp_path / "ws").run_sync(bundle_source=bundle)
    assert result.status == JobStatus.TIMED_OUT


def test_cancel_while_paused_does_not_count_the_pause_as_work(tmp_path):
    script = tmp_path / "forever.py"
    script.write_text("import time\nwhile True:\n    time.sleep(0.05)\n", encoding="utf-8")
    controller = ProcessController(command=[sys.executable, str(script)], cwd=tmp_path)
    controller.start()
    controller.pause()
    time.sleep(1.0)
    controller.terminate(force=True)
    controller.wait()
    assert controller.status == JobStatus.CANCELLED
    assert controller.metrics.total_pause_duration_sec >= 1.0
    assert controller.metrics.active_seconds < 1.0


def test_r1_demo_run_executes_the_job_once(tmp_path, monkeypatch):
    jobs_dir = tmp_path / "jobs"
    jobs_dir.mkdir()
    (jobs_dir / "monte_carlo_pi.py").write_text("print('DEMO RUNNING')\n", encoding="utf-8")
    monkeypatch.setattr(gridctl, "EXAMPLE_JOBS_DIR", jobs_dir)
    monkeypatch.chdir(tmp_path)  # demo-run writes ./workspaces and ./demo_results

    runs = []
    original_run_sync = JobRunner.run_sync

    def tracking_run_sync(self, *args, **kwargs):
        runs.append(1)
        return original_run_sync(self, *args, **kwargs)

    monkeypatch.setattr(JobRunner, "run_sync", tracking_run_sync)
    demo_run_cmd(SimpleNamespace(type="pi"))

    assert len(runs) == 1
    assert list((tmp_path / "demo_results").rglob("job_result.json"))
