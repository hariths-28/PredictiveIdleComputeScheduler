"""The one place that converts between epoch seconds (Python, API) and DATETIME(3) UTC (MySQL)."""

from __future__ import annotations

from datetime import UTC, datetime


def to_db(epoch: float | None) -> datetime | None:
    """Epoch seconds to the naive UTC datetime MySQL stores."""
    return None if epoch is None else datetime.fromtimestamp(epoch, UTC).replace(tzinfo=None)


def from_db(value: datetime | None) -> float | None:
    """A naive UTC datetime from MySQL back to epoch seconds."""
    return None if value is None else value.replace(tzinfo=UTC).timestamp()


def iso_utc(epoch: float) -> str:
    """ISO 8601 UTC with milliseconds and `Z`, as in the usage CSV (PRD Appendix D)."""
    return datetime.fromtimestamp(epoch, UTC).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def parse_iso_utc(text: str) -> float:
    return datetime.fromisoformat(text.replace("Z", "+00:00")).timestamp()
