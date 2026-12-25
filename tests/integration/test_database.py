"""Repositories, exports and analytics against a real MySQL."""

import csv
import threading
import time
from collections import Counter

import pytest
from factories import heartbeat, prediction

from idlegrid.common.models import JobManifest, NodeStatus, UsageSample
from idlegrid.db import admin, analytics, export
from idlegrid.db.repositories import attempts, jobs, models, nodes, usage, users
from idlegrid.db.repositories.scheduling import assign_job_to_node

pytestmark = pytest.mark.mysql
START = 1_790_000_000.0


@pytest.fixture
def owner(engine):
    with engine.begin() as conn:
        return users.create_user(conn, "Owner")[0]


def add_node(conn, owner, node_id, now=START):
    nodes.upsert_from_heartbeat(conn, heartbeat(node_id), owner, "10.0.0.1", NodeStatus.IDLE_RISKY, now, now)


def add_job(conn, owner, job_id, now=START, **manifest):
    m = JobManifest(job_id=job_id, job_name=job_id, entrypoint="a.py", **manifest)
    return jobs.create(conn, jobs.JobCreate(job_id, owner, m, "p", "0" * 64, 1, now))


def test_twenty_schedulers_never_book_a_laptop_or_job_twice(engine, owner):
    """PRD H-P2: 20 jobs and 5 laptops, with 20 threads all trying every pair at once."""
    with engine.begin() as conn:
        for i in range(5):
            add_node(conn, owner, f"n{i}")
        for i in range(20):
            add_job(conn, owner, f"j{i:02}")
    won, errors, barrier = [], [], threading.Barrier(20)

    def scheduler(seed):
        barrier.wait()
        for k in range(100):
            job_id, node_id = f"j{(k // 5 + seed) % 20:02}", f"n{(k + seed) % 5}"
            try:
                with engine.begin() as conn:
                    if assign_job_to_node(
                        conn, job_id=job_id, node_id=node_id, attempt_id=f"{job_id}-a1", now=START,
                        prediction=None, policy_name="fifo_any_idle", start_payload={},
                    ):  # fmt: skip
                        won.append((job_id, node_id))
            except Exception as e:
                errors.append(e)

    threads = [threading.Thread(target=scheduler, args=(i,)) for i in range(20)]
    [t.start() for t in threads]
    [t.join() for t in threads]
    assert not errors
    assert len(won) == 5
    assert max(Counter(j for j, _ in won).values()) == max(Counter(n for _, n in won).values()) == 1
    with engine.connect() as conn:
        assert sum(j.status.value == "ASSIGNED" for j in jobs.list_jobs(conn)) == 5
        assert len(attempts.list_for_jobs(conn, [j for j, _ in won])) == 5


def test_tokens_are_stored_only_as_hashes(engine):
    with engine.begin() as conn:
        user_id, token = users.create_user(conn, "Arya")
        assert users.get_user_by_token(conn, token).user_id == user_id
        stored = str(conn.exec_driver_sql("SELECT * FROM users").fetchall())
        assert token not in stored
        new_token = users.rotate_token(conn, user_id)
        assert users.get_user_by_token(conn, token) is None
        assert users.get_user_by_token(conn, new_token).user_id == user_id


def test_admin_command(engine, monkeypatch, capsys):
    monkeypatch.setattr(admin, "get_engine", lambda: engine)
    assert admin.main(["create-user", "--name", "Harith", "--admin"]) == 0
    assert admin.main(["create-user", "--name", "Harith"]) == 1
    assert admin.main(["rotate-token", "--name", "Nobody"]) == 1
    assert admin.main(["list-users"]) == 0
    assert "Harith  (admin)" in capsys.readouterr().out


def samples(node_id, count, start=START, state="IDLE", inactivity=300.0):
    return [
        UsageSample(
            ts_utc=start + 15 * i,
            tz_offset_min=330,
            node_id=node_id,
            cpu_percent=12.3,
            host_cpu_percent=4.5,
            ram_percent=40.1,
            user_inactivity_sec=inactivity + 15 * i,
            input_method="m",
            input_precision="PRECISE",
            host_state=state,
            on_ac_power=None,
            battery_percent=88.5,
            job_running=False,
            agent_version="0.1.0",
        )
        for i in range(count)
    ]


def test_usage_round_trip_and_duplicates(engine, owner):
    sent = samples("n1", 40, inactivity=123456.7)
    with engine.begin() as conn:
        add_node(conn, owner, "n1")
        assert usage.insert_batch_ignore(conn, "n1", sent[:30]) == (30, 0)
        assert usage.insert_batch_ignore(conn, "n1", sent) == (10, 30)
        back = usage.recent(conn, "n1", START)
        assert [s.model_dump() for s in back] == [s.model_dump() for s in sent]
        assert [len(c) for c in usage.iter_range(conn, START, START + 10_000, chunk=15)] == [15, 15, 10]


def test_export_hides_who_is_who(engine, owner, tmp_path, monkeypatch):
    with engine.begin() as conn:
        for node_id in ("node-secret-a", "node-secret-b"):
            add_node(conn, owner, node_id)
            usage.insert_batch_ignore(conn, node_id, samples(node_id, 3))
    monkeypatch.setattr(export, "get_engine", lambda: engine)
    out = tmp_path / "usage.csv"
    day = time.strftime("%Y-%m-%d", time.gmtime(START))
    after = time.strftime("%Y-%m-%d", time.gmtime(START + 86400))
    assert export.main(["usage", "--from", day, "--to", after, "--out", str(out), "--pseudonymise"]) == 0
    rows = list(csv.DictReader(open(out, encoding="utf-8")))
    assert {r["node_id"] for r in rows} == {"N1", "N2"} and len(rows) == 6
    assert "secret" not in out.read_text() and (tmp_path / "usage.mapping.json").exists()


def test_availability_and_data_quality(engine, owner):
    with engine.begin() as conn:
        add_node(conn, owner, "n1")
        usage.insert_batch_ignore(conn, "n1", samples("n1", 240))
        [report] = analytics.availability_report(conn, START, START + 7200)
        quality = analytics.data_quality_report(conn, START, START + 7200)
    assert report.available_percent == pytest.approx(50, abs=1)
    assert report.logged_percent == pytest.approx(50, abs=1)
    assert quality.received == {"n1": 240} and quality.expected_per_node == 480


def test_predictions_are_stored_and_expire_with_the_idle_period(engine, owner):
    from idlegrid.dispatcher.services.views import node_views

    now = time.time()
    with engine.begin() as conn:
        add_node(conn, owner, "n1", now - 100)
        nodes.set_prediction(conn, "n1", prediction("n1", made_at=now - 50))
        assert node_views(conn, nodes.list_all(conn), {})[0].prediction.q20_sec == 1800
        nodes.set_available_since(conn, "n1", now)  # the owner came back in between
        assert node_views(conn, nodes.list_all(conn), {})[0].prediction is None


def test_model_registry(engine):
    with engine.begin() as conn:
        for name in ("m1", "m2"):
            models.register(conn, name, "p", "full", START, START - 9, START, {"loss": 1.5})
        assert models.get_active(conn) is None
        models.set_active(conn, "m1")
        models.set_active(conn, "m2")
        assert models.get_active(conn).model_id == "m2"
        with pytest.raises(LookupError):
            models.set_active(conn, "m3")
