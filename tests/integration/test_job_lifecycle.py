"""The heart of the project: a job runs on another laptop, stops for the owner, and always finishes."""

import io
import time
import zipfile

import psutil
import pytest
from support import Server, wait_until

pytestmark = pytest.mark.mysql

COUNTER = """
import time
from pathlib import Path
for i in range({steps}):
    print("step", i, flush=True)
    time.sleep(0.1)
Path("output/answer.txt").write_text("42")
"""


def laptop_of(view):
    return view["assigned_node_id"]


def test_job_runs_and_its_results_come_back(fleet, submit, job, api):
    fleet(2)
    job_id = submit(COUNTER.format(steps=5), job_name="count")
    done = job(job_id, "COMPLETED")
    assert done["exit_code"] == 0
    assert done["attempts_count"] == 1
    assert laptop_of(done).startswith("node-sim-")
    assert "output/answer.txt" in done["artifact_files"]

    logs = api("GET", f"/jobs/{job_id}/logs").json()
    assert "===== attempt 1 on Simulated laptop" in logs["text"]
    assert [line for line in logs["text"].splitlines() if line.startswith("step")] == [
        f"step {i}" for i in range(5)
    ]
    assert logs["complete"] is True

    result = api("GET", f"/jobs/{job_id}/result")
    with zipfile.ZipFile(io.BytesIO(result.content)) as bundle:
        assert bundle.read("output/answer.txt") == b"42"


def test_owner_returns_job_pauses_then_resumes(fleet, submit, job):
    laptops = fleet(1)
    job_id = submit(COUNTER.format(steps=30))
    node_id = laptop_of(job(job_id, "RUNNING"))
    agent = laptops.agents[node_id]

    laptops.set_owner_active(node_id, True)
    wait_until(lambda: agent.worker.paused_attempt(), timeout=1.0)  # NFR-01: within a second
    pids = agent.worker.job_pids()
    before = sum(psutil.Process(pid).cpu_times().user for pid in pids)
    job(job_id, "PAUSED")
    time.sleep(0.5)
    assert sum(psutil.Process(pid).cpu_times().user for pid in pids) == before

    laptops.set_owner_active(node_id, False)
    job(job_id, "RUNNING")
    done = job(job_id, "COMPLETED")
    assert (done["attempts_count"], done["pause_count"]) == (1, 1)
    assert done["total_pause_duration_sec"] > 0.4
    assert (agent.cfg.metrics_dir / "pause_latency.csv").exists()


def test_owner_stays_so_the_job_moves_to_another_laptop(cfg, fleet, submit, job):
    cfg.scheduler.migrate_after_sec = 1.0
    laptops = fleet(2)
    job_id = submit(COUNTER.format(steps=20))
    first = laptop_of(job(job_id, "RUNNING"))
    laptops.set_owner_active(first, True)
    done = job(job_id, "COMPLETED")
    assert laptop_of(done) != first
    assert [a["status"] for a in done["attempts"]] == ["MIGRATED", "COMPLETED"]
    assert done["attempts"][0]["end_reason"] == "owner_active"
    assert done["wasted_seconds"] > 0
    assert done["attempts"][0]["total_pause_duration_sec"] == pytest.approx(1.2, abs=0.7)
    wait_until(lambda: laptops.agents[first].worker.current is None)


def test_failing_job_reports_its_error(fleet, submit, job, api):
    fleet(1)
    job_id = submit("import sys\nprint('about to fail')\nraise SystemExit(3)")
    failed = job(job_id, "FAILED")
    assert failed["exit_code"] == 3
    assert "about to fail" in api("GET", f"/jobs/{job_id}/logs").json()["text"]


def test_job_over_its_time_limit(fleet, submit, job):
    fleet(1)
    assert job(submit("import time\ntime.sleep(60)", timeout_seconds=1), "TIMED_OUT")["attempts_count"] == 1


def test_cancel_stops_the_process(fleet, submit, job, api):
    laptops = fleet(1)
    job_id = submit("import time\ntime.sleep(60)")
    agent = laptops.agents[laptop_of(job(job_id, "RUNNING"))]
    pids = agent.worker.job_pids()
    assert pids
    assert api("POST", f"/jobs/{job_id}/cancel").json()["status"] == "CANCELLED"
    wait_until(lambda: agent.worker.current is None)
    assert not any(psutil.pid_exists(pid) for pid in pids)
    assert job(submit("print('next')"), "COMPLETED")  # the laptop is free again


