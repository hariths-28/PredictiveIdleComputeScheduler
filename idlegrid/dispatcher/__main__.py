"""Run the coordinator (API, scheduler and dashboard): `idlegrid-dispatcher`."""

from __future__ import annotations

import argparse
import logging
import logging.handlers
import sys
from pathlib import Path

import uvicorn
from sqlalchemy.exc import OperationalError

from idlegrid.db.engine import DatabaseUnavailable, get_engine
from idlegrid.db.migrate import apply_migrations
from idlegrid.db.repositories import users
from idlegrid.dispatcher.app import create_app
from idlegrid.dispatcher.config import load_config

LOG_FORMAT = "%(asctime)s %(levelname)s %(name)s: %(message)s"


def setup_logging(data_dir: Path) -> None:
    log_dir = data_dir / "logs"
    log_dir.mkdir(parents=True, exist_ok=True)
    to_file = logging.handlers.RotatingFileHandler(
        log_dir / "dispatcher.log", maxBytes=10 * 1024**2, backupCount=10, encoding="utf-8"
    )
    logging.basicConfig(level=logging.INFO, format=LOG_FORMAT, handlers=[logging.StreamHandler(), to_file])


def main() -> int:
    parser = argparse.ArgumentParser(prog="idlegrid-dispatcher", description="IdleGrid coordinator")
    parser.add_argument("--config", type=Path, help="settings file (default: ./dispatcher.toml if it exists)")
    parser.add_argument("--host", help="address to listen on (default 0.0.0.0, all networks)")
    parser.add_argument("--port", type=int)
    parser.add_argument("--sim-nodes", type=int, metavar="N", help="add N simulated laptops (development)")
    parser.add_argument(
        "--sim-pattern",
        choices=["manual", "random"],
        help="simulated owners come and go at random, or only when you click (default)",
    )
    args = parser.parse_args()

    cfg = load_config(args.config)
    for section, name, value in (
        (cfg.server, "bind_host", args.host),
        (cfg.server, "port", args.port),
        (cfg.dev, "sim_nodes", args.sim_nodes),
        (cfg.dev, "sim_pattern", args.sim_pattern),
    ):
        if value is not None:
            setattr(section, name, value)
    setup_logging(cfg.server.data_dir)

    try:
        engine = get_engine()
        apply_migrations(engine)
        with engine.connect() as conn:
            if not users.list_users(conn):
                print("There are no users yet. Create yourself first, and keep the token it prints:")
                print("  python -m idlegrid.db.admin create-user --name Harith --admin")
                return 1
    except (DatabaseUnavailable, OperationalError) as exc:
        print(
            f"{exc}\nIs MySQL running, and is IDLEGRID_DB_URL right? See docs/runbook/database.md",
            file=sys.stderr,
        )
        return 1

    # Exactly one worker: the scheduler and its caches live in this process (PRD 10.3.4).
    uvicorn.run(
        create_app(cfg, engine),
        host=cfg.server.bind_host,
        port=cfg.server.port,
        workers=1,
        # Longer than the time between heartbeats. With uvicorn's 5 s, a connection was often closed just
        # as the next heartbeat was sent over it.
        timeout_keep_alive=75,
        log_level="warning",
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
