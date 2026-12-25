"""Features, dataset, models, registry and serving. Everything runs on generated laptops."""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from idlegrid.oracle import evaluate
from idlegrid.oracle import train as training
from idlegrid.oracle.dataset import (
    build_dataset,
    default_boundaries,
    load_usage,
    prediction_points,
    split_by_time,
    synthetic_histories,
)
from idlegrid.oracle.features import FEATURES, compute_features, feature_row, local_time
from idlegrid.oracle.history import (
    DAY_SEC,
    FutureDataError,
    NodeHistory,
    build_histories,
    columns_from_samples,
)
from idlegrid.oracle.models import GlobalBaseline, NodeHourBaseline, QuantileModel, lindy_quantiles, tidy
from idlegrid.oracle.oracle import IdleOracle, MLOracle
from idlegrid.oracle.registry import ActivationRefused, ModelRegistry
from idlegrid.oracle.synthetic import generate_usage, write_fleet_csvs

END = 1_765_000_000.0
NODES = ["node-000000000001", "node-000000000002"]


@pytest.fixture(scope="module")
def samples():
    by_node = {n: [] for n in NODES}
    for sample in generate_usage(NODES, days=12, seed=3, end=END):
        by_node[sample.node_id].append(sample)
    return by_node


@pytest.fixture(scope="module")
def histories(samples):
    return build_histories({n: columns_from_samples(s) for n, s in samples.items()})


@pytest.fixture(scope="module")
def rows(histories):
    return build_dataset(histories, step_sec=300)


@pytest.fixture(scope="module")
def splits(rows):
    return split_by_time(rows, *default_boundaries(rows))


@pytest.fixture(scope="module")
def artifact(splits):
    train, validation, test = splits
    models = training.train_models(train, validation)
    return training.make_artifact(models, train, test["t"].min(), "with-node", True, test)


# ───────────────────────── History and features ─────────────────────────
def test_features_do_not_change_when_the_future_is_deleted(samples, histories):
    rng = np.random.default_rng(0)
    points = prediction_points(histories, step_sec=600)
    for _, point in points.iloc[rng.choice(len(points), 15, replace=False)].iterrows():
        t = point["t"]
        past = {n: [s for s in samples[n] if s.ts_utc <= t] for n in NODES}
        cut = build_histories({n: columns_from_samples(s) for n, s in past.items() if s})
        node = point["node_id"]
        whole = feature_row(histories[node], t, point["session_start"], list(histories.values()))
        only_past = feature_row(cut[node], t, point["session_start"], list(cut.values()))
        assert whole == pytest.approx(only_past, nan_ok=True)


def test_view_refuses_the_future(histories):
    view = histories[NODES[0]].until(END - DAY_SEC)
    with pytest.raises(FutureDataError):
        view.idle_fraction(END - DAY_SEC, END)
    with pytest.raises(FutureDataError):
        view.completed_sessions(before=END)


def test_appending_in_pieces_equals_loading_at_once(samples, histories):
    node = NODES[0]
    pieces = NodeHistory(node)
    for i in range(0, len(samples[node]), 997):
        pieces.append(columns_from_samples(samples[node][max(0, i - 5) : i + 997]))  # with overlap
    assert pieces.sessions == histories[node].sessions
    np.testing.assert_array_equal(pieces.columns["ts"], histories[node].columns["ts"])


def test_forgetting_keeps_the_recent_part(samples):
    history = NodeHistory.from_samples(samples[NODES[0]])
    before = feature_row(history, END, END - 100)
    history.forget_before(END - 8 * DAY_SEC)
    assert history.columns["ts"][0] >= END - 8 * DAY_SEC
    assert feature_row(history, END, END - 100) == pytest.approx(before, nan_ok=True)


def test_local_time():
    # Thu 25 Dec 2025 20:00 UTC is Fri 01:30 in India.
    hour, weekday = local_time(pd.Timestamp("2025-12-25T20:00Z").timestamp(), 330)
    assert (hour, weekday) == (pytest.approx(1.5), 4)


def test_all_features_are_produced(histories):
    history = histories[NODES[0]]
    assert set(compute_features(history.meta, history.until(END), END - 60)) == set(FEATURES)


def test_usage_logs_survive_the_trip_through_csv(tmp_path, samples, histories):
    write_fleet_csvs(samples[NODES[0]], tmp_path)
    (tmp_path / "pause_latency.csv").write_text("a,b\n1,2\n")
    loaded = build_histories(load_usage(tmp_path))
    assert loaded[NODES[0]].is_synthetic
    assert loaded[NODES[0]].meta == histories[NODES[0]].meta
    assert loaded[NODES[0]].sessions == histories[NODES[0]].sessions


# ───────────────────────── Dataset ─────────────────────────
def test_labels_are_the_time_to_the_end_of_the_session(rows):
    np.testing.assert_allclose(rows["t"] + rows["remaining_sec"], rows["session_end"])
    assert (rows["remaining_sec"] > 0).all()