def test_manual_pause_lasts_until_manual_resume(fleet, submit, job, api):
    fleet(1)
    job_id = submit(COUNTER.format(steps=20))
    job(job_id, "RUNNING")
    assert api("POST", f"/jobs/{job_id}/pause").status_code == 200
    job(job_id, "PAUSED")
    time.sleep(2.0)  # longer than resume_after_idle_sec
    assert job(job_id)["status"] == "PAUSED"
    api("POST", f"/jobs/{job_id}/resume")
    job(job_id, "COMPLETED")


def test_busy_owner_gets_no_job(fleet, submit, job, api):
    laptops = fleet(1)
    laptops.set_owner_active("node-sim-1", True)
    wait_until(lambda: [n["status"] for n in api("GET", "/nodes").json()] == ["HOST_ACTIVE"])
    job_id = submit("print('hi')")
    time.sleep(1.0)
    assert job(job_id)["status"] == "QUEUED"
    laptops.set_owner_active("node-sim-1", False)
    job(job_id, "COMPLETED")


def test_lost_laptop_job_finishes_elsewhere_and_stale_result_is_refused(cfg, fleet, submit, job, api):
    """Chaos tests C2 and C3: a laptop drops off the network in the middle of a job, then comes back."""
    cfg.scheduler.offline_after_sec, cfg.scheduler.lost_grace_sec = 1.0, 0.5
    laptops = fleet(2)
    job_id = submit(COUNTER.format(steps=60))
    view = job(job_id, "RUNNING")
    lost = laptops.agents[laptop_of(view)]
    online_url = lost.client.base_url
    lost.client.base_url = "http://127.0.0.1:9"  # nothing listens there

    moved = wait_until(lambda: (v := job(job_id))["attempts_count"] == 2 and v)
    assert moved["attempts"][0]["status"] == "LOST"
    assert api("GET", f"/nodes/{lost.cfg.node_id}").json()["status"] == "OFFLINE"

    stale = {"job_id": job_id, "status": "COMPLETED", "exit_code": 0}
    import json

    stale_path = f"/attempts/{view['attempts'][0]['attempt_id']}/result"
    assert api("POST", stale_path, data={"result_json": json.dumps(stale)}).status_code == 409

    lost.client.base_url = online_url
    wait_until(lambda: lost.worker.current is None)  # told to stop its stale attempt
    done = job(job_id, "COMPLETED")
    assert [a["status"] for a in done["attempts"]] == ["LOST", "COMPLETED"]


def test_dispatcher_restart_keeps_running_jobs(cfg, engine, people, submit, job, server, fleet):
    """Chaos test C4."""
    cfg.scheduler.offline_after_sec, cfg.scheduler.lost_grace_sec = 2.0, 1.0
    fleet(1)
    job_id = submit(COUNTER.format(steps=80))
    job(job_id, "RUNNING")
    server.stop()
    time.sleep(3.5)  # longer than offline + grace: on return, every laptop looks lost
    again = Server(cfg, engine, port=server.port)
    try:
        done = job(job_id, "COMPLETED", timeout=30)
        assert done["attempts_count"] == 1
    finally:
        again.stop()


def test_agent_restart_requeues_its_job(fleet, submit, job, tmp_path, server, people):
    """Chaos test C5: the agent dies, its orphaned job is stopped, and the job starts again."""
    laptops = fleet(1)
    job_id = submit(COUNTER.format(steps=40))
    job(job_id, "RUNNING")
    agent = laptops.agents["node-sim-1"]
    pids = agent.worker.job_pids()
    agent.worker.stop = lambda: None  # like a crash: no clean-up
    agent.stop()
    assert all(psutil.pid_exists(pid) for pid in pids)

    fleet(1)
    done = job(job_id, "COMPLETED", timeout=30)
    assert [a["status"] for a in done["attempts"]] == ["LOST", "COMPLETED"]
    assert done["attempts"][0]["end_reason"] == "agent_restarted"
