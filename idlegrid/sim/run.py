"""Run a simulation study from a config file (PRD 11.2).

    python -m idlegrid.sim.run --config experiments/configs/sim_main.toml

Trains the predictor on the days before the simulated period, replays the simulated period with every
policy, and writes summary.csv, comparison.csv, report.md and figures. To use real data, change only
the [data] and [period] parts of the config.
"""

from __future__ import annotations

import argparse
import itertools
import multiprocessing
import os
import tomllib
from collections.abc import Mapping, Sequence
from concurrent.futures import ProcessPoolExecutor
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pandas as pd

from idlegrid.dispatcher.policies import Policy, make_policy
from idlegrid.oracle.dataset import build_dataset, load_usage, split_by_time, synthetic_histories
from idlegrid.oracle.evaluate import SYNTHETIC_WARNING, markdown_table
from idlegrid.oracle.history import NodeHistory, build_histories
from idlegrid.oracle.train import histories_from_database, parse_day, train_models
from idlegrid.sim.engine import EngineConfig, Simulator
from idlegrid.sim.metrics import summarise
from idlegrid.sim.stats import compare, summary_table
from idlegrid.sim.traces import (
    NodeTrace,
    NoPredictions,
    PerfectPredictions,
    build_prediction_table,
    build_traces,
    feature_grid,
)
from idlegrid.sim.workload import (
    LognormalRuntime,
    RuntimeDist,
    UniformRuntime,
    Workload,
    hpo_batch,
    poisson_jobs,
)

HOUR_SEC = 3600.0
RESULTS_DIR = Path("experiments/results")


@dataclass(frozen=True)
class Scenario:
    """One simulated run."""

    window: float  # epoch seconds at which the jobs are submitted
    seed: int
    variant: Mapping[str, Any]
    workload: Mapping[str, Any]
    policy: Mapping[str, Any]


# ───────────────────────── From config to objects ─────────────────────────
def load_histories(data: Mapping[str, Any]) -> dict[str, NodeHistory]:
    source = data["source"]
    if source == "synthetic":
        end = parse_day(data["end"]) - data["tz_offset_min"] * 60
        return synthetic_histories(data["laptops"], data["days"], data["seed"], end)
    if source == "files":
        return build_histories(load_usage(data["path"]), data.get("perf_scores"))
    if source == "database":
        from idlegrid.db.engine import get_engine

        return histories_from_database(get_engine())
    raise ValueError(f"unknown data source {source!r}; use synthetic, files or database")


def make_runtime(spec: Mapping[str, Any]) -> RuntimeDist:
    if "runtime_median_sec" in spec:  # measured trial runtimes, see workload.fit_lognormal
        return LognormalRuntime(spec["runtime_median_sec"], spec["runtime_sigma"])
    return UniformRuntime(tuple(spec["runtime_classes"]))


def make_workload(
    spec: Mapping[str, Any], submit_at: float, seed: int, noise: float, laptops: int
) -> Workload:
    runtime = make_runtime(spec)
    if spec["kind"] == "hpo":
        return hpo_batch(spec["trials"], runtime, laptops, submit_at, seed, noise)
    duration = spec["duration_hours"] * HOUR_SEC
    return poisson_jobs(spec["rate_per_hour"], runtime, duration, submit_at, seed, noise)


def make_scenario_policy(scenario: Scenario) -> Policy:
    spec = scenario.policy
    options = {k: v for k, v in spec.items() if k not in ("name", "policy", "predictor")}
    if "safety_buffer_sec" in scenario.variant:
        options["safety_buffer_sec"] = scenario.variant["safety_buffer_sec"]
    if spec["policy"] == "random":
        options["seed"] = scenario.seed
    return make_policy(spec["policy"], **options)