def test_split_is_in_time_order_and_shares_no_session(splits, rows):
    train, validation, test = splits
    assert min(len(train), len(validation), len(test)) > 0
    assert train["session_end"].max() <= validation["session_start"].min()
    assert validation["session_end"].max() <= test["session_start"].min()


# ───────────────────────── Models ─────────────────────────
def test_tidy_orders_and_clips():
    np.testing.assert_array_equal(tidy(np.array([[50.0, -5.0, 1e9]])), [[0.0, 50.0, 86_400.0]])


def test_baselines_on_a_hand_made_table():
    rows = pd.DataFrame(
        {
            "node_id": ["a"] * 5 + ["b"],
            "hour_of_week": 7,
            "elapsed_sec": 10.0,
            "remaining_sec": [100.0, 200.0, 300.0, 400.0, 500.0, 9000.0],
            "session_start": range(6),
        }
    )
    b2 = NodeHourBaseline().fit(rows)
    assert b2.predict(rows)[0].tolist() == pytest.approx([140, 180, 300])  # laptop a: 5 own sessions
    assert b2.predict(rows)[5].tolist() == pytest.approx([150, 200, 350])  # laptop b: 1, so everyone's
    assert b2.share_from_own_cell(rows) == pytest.approx(5 / 6)
    later = rows.assign(elapsed_sec=1000.0)  # an elapsed time that nobody has reached yet
    np.testing.assert_allclose(GlobalBaseline().fit(rows).predict(later)[0], lindy_quantiles(1000.0))


def test_model_predictions_are_ordered_and_missing_features_are_an_error(artifact, splits):
    m1, test = artifact["models"]["M1"], splits[2]
    predicted = m1.predict(test)
    assert (np.diff(predicted, axis=1) >= 0).all() and (predicted >= 0).all()
    with pytest.raises(ValueError, match="missing features: ram_percent"):
        m1.predict(test.drop(columns="ram_percent"))


def test_model_is_calibrated_on_the_validation_split(artifact, splits):
    _, validation, _ = splits
    scores = evaluate.measure(
        validation["remaining_sec"].to_numpy(), artifact["models"]["M1"].predict(validation)
    )
    assert scores["coverage_q20"] == pytest.approx(0.8, abs=0.02)


def test_model_learns_a_pattern_that_baselines_cannot_see(splits):
    """A made-up rule: RAM use tells exactly how long the laptop stays idle."""
    train, validation, test = (part.assign(remaining_sec=60.0 * part["ram_percent"]) for part in splits)
    actual = test["remaining_sec"].to_numpy()
    m1 = evaluate.measure(actual, QuantileModel(FEATURES).fit(train, validation).predict(test))
    b2 = evaluate.measure(actual, NodeHourBaseline().fit(train).predict(test))
    assert m1["pinball_q50"] < b2["pinball_q50"] / 5


# ───────────────────────── Evaluation ─────────────────────────
def test_measures_by_hand():
    actual, predicted = np.array([100.0, 100.0]), np.array([60.0, 110.0])
    assert evaluate.pinball_loss(actual, predicted, 0.2) == pytest.approx((0.2 * 40 + 0.8 * 10) / 2)
    assert evaluate.coverage(actual, predicted) == 0.5
    decisions = evaluate.decision_quality(np.array([700.0, 500.0, 900.0]), np.array([650.0, 650.0, 100.0]))
    assert decisions.loc[0, ["precision", "recall"]].tolist() == [0.5, 0.5]


def test_acceptance_rule():
    good = {"pinball_q20": 1.0, "pinball_q50": 1.0, "coverage_q20": 0.8}
    worse = {"pinball_q20": 2.0, "pinball_q50": 2.0, "coverage_q20": 0.8}
    assert evaluate.acceptance({"M1": good, "B2": worse}) == []
    assert len(evaluate.acceptance({"M1": {**worse, "coverage_q20": 0.6}, "B2": good})) == 3


def test_report_is_marked_synthetic(artifact, splits, tmp_path):
    text = evaluate.write_report(artifact, splits[2], tmp_path).read_text(encoding="utf-8")
    assert "SYNTHETIC DATA" in text and "| M1 |" in text


# ───────────────────────── Registry ─────────────────────────
def test_registry_round_trip_and_activation_rules(artifact, splits, tmp_path):
    registry = ModelRegistry(tmp_path)
    model_id = artifact["model_id"]
    registry.save(artifact)
    assert registry.list_ids() == [model_id] and registry.active_id() is None
    with pytest.raises(FileExistsError):
        registry.save(artifact)
    test = splits[2]
    np.testing.assert_array_equal(
        registry.load(model_id)["models"]["M1"].predict(test), artifact["models"]["M1"].predict(test)
    )
    with pytest.raises(ActivationRefused, match="synthetic"):
        registry.activate(model_id)
    registry.activate(model_id, force=True)
    assert registry.active_id() == model_id

    failed = {**artifact, "model_id": "bad", "synthetic": False}
    failed["metrics"] = {"accepted": False, "problems": ["too optimistic"]}
    registry.save(failed)
    with pytest.raises(ActivationRefused, match="too optimistic"):
        registry.activate("bad")


