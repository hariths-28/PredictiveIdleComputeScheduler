"""Session-based synthetic usage generator for tests (PRD §10.4.3, Appendix D).

Simulates realistic per-node laptop behaviour (ACTIVE, IDLE, OFF/sleep) first,
then derives Appendix D UsageSample rows at 15-second intervals with exact
inactivity progression, power dynamics, and no future timestamps.
"""

from __future__ import annotations

import argparse
import csv
import logging
import random
import time
from collections import defaultdict
from collections.abc import Iterator, Sequence
from datetime import UTC, datetime
from pathlib import Path

from idlegrid.common.models import HostState, InputDetection, UsageSample
from idlegrid.oracle.availability import (
    IDLE_THRESHOLD_SEC,
    MAX_GAP_SEC,
    SAMPLE_INTERVAL_SEC,
)

logger = logging.getLogger(__name__)

# Written into every generated row, so synthetic data can always be told apart from logged data.
SYNTHETIC_VERSION = "synthetic"

APPENDIX_D_HEADER: list[str] = [
    "ts_utc",
    "tz_offset_min",
    "node_id",
    "cpu_percent",
    "host_cpu_percent",
    "ram_percent",
    "user_inactivity_sec",
    "input_method",
    "input_precision",
    "host_state",
    "on_ac_power",
    "battery_percent",
    "job_running",
    "agent_version",
]

_INPUT_PROFILES: list[tuple[str, InputDetection]] = [
    ("win32_getlastinputinfo", InputDetection.PRECISE),
    ("macos_quartz", InputDetection.PRECISE),
    ("x11_xss", InputDetection.PRECISE),
    ("gnome_mutter_dbus", InputDetection.PRECISE),
    ("logind", InputDetection.COARSE),
]


def format_iso_utc(ts: float) -> str:
    """Format an epoch UTC timestamp as ISO 8601 with milliseconds and 'Z'."""
    total_ms = round(ts * 1000)
    sec, ms = divmod(total_ms, 1000)
    dt = datetime.fromtimestamp(sec, tz=UTC)
    return f"{dt.strftime('%Y-%m-%dT%H:%M:%S')}.{ms:03d}Z"


def parse_iso_utc(iso_str: str) -> float:
    """Parse an ISO 8601 UTC string (with 'Z') into epoch UTC seconds."""
    text = iso_str.strip()
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    return datetime.fromisoformat(text).timestamp()


def _choose_episode(
    rng: random.Random,
    local_hour: int,
    is_weekend: bool,
    prev_mode: str | None,
    idle_scale: float,
) -> tuple[str, float]:
    """Sample the next behaviour mode ('ACTIVE', 'IDLE', 'OFF') and duration in seconds."""
    if prev_mode == "OFF":
        # Waking from sleep/lid-closed almost always begins with owner interaction
        mode = "ACTIVE"
    else:
        if 0 <= local_hour < 8:
            weights = (0.08, 0.50, 0.42)  # ACTIVE, IDLE, OFF
        elif 10 <= local_hour < 16 and not is_weekend:
            weights = (0.42, 0.45, 0.13)
        elif 19 <= local_hour < 23:
            weights = (0.72, 0.21, 0.07)
        else:
            weights = (0.45, 0.43, 0.12)
        mode = rng.choices(["ACTIVE", "IDLE", "OFF"], weights=weights, k=1)[0]

    if mode == "ACTIVE":
        if 0 <= local_hour < 8:
            dur_min = rng.uniform(5.0, 15.0)
        elif 19 <= local_hour < 23:
            dur_min = rng.uniform(35.0, 110.0)
        else:
            dur_min = rng.uniform(20.0, 60.0)
        return mode, dur_min * 60.0

    if mode == "IDLE":
        if 0 <= local_hour < 8:
            base_min = rng.uniform(45.0, 210.0)
        elif 10 <= local_hour < 16 and not is_weekend:
            base_min = rng.uniform(20.0, 75.0)
        elif 19 <= local_hour < 23:
            base_min = rng.uniform(15.0, 45.0)
        else:
            base_min = rng.uniform(20.0, 75.0)
        # Include lead-in ramp from inactivity < 120 to >= 120
        return mode, IDLE_THRESHOLD_SEC + base_min * 60.0 * idle_scale

    # OFF mode: always exceed MAX_GAP_SEC so real gaps appear in traces
    if 0 <= local_hour < 8:
        dur_min = rng.uniform(60.0, 240.0)
    else:
        dur_min = rng.uniform(15.0, 75.0)
    return "OFF", max(MAX_GAP_SEC + SAMPLE_INTERVAL_SEC * 2, dur_min * 60.0 * idle_scale)


