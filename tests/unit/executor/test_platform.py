import pytest

from idlegrid.executor.platform import check_job_env, minimal_env


def test_jobs_never_see_our_secrets(monkeypatch):
    monkeypatch.setenv("IDLEGRID_TOKEN", "t")
    monkeypatch.setenv("IDLEGRID_DB_URL", "u")
    monkeypatch.setenv("AWS_SECRET_ACCESS_KEY", "k")
    env = minimal_env({"MODE": "fast"}, max_job_cores=2)
    assert not {"IDLEGRID_TOKEN", "IDLEGRID_DB_URL", "AWS_SECRET_ACCESS_KEY"} & env.keys()
    assert env["MODE"] == "fast" and env["OMP_NUM_THREADS"] == "2" and "PATH" in env


@pytest.mark.parametrize("name", ["PATH", "HOME", "lower", "A B", "1A", ""])
def test_jobs_cannot_set_these(name):
    with pytest.raises(ValueError):
        check_job_env({name: "x"})
