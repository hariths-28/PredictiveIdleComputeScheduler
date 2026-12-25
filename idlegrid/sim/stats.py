"""Is the predictive policy really better, or was it luck? (PRD 11.2)

Every policy runs exactly the same scenarios, so we compare them pair by pair. The seeds of one time
window share the same laptop activity and are not independent evidence, so they are averaged first:
one window is one observation.
"""

from __future__ import annotations

from collections.abc import Sequence

import numpy as np
import pandas as pd

RESAMPLES = 10_000
SCENARIO = ["variant", "workload"]
# Metrics that are tested, all "lower is better".
TESTED_METRICS = (
    "wasted_compute_sec",
    "preemptions",
    "migrations",
    "makespan_sec",
    "mean_queue_wait_sec",
    "mean_jct_sec",
)


def holm(p_values: Sequence[float]) -> list[float]:
    """Holm-Bonferroni: raise p-values because testing many metrics makes a lucky hit more likely."""
    order = np.argsort(p_values)
    adjusted, highest = np.empty(len(p_values)), 0.0
    for rank, i in enumerate(order):
        highest = max(highest, min(1.0, p_values[i] * (len(p_values) - rank)))
        adjusted[i] = highest
    return adjusted.tolist()


def bootstrap_interval(statistic, *samples: np.ndarray, seed: int = 0) -> tuple[float, float]:
    """95% interval of a statistic of paired samples: recompute it on windows drawn at random."""
    rng = np.random.default_rng(seed)
    n = len(samples[0])
    drawn = rng.integers(n, size=(RESAMPLES, n))
    values = statistic(*(sample[drawn] for sample in samples))
    if np.isnan(values).all():
        return np.nan, np.nan
    low, high = np.nanpercentile(values, [2.5, 97.5])
    return float(low), float(high)


def _reduction(baseline: np.ndarray, candidate: np.ndarray) -> np.ndarray:
    """By how much the candidate lowers the average. Works on one sample or on many resamples.

    This compares averages instead of taking the median of per-window percentages, because many windows
    have a baseline of zero, for which no percentage exists. Skipping those would flatter the candidate.
    """
    base = baseline.mean(axis=-1)
    with np.errstate(divide="ignore", invalid="ignore"):
        return np.where(base > 0, 1 - candidate.mean(axis=-1) / base, np.nan)


def per_window(results: pd.DataFrame) -> pd.DataFrame:
    """Average the seeds of each window."""
    numbers = results.select_dtypes("number").columns.difference(["window", "seed"])
    return results.groupby([*SCENARIO, "policy", "window"], sort=False)[list(numbers)].mean().reset_index()


def summary_table(results: pd.DataFrame) -> pd.DataFrame:
    """Average of every metric for each variant, workload and policy."""
    windows = per_window(results).drop(columns="window")
    return windows.groupby([*SCENARIO, "policy"], sort=False).mean().reset_index()


def compare(results: pd.DataFrame, baseline: str, candidate: str, perfect: str | None = None) -> pd.DataFrame:
    """Candidate against baseline, for each workload and metric.

    `reduction` is the relative decrease (negative: it got worse). `gap_closed` is the share of the
    improvement that perfect predictions would bring.
    """
    from scipy.stats import wilcoxon

    lines = []
    for scenario, group in per_window(results).groupby(SCENARIO, sort=False):
        tables = {name: g.set_index("window").sort_index() for name, g in group.groupby("policy")}
        tests = []
        for metric in TESTED_METRICS:
            base, cand = tables[baseline][metric].to_numpy(), tables[candidate][metric].to_numpy()
            usable = ~(np.isnan(base) | np.isnan(cand))
            base, cand = base[usable], cand[usable]
            p = float(wilcoxon(base, cand).pvalue) if len(base) and np.any(base != cand) else 1.0
            low, high = bootstrap_interval(_reduction, base, cand) if len(base) else (np.nan, np.nan)
            line = {
                "metric": metric,
                "windows": len(base),
                "baseline_mean": base.mean() if len(base) else np.nan,
                "candidate_mean": cand.mean() if len(cand) else np.nan,
                "reduction": float(_reduction(base, cand)) if len(base) else np.nan,
                "ci_low": low,
                "ci_high": high,
                "p": p,
            }
            if perfect in tables:
                possible = base.mean() - tables[perfect][metric].to_numpy()[usable].mean()
                line["gap_closed"] = (base.mean() - cand.mean()) / possible if possible > 0 else np.nan
            tests.append(line)
        for line, p in zip(tests, holm([t["p"] for t in tests]), strict=True):
            lines.append({**dict(zip(SCENARIO, scenario, strict=True)), **line, "p_holm": p})
    return pd.DataFrame(lines)
