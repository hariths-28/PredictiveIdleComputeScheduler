"""Tuning over several laptops, experiment runs, and predictions reaching the policy."""

import json

import pytest
from factories import prediction
from support import Server, fresh_database, wait_until

from idlegrid.packager.bundle import JobPackager

pytestmark = pytest.mark.mysql

OBJECTIVE = """
import time
def objective(params):
    time.sleep({seconds})
    return -(params["x"] - 2) ** 2
"""


@pytest.fixture(scope="module", autouse=True)
def optuna_database():
    from optuna.storages import RDBStorage

    engine = fresh_database("idlegrid_test_optuna")
    url = engine.url.render_as_string(hide_password=False)
    engine.dispose()
    storage = RDBStorage(url)
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr("idlegrid.dispatcher.app.get_optuna_storage", lambda: storage)
        yield


@pytest.fixture
def create_study(api, tmp_path):
    def create(code, n_trials=8, max_parallel=3, **changes):
        (tmp_path / "objective.py").write_text(code, encoding="utf-8")
        bundle = JobPackager.create_bundle(tmp_path / "objective.py", ram_required_mb=64)
        spec = {
            "name": "square",
            "search_space": {"x": {"type": "float", "low": -5, "high": 5}},
            "n_trials": n_trials,
            "max_parallel": max_parallel,
            "estimated_trial_runtime_sec": 1,
        } | changes
        return api(
            "POST", "/hpo/studies", data={"spec": json.dumps(spec)}, files={"bundle": ("o.zip", bundle)}
        )

    return create


def finished(api, study_id, timeout=60):
    def check():
        view = api("GET", f"/hpo/studies/{study_id}").json()
        return view["status"] != "RUNNING" and view

    return wait_until(check, timeout)


def test_a_study_spreads_over_the_laptops_and_finds_the_best(fleet, create_study, api):
    fleet(3)
    created = create_study(OBJECTIVE.format(seconds=0.2))
    assert created.status_code == 201, created.text
    study = finished(api, created.json()["study_id"])
    assert (study["status"], study["asked"], study["completed"], study["failed"]) == ("COMPLETED", 8, 8, 0)
    values = [t["value"] for t in study["trials"]]
    assert study["best_value"] == pytest.approx(max(values))
    assert study["best_params"]["x"] == pytest.approx(2, abs=5)
    assert sorted(t["trial_number"] for t in study["trials"]) == list(range(8))
    assert len({t["node_id"] for t in study["trials"]}) >= 2


def test_a_study_survives_a_dispatcher_restart(cfg, engine, server, fleet, create_study, api):
    fleet(2)
    study_id = create_study(OBJECTIVE.format(seconds=0.5), n_trials=6, max_parallel=2).json()["study_id"]
    wait_until(lambda: api("GET", f"/hpo/studies/{study_id}").json()["completed"] >= 1)
    server.stop()
    again = Server(cfg, engine, port=server.port)
    try:
        study = finished(api, study_id)
        assert (study["status"], study["completed"]) == ("COMPLETED", 6)
        assert len(study["trials"]) == 6
    finally:
        again.stop()


def test_a_broken_objective_stops_the_study(fleet, create_study, api):
    fleet(2)
    study_id = create_study("def objective(p):\n    raise ValueError", n_trials=20, max_parallel=2).json()[
        "study_id"
    ]
    study = finished(api, study_id)
    assert study["status"] == "FAILED" and study["asked"] < 12


def test_cancelling_a_study_cancels_its_jobs(fleet, create_study, api):
    fleet(1)
    study_id = create_study(OBJECTIVE.format(seconds=30)).json()["study_id"]
    wait_until(lambda: api("GET", f"/jobs?study={study_id}&status=RUNNING").json())
    assert api("POST", f"/hpo/studies/{study_id}/cancel", "other").status_code == 403
    assert api("POST", f"/hpo/studies/{study_id}/cancel").json()["status"] == "CANCELLED"
    assert {j["status"] for j in api("GET", f"/jobs?study={study_id}").json()} == {"CANCELLED"}


def test_a_study_that_cannot_work_is_refused(create_study):
    assert (
        create_study(OBJECTIVE, search_space={"x": {"type": "float"}}).json()["error"]
        == "invalid_search_space"
    )
    assert create_study(OBJECTIVE, objective_module="other").json()["error"] == "bundle_invalid"
    assert create_study(OBJECTIVE, n_trials=0).status_code == 422


def test_an_experiment_run_collects_its_jobs_and_totals(fleet, submit, job, api):
    run = api("POST", "/experiments", "admin", json={"name": "pilot", "policy": "random"}).json()
    fleet(2)
    job_ids = [submit("import time\ntime.sleep(0.5)") for _ in range(3)]
    for job_id in job_ids:
        job(job_id, "COMPLETED")
    done = api("POST", f"/experiments/{run['run_id']}/finish", "admin").json()
    job_id = submit("print('after the run')")
    summary = done["summary"]
    assert (summary["jobs_total"], summary["jobs_completed"]) == (3, 3)
    assert summary["goodput"] == 1.0 and summary["useful_compute_sec"] > 1.0
    assert summary["makespan_sec"] > 0
    assert job(job_id)["experiment_run_id"] is None
    assert api("GET", "/metrics/summary").json()["jobs_total"] == 4


class KnownFuture:
    """Predicts a long idle window for one laptop only."""

    def predict_many(self, node_ids, now):
        return {n: prediction(n, 7200.0 if n == "node-sim-2" else 90.0, made_at=now) for n in node_ids}


def test_predictive_policy_sends_the_long_job_to_the_long_window(server, fleet, submit, job, api):
    server.grid.oracle.oracle = KnownFuture()
    api("POST", "/admin/policy", "admin", json={"policy": "predictive"})
    fleet(3)
    wait_until(
        lambda: sorted(n["status"] for n in api("GET", "/nodes").json()) == ["IDLE_RISKY"] * 2 + ["IDLE_SAFE"]
    )
    view = job(submit("print(1)", estimated_runtime_sec=1200), "COMPLETED")
    assert view["assigned_node_id"] == "node-sim-2"
    assert view["attempts"][0]["predicted_q20_sec"] == 7200