def _simulate_node(
    node_id: str,
    node_idx: int,
    start_ts: float,
    end_ts: float,
    seed: int,
    tz_offset_min: int,
    agent_version: str,
) -> list[UsageSample]:
    """Simulate a single node's behaviour timeline and emit UsageSample rows."""
    rng = random.Random(seed)
    input_method, input_precision = _INPUT_PROFILES[node_idx % len(_INPUT_PROFILES)]
    has_battery = (node_idx % 5) != 3  # One desktop/no-battery node in a 5-node fleet
    idle_scale = rng.uniform(0.75, 1.35)

    # Power state: rare plug/unplug transitions (< 10/day)
    on_ac: bool | None = True if has_battery else None
    battery: float | None = round(rng.uniform(55.0, 95.0), 1) if has_battery else None
    power_cooldown_steps = rng.randint(240, 960)  # 1 to 4 hours before next change

    mode: str | None = None
    mode_until = start_ts - 1.0
    inactivity = rng.uniform(0.0, 10.0)
    busy_burst_left = 0
    recent_host_cpus: list[float] = []

    samples: list[UsageSample] = []
    ts = start_ts

    while ts <= end_ts:
        local_dt = datetime.fromtimestamp(ts + tz_offset_min * 60, tz=UTC)
        local_hour = local_dt.hour
        is_weekend = local_dt.weekday() >= 5

        if ts >= mode_until or mode is None:
            prev_mode = mode
            mode, dur_sec = _choose_episode(rng, local_hour, is_weekend, prev_mode, idle_scale)
            mode_until = ts + dur_sec
            busy_burst_left = 0

            if mode == "ACTIVE":
                inactivity = round(rng.uniform(0.0, 10.0), 1)
            elif mode == "IDLE":
                # Reset to a small recent-input value if coming from OFF or starting fresh
                if prev_mode in (None, "OFF"):
                    inactivity = round(rng.uniform(0.0, 10.0), 1)
                # Coming from ACTIVE: keep existing small inactivity (<120) and climb smoothly by 15s

        # Update battery / AC state gently
        if has_battery:
            assert on_ac is not None and battery is not None
            power_cooldown_steps -= 1
            if not on_ac and battery <= 15.0:
                on_ac = True
                power_cooldown_steps = rng.randint(480, 1440)
            elif power_cooldown_steps <= 0:
                # Night hours favour staying plugged in
                p_ac = 0.92 if (0 <= local_hour < 8) else 0.72
                new_ac = rng.random() < p_ac
                if new_ac != on_ac:
                    on_ac = new_ac
                    power_cooldown_steps = rng.randint(480, 1920)  # 2h to 8h cooldown
                else:
                    power_cooldown_steps = rng.randint(240, 720)

            delta = 0.04 if on_ac else (-0.03 if mode == "IDLE" else -0.07)
            battery = round(min(100.0, max(5.0, battery + delta)), 1)

        if mode == "OFF":
            # Laptop asleep or lid closed: no telemetry samples emitted
            recent_host_cpus.clear()
            ts += SAMPLE_INTERVAL_SEC
            continue

        if mode == "ACTIVE":
            # Periodic owner input resets inactivity; otherwise grows briefly while staying < 120
            if inactivity + SAMPLE_INTERVAL_SEC >= IDLE_THRESHOLD_SEC or rng.random() < 0.45:
                inactivity = round(rng.uniform(0.0, 10.0), 1)
            else:
                inactivity = round(inactivity + SAMPLE_INTERVAL_SEC, 1)
            host_cpu = round(rng.uniform(18.0, 82.0), 1)
            ram_pct = round(rng.uniform(45.0, 82.0), 1)
        else:
            # IDLE behaviour mode: inactivity grows by exactly SAMPLE_INTERVAL_SEC (15s) per step
            inactivity = round(inactivity + SAMPLE_INTERVAL_SEC, 1)
            if busy_burst_left > 0:
                host_cpu = round(rng.uniform(48.0, 78.0), 1)
                busy_burst_left -= 1
            elif inactivity >= IDLE_THRESHOLD_SEC and rng.random() < 0.002:
                busy_burst_left = rng.randint(3, 7)
                host_cpu = round(rng.uniform(48.0, 78.0), 1)
            else:
                host_cpu = round(rng.uniform(2.0, 15.0), 1)
            ram_pct = round(rng.uniform(28.0, 52.0), 1)

        recent_host_cpus.append(host_cpu)
        if len(recent_host_cpus) > 3:
            recent_host_cpus.pop(0)
        mean_cpu = sum(recent_host_cpus) / len(recent_host_cpus)

        # HostState rules per PRD §10.1.5 (ACTIVE wins whenever inactivity < 120)
        if input_precision == InputDetection.NONE:
            host_state = HostState.UNKNOWN
        elif inactivity < IDLE_THRESHOLD_SEC:
            host_state = HostState.ACTIVE
        elif mean_cpu > 40.0 or ram_pct > 92.0:
            host_state = HostState.BUSY
        else:
            host_state = HostState.IDLE

        samples.append(
            UsageSample(
                ts_utc=ts,
                tz_offset_min=tz_offset_min,
                node_id=node_id,
                cpu_percent=host_cpu,
                host_cpu_percent=host_cpu,
                ram_percent=ram_pct,
                user_inactivity_sec=inactivity,
                input_method=input_method,
                input_precision=input_precision,
                host_state=host_state,
                on_ac_power=on_ac,
                battery_percent=battery,
                job_running=False,
                agent_version=agent_version,
            )
        )
        ts += SAMPLE_INTERVAL_SEC

    return samples


