"""How good is a predictor? (PRD 10.4.7 and 11.4)

    python -m idlegrid.oracle.evaluate --model data/models/<id>.joblib --input <usage logs>

writes experiments/results/oracle/<id>/report.md. `train` calls the same code on its test split.
"""

from __future__ import annotations

import argparse
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from idlegrid.oracle.features import ELAPSED_BUCKETS_SEC, elapsed_bucket
from idlegrid.oracle.models import QUANTILE_NAMES, QUANTILES, QuantileModel

RESULTS_DIR = Path("experiments/results/oracle")
SYNTHETIC_WARNING = (
    "> **SYNTHETIC DATA.** These numbers come from generated laptops, not real ones. They show that the "
    "pipeline works. They say nothing about how well idle time can be predicted in reality, and must not "
    "be reported as findings.\n"
)
Q20_COVERAGE_RANGE = (0.75, 0.85)
DECISION_MINUTES = (10, 30, 60)


# ───────────────────────── Measures ─────────────────────────
def pinball_loss(actual: np.ndarray, predicted: np.ndarray, q: float) -> float:
    """The standard score for a quantile prediction, in seconds. Lower is better.

    For q20, guessing too high costs four times as much as guessing equally far too low.
    """
    error = actual - predicted
    return float(np.mean(np.maximum(q * error, (q - 1) * error)))


def coverage(actual: np.ndarray, predicted: np.ndarray) -> float:
    """How often the laptop stayed idle at least as long as predicted. Should be 1 - q."""
    return float(np.mean(actual >= predicted))


def measure(actual: np.ndarray, predicted: np.ndarray) -> dict[str, float]:
    """All headline numbers for one predictor. `predicted` has the columns q10, q20, q50."""
    result = {}
    for i, (name, q) in enumerate(zip(QUANTILE_NAMES, QUANTILES, strict=True)):
        result[f"pinball_{name}"] = pinball_loss(actual, predicted[:, i], q)
        result[f"coverage_{name}"] = coverage(actual, predicted[:, i])
    result["mae_q50_min"] = float(np.mean(np.abs(actual - predicted[:, 2]))) / 60
    return result


def decision_quality(actual: np.ndarray, q20: np.ndarray) -> pd.DataFrame:
    """If we start a job of d minutes only when q20 >= d, how often is that right?"""
    lines = []
    for minutes in DECISION_MINUTES:
        start_it, would_fit = q20 >= minutes * 60, actual >= minutes * 60
        both = np.sum(start_it & would_fit)
        lines.append(
            {
                "job_minutes": minutes,
                "precision": both / start_it.sum() if start_it.any() else np.nan,
                "recall": both / would_fit.sum() if would_fit.any() else np.nan,
                "share_started": start_it.mean(),
            }
        )
    return pd.DataFrame(lines)


def acceptance(metrics: Mapping[str, Mapping[str, float]]) -> list[str]:
    """Reasons why M1 may not go live. An empty list means it is accepted."""
    m1, b2 = metrics["M1"], metrics["B2"]
    problems = [
        f"M1 does not beat B2 on pinball loss at {q} ({m1[f'pinball_{q}']:.1f} vs {b2[f'pinball_{q}']:.1f} s)"
        for q in ("q20", "q50")
        if m1[f"pinball_{q}"] >= b2[f"pinball_{q}"]
    ]
    low, high = Q20_COVERAGE_RANGE
    if not low <= m1["coverage_q20"] <= high:
        problems.append(f"q20 coverage {m1['coverage_q20']:.3f} is outside {low}-{high}")
    return problems


