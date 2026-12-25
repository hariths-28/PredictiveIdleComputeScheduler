import os
import stat
import sys

import pytest

from idlegrid.agent.config import AgentConfig, load_config, load_or_create_node_id, save_settings


def test_defaults_are_safe_for_the_owner(tmp_path):
    cfg = AgentConfig(data_dir=tmp_path)
    assert cfg.idle_threshold_sec == 120
    assert cfg.pause_if_inactivity_below_sec == 2
    assert cfg.require_ac_power and cfg.pause_on_host_busy and not cfg.dedicated_mode


def test_node_id_is_made_once_and_kept(tmp_path, monkeypatch):
    first = load_or_create_node_id(tmp_path)
    monkeypatch.setattr("uuid.getnode", lambda: 1234)  # a USB network adapter was plugged in
    assert load_or_create_node_id(tmp_path) == first
    assert AgentConfig(data_dir=tmp_path).node_id == first


def test_order_of_file_environment_and_arguments(tmp_path, monkeypatch, caplog):
    path = tmp_path / "agent.toml"
    monkeypatch.delenv("IDLEGRID_TOKEN", raising=False)
    monkeypatch.delenv("IDLEGRID_URL", raising=False)
    save_settings(path, dispatcher_url="http://from-file:8000/", token="t1", keep_workspaces=2, colour="red")
    cfg = load_config(path, data_dir=tmp_path)
    assert (cfg.dispatcher_url, cfg.token, cfg.keep_workspaces) == ("http://from-file:8000", "t1", 2)
    assert "colour" in caplog.text

    monkeypatch.setenv("IDLEGRID_URL", "http://from-env")
    assert load_config(path, data_dir=tmp_path).dispatcher_url == "http://from-env"
    assert load_config(path, data_dir=tmp_path, dispatcher_url="http://arg").dispatcher_url == "http://arg"


def test_saving_keeps_other_settings(tmp_path):
    path = tmp_path / "agent.toml"
    save_settings(path, accepting_jobs=False, max_job_cores=2)
    save_settings(path, accepting_jobs=True)
    cfg = load_config(path, data_dir=tmp_path)
    assert (cfg.accepting_jobs, cfg.max_job_cores) == (True, 2)


@pytest.mark.skipif(sys.platform == "win32", reason="Windows has no such file modes")
def test_the_file_with_the_token_is_private(tmp_path):
    path = tmp_path / "agent.toml"
    save_settings(path, keep_workspaces=1)
    assert stat.S_IMODE(os.stat(path).st_mode) == 0o600


def test_the_token_is_never_printed(tmp_path):
    made_up = "made-up-value"
    assert made_up not in repr(AgentConfig(token=made_up, data_dir=tmp_path))
