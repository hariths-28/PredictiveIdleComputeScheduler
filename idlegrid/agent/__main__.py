"""Command line of the node agent: `idlegrid-agent <command>`."""

from __future__ import annotations

import argparse
import logging
import sys
import time
from dataclasses import replace
from pathlib import Path

from idlegrid.agent.config import config_path, load_config, save_settings
from idlegrid.agent.idle import get_idle_detector
from idlegrid.agent.usage_logger import UsageLogger


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="idlegrid-agent", description=__doc__)
    parser.add_argument("--config", type=Path, help=f"settings file (default {config_path()})")
    commands = parser.add_subparsers(dest="command", required=True)

    connect = commands.add_parser("connect", help="save the dispatcher's address and your token")
    connect.add_argument("--url", required=True, help="for example http://100.101.102.103:8000")
    connect.add_argument("--token", required=True)

    run = commands.add_parser("run", help="share this laptop: heartbeats, usage log and jobs")
    run.add_argument("--url", help="dispatcher address, instead of the saved one")
    run.add_argument("--dedicated", action="store_true", default=None, help="ignore keyboard and mouse")
    run.add_argument("--allow-battery", action="store_true", help="also run jobs when not plugged in")

    log_only = commands.add_parser("log-only", help="only record usage to CSV; needs no dispatcher")
    log_only.add_argument("--interval", type=float, help="seconds between rows (default 15)")
    log_only.add_argument("--usage-dir", type=Path, help="folder for the daily CSV files")

    commands.add_parser("enable", help="accept jobs on this laptop")
    commands.add_parser("disable", help="stop accepting jobs, and pause a running one")
    commands.add_parser("status", help="show this laptop's ID, connection and recent pauses")
    commands.add_parser("idle-test", help="show live how long ago you last touched the laptop")
    commands.add_parser("benchmark", help="measure this laptop's speed")
    return parser


def main() -> int:
    args = build_parser().parse_args()
    path = args.config or config_path()
    if args.command == "connect":
        save_settings(path, dispatcher_url=args.url.rstrip("/"), token=args.token)
        print(f"Saved to {path}. Start sharing with: idlegrid-agent run")
        return 0
    if args.command in ("enable", "disable"):
        save_settings(path, accepting_jobs=args.command == "enable")
        print(f"Jobs on this laptop: {'on' if args.command == 'enable' else 'off'}")
        return 0

    cfg = load_config(path)
    logging.basicConfig(
        level=cfg.log_level.upper(), format="%(asctime)s [%(levelname)s] %(name)s: %(message)s"
    )
    if args.command == "log-only":
        if args.interval:
            cfg = replace(cfg, usage_interval_sec=args.interval)
        return 0 if UsageLogger(cfg, usage_dir=args.usage_dir).start() else 1
    if args.command == "run":
        return run(args, path)
    if args.command == "status":
        return show_status(cfg)
    if args.command == "idle-test":
        return idle_test()
    if args.command == "benchmark":
        return benchmark()
    return 1


def run(args: argparse.Namespace, path: Path) -> int:
    # Imported here because it needs requests and pydantic, while log-only must run with psutil alone.
    from idlegrid.agent.agent import NodeAgent

    cfg = load_config(
        path,
        dispatcher_url=args.url,
        dedicated_mode=args.dedicated,
        require_ac_power=False if args.allow_battery else None,
    )
    if not cfg.token:
        print("No token yet. Run: idlegrid-agent connect --url ... --token ...", file=sys.stderr)
        return 1
    return 0 if NodeAgent(cfg, settings_file=path).run_forever() else 1


def show_status(cfg) -> int:
    import requests

    detector = get_idle_detector()
    try:
        health = requests.get(f"{cfg.dispatcher_url}/healthz", timeout=3).json()
        connection = f"reachable, database {health.get('db', 'unknown')}"
    except (requests.RequestException, ValueError):
        connection = "NOT reachable"
    print(f"Laptop ID:     {cfg.node_id}")
    print(f"Dispatcher:    {cfg.dispatcher_url} ({connection})")
    print(f"Accepts jobs:  {'yes' if cfg.accepting_jobs else 'no'}")
    print(f"Idle reading:  {detector.seconds_since_input()} s, {detector.method} ({detector.precision})")
    latency_file = cfg.metrics_dir / "pause_latency.csv"
    if latency_file.exists():
        print("Last pauses:")
        for line in latency_file.read_text(encoding="utf-8").splitlines()[1:][-5:]:
            when, latency, _ = line.split(",")
            print(f"  {when}  {latency} s")
    return 0


def idle_test() -> int:
    detector = get_idle_detector()
    print(f"Method: {detector.method}, precision: {detector.precision}")
    if detector.precision == "NONE":
        print("Keyboard and mouse activity can't be read on this laptop.")
        return 1
    print("Leave the laptop alone and the number grows; touch it and it drops to 0. Ctrl+C to stop.")
    try:
        while True:
            print(f"{detector.seconds_since_input()} s since last input")
            time.sleep(1)
    except KeyboardInterrupt:
        return 0


def benchmark() -> int:
    from idlegrid.agent.perf import REFERENCE_RATE, measure_perf_score

    score = measure_perf_score()
    print(
        f"Speed score: {score} ({score * REFERENCE_RATE:.0f} rounds/s; the reference is {REFERENCE_RATE:.0f})"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