def iter_node_usage(
    node_ids: Sequence[str],
    days: float = 7.0,
    seed: int = 1,
    end: float | None = None,
    tz_offset_min: int = 330,
    agent_version: str = SYNTHETIC_VERSION,
) -> Iterator[list[UsageSample]]:
    """Like `generate_usage`, but one laptop at a time, so months of data fit in memory."""
    end_ts = float(int(time.time())) if end is None else float(int(end))
    total_steps = max(0, int((days * 86400.0) / SAMPLE_INTERVAL_SEC))
    start_ts = end_ts - total_steps * SAMPLE_INTERVAL_SEC
    for idx, node_id in enumerate(node_ids):
        yield _simulate_node(
            node_id=node_id,
            node_idx=idx,
            start_ts=start_ts,
            end_ts=end_ts,
            seed=seed * 1009 + idx * 97,
            tz_offset_min=tz_offset_min,
            agent_version=agent_version,
        )


def generate_usage(
    node_ids: Sequence[str],
    days: float = 7.0,
    seed: int = 1,
    end: float | None = None,
    tz_offset_min: int = 330,
    agent_version: str = SYNTHETIC_VERSION,
) -> list[UsageSample]:
    """Generate deterministic, session-based synthetic UsageSample rows for tests.

    Args:
        node_ids: Node identifiers (e.g. 'node-' + 12 hex chars).
        days: Number of days of history to simulate ending at `end`.
        seed: Random seed for deterministic generation.
        end: End epoch timestamp (UTC). Defaults to current UTC time rounded down
            to integer seconds so no future timestamps are emitted.
        tz_offset_min: Local timezone offset from UTC in minutes (IST = 330).
        agent_version: Agent version string recorded on each row.

    Returns:
        Chronologically sorted list of UsageSample across all requested nodes.
    """
    all_samples: list[UsageSample] = []
    for node_samples in iter_node_usage(node_ids, days, seed, end, tz_offset_min, agent_version):
        all_samples.extend(node_samples)

    all_samples.sort(key=lambda s: (s.ts_utc, s.node_id))
    logger.debug("Generated %d synthetic samples across %d nodes", len(all_samples), len(node_ids))
    return all_samples


def samples_to_csv_rows(samples: Sequence[UsageSample]) -> list[dict[str, str]]:
    """Convert UsageSample models into Appendix D CSV row dictionaries."""
    rows: list[dict[str, str]] = []
    for s in samples:
        on_ac_str = "" if s.on_ac_power is None else ("1" if s.on_ac_power else "0")
        batt_str = "" if s.battery_percent is None else f"{s.battery_percent:.1f}"
        inact_str = "" if s.user_inactivity_sec is None else f"{s.user_inactivity_sec:.1f}"

        rows.append(
            {
                "ts_utc": format_iso_utc(s.ts_utc),
                "tz_offset_min": str(s.tz_offset_min),
                "node_id": s.node_id,
                "cpu_percent": f"{s.cpu_percent:.1f}",
                "host_cpu_percent": f"{s.host_cpu_percent:.1f}",
                "ram_percent": f"{s.ram_percent:.1f}",
                "user_inactivity_sec": inact_str,
                "input_method": s.input_method,
                "input_precision": s.input_precision.value,
                "host_state": s.host_state.value,
                "on_ac_power": on_ac_str,
                "battery_percent": batt_str,
                "job_running": "1" if s.job_running else "0",
                "agent_version": s.agent_version,
            }
        )
    return rows


