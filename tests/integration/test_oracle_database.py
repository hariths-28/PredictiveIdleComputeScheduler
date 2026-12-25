"""The predictor against a real database: train from it, register, activate, predict."""

from __future__ import annotations

import time

import pytest
from sqlalchemy import text

from idlegrid.common.timeutil import to_db
from idlegrid.db.repositories import nodes, usage
from idlegrid.dispatcher.config import OracleConfig
from idlegrid.dispatcher.services.oracle_client import OracleClient
from idlegrid.oracle import train as training
from idlegrid.oracle.dataset import build_dataset, default_boundaries, split_by_time
from idlegrid.oracle.registry import ActivationRefused, ModelRegistry
from idlegrid.oracle.synthetic import generate_usage

pytestmark = pytest.mark.mysql
NODES = ["node-000000000001", "node-000000000002"]


def test_from_usage_table_to_live_predictions(engine, people, tmp_path):
    now = float(int(time.time()))
    with engine.begin() as conn:
        owner = conn.execute(text("SELECT user_id FROM users LIMIT 1")).scalar_one()
        for node_id in NODES:
            conn.execute(
                text(
                    "INSERT INTO nodes (node_id, owner_user_id, hostname, os, status, perf_score,"
                    " last_heartbeat_at, first_seen_at)"
                    " VALUES (:id, :owner, :id, 'windows', 'IDLE_RISKY', 1.5, :now, :now)"
                ),
                {"id": node_id, "owner": owner, "now": to_db(now)},
            )
        nodes.set_available_since(conn, NODES[0], now - 600)
        samples = generate_usage(NODES, days=12, seed=3, end=now)
        for node_id in NODES:
            usage.insert_batch_ignore(conn, node_id, [s for s in samples if s.node_id == node_id])

    histories = training.histories_from_database(engine)
    assert set(histories) == set(NODES)
    assert histories[NODES[0]].meta.perf_score == 1.5
    rows = build_dataset(histories, step_sec=300)
    train, validation, test = split_by_time(rows, *default_boundaries(rows))
    artifact = training.make_artifact(
        training.train_models(train, validation), train, test["t"].min(), "with-node", True, test
    )

    client = OracleClient.from_config(engine, OracleConfig(model_dir=tmp_path))
    before = client.refresh(NODES, now)
    assert {n: p.method for n, p in before.items()} == {NODES[0]: "heuristic", NODES[1]: "none"}

    registry = ModelRegistry(tmp_path, engine)
    registry.save(artifact)
    with pytest.raises(ActivationRefused):
        registry.activate(artifact["model_id"])
    registry.activate(artifact["model_id"], force=True)
    assert client.reload() == artifact["model_id"]
    after = client.refresh(NODES, now)[NODES[0]]
    assert after.method == "model" and after.model_version == artifact["model_id"]
    assert after.elapsed_idle_sec == pytest.approx(600)
