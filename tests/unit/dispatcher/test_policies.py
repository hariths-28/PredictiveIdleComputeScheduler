"""Hand-built scenarios for every scheduling policy (PRD 10.3.9, Appendix F.4)."""

import subprocess
import sys

import pytest

from idlegrid.common.models import IdlePrediction
from idlegrid.dispatcher.policies import POLICIES, SchedJob, SchedNode, make_policy, required_sec

NOW = 10_000.0


def job(job_id="j1", priority=0, queued_at=NOW - 10, runtime=300.0, ram=1024):
    return SchedJob(job_id, priority, queued_at, runtime, ram, "SCRIPT")


def node(node_id="n1", perf=1.0, idle=600.0, ram=8192.0, precision="PRECISE"):
    return SchedNode(node_id, perf, idle, ram, precision)


def predict(node_id, q20, q50=None, method="model"):
    return IdlePrediction(
        node_id=node_id,
        made_at=NOW,
        elapsed_idle_sec=0,
        q10_sec=q20 / 2,
        q20_sec=q20,
        q50_sec=q50 or q20 * 2,
        method=method,
    )


def pairs(plan):
    return [(a.job_id, a.node_id) for a in plan]


@pytest.mark.parametrize("name", sorted(POLICIES))
def test_rules_shared_by_every_policy(name):
    policy = make_policy(name)
    assert policy.assign([], [node()], {}, NOW) == []
    assert policy.assign([job()], [], {}, NOW) == []
    # One job per laptop per round, highest priority first, then oldest.
    jobs = [job("late", queued_at=NOW - 5), job("early", queued_at=NOW - 50), job("urgent", priority=10)]
    nodes = [node("n1", idle=5000), node("n2", idle=5000)]
    assert [a.job_id for a in policy.assign(jobs, nodes, {}, NOW)] == ["urgent", "early"]
    # 1 GB stays free for the owner.
    assert policy.assign([job(ram=1024)], [node(ram=2047, idle=5000)], {}, NOW) == []
    assert len(policy.assign([job(ram=1024)], [node(ram=2048, idle=5000)], {}, NOW)) == 1


@pytest.mark.parametrize("name", sorted(POLICIES))
def test_coarse_laptops_only_when_no_precise_one_is_free(name):
    coarse, precise = node("a", idle=9000, precision="COARSE"), node("b", idle=8000)
    assert pairs(make_policy(name).assign([job()], [coarse, precise], {}, NOW)) == [("j1", "b")]
    assert pairs(make_policy(name).assign([job()], [coarse], {}, NOW)) == [("j1", "a")]


def test_a_job_that_does_not_fit_does_not_block_the_next_one():
    plan = make_policy("fifo_any").assign([job("big", ram=9000), job("small")], [node()], {}, NOW)
    assert pairs(plan) == [("small", "n1")]


def test_fifo_and_reactive_choices():
    nodes = [node("b", idle=900), node("a", idle=100)]
    assert pairs(make_policy("fifo_any").assign([job()], nodes, {}, NOW)) == [("j1", "a")]
    assert pairs(make_policy("reactive_longest_idle").assign([job()], nodes, {}, NOW)) == [("j1", "b")]


def test_random_is_repeatable():
    nodes = [node(f"n{i}") for i in range(10)]
    jobs = [job(f"j{i}") for i in range(5)]
    first, second = (make_policy("random", seed=7).assign(jobs, nodes, {}, NOW) for _ in range(2))
    assert first == second


def test_required_time_scales_with_laptop_speed():
    assert required_sec(job(runtime=100), node(perf=1.0)) == pytest.approx(170)
    assert required_sec(job(runtime=100), node(perf=2.0)) == pytest.approx(115)


def test_predictive_takes_the_smallest_window_that_fits():
    nodes = [node("short"), node("medium"), node("long")]
    predictions = {
        "short": predict("short", 100),
        "medium": predict("medium", 500),
        "long": predict("long", 9000),
    }
    plan = make_policy("predictive").assign([job(runtime=300)], nodes, predictions, NOW)  # needs 390 s
    assert pairs(plan) == [("j1", "medium")]
    assert (plan[0].q20_sec, plan[0].q50_sec) == (500, 1000)


def test_predictive_waits_then_takes_the_best_odds():
    nodes = [node("a"), node("b")]
    predictions = {"a": predict("a", 50, q50=60), "b": predict("b", 40, q50=200)}
    policy = make_policy("predictive")
    assert policy.assign([job(queued_at=NOW - 900)], nodes, predictions, NOW) == []
    assert pairs(policy.assign([job(queued_at=NOW - 901)], nodes, predictions, NOW)) == [("j1", "b")]


def test_predictive_uses_elapsed_idle_time_without_a_prediction():
    nodes = [node("a", idle=100), node("b", idle=1000)]
    plan = make_policy("predictive").assign([job()], nodes, {"a": predict("a", 9e9, method="none")}, NOW)
    assert pairs(plan) == [("j1", "b")]
    assert plan[0].q20_sec is None


def test_unknown_policy():
    with pytest.raises(ValueError, match="unknown policy"):
        make_policy("nope")


def test_policies_stay_pure():
    """The simulator imports this module, so it must not pull in the server or the database."""
    code = (
        "import sys, idlegrid.dispatcher.policies;"
        "print([m for m in ('fastapi','sqlalchemy','requests') if m in sys.modules])"
    )
    result = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, check=True)
    assert result.stdout.strip() == "[]"