def breakdown(rows: pd.DataFrame, predicted: np.ndarray) -> dict[str, pd.DataFrame]:
    """M1's error and coverage for each laptop, system, time of day and elapsed idle time."""
    starts = [int(s // 60) for s in ELAPSED_BUCKETS_SEC]
    labels = [f"{a}-{b} min" for a, b in zip(starts, starts[1:], strict=False)] + [f"{starts[-1]}+ min"]
    systems = np.select(
        [rows["os_windows"] == 1, rows["os_darwin"] == 1, rows["os_linux"] == 1],
        ["Windows", "macOS", "Linux"],
        "unknown",
    )
    table = pd.DataFrame(
        {
            "Laptop": rows["node_id"].to_numpy(),
            "System": systems,
            "Local hour": [f"{h // 6 * 6:02d}-{h // 6 * 6 + 6:02d}" for h in rows["hour"]],
            "Idle so far": pd.Categorical.from_codes(elapsed_bucket(rows["elapsed_sec"].to_numpy()), labels),
            "abs_error": np.abs(rows["remaining_sec"].to_numpy() - predicted[:, 2]) / 60,
            "covered": rows["remaining_sec"].to_numpy() >= predicted[:, 1],
        }
    )
    return {
        key: table.groupby(key, observed=True)
        .agg(points=("covered", "size"), mae_q50_min=("abs_error", "mean"), coverage_q20=("covered", "mean"))
        .reset_index()
        for key in ("Laptop", "System", "Local hour", "Idle so far")
    }


def feature_importance(model: QuantileModel, rows: pd.DataFrame, seed: int = 0) -> pd.DataFrame:
    """Permutation importance: how much worse q50 gets when one feature's values are shuffled."""
    sample = rows.sample(min(len(rows), 10_000), random_state=seed)
    actual = sample["remaining_sec"].to_numpy()
    base = pinball_loss(actual, model.predict(sample)[:, 2], 0.5)
    rng = np.random.default_rng(seed)
    losses = {
        name: pinball_loss(
            actual, model.predict(sample.assign(**{name: rng.permutation(sample[name])}))[:, 2], 0.5
        )
        for name in ["node_id", *model.features]
        if name != "node_id" or model.node_ids
    }
    return (
        pd.DataFrame({"feature": losses.keys(), "loss_increase_sec": [v - base for v in losses.values()]})
        .sort_values("loss_increase_sec", ascending=False)
        .reset_index(drop=True)
    )


def leave_one_node_out(train: pd.DataFrame, val: pd.DataFrame, test: pd.DataFrame) -> pd.DataFrame:
    """Train without one laptop, then test on it: what a brand-new laptop could expect."""
    from idlegrid.oracle.features import FEATURES
    from idlegrid.oracle.models import GlobalBaseline

    lines = []
    for node_id in sorted(test["node_id"].unique()):
        seen, unseen = train[train["node_id"] != node_id], test[test["node_id"] == node_id]
        model = QuantileModel(FEATURES).fit(seen, val[val["node_id"] != node_id])
        actual = unseen["remaining_sec"].to_numpy()
        m1 = measure(actual, model.predict(unseen))
        b1 = measure(actual, GlobalBaseline().fit(seen).predict(unseen))
        lines.append(
            {
                "left_out": node_id,
                "M1_pinball_q20": m1["pinball_q20"],
                "B1_pinball_q20": b1["pinball_q20"],
                "M1_coverage_q20": m1["coverage_q20"],
                "M1_mae_q50_min": m1["mae_q50_min"],
            }
        )
    return pd.DataFrame(lines)


# ───────────────────────── Report ─────────────────────────
def markdown_table(frame: pd.DataFrame, digits: int = 3) -> str:
    def cell(value: object) -> str:
        return f"{value:.{digits}f}" if isinstance(value, float) else str(value)

    lines = ["| " + " | ".join(frame.columns) + " |", "|" + "---|" * len(frame.columns)]
    lines += ["| " + " | ".join(cell(v) for v in row) + " |" for row in frame.itertuples(index=False)]
    return "\n".join(lines) + "\n"


def write_report(
    artifact: Mapping[str, Any],
    test: pd.DataFrame,
    out_dir: Path,
    left_out: pd.DataFrame | None = None,
) -> Path:
    """Write report.md (and calibration.png if matplotlib is installed) for one trained model."""
    out_dir.mkdir(parents=True, exist_ok=True)
    models = artifact["models"]
    actual = test["remaining_sec"].to_numpy()
    predictions = {name: model.predict(test) for name, model in models.items()}
    metrics = {name: measure(actual, p) for name, p in predictions.items()}
    problems = acceptance(metrics)

    sections = [f"# Idle-time predictor: {artifact['model_id']}\n"]
    if artifact["synthetic"]:
        sections.append(SYNTHETIC_WARNING)
    sections += [
        f"Tested on {len(test):,} prediction points from {test['session_start'].nunique():,} idle sessions "
        f"that the model never saw. **{'Accepted' if not problems else 'Not accepted'}** for live use by the "
        f"PRD's rule{'' if not problems else ': ' + '; '.join(problems)}.\n",
        "## Predictors compared\n",
        "Pinball loss is in seconds, lower is better. Coverage should be 0.9 for q10, 0.8 for q20 and 0.5 "
        "for q50.\n",
        markdown_table(pd.DataFrame([{"model": name, **m} for name, m in metrics.items()])),
        f"B2 had its own numbers for {models['B2'].share_from_own_cell(test):.0%} of the points and used B1 "
        "for the rest.\n",
        "## If a job starts only when q20 covers it\n",
        "Precision: of the jobs started, how many would have fitted. Recall: of the jobs that would have "
        "fitted, how many were started.\n",
        markdown_table(decision_quality(actual, predictions["M1"][:, 1])),
        "## Where M1 does well and badly\n",
        *[markdown_table(table) for table in breakdown(test, predictions["M1"]).values()],
        "## What M1 looks at\n",
        "Extra q50 loss, in seconds, when a feature is shuffled. Around zero means it is not used.\n",
        markdown_table(feature_importance(models["M1"], test), digits=1),
    ]
    if left_out is not None:
        sections += ["## A laptop it has never seen\n", markdown_table(left_out)]
    try:
        from idlegrid.sim.plots import plot_calibration
    except ImportError:
        sections.append("_No calibration plot: matplotlib is not installed (requirements/research.txt)._\n")
    else:
        plot_calibration(metrics, out_dir / "calibration.png", artifact["synthetic"])
        sections.append("## Calibration\n\n![Promised against observed coverage](calibration.png)\n")

    report = out_dir / "report.md"
    report.write_text("\n".join(sections), encoding="utf-8")
    return report


def main(argv: Sequence[str] | None = None) -> int:
    import joblib

    from idlegrid.oracle.train import add_data_arguments, histories_from_arguments, parse_day
    from idlegrid.oracle.dataset import build_dataset

    parser = argparse.ArgumentParser(description="Test a trained predictor on usage data it has not seen.")
    parser.add_argument("--model", type=Path, required=True, help="The .joblib file.")
    parser.add_argument("--test-from", help="First day to test, YYYY-MM-DD (default: end of training).")
    parser.add_argument("--test-to", help="Day to stop before, YYYY-MM-DD (default: end of the data).")
    parser.add_argument("--results", type=Path, default=RESULTS_DIR)
    add_data_arguments(parser)
    args = parser.parse_args(argv)

    artifact = joblib.load(args.model)
    trained_until = artifact["train_window"][1]
    start = parse_day(args.test_from) if args.test_from else trained_until
    if start < trained_until:
        parser.error("--test-from lies inside the training period, so the test would be unfair")
    rows = build_dataset(histories_from_arguments(args))
    end = parse_day(args.test_to) if args.test_to else np.inf
    test = rows[(rows["session_start"] >= start) & (rows["session_end"] <= end)]
    if test.empty:
        parser.error("no completed idle sessions in the test period")
    print(write_report(artifact, test, args.results / artifact["model_id"]))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
