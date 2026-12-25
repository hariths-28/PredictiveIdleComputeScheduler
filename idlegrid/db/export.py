"""Export tables for analysis: `python -m idlegrid.db.export usage --from 2026-12-01 --to 2027-01-01 --out usage.csv`.

A .parquet file name writes Parquet (needs pandas and pyarrow); anything else writes CSV.
"""

from __future__ import annotations

import argparse
import csv
import json
import sys
from collections.abc import Iterator, Sequence
from datetime import UTC, datetime
from pathlib import Path

from sqlalchemy import Connection, text

from idlegrid.common.timeutil import from_db, iso_utc, to_db
from idlegrid.db.engine import DatabaseUnavailable, get_engine
from idlegrid.db.repositories import usage

# Table exported and the column that places a row in time.
TABLES = {
    "attempts": ("job_attempts", "assigned_at"),
    "jobs": ("jobs", "created_at"),
    "events": ("node_status_events", "at"),
}


class Pseudonyms:
    """Replaces node IDs by N1, N2, ... in order of first appearance."""

    def __init__(self) -> None:
        self.mapping: dict[str, str] = {}

    def __call__(self, node_id: str) -> str:
        return self.mapping.setdefault(node_id, f"N{len(self.mapping) + 1}")


def usage_rows(conn: Connection, start: float, end: float) -> Iterator[dict]:
    """Rows exactly as in the laptops' CSV files (PRD Appendix D)."""
    for samples in usage.iter_range(conn, start, end):
        for sample in samples:
            row = sample.model_dump(mode="json")
            row["ts_utc"] = iso_utc(sample.ts_utc)
            row["job_running"] = int(sample.job_running)
            row["on_ac_power"] = None if sample.on_ac_power is None else int(sample.on_ac_power)
            yield row


def table_rows(conn: Connection, what: str, start: float, end: float) -> Iterator[dict]:
    table, time_column = TABLES[what]
    rows = conn.execute(
        text(
            f"SELECT * FROM {table} WHERE {time_column} >= :start AND {time_column} < :end ORDER BY {time_column}"
        ),
        {"start": to_db(start), "end": to_db(end)},
    ).mappings()
    for row in rows:
        yield {k: iso_utc(from_db(v)) if isinstance(v, datetime) else v for k, v in row.items()}


def write_rows(rows: Iterator[dict], out: Path) -> int:
    out.parent.mkdir(parents=True, exist_ok=True)
    if out.suffix == ".parquet":
        import pandas as pd

        frame = pd.DataFrame(list(rows))
        frame.to_parquet(out, index=False)
        return len(frame)
    count = 0
    with open(out, "w", newline="", encoding="utf-8") as f:
        writer = None
        for count, row in enumerate(rows, 1):
            if writer is None:
                writer = csv.DictWriter(f, fieldnames=list(row), lineterminator="\n")
                writer.writeheader()
            writer.writerow(row)
    return count


def _day(value: str) -> float:
    return datetime.fromisoformat(value).replace(tzinfo=UTC).timestamp()


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m idlegrid.db.export", description=__doc__)
    parser.add_argument("what", choices=["usage", *TABLES])
    parser.add_argument("--from", dest="start", type=_day, required=True, help="first day (UTC), YYYY-MM-DD")
    parser.add_argument("--to", dest="end", type=_day, required=True, help="day after the last one (UTC)")
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--pseudonymise", action="store_true", help="replace node IDs by N1, N2, ...")
    args = parser.parse_args(argv)

    pseudonyms = Pseudonyms()
    try:
        with get_engine().connect() as conn:
            source = usage_rows if args.what == "usage" else lambda *a: table_rows(a[0], args.what, *a[1:])
            rows = source(conn, args.start, args.end)
            if args.pseudonymise:
                rows = (r | {"node_id": pseudonyms(r["node_id"])} if "node_id" in r else r for r in rows)
            count = write_rows(rows, args.out)
    except DatabaseUnavailable as exc:
        print(exc, file=sys.stderr)
        return 1
    print(f"Wrote {count} rows to {args.out}")
    if args.pseudonymise:
        mapping = args.out.with_name(args.out.stem + ".mapping.json")
        mapping.write_text(json.dumps(pseudonyms.mapping, indent=2), encoding="utf-8")
        print(f"Real node IDs are in {mapping}. Keep that file private.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