# ───────────────────────── Serving ─────────────────────────
class FakeSource:
    def __init__(self, samples, idle):
        self.samples, self.idle, self.calls = samples, idle, 0

    def recent(self, node_id, since):
        self.calls += 1
        return [s for s in self.samples.get(node_id, []) if s.ts_utc > since]

    def available_since(self):
        return self.idle


def test_oracle_chooses_the_best_method_it_has_data_for(samples, artifact, tmp_path):
    young = "node-00000000000a"
    data = {
        NODES[0]: samples[NODES[0]],
        young: [
            s.model_copy(update={"node_id": young}) for s in samples[NODES[1]] if s.ts_utc > END - DAY_SEC
        ],
    }
    idle = {NODES[0]: END - 400, young: END - 400, "unknown": END - 400, "busy": None}
    oracle = MLOracle(None, tmp_path, source=FakeSource(data, idle))
    methods = {n: p.method for n, p in oracle.predict_many(list(idle), END).items()}
    assert methods == {
        NODES[0]: "heuristic",
        young: "heuristic_global",
        "unknown": "heuristic_global",
        "busy": "none",
    }

    oracle.registry.save(artifact)
    oracle.registry.activate(artifact["model_id"], force=True)
    assert oracle.reload() == artifact["model_id"]
    after = oracle.predict_many(list(idle), END)
    assert after[NODES[0]].method == "model" and after[NODES[0]].model_version == artifact["model_id"]
    assert after[young].method == "heuristic_global"
    assert after[NODES[0]].elapsed_idle_sec == 400
    for p in after.values():
        assert 0 <= p.q10_sec <= p.q20_sec <= p.q50_sec


def test_live_prediction_equals_the_offline_one(samples, histories, artifact, tmp_path):
    """No training/serving skew: a service that watched the data arrive gives the same answer."""
    session = histories[NODES[0]].sessions[-3]
    now = session.start + 0.5 * session.duration_sec
    seen = {n: [s for s in samples[n] if s.ts_utc <= now] for n in NODES}
    oracle = IdleOracle(None, tmp_path, source=FakeSource(seen, {NODES[0]: session.start}))
    oracle.registry.save(artifact)
    oracle.registry.activate(artifact["model_id"], force=True)
    oracle.reload()
    live = oracle.predict(NODES[0], now)
    row = feature_row(histories[NODES[0]], now, session.start, list(histories.values()))
    offline = artifact["models"]["M1"].predict(pd.DataFrame([row]))[0]
    assert [live.q10_sec, live.q20_sec, live.q50_sec] == pytest.approx(offline.tolist())


def test_oracle_asks_for_new_samples_once_a_minute(samples, tmp_path):
    source = FakeSource(samples, {NODES[0]: END - 400})
    oracle = IdleOracle(None, tmp_path, source=source)
    for seconds in (0, 30, 59, 61):
        oracle.predict(NODES[0], END + seconds)
    assert source.calls == 2


def test_broken_model_file_falls_back_to_heuristics(samples, tmp_path, caplog):
    (tmp_path / "broken.joblib").write_bytes(b"not a model")
    (tmp_path / "active.json").write_text('{"model_id": "broken"}')
    oracle = IdleOracle(None, tmp_path, source=FakeSource(samples, {NODES[0]: END - 400}))
    assert oracle.predict(NODES[0], END).method == "heuristic"
    assert "Could not load the active oracle model" in caplog.text


def test_suitability(samples, tmp_path):
    oracle = IdleOracle(None, tmp_path, source=FakeSource(samples, {NODES[0]: END - 400, "busy": None}))
    assert oracle.evaluate_node_suitability(NODES[0], 1.0, END, safety_buffer_sec=0).is_suitable
    refused = oracle.evaluate_node_suitability("busy", 60.0, END)
    assert not refused.is_suitable and refused.required_sec == 120.0


# ───────────────────────── Command line ─────────────────────────
def test_training_command_on_logs(tmp_path, samples, capsys):
    write_fleet_csvs([s for n in NODES for s in samples[n]], tmp_path / "logs")
    options = ["--input", str(tmp_path / "logs"), "--results", str(tmp_path / "results")]
    assert training.main([*options, "--out", str(tmp_path / "models")]) == 0
    assert len(ModelRegistry(tmp_path / "models").list_ids()) == 1
    assert len(list((tmp_path / "results").glob("oracle-*-synthetic/report.md"))) == 1


def test_synthetic_fleet_is_repeatable():
    a, b = (synthetic_histories(2, 1.0, seed=5, end=END) for _ in range(2))
    assert [h.sessions for h in a.values()] == [h.sessions for h in b.values()]
    assert all(h.is_synthetic for h in a.values())
