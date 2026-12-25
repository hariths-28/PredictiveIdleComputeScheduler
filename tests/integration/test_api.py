"""Who may do what, over real HTTP."""

import io
import json

import pytest
import requests
from factories import heartbeat

pytestmark = pytest.mark.mysql


def send_heartbeat(api, who="member", **changes):
    return api("POST", "/heartbeat", who, json=heartbeat(**changes).model_dump(mode="json"))


def test_everything_needs_a_token_except_health(server):
    for path in ("/nodes", "/jobs", "/me", "/hpo/studies", "/admin/config"):
        assert requests.get(f"{server.url}/api/v1{path}", timeout=5).status_code == 401
    health = requests.get(f"{server.url}/healthz", timeout=5).json()
    assert (health["status"], health["db"]) == ("ok", "ok")
    assert requests.get(server.url, timeout=5).status_code == 200


def test_roles(api, submit):
    assert api("GET", "/me", "admin").json()["is_admin"] is True
    assert api("POST", "/admin/policy", json={"policy": "predictive"}).status_code == 403
    assert api("POST", "/admin/policy", "admin", json={"policy": "predictive"}).status_code == 200
    assert api("POST", "/admin/policy", "admin", json={"policy": "psychic"}).status_code == 400
    assert "mysql" not in api("GET", "/admin/config", "admin").text

    job_id = submit("print(1)")
    assert api("POST", f"/jobs/{job_id}/cancel", "other").status_code == 403
    assert api("POST", f"/jobs/{job_id}/pause").status_code == 409  # not on a laptop
    assert api("POST", f"/jobs/{job_id}/cancel", "admin").json()["status"] == "CANCELLED"
    assert api("GET", f"/jobs/{job_id}/result").status_code == 404


def test_a_laptop_belongs_to_the_first_person_who_registers_it(api):
    assert send_heartbeat(api).json()["node_status"] == "IDLE_RISKY"
    assert send_heartbeat(api, "other").status_code == 403
    assert api("POST", "/nodes/node-1/drain", "other").status_code == 403
    assert api("POST", "/nodes/node-1/drain").json()["accepting_jobs"] is False
    assert send_heartbeat(api).json()["node_status"] == "DRAINING"
    api("POST", "/nodes/node-1/undrain", "admin")
    assert send_heartbeat(api).json()["node_status"] == "IDLE_RISKY"


def test_an_agent_from_another_major_version_is_told_to_update(api):
    assert send_heartbeat(api, schema_version="9.0").status_code == 426


def test_bad_submissions_are_explained(api):
    def post(content, name="job.zip"):
        return api("POST", "/jobs", files={"bundle": (name, io.BytesIO(content))})

    assert post(b"rubbish").json()["error"] == "bundle_invalid"
    assert api("POST", "/jobs").json()["error"] == "nothing_submitted"
    assert api("POST", "/jobs", data={"preset": "nope"}).json()["error"] == "unknown_preset"
    assert post(b"print(1)", "hello.py").json()["job_name"] == "hello"
    assert api("GET", "/jobs?limit=0").json()["error"] == "invalid_request"


def test_a_refused_start_goes_back_in_the_queue(api, submit, job, server):
    send_heartbeat(api)
    job_id = submit("print(1)")
    job(job_id, "ASSIGNED")
    command = send_heartbeat(api).json()["commands"][0]
    assert command["type"] == "START"
    refused = {"command_id": command["command_id"], "ok": False, "error": "host_active", "at": 1.0}
    send_heartbeat(api, host_state="ACTIVE", command_results=[refused])
    view = job(job_id, "QUEUED")
    assert view["attempts"][0]["status"] != "ASSIGNED"


def test_resent_log_text_is_stored_once(api, submit, job):
    send_heartbeat(api)
    job_id = submit("print(1)")
    attempt_id = job(job_id, "ASSIGNED")["attempts"][0]["attempt_id"]

    def upload(offset, text, who="member"):
        return api("POST", f"/attempts/{attempt_id}/logs", who, json={"offset": offset, "text": text})

    assert upload(0, "one\n").json() == {"next_offset": 4}
    assert upload(0, "one\ntwo\n").json() == {"next_offset": 8}
    assert upload(50, "lost some").json() == {"next_offset": 8}
    assert upload(8, "x", "other").status_code == 403
    assert api("GET", f"/jobs/{job_id}/logs").json()["text"].endswith("=====\none\ntwo\n")


def test_live_updates(server, people, api, submit):
    from websockets.exceptions import ConnectionClosed
    from websockets.sync.client import connect

    send_heartbeat(api)
    submit("print(1)")
    url = f"ws://127.0.0.1:{server.port}/ws/v1/telemetry?token="
    with connect(url + people["other"]) as socket:
        snapshot = json.loads(socket.recv(timeout=5))
        assert [n["node_id"] for n in snapshot["nodes"]] == ["node-1"]
        assert len(snapshot["jobs"]) == 1
    with connect(url + "wrong") as socket, pytest.raises(ConnectionClosed) as closed:
        socket.recv(timeout=5)
    assert closed.value.rcvd.code == 4401


def test_presets_and_simulated_owner_need_a_simulated_laptop(api):
    send_heartbeat(api)
    reply = api("POST", "/dev/nodes/node-1/simulate-activity", json={"active": True})
    assert reply.status_code == 404
