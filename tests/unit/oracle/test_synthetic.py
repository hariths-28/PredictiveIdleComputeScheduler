"""Unit tests for session-based synthetic trace generator and Appendix D CSV compliance.

PRD §10.4.3, Appendix D.
"""

from __future__ import annotations

import statistics
import subprocess
import sys
import time
from collections import Counter, defaultdict
from pathlib import Path

import pytest

from idlegrid.common.models import HostState, UsageSample
from idlegrid.oracle.availability import IDLE_THRESHOLD_SEC, EndReason, sessionize
from idlegrid.oracle.synthetic import (
    APPENDIX_D_HEADER,
    format_iso_utc,
    generate_usage,
    main as synthetic_main,
    parse_iso_utc,
    read_usage_csv,
    write_usage_csv,
)


def test_iso_utc_formatting_roundtrip() -> None:
    ts = 1728984615.123
    iso_str = format_iso_utc(ts)
    assert iso_str == "2024-10-15T09:30:15.123Z"
    assert abs(parse_iso_utc(iso_str) - ts) < 0.001


def test_generate_usage_deterministic_and_no_future() -> None:
    end_ts = 1_760_000_000.0
    node_ids = ["node-000000000001", "node-000000000002"]

    s1 = generate_usage(node_ids=node_ids, days=1.0, seed=7, end=end_ts)
    s2 = generate_usage(node_ids=node_ids, days=1.0, seed=7, end=end_ts)
    assert s1 == s2
    assert len(s1) > 0
    assert max(s.ts_utc for s in s1) <= end_ts

    # Default end uses current UTC time (no future dates)
    now_before = time.time()
    s_now = generate_usage(node_ids=["node-000000000001"], days=1.0, seed=9)
    assert max(s.ts_utc for s in s_now) <= time.time()
    assert min(s.ts_utc for s in s_now) >= now_before - 86400.0 - 15.0


def test_csv_format_encodings_and_roundtrip(tmp_path: Path) -> None:
    node_ids = [f"node-{i:012x}" for i in range(5)]
    samples = generate_usage(node_ids=node_ids, days=0.5, seed=42, end=1_760_000_000.0)
    csv_path = tmp_path / "usage.csv"

    write_usage_csv(samples, csv_path)
    raw_bytes = csv_path.read_bytes()
    assert b"\r" not in raw_bytes, "CSV must use LF (\\n), never CRLF (\\r\\n)"

    lines = raw_bytes.decode("utf-8").splitlines()
    assert lines[0].split(",") == APPENDIX_D_HEADER

    reloaded = read_usage_csv(csv_path)
    assert reloaded == samples


def test_synthetic_realism_7_days_5_nodes() -> None:
    node_ids = [f"node-{i:012x}" for i in range(1, 6)]
    days = 7.0
    samples = generate_usage(node_ids=node_ids, days=days, seed=1, end=1_760_000_000.0)
    assert len(samples) > 0

    # Idle fraction between 30% and 80%
    idle_count = sum(1 for s in samples if s.host_state == HostState.IDLE)
    idle_fraction = idle_count / len(samples)
    assert 0.30 <= idle_fraction <= 0.80, f"Unrealistic idle fraction: {idle_fraction:.3f}"

    # Every BUSY row must have user_inactivity_sec >= IDLE_THRESHOLD_SEC (ACTIVE wins rule)
    for s in samples:
        if s.host_state == HostState.BUSY:
            assert s.user_inactivity_sec is not None and s.user_inactivity_sec >= IDLE_THRESHOLD_SEC

    # Sessionize realism checks
    sessions = sessionize(samples)
    assert len(sessions) > 0
    durations = [sess.duration_sec for sess in sessions]
    median_len = statistics.median(durations)
    assert median_len >= 600.0, f"Median idle session too short: {median_len:.1f}s"

    reasons = Counter(sess.end_reason for sess in sessions)
    assert reasons[EndReason.GAP] >= 1, "Expected at least one GAP session end"
    assert reasons[EndReason.ACTIVE] >= 1, "Expected at least one ACTIVE session end"

    # Fewer than 10 power changes per node-day
    by_node: dict[str, list[UsageSample]] = defaultdict(list)
    for s in samples:
        by_node[s.node_id].append(s)

    for node_id, node_samples in by_node.items():
        node_samples.sort(key=lambda x: x.ts_utc)
        changes = sum(1 for a, b in zip(node_samples, node_samples[1:]) if a.on_ac_power != b.on_ac_power)
        changes_per_day = changes / days
        assert changes_per_day < 10.0, f"Too many power changes for {node_id}: {changes_per_day:.2f}/day"


def test_cli_generates_daily_csvs(tmp_path: Path) -> None:
    exit_code = synthetic_main(["--nodes", "5", "--days", "2", "--seed", "1", "--out", str(tmp_path)])
    assert exit_code == 0
    csv_files = list(tmp_path.glob("*/*.csv"))
    assert len(csv_files) >= 5
    for f in csv_files:
        assert b"\r" not in f.read_bytes()
        assert len(read_usage_csv(f)) > 0


def test_validate_usage_csv_script_if_present(tmp_path: Path) -> None:
    repo_root = Path(__file__).resolve().parents[3]
    validator = repo_root / "scripts" / "validate_usage_csv.py"
    if not validator.exists():
        pytest.skip("scripts/validate_usage_csv.py is not present in this repo")

    samples = generate_usage(node_ids=["node-000000000001"], days=0.25, seed=1, end=1_760_000_000.0)
    csv_path = tmp_path / "2025-10-09.csv"
    write_usage_csv(samples, csv_path)
    proc = subprocess.run(
        [sys.executable, str(validator), str(csv_path)],
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0, f"Validator failed: {proc.stdout}\n{proc.stderr}"
