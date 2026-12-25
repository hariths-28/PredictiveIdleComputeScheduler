"""Helpers shared by the tests."""

import os
import socket
import threading
import time
from contextlib import contextmanager

import pytest


def wait_until(check, timeout: float = 20.0, every: float = 0.05):
    """Returns check()'s first truthy value, or fails."""
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if value := check():
            return value
        time.sleep(every)
    raise AssertionError("timed out waiting for the condition")


@contextmanager
def fresh_database(name: str):
    """The URL of a new, empty database that is removed afterwards. Test runs never share one."""
    server_url = os.environ.get("IDLEGRID_DB_URL")
    if not server_url:
        pytest.skip("IDLEGRID_DB_URL not set (no MySQL available)")
    from sqlalchemy import create_engine, make_url

    url = make_url(server_url)
    name = f"{name}_{os.getpid()}"
    server = create_engine(url)
    with server.begin() as conn:
        conn.exec_driver_sql(f"CREATE DATABASE `{name}`")
    yield url.set(database=name).render_as_string(hide_password=False)
    with server.begin() as conn:
        conn.exec_driver_sql(f"DROP DATABASE `{name}`")
    server.dispose()


def empty_tables(engine) -> None:
    from sqlalchemy import inspect

    with engine.begin() as conn:
        conn.exec_driver_sql("SET FOREIGN_KEY_CHECKS = 0")
        for table in inspect(engine).get_table_names():
            if table != "schema_migrations":
                conn.exec_driver_sql(f"DELETE FROM `{table}`")
        conn.exec_driver_sql("SET FOREIGN_KEY_CHECKS = 1")


class Server:
    """Runs the dispatcher as in production, with uvicorn, and can be stopped like a crash."""

    def __init__(self, cfg, engine, port=None):
        import uvicorn

        from idlegrid.dispatcher.app import create_app

        if port is None:
            with socket.socket() as s:
                s.bind(("127.0.0.1", 0))
                port = s.getsockname()[1]
        self.port = port
        self.url = f"http://127.0.0.1:{port}"
        self.app = create_app(cfg, engine)
        config = uvicorn.Config(self.app, host="127.0.0.1", port=port, log_level="error")
        self._server = uvicorn.Server(config)
        self._thread = threading.Thread(target=self._server.run, daemon=True)
        self._thread.start()
        wait_until(lambda: self._server.started)

    @property
    def grid(self):
        return self.app.state.grid

    def stop(self):
        self._server.should_exit = True
        self._thread.join(timeout=10)