def write_usage_csv(samples: Sequence[UsageSample], path: Path | str) -> Path:
    """Write usage samples to an Appendix D CSV file with LF ('\\n') line endings."""
    dest = Path(path)
    dest.parent.mkdir(parents=True, exist_ok=True)
    rows = samples_to_csv_rows(samples)
    with dest.open("w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=APPENDIX_D_HEADER, lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)
    return dest


def read_usage_csv(path: Path | str) -> list[UsageSample]:
    """Parse an Appendix D CSV file back into UsageSample models."""
    src = Path(path)
    samples: list[UsageSample] = []
    with src.open("r", newline="", encoding="utf-8") as f:
        reader = csv.DictReader(f)
        for row in reader:
            on_ac: bool | None = None
            if row["on_ac_power"] == "1":
                on_ac = True
            elif row["on_ac_power"] == "0":
                on_ac = False

            batt = float(row["battery_percent"]) if row["battery_percent"] != "" else None
            inact = float(row["user_inactivity_sec"]) if row["user_inactivity_sec"] != "" else None

            samples.append(
                UsageSample(
                    ts_utc=parse_iso_utc(row["ts_utc"]),
                    tz_offset_min=int(row["tz_offset_min"]),
                    node_id=row["node_id"],
                    cpu_percent=float(row["cpu_percent"]),
                    host_cpu_percent=float(row["host_cpu_percent"]),
                    ram_percent=float(row["ram_percent"]),
                    user_inactivity_sec=inact,
                    input_method=row["input_method"],
                    input_precision=InputDetection(row["input_precision"]),
                    host_state=HostState(row["host_state"]),
                    on_ac_power=on_ac,
                    battery_percent=batt,
                    job_running=row["job_running"] == "1",
                    agent_version=row["agent_version"],
                )
            )
    return samples


def default_node_ids(n_nodes: int, seed: int) -> list[str]:
    rng = random.Random(seed)
    return [f"node-{rng.getrandbits(48):012x}" for _ in range(n_nodes)]


def write_fleet_csvs(
    samples: Sequence[UsageSample],
    out_dir: Path | str,
) -> list[Path]:
    """Write samples partitioned by node_id and UTC date (<out>/<node_id>/YYYY-MM-DD.csv)."""
    root = Path(out_dir)
    grouped: dict[tuple[str, str], list[UsageSample]] = defaultdict(list)
    for s in samples:
        day_str = datetime.fromtimestamp(s.ts_utc, tz=UTC).strftime("%Y-%m-%d")
        grouped[(s.node_id, day_str)].append(s)

    written: list[Path] = []
    for (node_id, day_str), day_samples in sorted(grouped.items()):
        file_path = root / node_id / f"{day_str}.csv"
        written.append(write_usage_csv(day_samples, file_path))
    return written


def main(argv: Sequence[str] | None = None) -> int:
    """CLI entrypoint for generating synthetic Appendix D CSV files."""
    parser = argparse.ArgumentParser(
        description="Generate synthetic IdleGrid usage CSVs for tests (Appendix D format)."
    )
    parser.add_argument("--nodes", type=int, default=5, help="Number of simulated laptop nodes.")
    parser.add_argument("--days", type=float, default=7.0, help="Days of trace history to simulate.")
    parser.add_argument("--seed", type=int, default=1, help="Random seed.")
    parser.add_argument("--end", help="Last moment to simulate, e.g. 2026-12-12T18:30:00Z (default: now).")
    parser.add_argument("--out", type=Path, required=True, help="Output directory for daily CSVs.")
    args = parser.parse_args(argv)

    node_ids = default_node_ids(args.nodes, args.seed)
    end = parse_iso_utc(args.end) if args.end else None
    n_samples = n_files = 0
    for samples in iter_node_usage(node_ids, days=args.days, seed=args.seed, end=end):
        n_files += len(write_fleet_csvs(samples, args.out))
        n_samples += len(samples)
    print(f"Generated {n_samples} samples across {n_files} CSV files in {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
