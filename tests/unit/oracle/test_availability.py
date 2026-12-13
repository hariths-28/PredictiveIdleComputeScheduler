"""Unit tests for availability definition and sessionizer.

PRD §10.4.4, §10.4.11.
"""

from __future__ import annotations

import random
from collections import defaultdict

from idlegrid.common.models import HostState, InputDetection, UsageSample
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


def make_sample(
    ts_utc: float,
    node_id: str = "node-1",
    host_state: HostState = HostState.IDLE,
    user_inactivity_sec: float | None = 120.0,
    on_ac_power: bool | None = True,
    input_precision: InputDetection = InputDetection.PRECISE,
    cpu_percent: float = 5.0,
    ram_percent: float = 30.0,
) -> UsageSample:
    return UsageSample(
        ts_utc=ts_utc,
        tz_offset_min=330,
        node_id=node_id,
        cpu_percent=cpu_percent,
        host_cpu_percent=cpu_percent,
        ram_percent=ram_percent,
        user_inactivity_sec=user_inactivity_sec,
        input_method="macos_quartz",
        input_precision=input_precision,
        host_state=host_state,
        on_ac_power=on_ac_power,
        battery_percent=90.0 if on_ac_power else (50.0 if on_ac_power is False else None),
        job_running=False,
        agent_version="0.1.0",
    )


def _assert_session_invariants(sessions: list[Session]) -> None:
    by_node: dict[str, list[Session]] = defaultdict(list)
    for sess in sessions:
        assert sess.start < sess.end, f"Session must have start < end: {sess}"
        assert sess.duration_sec == sess.end - sess.start
        by_node[sess.node_id].append(sess)

    for node_id, node_sessions in by_node.items():
        starts = [s.start for s in node_sessions]
        assert starts == sorted(starts), f"Sessions not sorted for {node_id}"
        for prev, curr in zip(node_sessions, node_sessions[1:]):
            assert prev.end <= curr.start, f"Overlapping sessions for {node_id}: {prev} vs {curr}"


def test_constants() -> None:
    assert IDLE_THRESHOLD_SEC == 120.0
    assert SAMPLE_INTERVAL_SEC == 15.0
    assert MAX_GAP_SEC == 45.0


def test_is_available() -> None:
    s = make_sample(1000.0)
    assert is_available(s) is True

    assert is_available(make_sample(1000.0, host_state=HostState.ACTIVE)) is False
    assert is_available(make_sample(1000.0, host_state=HostState.BUSY)) is False
    assert is_available(make_sample(1000.0, host_state=HostState.UNKNOWN)) is False

    assert is_available(make_sample(1000.0, on_ac_power=False), require_ac=True) is False
    assert is_available(make_sample(1000.0, on_ac_power=False), require_ac=False) is True
    assert is_available(make_sample(1000.0, on_ac_power=None), require_ac=True) is True

    assert is_available(make_sample(1000.0, input_precision=InputDetection.NONE)) is False
    assert is_available(make_sample(1000.0, input_precision=InputDetection.COARSE)) is True


def test_sessionize_empty() -> None:
    assert sessionize([]) == []


def test_sessionize_single_sample_censored() -> None:
    s1 = make_sample(1000.0, user_inactivity_sec=120.0)
    sessions = sessionize([s1])
    assert len(sessions) == 1
    sess = sessions[0]
    assert sess.node_id == "node-1"
    assert sess.start == 1000.0
    assert sess.end == 1000.0 + SAMPLE_INTERVAL_SEC
    assert sess.end_reason == EndReason.CENSORED
    _assert_session_invariants(sessions)


def test_sessionize_active_end_with_exact_moment_correction() -> None:
    s1 = make_sample(1000.0, user_inactivity_sec=120.0)
    s2 = make_sample(1015.0, user_inactivity_sec=135.0)
    s3 = make_sample(1030.0, user_inactivity_sec=150.0)
    s_active = make_sample(1045.0, host_state=HostState.ACTIVE, user_inactivity_sec=5.0)

    sessions = sessionize([s1, s2, s3, s_active])
    assert len(sessions) == 1
    sess = sessions[0]
    assert sess.start == 1000.0
    assert sess.end == 1040.0
    assert sess.end_reason == EndReason.ACTIVE
    _assert_session_invariants(sessions)


def test_sessionize_start_calculation_with_excess_inactivity() -> None:
    s_prev = make_sample(900.0, host_state=HostState.ACTIVE, user_inactivity_sec=2.0)
    s1 = make_sample(930.0, user_inactivity_sec=140.0)  # gap=30 <= 45; start = 930 - 20 = 910 >= 900
    s2 = make_sample(945.0, user_inactivity_sec=155.0)

    sessions = sessionize([s_prev, s1, s2])
    assert len(sessions) == 1
    sess = sessions[0]
    assert sess.start == 910.0
    assert sess.end == 960.0
    assert sess.end_reason == EndReason.CENSORED
    _assert_session_invariants(sessions)


def test_sessionize_start_clipped_to_previous_sample() -> None:
    s_prev = make_sample(970.0, host_state=HostState.ACTIVE, user_inactivity_sec=2.0)
    s1 = make_sample(1000.0, user_inactivity_sec=200.0)  # gap=30 <= 45; 920 < 970 -> clipped to 970

    sessions = sessionize([s_prev, s1])
    assert len(sessions) == 1
    sess = sessions[0]
    assert sess.start == 970.0
    _assert_session_invariants(sessions)


