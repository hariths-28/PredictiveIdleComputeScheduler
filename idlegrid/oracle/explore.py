"""First look at usage logs: when are the laptops idle, and for how long? (PRD task R-P1-1)

    python -m idlegrid.oracle.explore --input <folder with usage CSVs>

Run this before training on real data. It shows gaps in the logging and whether there is any daily
pattern to learn from.
"""

from __future__ import annotations

import argparse
from collections.abc import Mapping, Sequence
from pathlib import Path

import numpy as np
import pandas as pd

from idlegrid.oracle.availability import SAMPLE_INTERVAL_SEC
from idlegrid.oracle.evaluate import SYNTHETIC_WARNING, markdown_table
from idlegrid.oracle.history import DAY_SEC, NodeHistory
from idlegrid.oracle.train import add_data_arguments, histories_from_arguments

WEEKDAYS = ("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun")


def laptop_table(histories: Mapping[str, NodeHistory]) -> pd.DataFrame:
    """How complete each laptop's log is and what its idle sessions look like."""
    lines = []
    for node_id, history in histories.items():
        ts = history.columns["ts"]
        span = ts[-1] - ts[0] + SAMPLE_INTERVAL_SEC
        minutes = (history.session_end - history.session_start) / 60
        reasons = [s.end_reason.value for s in history.sessions]
        lines.append(
            {
                "laptop": node_id,
                "system": history.meta.os,
                "days": span / DAY_SEC,
                "logged": min(1.0, len(ts) * SAMPLE_INTERVAL_SEC / span),
                "available": minutes.sum() * 60 / span,
                "sessions": len(minutes),
                "median_min": float(np.median(minutes)) if len(minutes) else np.nan,
                "p90_min": float(np.percentile(minutes, 90)) if len(minutes) else np.nan,
                "ended_by_owner": reasons.count("ACTIVE") / max(1, len(reasons)),
                "ended_by_sleep": reasons.count("GAP") / max(1, len(reasons)),
            }
        )
    return pd.DataFrame(lines)


def session_table(histories: Mapping[str, NodeHistory]) -> pd.DataFrame:
    """Idle sessions by the local time and weekday at which they started."""
    parts = []
    for history in histories.values():
        starts = history.session_start
        if len(starts) == 0:
            continue
        nearest = np.searchsorted(history.columns["ts"], starts, side="right") - 1
        local = starts + history.columns["tz_offset_min"][nearest] * 60
        parts.append(
            pd.DataFrame(
                {
                    "weekday": (local // DAY_SEC + 3).astype(int) % 7,
                    "hour": (local % DAY_SEC // 3600).astype(int),
                    "minutes": (history.session_end - starts) / 60,
                }
            )
        )
    return pd.concat(parts, ignore_index=True)


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Summarise usage logs before training on them.")
    add_data_arguments(parser)
    parser.add_argument("--out", type=Path, default=Path("experiments/results/usage"))
    args = parser.parse_args(argv)
    histories = histories_from_arguments(args)
    sessions = session_table(histories)

    def by(column: str, names: Sequence[str]) -> pd.DataFrame:
        table = sessions.groupby(column)["minutes"].agg(["size", "median", "mean"]).reset_index()
        table[column] = [names[i] for i in table[column]]
        return table.rename(columns={"size": "sessions", "median": "median_min", "mean": "mean_min"})

    lines = ["# Laptop usage\n"]
    if any(h.is_synthetic for h in histories.values()):
        lines.append(SYNTHETIC_WARNING)
    lines += [
        "`logged` is the share of time with samples (the rest: off, asleep, or logger not running). "
        "`available` is the share of time in which a job could have run.\n",
        markdown_table(laptop_table(histories), digits=2),
        "## Idle sessions by weekday\n",
        markdown_table(by("weekday", WEEKDAYS), digits=1),
        "## Idle sessions by the hour they started\n",
        markdown_table(by("hour", [f"{h:02d}:00" for h in range(24)]), digits=1),
    ]
    args.out.mkdir(parents=True, exist_ok=True)
    report = args.out / "report.md"
    report.write_text("\n".join(lines), encoding="utf-8")
    print(report)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