# ───────────────────────── Running ─────────────────────────
class Study:
    """Everything the runs share: the laptops, the predictions and the config."""

    def __init__(self, config: Mapping[str, Any], histories: Mapping[str, NodeHistory]):
        self.config = config
        tz_sec = config["data"]["tz_offset_min"] * 60
        self.validate_from, self.test_from, self.test_to = (
            parse_day(config["period"][key]) - tz_sec for key in ("validate_from", "test_from", "test_to")
        )
        self.horizon = config["period"]["horizon_hours"] * HOUR_SEC
        self.synthetic = any(h.is_synthetic for h in histories.values())
        self.traces: list[NodeTrace] = list(build_traces(histories).values())
        self.predictions: dict[str, Any] = {"none": NoPredictions(), "perfect": PerfectPredictions()}
        self._train(histories)

    def _train(self, histories: Mapping[str, NodeHistory]) -> None:
        """Train on the days before the simulated period only, and predict everything in it."""
        needed = {p.get("predictor", "none") for p in self.config["policy"]} - set(self.predictions)
        if not needed:
            return
        rows = build_dataset(histories)
        train, validation, _ = split_by_time(rows, self.validate_from, self.test_from)
        if train.empty or validation.empty:
            raise ValueError("no completed idle sessions before the simulated period to train on")
        models = train_models(train, validation, ablations=not needed <= {"B1", "B2", "M1"})
        grid = feature_grid(histories, self.test_from, self.test_to)
        for name in needed:
            self.predictions[name] = build_prediction_table(name, models[name], grid)

    def windows(self) -> list[float]:
        """Submission times, every 6 hours, as long as a full horizon of recorded activity follows."""
        step = self.config["period"].get("window_hours", 6) * HOUR_SEC
        count = int((self.test_to - self.horizon - self.test_from) // step) + 1
        return [self.test_from + i * step for i in range(count)]

    def scenarios(self) -> list[Scenario]:
        c = self.config
        variants = c.get("variant", [{"name": "default"}])
        grid = itertools.product(self.windows(), range(c["seeds"]), variants, c["workload"], c["policy"])
        return [Scenario(*combination) for combination in grid]

    def run(self, scenario: Scenario) -> dict[str, Any]:
        """One run. The jobs depend on window and seed only, so every policy gets the same ones."""
        variant = scenario.variant
        job_seed = int(scenario.window // HOUR_SEC) * 1000 + scenario.seed
        workload = make_workload(
            scenario.workload,
            submit_at=scenario.window,
            seed=job_seed,
            noise=variant.get("runtime_noise", 0.2),
            laptops=len(self.traces),
        )
        engine = EngineConfig(migrate_after_sec=variant.get("migrate_after_sec", 300.0))
        result = Simulator(
            self.traces,
            workload,
            make_scenario_policy(scenario),
            self.predictions[scenario.policy.get("predictor", "none")],
            scenario.window,
            scenario.window + self.horizon,
            engine,
        ).run()
        return {
            "variant": variant["name"],
            "workload": scenario.workload["name"],
            "policy": scenario.policy["name"],
            "window": scenario.window,
            "seed": scenario.seed,
            **summarise(result).as_dict(),
        }


_study: Study | None = None  # set once in every worker process


def _start_worker(study: Study) -> None:
    global _study
    _study = study


def _run_in_worker(scenario: Scenario) -> dict[str, Any]:
    return _study.run(scenario)


def run_study(study: Study, processes: int | None = None) -> pd.DataFrame:
    """All runs, spread over the processor's cores. The order and results do not depend on how many."""
    scenarios = study.scenarios()
    processes = processes or os.cpu_count() or 1
    if processes == 1:
        return pd.DataFrame([study.run(s) for s in scenarios])
    # "spawn" works the same on every system; "fork" can hang after scikit-learn has used threads.
    context = multiprocessing.get_context("spawn")
    with ProcessPoolExecutor(processes, context, initializer=_start_worker, initargs=(study,)) as pool:
        return pd.DataFrame(pool.map(_run_in_worker, scenarios, chunksize=20))


# ───────────────────────── Report ─────────────────────────
def _p_text(p: float) -> str:
    return "<0.001" if p < 0.001 else f"{p:.3f}"


def write_results(study: Study, results: pd.DataFrame, results_dir: Path = RESULTS_DIR) -> Path:
    config = study.config
    out = results_dir / "sim" / config["name"]
    raw = results_dir / "raw"
    out.mkdir(parents=True, exist_ok=True)
    raw.mkdir(parents=True, exist_ok=True)
    results.to_csv(raw / f"sim-{config['name']}.csv", index=False)

    names = config["compare"]
    summary = summary_table(results)
    comparison = compare(results, names["baseline"], names["candidate"], names.get("perfect"))
    summary.to_csv(out / "summary.csv", index=False, float_format="%.4f")
    comparison.to_csv(out / "comparison.csv", index=False, float_format="%.5g")

    unfinished = (results["completed_share"] < 1).mean()
    lines = [f"# Simulation: {config['name']}\n"]
    if study.synthetic:
        lines.append(SYNTHETIC_WARNING)
    lines += [
        f"{len(results):,} runs: {len(study.windows())} submission times, {config['seeds']} seeds each, "
        f"{len(study.traces)} laptops. In {unfinished:.1%} of the runs some jobs were still unfinished after "
        f"{study.horizon / HOUR_SEC:.0f} hours; their makespan counts as that limit.\n",
        f"## {names['candidate']} against {names['baseline']}\n",
        "`reduction` is how much lower the average is (negative: higher, so worse), with a 95% interval. "
        "`p_holm` is the Wilcoxon signed-rank p-value corrected for testing several metrics; below 0.05 "
        "counts as a real difference. `gap_closed` is the share of what perfect predictions would gain.\n",
        "Windows overlap when jobs run for longer than 6 hours, so they are not fully independent and the "
        "p-values are somewhat optimistic.\n",
        markdown_table(
            comparison.assign(**{c: [_p_text(p) for p in comparison[c]] for c in ("p", "p_holm")})
        ),
        "## Averages\n",
        markdown_table(summary),
    ]
    try:
        from idlegrid.sim.plots import plot_all
    except ImportError:
        lines.append("_No figures: matplotlib is not installed (requirements/research.txt)._\n")
    else:
        figures = plot_all(results, out, study.synthetic)
        lines += ["## Figures\n", *[f"![{name}]({name})\n" for name in figures]]
    report = out / "report.md"
    report.write_text("\n".join(lines), encoding="utf-8")
    return report


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Compare scheduling policies on recorded laptop activity.")
    parser.add_argument("--config", type=Path, required=True)
    parser.add_argument("--processes", type=int, help="Default: all cores.")
    parser.add_argument("--results", type=Path, default=RESULTS_DIR)
    args = parser.parse_args(argv)

    config = tomllib.loads(args.config.read_text(encoding="utf-8"))
    study = Study(config, load_histories(config["data"]))
    print(write_results(study, run_study(study, args.processes), args.results))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
