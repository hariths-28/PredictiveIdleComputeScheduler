"""Dispatcher parts that work without a database: settings, stored files and cached predictions."""

import io

import pytest
from factories import prediction
from pydantic import ValidationError

from idlegrid.common.paths import REPO_ROOT
from idlegrid.dispatcher.config import DispatcherConfig, load_config
from idlegrid.dispatcher.errors import ApiError
from idlegrid.dispatcher.policies import POLICIES, make_policy
from idlegrid.dispatcher.services.blob_store import BlobStore
from idlegrid.dispatcher.services.oracle_client import OracleClient


def test_settings_from_file_and_environment(tmp_path, monkeypatch):
    path = tmp_path / "dispatcher.toml"
    path.write_text(
        '[server]\nport = 9000\n[scheduler]\npolicy = "predictive"\n[policy.predictive]\nquantile = "q50"'
    )
    cfg = load_config(path)
    assert (cfg.server.port, cfg.scheduler.policy, cfg.policy.predictive.quantile) == (
        9000,
        "predictive",
        "q50",
    )
    monkeypatch.setenv("IDLEGRID_PORT", "9001")
    assert load_config(path).server.port == 9001


def test_the_example_file_shows_the_defaults():
    assert load_config(REPO_ROOT / "dispatcher.example.toml") == DispatcherConfig()


def test_a_mistyped_policy_is_refused(tmp_path):
    path = tmp_path / "dispatcher.toml"
    path.write_text('[scheduler]\npolicy = "psychic"')
    with pytest.raises(ValidationError, match="psychic"):
        load_config(path)


@pytest.mark.parametrize("name", sorted(POLICIES))
def test_every_policy_accepts_its_settings(name):
    assert make_policy(name, **DispatcherConfig().policy_options(name)).name == name


def test_file_store_limits_size_and_leaves_nothing_behind(tmp_path):
    store = BlobStore(tmp_path)
    sha256, size = store.save("results/a.zip", io.BytesIO(b"abc"), 10)
    assert (size, sha256[:8]) == (3, "ba7816bf")
    with pytest.raises(ApiError) as too_big:
        store.save("results/b.zip", io.BytesIO(b"x" * 11), 10)
    assert too_big.value.status_code == 413
    assert [p.name for p in (tmp_path / "results").iterdir()] == ["a.zip"]


def test_logs_are_read_in_whole_characters(tmp_path):
    store = BlobStore(tmp_path)
    assert store.read_log("j", 0) == ("", 0, True)
    euro = "€".encode()
    store.append_log("j", b"ab" + euro[:1])
    assert store.read_log("j", 0) == ("ab", 2, False)
    store.append_log("j", euro[1:])
    assert store.read_log("j", 2) == ("€", 5, True)


class PretendOracle:
    def __init__(self):
        self.calls, self.broken = 0, False

    def predict_many(self, node_ids, now):
        self.calls += 1
        if self.broken:
            raise RuntimeError("bad model")
        return {node_id: prediction(node_id) for node_id in node_ids}

    def reload(self):
        return "m2"


def test_predictions_are_cached_and_survive_a_broken_model():
    oracle = PretendOracle()
    client = OracleClient(oracle, refresh_sec=30)
    assert client.due(["n1"], 100)
    client.refresh(["n1"], 100)
    assert not client.due(["n1"], 110)
    assert client.due(["n1", "n2"], 110)  # a laptop has just become idle
    assert client.due(["n1"], 130)
    oracle.broken = True
    client.refresh(["n1"], 130)
    assert client.cached("n1").method == "stale"
    assert client.reload() == "m2"
    assert client.due(["n1"], 131)


def test_the_grid_works_without_a_predictor():
    client = OracleClient(None)
    assert not client.due(["n1"], 100)
    assert client.cached("n1") is None and client.reload() is None
