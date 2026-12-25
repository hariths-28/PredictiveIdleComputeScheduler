"""A real dispatcher on a free port, a clean MySQL database, and laptops with pretend owners."""

import pytest
from support import Server, empty_tables, fresh_database, wait_until


@pytest.fixture(scope="session")
def migrated_engine():
    from idlegrid.db.engine import get_engine
    from idlegrid.db.migrate import apply_migrations

    with fresh_database("idlegrid_test") as url:
        engine = get_engine(url)
        apply_migrations(engine)
        yield engine
        engine.dispose()


@pytest.fixture
def engine(migrated_engine):
    """Every test starts with empty tables."""
    empty_tables(migrated_engine)
    return migrated_engine


@pytest.fixture
def cfg(tmp_path):
    from idlegrid.dispatcher.config import DispatcherConfig

    config = DispatcherConfig()
    config.server.data_dir = tmp_path / "data"
    config.scheduler.tick_sec = 0.1
    config.scheduler.heartbeat_interval_sec = 0.3
    config.scheduler.resume_after_idle_sec = 1.0
    config.oracle.enabled = False
    return config


@pytest.fixture
def people(engine):
    """{"admin": token, "member": token, "other": token}"""
    from idlegrid.db.repositories import users

    with engine.begin() as conn:
        return {
            "admin": users.create_user(conn, "Admin", is_admin=True)[1],
            "member": users.create_user(conn, "Member")[1],
            "other": users.create_user(conn, "Other")[1],
        }


@pytest.fixture
def server(cfg, engine):
    running = Server(cfg, engine)
    yield running
    running.stop()


@pytest.fixture
def fleet(server, people, tmp_path):
    """fleet(2) starts two laptops that belong to "member"."""
    from idlegrid.devtools.fake_agents import FakeFleet

    fleets = []

    def start(count, **changes):
        laptops = FakeFleet(server.url, people["member"], count, tmp_path / "laptops", **changes)
        laptops.start()
        fleets.append(laptops)
        return laptops

    yield start
    for laptops in fleets:
        laptops.stop()


@pytest.fixture
def api(server, people):
    """api("GET", "/nodes", who="admin") returns the response."""
    import requests

    def call(method, path, who="member", **kwargs):
        headers = {"Authorization": f"Bearer {people[who]}"}
        return requests.request(method, f"{server.url}/api/v1{path}", headers=headers, timeout=10, **kwargs)

    return call


@pytest.fixture
def submit(api, tmp_path):
    """submit("print('hi')") packages a script, submits it and returns the job ID."""
    from idlegrid.packager.bundle import JobPackager

    def send(code, who="member", **options):
        script = tmp_path / "job_script.py"
        script.write_text(code, encoding="utf-8")
        options.setdefault("ram_required_mb", 64)
        bundle = JobPackager.create_bundle(script, **options)
        response = api("POST", "/jobs", who, files={"bundle": ("job.zip", bundle, "application/zip")})
        assert response.status_code == 201, response.text
        return response.json()["job_id"]

    return send


@pytest.fixture
def job(api):
    """job(job_id) returns its JobView; job(job_id, "RUNNING") first waits for that status."""

    def get(job_id, status=None, timeout=20.0):
        def current():
            view = api("GET", f"/jobs/{job_id}").json()
            return view if status is None or view["status"] == status else None

        try:
            return wait_until(current, timeout)
        except AssertionError:
            raise AssertionError(f"job is not {status}: {api('GET', f'/jobs/{job_id}').json()}") from None

    return get
