"""The simulator, checked against small scenarios worked out by hand."""

from __future__ import annotations

import tomllib
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from idlegrid.dispatcher.policies import make_policy
from idlegrid.oracle.availability import EndReason, Session
from idlegrid.sim.engine import EngineConfig, Simulator
from idlegrid.sim.metrics import summarise
from idlegrid.sim.run import Study, load_histories, run_study, write_results
from idlegrid.sim.stats import compare, holm
from idlegrid.sim.traces import NodeTrace, NoPredictions, PerfectPredictions
from idlegrid.sim.workload import SimJob, UniformRuntime, Workload, fit_lognormal, hpo_batch, poisson_jobs

ACTIVE, GAP = EndReason.ACTIVE, EndReason.GAP
CONFIGS = Path(__file__).resolve().parents[3] / "experiments" / "configs"


def laptop(node_id, *sessions, perf_score=1.0):
    return NodeTrace(node_id, tuple(Session(node_id, a, b, why) for a, b, why in sessions), perf_score)


def job(name, runtime, submit_at=0.0, estimate=None):
    return SimJob(name, submit_at, estimate or runtime, runtime)


def simulate(laptops, jobs, policy="fifo_any", predictions=None, end=100_000.0, parallel=None, **config):
    result = Simulator(
        laptops,
        Workload("test", tuple(jobs), parallel),
        make_policy(policy) if isinstance(policy, str) else policy,
        predictions or NoPredictions(),
        start=0.0,
        end=end,
        config=EngineConfig(**config),
    ).run()
    return summarise(result), result


def test_uninterrupted_job():
    metrics, _ = simulate([laptop("a", (0, 1000, ACTIVE))], [job("j", 400, submit_at=100)])
    assert metrics.makespan_sec == 400
    assert metrics.useful_compute_sec == 400
    assert (metrics.wasted_compute_sec, metrics.preemptions, metrics.goodput) == (0, 0, 1)
    assert metrics.harvest_ratio == pytest.approx(400 / 500)


def test_faster_laptop_needs_less_time():
    metrics, _ = simulate([laptop("a", (0, 1000, ACTIVE), perf_score=2.0)], [job("j", 400)])
    assert metrics.makespan_sec == 200


def test_short_interruption_pauses_and_resumes():
    trace = laptop("a", (0, 300, ACTIVE), (500, 2000, ACTIVE))
    metrics, result = simulate([trace], [job("j", 400)])
    assert metrics.makespan_sec == 600  # 300 s of work, 200 s pause, 100 s of work
    assert (metrics.preemptions, metrics.migrations, metrics.wasted_compute_sec) == (1, 0, 0)
    assert len(result.attempts) == 1


def test_long_interruption_migrates_and_starts_from_zero():
    laptops = [laptop("a", (0, 300, ACTIVE)), laptop("b", (200, 2000, ACTIVE))]
    metrics, result = simulate(laptops, [job("j", 400)])
    assert [a.node_id for a in result.attempts] == ["a", "b"]
    assert result.jobs[0].finished_at == 300 + 300 + 400  # interrupted, given up after 300 s, redone
    assert (metrics.wasted_compute_sec, metrics.migrations, metrics.preemptions) == (300, 1, 1)
    assert metrics.goodput == pytest.approx(400 / 700)
    assert result.jobs[0].priority == 10


def test_laptop_coming_back_too_late_does_not_revive_the_attempt():
    metrics, _ = simulate([laptop("a", (0, 300, ACTIVE), (700, 5000, ACTIVE))], [job("j", 400)])
    assert metrics.migrations == 1
    assert metrics.makespan_sec == 1100


def test_vanished_laptop_loses_the_job_after_75_seconds():
    laptops = [laptop("a", (0, 300, GAP)), laptop("b", (200, 2000, ACTIVE))]
    metrics, result = simulate(laptops, [job("j", 400)])
    assert result.jobs[0].finished_at == 300 + 75 + 400
    assert (metrics.node_losses, metrics.preemptions, metrics.wasted_compute_sec) == (1, 0, 300)
    assert result.jobs[0].priority == 5


def test_two_interruptions_each_get_their_own_timer():
    # The first pause's timer (due at 400) must not end the second pause (from 350 to 500).
    trace = laptop("a", (0, 100, ACTIVE), (300, 350, ACTIVE), (500, 2000, ACTIVE))
    metrics, _ = simulate([trace], [job("j", 400)])
    assert (metrics.preemptions, metrics.migrations) == (2, 0)
    assert metrics.makespan_sec == 750


def test_job_that_ends_exactly_when_the_owner_returns_counts_as_done():
    metrics, _ = simulate([laptop("a", (0, 400, ACTIVE))], [job("j", 400)])
    assert (metrics.completed_share, metrics.preemptions) == (1, 0)


