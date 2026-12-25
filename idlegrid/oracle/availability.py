"""Single source of truth for node availability and sessionization.

PRD §10.4.4.
Shared across Oracle, Simulator, Analytics and Agent.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Sequence
from dataclasses import dataclass
from enum import Enum

from idlegrid.common.models import HostState, InputDetection, UsageSample

IDLE_THRESHOLD_SEC: float = 120.0  # Must equal agent idle_threshold_sec
SAMPLE_INTERVAL_SEC: float = 15.0
MAX_GAP_SEC: float = 45.0  # > 3 missed samples = agent off / laptop asleep


class EndReason(str, Enum):
    """Reason an idle availability session ended."""

    ACTIVE = "ACTIVE"
    BUSY = "BUSY"
    UNPLUGGED = "UNPLUGGED"
    GAP = "GAP"
    CENSORED = "CENSORED"


@dataclass(frozen=True)
class Session:
    """A contiguous interval during which a node is available for jobs."""

    node_id: str
    start: float
    end: float
    end_reason: EndReason

    @property
    def duration_sec(self) -> float:
        """Duration of the session in seconds."""
        return max(0.0, self.end - self.start)


def is_available(s: UsageSample, require_ac: bool = True) -> bool:
    """Determine whether a single usage sample represents an available node.

    An available sample must:
    1. Have host_state == IDLE
    2. Be on AC power (if require_ac is True; None / desktop counts as AC)
    3. Have valid input detection (input_precision != NONE)
    """
    if s.host_state != HostState.IDLE:
        return False

    if require_ac and s.on_ac_power is False:
        return False

    return s.input_precision != InputDetection.NONE


def _compute_session_start(
    first: UsageSample,
    prev_sample: UsageSample | None,
    prev_session_end: float | None,
) -> float:
    """Compute the clipped start timestamp for a new availability session."""
    if first.user_inactivity_sec is None:
        calc_start = first.ts_utc
    else:
        offset = max(0.0, first.user_inactivity_sec - IDLE_THRESHOLD_SEC)
        calc_start = first.ts_utc - offset

    # (a) Clip to previous sample if within MAX_GAP_SEC; otherwise to first.ts_utc
    if prev_sample is not None and (first.ts_utc - prev_sample.ts_utc) <= MAX_GAP_SEC:
        calc_start = max(calc_start, prev_sample.ts_utc)
    else:
        calc_start = max(calc_start, first.ts_utc)

    # (b) Never overlap with the previous session of the same node
    if prev_session_end is not None:
        calc_start = max(calc_start, prev_session_end)

    return calc_start


def sessionize(
    samples: Sequence[UsageSample],
    require_ac: bool = True,
) -> list[Session]:
    """Group available samples into maximal runs with consecutive gaps <= MAX_GAP_SEC.

    Semantics per PRD §10.4.4:
    - start = first.ts - (first.user_inactivity_sec - IDLE_THRESHOLD_SEC), clipped to
      >= previous sample's ts if within MAX_GAP_SEC (else first.ts), and >= previous
      session's end for the same node. If user_inactivity_sec is None, start = first.ts.
    - end:
      - next sample within MAX_GAP_SEC and host_state == ACTIVE:
        end = max(start, next.ts - (next.user_inactivity_sec or 0.0)), end_reason = ACTIVE
      - next sample within MAX_GAP_SEC and unavailable otherwise:
        end = next.ts, end_reason = UNPLUGGED (if require_ac and on_ac_power is False) else BUSY
      - gap > MAX_GAP_SEC:
        end = last.ts + SAMPLE_INTERVAL_SEC, end_reason = GAP
      - end of data:
        end = last.ts + SAMPLE_INTERVAL_SEC, end_reason = CENSORED
    """
    if not samples:
        return []

    by_node: dict[str, list[UsageSample]] = defaultdict(list)
    for s in samples:
        by_node[s.node_id].append(s)

    all_sessions: list[Session] = []

    for node_id in sorted(by_node):
        node_samples = sorted(by_node[node_id], key=lambda x: x.ts_utc)

        current_start: float | None = None
        last_avail: UsageSample | None = None
        prev_sample: UsageSample | None = None
        prev_session_end: float | None = None

        for s in node_samples:
            s_avail = is_available(s, require_ac=require_ac)

            if current_start is not None:
                assert last_avail is not None
                assert prev_sample is not None
                gap = s.ts_utc - prev_sample.ts_utc

                if gap > MAX_GAP_SEC:
                    end = last_avail.ts_utc + SAMPLE_INTERVAL_SEC
                    if end > current_start:
                        all_sessions.append(
                            Session(
                                node_id=node_id,
                                start=current_start,
                                end=end,
                                end_reason=EndReason.GAP,
                            )
                        )
                        prev_session_end = end
                    current_start = None
                    last_avail = None
                    # Fall through to check if current sample begins a new session

                elif not s_avail:
                    if s.host_state == HostState.ACTIVE:
                        inact = s.user_inactivity_sec if s.user_inactivity_sec is not None else 0.0
                        end = max(current_start, s.ts_utc - inact)
                        end_reason = EndReason.ACTIVE
                    elif require_ac and s.on_ac_power is False:
                        end = max(current_start, s.ts_utc)
                        end_reason = EndReason.UNPLUGGED
                    else:
                        end = max(current_start, s.ts_utc)
                        end_reason = EndReason.BUSY

                    if end > current_start:
                        all_sessions.append(
                            Session(
                                node_id=node_id,
                                start=current_start,
                                end=end,
                                end_reason=end_reason,
                            )
                        )
                        prev_session_end = end
                    current_start = None
                    last_avail = None
                    prev_sample = s
                    continue

                else:
                    last_avail = s
                    prev_sample = s
                    continue

            if s_avail:
                current_start = _compute_session_start(s, prev_sample, prev_session_end)
                last_avail = s

            prev_sample = s

        if current_start is not None and last_avail is not None:
            end = last_avail.ts_utc + SAMPLE_INTERVAL_SEC
            if end > current_start:
                all_sessions.append(
                    Session(
                        node_id=node_id,
                        start=current_start,
                        end=end,
                        end_reason=EndReason.CENSORED,
                    )
                )

    return all_sessions


def elapsed_idle(available_since: float, now: float) -> float:
    """Calculate elapsed idle duration in seconds, clamped to >= 0."""
    return max(0.0, now - available_since)
