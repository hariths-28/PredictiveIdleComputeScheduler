"""Figures for the report and the paper. Needs matplotlib (requirements/research.txt)."""

from __future__ import annotations

from collections.abc import Mapping
from pathlib import Path

import matplotlib

matplotlib.use("Agg")  # draw to files, never open a window
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd

from idlegrid.sim.stats import bootstrap_interval, per_window

INK, MUTED, GRID = "#191919", "#666666", "#e4e4e4"
BLUE, ORANGE, AQUA, GRAY, PALE_BLUE = "#257de0", "#f47230", "#00b894", "#b4b4b4", "#9dc8f7"
SYNTHETIC_NOTE = "SYNTHETIC DATA: generated laptops, not measurements"

# metric -> (title, unit divisor)
FIGURES = {
    "wasted_compute_sec": ("Wasted compute (hours)", 3600.0),
    "preemptions": ("Owner interruptions (count)", 1.0),
    "makespan_sec": ("Makespan (hours)", 3600.0),
}


def _clean(ax: plt.Axes) -> None:
    ax.spines[["top", "right", "left"]].set_visible(False)
    ax.spines["bottom"].set_color(GRID)
    ax.tick_params(length=0, colors=MUTED, labelsize=8)


def _save(fig: plt.Figure, path: Path, synthetic: bool) -> None:
    if synthetic:
        fig.text(0.995, 0.005, SYNTHETIC_NOTE, ha="right", va="bottom", fontsize=8, color=MUTED)
    fig.savefig(path, dpi=200, facecolor="white")
    plt.close(fig)


def _bar_color(policy: str) -> str:
    if policy.startswith("predictive"):
        return BLUE
    return PALE_BLUE if policy == "oracle_perfect" else GRAY


def plot_policies(results: pd.DataFrame, metric: str, path: Path, synthetic: bool) -> None:
    """Average of one metric per policy, one panel per workload, with 95% intervals over windows."""
    title, divisor = FIGURES[metric]
    windows = per_window(results)
    workloads, policies = list(windows["workload"].unique()), list(windows["policy"].unique())
    height = 1.3 + 0.3 * len(policies)
    fig, axes = plt.subplots(
        1, len(workloads), figsize=(2.3 * len(workloads) + 1.4, height), sharey=True, squeeze=False
    )
    for ax, workload in zip(axes[0], workloads, strict=True):
        for y, policy in enumerate(policies):
            chosen = windows[(windows["workload"] == workload) & (windows["policy"] == policy)]
            values = chosen[metric].to_numpy() / divisor
            low, high = bootstrap_interval(lambda sample: sample.mean(axis=-1), values)
            ax.barh(y, values.mean(), height=0.62, color=_bar_color(policy))
            ax.plot([low, high], [y, y], color=INK, linewidth=1)
            ax.annotate(
                f"{values.mean():.{1 if values.mean() >= 1 else 2}f}", (high, y), (4, 0), textcoords="offset points",
                va="center", fontsize=8, color=INK,
            )  # fmt: skip
        ax.set_title(workload.replace("_", " "), fontsize=9, color=INK, loc="left")
        ax.set_yticks(range(len(policies)), policies)
        ax.margins(x=0.22)
        ax.set_xlim(left=0)
        ax.locator_params(axis="x", nbins=4)
        _clean(ax)
    axes[0][0].invert_yaxis()
    axes[0][0].tick_params(axis="y", labelcolor=INK)
    fig.suptitle(f"{title}, lower is better", x=0.01, ha="left", fontsize=11, color=INK)
    fig.tight_layout(rect=(0, 0.04, 1, 0.98))
    _save(fig, path, synthetic)


def plot_calibration(metrics: Mapping[str, Mapping[str, float]], path: Path, synthetic: bool) -> None:
    """How often a laptop stays idle as long as promised. Good predictions lie on the grey line."""
    promised = np.array([0.5, 0.8, 0.9])
    fig, ax = plt.subplots(figsize=(4.6, 4.2))
    ax.plot([0.4, 1], [0.4, 1], color=GRID, linewidth=2, zorder=0)
    ax.annotate("perfect", (0.44, 0.44), (6, -10), textcoords="offset points", fontsize=8, color=MUTED)
    for name, color, marker in (("B1", ORANGE, "s"), ("B2", AQUA, "^"), ("M1", BLUE, "o")):
        observed = [metrics[name][f"coverage_{q}"] for q in ("q50", "q20", "q10")]
        ax.plot(promised, observed, color=color, linewidth=2, marker=marker, markersize=7, label=name,
                markeredgecolor="white")  # fmt: skip
    ax.set(xlim=(0.4, 1), ylim=(0.4, 1))
    ax.set_xlabel("Promised: 50% (q50), 80% (q20), 90% (q10)", fontsize=9, color=MUTED)
    ax.set_ylabel("Observed share that stayed idle long enough", fontsize=9, color=MUTED)
    ax.legend(frameon=False, fontsize=9, loc="upper left")
    ax.grid(color=GRID, linewidth=0.5)
    _clean(ax)
    fig.tight_layout(rect=(0, 0.03, 1, 1))
    _save(fig, path, synthetic)


def plot_all(results: pd.DataFrame, out_dir: Path, synthetic: bool) -> list[str]:
    """One figure per metric, for the first variant in the results. Returns the file names."""
    first = results[results["variant"] == results["variant"].iloc[0]]
    names = []
    for metric in FIGURES:
        names.append(f"{metric.removesuffix('_sec')}.png")
        plot_policies(first, metric, out_dir / names[-1], synthetic)
    return names
