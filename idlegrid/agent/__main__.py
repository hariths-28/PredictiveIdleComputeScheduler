import argparse
import logging
import subprocess
import sys

from idlegrid.agent.config import NodeConfig
from idlegrid.agent.usage_logger import DEFAULT_USAGE_DIR, USAGE_INTERVAL_SEC, UsageLogger


def setup_logging(log_level_str: str):
    log_level = getattr(logging, log_level_str.upper(), logging.INFO)
    logging.basicConfig(
        level=log_level,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
    )


def parse_args():
    parser = argparse.ArgumentParser(description="Predictive Idle-Compute Node Agent (Client Side)")
    parser.add_argument(
        "command",
        nargs="?",
        choices=["run", "log-only"],
        default="run",
        help="run: heartbeats to the dispatcher (default). log-only: just record usage to CSV, no server needed",
    )
    parser.add_argument(
        "--config",
        type=str,
        default="config.json",
        help="Path to JSON configuration file (default: config.json)",
    )
    parser.add_argument("--dispatcher", type=str, default=None, help="Dispatcher REST API URL endpoint")
    parser.add_argument(
        "--interval",
        type=int,
        default=None,
        help=f"Seconds between heartbeats (default 5) or, with log-only, rows (default {USAGE_INTERVAL_SEC})",
    )
    parser.add_argument("--node-id", type=str, default=None, help="Custom Node ID override")
    parser.add_argument(
        "--log-level",
        type=str,
        choices=["DEBUG", "INFO", "WARNING", "ERROR"],
        default=None,
        help="Logging level",
    )
    parser.add_argument(
        "--usage-dir",
        type=str,
        default=None,
        help=f"Folder for the daily usage CSVs (log-only default: {DEFAULT_USAGE_DIR}; run logs only if set)",
    )
    parser.add_argument(
        "--watch-pid", type=int, default=None, help="Put a running process under the kill switch"
    )
    parser.add_argument(
        "--simulate-job",
        action="store_true",
        help="Demo: start a dummy job that the kill switch stops when the owner returns",
    )
    return parser.parse_args()


def main():
    args = parse_args()

    # Load configuration from file if exists, otherwise defaults
    config = NodeConfig.load_from_file(args.config)

    # Apply CLI overrides if provided
    if args.dispatcher:
        config.dispatcher_url = args.dispatcher
    if args.interval:
        config.heartbeat_interval = args.interval
    if args.node_id:
        config.node_id = args.node_id
    if args.log_level:
        config.log_level = args.log_level
    if args.usage_dir:
        config.usage_dir = args.usage_dir
    setup_logging(config.log_level)

    if args.command == "log-only":
        UsageLogger(config, log_interval=args.interval or USAGE_INTERVAL_SEC).start()
        return

    # Imported here because it needs requests, while log-only must run with psutil alone.
    from idlegrid.agent.agent import NodeAgent

    agent = NodeAgent(config)
    simulated_proc = None
    try:
        if args.simulate_job:
            simulated_proc = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(300)"])
            agent.register_job(simulated_proc.pid, job_id="demo-job")
            print(
                f"[DEMO] Dummy job started (PID {simulated_proc.pid}). Move the mouse to trigger preemption."
            )
        if args.watch_pid:
            agent.register_job(args.watch_pid)
        agent.start()
    finally:
        if simulated_proc and simulated_proc.poll() is None:
            simulated_proc.terminate()


if __name__ == "__main__":
    main()