def test_unfinished_jobs_are_reported():
    metrics, _ = simulate([laptop("a", (0, 100, ACTIVE))], [job("j", 400)], end=1000)
    assert metrics.completed_share == 0
    assert metrics.makespan_sec == 1000
    assert np.isnan(metrics.mean_jct_sec)


def test_study_keeps_only_max_parallel_trials_in_the_system():
    laptops = [laptop(n, (0, 10_000, ACTIVE)) for n in "abc"]
    _, result = simulate(laptops, [job(f"j{i}", 100) for i in range(6)], parallel=2)
    assert sorted(j.created_at for j in result.jobs) == [0, 0, 100, 100, 200, 200]


def test_perfect_predictions_avoid_the_laptop_whose_owner_returns():
    laptops = [laptop("a", (0, 300, ACTIVE)), laptop("b", (0, 5000, ACTIVE))]
    reactive, _ = simulate(laptops, [job("j", 400)])
    perfect, _ = simulate(laptops, [job("j", 400)], "predictive", PerfectPredictions())
    assert (reactive.migrations, perfect.migrations) == (1, 0)


def test_job_that_never_fits_starts_after_the_starvation_limit():
    trace = laptop("a", (0, 2000, ACTIVE), (2100, 9000, ACTIVE))
    _, result = simulate([trace], [job("j", 3000)], "predictive", PerfectPredictions())
    assert result.attempts[0].assigned_at == 930  # the first 30 s check after more than 900 s


# ───────────────────────── Workloads and statistics ─────────────────────────
def test_workloads_repeat_with_the_same_seed():
    runtime = UniformRuntime(("short",))
    assert hpo_batch(5, runtime, 2, 0.0, seed=1) == hpo_batch(5, runtime, 2, 0.0, seed=1)
    assert hpo_batch(5, runtime, 2, 0.0, seed=1) != hpo_batch(5, runtime, 2, 0.0, seed=2)
    jobs = poisson_jobs(10, runtime, 7200, 1000.0, seed=1).jobs
    assert all(1000 <= j.submit_at <= 8200 and 120 <= j.est_runtime_sec <= 300 for j in jobs)
    exact = hpo_batch(5, runtime, 2, 0.0, seed=1, noise=0.0).jobs
    assert all(j.est_runtime_sec == j.true_runtime_sec for j in exact)


def test_fit_lognormal():
    fitted = fit_lognormal([100.0, 400.0])
    assert fitted.median_sec == pytest.approx(200)
    assert fitted.sigma == pytest.approx(np.log(2))


def test_holm_by_hand():
    assert holm([0.01, 0.04, 0.03]) == pytest.approx([0.03, 0.06, 0.06])


def test_comparison_finds_a_real_difference_and_averages_seeds():
    rng = np.random.default_rng(0)
    lines = []
    for window in range(20):
        for seed in range(3):
            base = 100 + rng.normal()
            for policy, value in (("old", base), ("new", base * 0.8), ("best", base * 0.6)):
                metrics = dict.fromkeys(
                    ("wasted_compute_sec", "preemptions", "migrations", "makespan_sec",
                     "mean_queue_wait_sec", "mean_jct_sec"), value,
                )  # fmt: skip
                lines.append(
                    {
                        "variant": "v",
                        "workload": "w",
                        "policy": policy,
                        "window": window,
                        "seed": seed,
                        **metrics,
                    }
                )
    line = compare(pd.DataFrame(lines), "old", "new", "best").iloc[0]
    assert line["windows"] == 20
    assert line["reduction"] == pytest.approx(0.2)
    assert line["gap_closed"] == pytest.approx(0.5)
    assert line["p_holm"] < 0.001


# ───────────────────────── The whole study ─────────────────────────
def small_config(name="sim_main.toml"):
    config = tomllib.loads((CONFIGS / name).read_text(encoding="utf-8"))
    config["data"] |= {"laptops": 3, "days": 14, "end": "2026-12-13"}
    config["period"] |= {
        "validate_from": "2026-12-08",
        "test_from": "2026-12-10",
        "window_hours": 12,
        "horizon_hours": 36,
    }
    config["seeds"] = 1
    return config


def test_small_study_is_repeatable_and_labelled(tmp_path):
    config = small_config()
    histories = load_histories(config["data"])
    study = Study(config, histories)
    results = run_study(study, processes=1)
    assert len(results) == 4 * 5 * 6  # windows x workloads x policies
    pd.testing.assert_frame_equal(results, run_study(Study(config, histories), processes=2))
    assert "SYNTHETIC DATA" in write_results(study, results, tmp_path).read_text(encoding="utf-8")


@pytest.mark.parametrize("name", ["sim_sensitivity.toml", "sim_ablation.toml"])
def test_other_configs_work(name):
    config = small_config(name)
    config["period"]["window_hours"] = 48
    study = Study(config, load_histories(config["data"]))
    results = run_study(study, processes=1)
    assert len(results) == len(study.scenarios())
    assert set(results["policy"]) == {p["name"] for p in config["policy"]}