def test_sessionize_unplugged_end() -> None:
    s1 = make_sample(1000.0, on_ac_power=True)
    s2 = make_sample(1015.0, on_ac_power=False)

    sessions = sessionize([s1, s2], require_ac=True)
    assert len(sessions) == 1
    sess = sessions[0]
    assert sess.end == 1015.0
    assert sess.end_reason == EndReason.UNPLUGGED
    _assert_session_invariants(sessions)


def test_sessionize_require_ac_false_keeps_battery_session() -> None:
    s1 = make_sample(1000.0, on_ac_power=True)
    s2 = make_sample(1015.0, on_ac_power=False)

    sessions = sessionize([s1, s2], require_ac=False)
    assert len(sessions) == 1
    sess = sessions[0]
    assert sess.start == 1000.0
    assert sess.end == 1030.0
    assert sess.end_reason == EndReason.CENSORED
    _assert_session_invariants(sessions)


def test_sessionize_busy_end() -> None:
    s1 = make_sample(1000.0, host_state=HostState.IDLE)
    s2 = make_sample(1015.0, host_state=HostState.BUSY)

    sessions = sessionize([s1, s2])
    assert len(sessions) == 1
    sess = sessions[0]
    assert sess.end == 1015.0
    assert sess.end_reason == EndReason.BUSY
    _assert_session_invariants(sessions)


def test_sessionize_gap_end() -> None:
    s1 = make_sample(1000.0)
    s2 = make_sample(1015.0)
    s3 = make_sample(1070.0)

    sessions = sessionize([s1, s2, s3])
    assert len(sessions) == 2
    sess1, sess2 = sessions
    assert sess1.end == 1015.0 + SAMPLE_INTERVAL_SEC
    assert sess1.end_reason == EndReason.GAP
    assert sess2.start == 1070.0
    assert sess2.end_reason == EndReason.CENSORED
    _assert_session_invariants(sessions)


def test_sessionize_overlap_regression_after_gap() -> None:
    """Regression: after a gap, start must clip to first.ts, never to pre-gap sample."""
    s1 = make_sample(0.0, user_inactivity_sec=120.0)
    s2 = make_sample(15.0, user_inactivity_sec=135.0)
    s3 = make_sample(1000.0, user_inactivity_sec=1135.0)

    sessions = sessionize([s1, s2, s3])
    assert len(sessions) == 2
    assert sessions[0] == Session(node_id="node-1", start=0.0, end=30.0, end_reason=EndReason.GAP)
    assert sessions[1] == Session(node_id="node-1", start=1000.0, end=1015.0, end_reason=EndReason.CENSORED)
    _assert_session_invariants(sessions)


def test_sessionize_none_inactivity() -> None:
    s1 = make_sample(1000.0, user_inactivity_sec=None)
    s2 = make_sample(1015.0, user_inactivity_sec=135.0)
    s3 = make_sample(1030.0, host_state=HostState.ACTIVE, user_inactivity_sec=None)

    sessions = sessionize([s1, s2, s3])
    assert len(sessions) == 1
    assert sessions[0].start == 1000.0
    assert sessions[0].end == 1030.0
    assert sessions[0].end_reason == EndReason.ACTIVE
    _assert_session_invariants(sessions)


def test_sessionize_multiple_nodes_interleaved() -> None:
    samples = [
        make_sample(1015.0, node_id="node-B", user_inactivity_sec=135.0),
        make_sample(1000.0, node_id="node-A", user_inactivity_sec=120.0),
        make_sample(1030.0, node_id="node-A", host_state=HostState.ACTIVE, user_inactivity_sec=3.0),
        make_sample(1000.0, node_id="node-B", user_inactivity_sec=120.0),
        make_sample(1015.0, node_id="node-A", user_inactivity_sec=135.0),
    ]
    sessions = sessionize(samples)
    assert len(sessions) == 2
    by_node = {s.node_id: s for s in sessions}
    assert by_node["node-A"] == Session(
        node_id="node-A", start=1000.0, end=1027.0, end_reason=EndReason.ACTIVE
    )
    assert by_node["node-B"] == Session(
        node_id="node-B", start=1000.0, end=1030.0, end_reason=EndReason.CENSORED
    )
    _assert_session_invariants(sessions)


def test_sessionize_property_random_sequences() -> None:
    """Property check over 200 seeded random sequences: sorted, start < end, non-overlapping."""
    rng = random.Random(2026)
    states = [HostState.IDLE, HostState.ACTIVE, HostState.BUSY, HostState.UNKNOWN]
    precisions = [InputDetection.PRECISE, InputDetection.COARSE, InputDetection.NONE]

    for seed_idx in range(200):
        samples: list[UsageSample] = []
        ts = 1_700_000_000.0
        n_samples = rng.randint(1, 40)
        for _ in range(n_samples):
            ts += rng.choice([15.0, 15.0, 15.0, 30.0, 60.0, 120.0])
            node_id = f"node-{rng.randint(1, 3)}"
            state = rng.choice(states)
            inact = None if rng.random() < 0.05 else rng.uniform(0.0, 500.0)
            on_ac = rng.choice([True, False, None])
            prec = rng.choice(precisions)
            samples.append(
                make_sample(
                    ts_utc=ts,
                    node_id=node_id,
                    host_state=state,
                    user_inactivity_sec=inact,
                    on_ac_power=on_ac,
                    input_precision=prec,
                )
            )
        rng.shuffle(samples)
        sessions = sessionize(samples, require_ac=bool(seed_idx % 2))
        _assert_session_invariants(sessions)


def test_elapsed_idle() -> None:
    assert elapsed_idle(100.0, 150.0) == 50.0
    assert elapsed_idle(100.0, 90.0) == 0.0
