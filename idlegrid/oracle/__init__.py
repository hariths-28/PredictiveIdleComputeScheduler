"""ML Oracle: idle-window prediction (PRD section 10.4)."""

from idlegrid.oracle.availability import (
    IDLE_THRESHOLD_SEC,
    MAX_GAP_SEC,
    SAMPLE_INTERVAL_SEC,
    EndReason,
    Session,
    elapsed_idle,
    is_available,
    sessionize,
)

__all__ = [
    "IDLE_THRESHOLD_SEC",
    "MAX_GAP_SEC",
    "SAMPLE_INTERVAL_SEC",
    "EndReason",
    "Session",
    "elapsed_idle",
    "is_available",
    "sessionize",
]
