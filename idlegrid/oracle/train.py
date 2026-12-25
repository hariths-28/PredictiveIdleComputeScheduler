"""Train the idle-time predictor (PRD 10.4.7).

On real data, from the laptops' log folders or from the project database:

    python -m idlegrid.oracle.train --input <folder with usage CSVs>
    python -m idlegrid.oracle.train                     # reads IDLEGRID_DB_URL

On generated data, to test the pipeline:

    python -m idlegrid.oracle.train --synthetic
"""

from __future__ import annotations

import argparse
import time
from collections.abc import Sequence
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

import idlegrid
from idlegrid.oracle import evaluate
from idlegrid.oracle.dataset import (
    build_dataset,
    default_boundaries,
    load_usage,
    session_weights,
    split_by_time,
    synthetic_histories,
)
from idlegrid.oracle.features import FEATURE_GROUPS, FEATURES
from idlegrid.oracle.history import NodeHistory, build_histories, columns_from_samples
from idlegrid.oracle.models import ForestModel, GlobalBaseline, NodeHourBaseline, QuantileModel
from idlegrid.oracle.registry import DEFAULT_MODEL_DIR, ModelRegistry, engine_from_env

# The generated fleet covers the dates that the PRD planned for the real one (12 Oct - 12 Dec 2026, IST).
SYNTHETIC_FLEET = {
    "n_nodes": 5,
    "days": 62.0,
    "seed": 1,
    "end": datetime(2026, 12, 12, 18, 30, tzinfo=UTC).timestamp(),
}


def train_models(
    train: pd.DataFrame,
    validation: pd.DataFrame,
    variant: str = "with-node",
    weighted: bool = False,
    ablations: bool = False,
) -> dict[str, Any]:
    """Fit B1, B2 and M1. With `ablations`, also M2 and M1 without each group of features."""
    node_ids = sorted(train["node_id"].unique()) if variant == "with-node" else []
    weights = session_weights(train) if weighted else None
    models: dict[str, Any] = {
        "B1": GlobalBaseline().fit(train),
        "B2": NodeHourBaseline().fit(train),
        "M1": QuantileModel(FEATURES, node_ids).fit(train, validation, weights),
    }
    if ablations:
        models["M2"] = ForestModel(FEATURES, node_ids).fit(train, weights)
        for group, members in FEATURE_GROUPS.items():
            kept = [f for f in FEATURES if f not in members]
            models[f"M1-no-{group}"] = QuantileModel(kept, node_ids).fit(train, validation, weights)
    return models


def make_artifact(
    models: dict[str, Any],
    train: pd.DataFrame,
    train_until: float,
    variant: str,
    synthetic: bool,
    test: pd.DataFrame | None = None,
) -> dict[str, Any]:
    """Everything worth saving about a trained model. `train_until` is when its knowledge ends."""
    now = time.time()
    artifact = {
        "model_id": f"oracle-{datetime.fromtimestamp(now, UTC):%Y%m%d-%H%M}{'-synthetic' if synthetic else ''}",
        "models": models,
        "feature_names": models["M1"].feature_names,
        "variant": variant,
        "trained_at": now,
        "train_window": [float(train["t"].min()), float(train_until)],
        "synthetic": synthetic,
        "code_version": idlegrid.__version__,
        "metrics": {"accepted": False, "problems": ["not tested"]},
    }
    if test is not None and len(test):
        actual = test["remaining_sec"].to_numpy()
        scores = {name: evaluate.measure(actual, m.predict(test)) for name, m in models.items()}
        problems = evaluate.acceptance(scores)
        artifact["metrics"] = {"accepted": not problems, "problems": problems, **scores}
    return artifact


# ───────────────────────── Command line ─────────────────────────
def parse_day(text: str) -> float:
    """YYYY-MM-DD (midnight UTC) as epoch seconds."""
    return datetime.strptime(text, "%Y-%m-%d").replace(tzinfo=UTC).timestamp()


def add_data_arguments(parser: argparse.ArgumentParser) -> None:
    source = parser.add_mutually_exclusive_group()
    source.add_argument("--input", type=Path, help="Usage logs: a folder of CSVs, one CSV, or a .parquet.")
    source.add_argument("--synthetic", action="store_true", help="Use generated laptops instead.")


def histories_from_arguments(args: argparse.Namespace) -> dict[str, NodeHistory]:
    if args.synthetic:
        return synthetic_histories(**SYNTHETIC_FLEET)
    if args.input:
        return build_histories(load_usage(args.input))
    engine = engine_from_env()
    if engine is None:
        raise SystemExit("Give --input <usage logs> or --synthetic, or set IDLEGRID_DB_URL.")
    return histories_from_database(engine)


def histories_from_database(
    engine: Any, start: float = 0.0, end: float | None = None
) -> dict[str, NodeHistory]:
    from idlegrid.db.repositories import nodes, usage

    histories = {}
    with engine.connect() as conn:
        for node in nodes.list_all(conn):
            history = NodeHistory(node.node_id, node.perf_score or 1.0)
            for chunk in usage.iter_range(conn, start, end or time.time(), node_ids=[node.node_id]):
                history.append(columns_from_samples(chunk))
            if len(history.columns["ts"]):
                histories[node.node_id] = history
    return histories


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Train and test the idle-time predictor.")
    add_data_arguments(parser)
    parser.add_argument("--from", dest="start", help="First day to use, YYYY-MM-DD.")
    parser.add_argument("--to", dest="end", help="Day to stop before, YYYY-MM-DD.")
    parser.add_argument("--variant", choices=["with-node", "no-node"], default="with-node")
    parser.add_argument("--weighted", action="store_true", help="Count every session once, not every minute.")
    parser.add_argument("--ablations", action="store_true", help="Also train the comparison models.")
    parser.add_argument("--leave-one-out", action="store_true", help="Also test on laptops never seen.")
    parser.add_argument("--out", type=Path, default=DEFAULT_MODEL_DIR)
    parser.add_argument("--results", type=Path, default=evaluate.RESULTS_DIR)
    args = parser.parse_args(argv)

    histories = histories_from_arguments(args)
    rows = build_dataset(histories)
    start = parse_day(args.start) if args.start else -np.inf
    end = parse_day(args.end) if args.end else np.inf
    rows = rows[(rows["session_start"] >= start) & (rows["session_end"] <= end)]
    if rows.empty:
        raise SystemExit("No completed idle sessions in this data, so there is nothing to learn from.")
    train_end, val_end = default_boundaries(rows)
    train, validation, test = split_by_time(rows, train_end, val_end)
    if train.empty or validation.empty or test.empty:
        raise SystemExit("Too little data to split into training, validation and test. Log for more days.")

    synthetic = any(h.is_synthetic for h in histories.values())
    models = train_models(train, validation, args.variant, args.weighted, args.ablations)
    artifact = make_artifact(models, train, val_end, args.variant, synthetic, test)
    registry = ModelRegistry(args.out, None if synthetic else engine_from_env())
    path = registry.save(artifact)
    left_out = evaluate.leave_one_node_out(train, validation, test) if args.leave_one_out else None
    report = evaluate.write_report(artifact, test, args.results / artifact["model_id"], left_out)
    print(f"Model:  {path}\nReport: {report}")
    print(
        "Accepted." if artifact["metrics"]["accepted"] else f"Not accepted: {artifact['metrics']['problems']}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
