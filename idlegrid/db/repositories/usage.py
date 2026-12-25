"""Usage samples: the training data for the idle-time predictor."""

from __future__ import annotations

import time
from collections.abc import Iterator

from sqlalchemy import Connection, bindparam, text

from idlegrid.common.models import UsageSample
from idlegrid.common.timeutil import from_db, to_db

INSERT_CHUNK = 1000
COLUMNS = list(UsageSample.model_fields)
FLOAT_COLUMNS = {"cpu_percent", "host_cpu_percent", "ram_percent", "user_inactivity_sec", "battery_percent"}
# MySQL prints FLOAT columns with 6 digits, which would turn 123456.7 s into 123457. Read them as DOUBLE.
SELECT_COLUMNS = ", ".join(
    f"ROUND(CAST({c} AS DOUBLE), 2) AS {c}" if c in FLOAT_COLUMNS else c for c in COLUMNS
)


def insert_batch_ignore(conn: Connection, node_id: str, samples: list[UsageSample]) -> tuple[int, int]:
    """Stores samples for one laptop and returns (accepted, duplicates). Safe to repeat."""
    received_at = to_db(time.time())
    sql = text(
        f"INSERT IGNORE INTO usage_samples ({', '.join(COLUMNS)}, received_at)"
        f" VALUES ({', '.join(':' + c for c in COLUMNS)}, :received_at)"
    )
    accepted = 0
    for start in range(0, len(samples), INSERT_CHUNK):
        rows = [
            s.model_dump(mode="json")
            | {"node_id": node_id, "ts_utc": to_db(s.ts_utc), "received_at": received_at}
            for s in samples[start : start + INSERT_CHUNK]
        ]
        accepted += conn.execute(sql, rows).rowcount
    return accepted, len(samples) - accepted


def _to_sample(row) -> UsageSample:
    return UsageSample.model_validate(dict(row) | {"ts_utc": from_db(row["ts_utc"])})


def recent(conn: Connection, node_id: str, since: float) -> list[UsageSample]:
    """One laptop's samples since a moment, oldest first."""
    rows = conn.execute(
        text(
            f"SELECT {SELECT_COLUMNS} FROM usage_samples"
            " WHERE node_id = :node_id AND ts_utc >= :since ORDER BY ts_utc"
        ),
        {"node_id": node_id, "since": to_db(since)},
    ).mappings()
    return [_to_sample(row) for row in rows]


def iter_range(
    conn: Connection, start: float, end: float, node_ids: list[str] | None = None, chunk: int = 50_000
) -> Iterator[list[UsageSample]]:
    """All samples with start <= time < end, in chunks, ordered by time and then laptop."""
    sql = f"SELECT {SELECT_COLUMNS} FROM usage_samples WHERE ts_utc >= :start AND ts_utc < :end"
    params: dict = {"start": to_db(start), "end": to_db(end)}
    binds = []
    if node_ids is not None:
        sql += " AND node_id IN :node_ids"
        params["node_ids"] = node_ids
        binds.append(bindparam("node_ids", expanding=True))
    query = text(sql + " ORDER BY ts_utc, node_id").bindparams(*binds)
    result = conn.execution_options(stream_results=True).execute(query, params).mappings()
    while rows := result.fetchmany(chunk):
        yield [_to_sample(row) for row in rows]
