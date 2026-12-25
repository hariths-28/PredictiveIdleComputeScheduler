import json
import subprocess
import sys

import pytest

from idlegrid.common.models import StudySpec
from idlegrid.common.paths import REPO_ROOT
from idlegrid.hpo.bundle import build_trial_bundle
from idlegrid.hpo.spec import load_search_space, to_distributions
from idlegrid.packager.bundle import JobPackager, JobUnpackager


def spec(space, **changes):
    return StudySpec(name="s", search_space=space, n_trials=4, max_parallel=2, **changes)


def test_the_example_search_space_is_valid():
    space = load_search_space((REPO_ROOT / "examples/hpo/space.json").read_text(encoding="utf-8"))
    assert to_distributions(spec(space))["max_iter"].high == 150


@pytest.mark.parametrize(
    ("param", "problem"),
    [
        ({"type": "float", "low": 1}, "low and high"),
        ({"type": "int", "low": 1, "high": 2.5}, "whole numbers"),
        ({"type": "categorical"}, "choices"),
        ({"type": "float", "low": 5, "high": 1}, "'x'"),
        ({"type": "float", "low": 0, "high": 1, "log": True}, "'x'"),
    ],
)
def test_impossible_search_spaces_are_explained(param, problem):
    with pytest.raises(ValueError, match=problem):
        to_distributions(spec({"x": param}))


def run_trial(tmp_path, code):
    (tmp_path / "objective.py").write_text(code, encoding="utf-8")
    study = JobPackager.create_bundle(tmp_path / "objective.py", ram_required_mb=99)
    trial = build_trial_bundle(study, {"x": 3}, "study_1", 7, spec({}, trial_timeout_sec=55))
    workspace = tmp_path / "work"
    manifest = JobUnpackager.extract_bundle(trial, workspace)
    assert (manifest.hpo.trial_number, manifest.timeout_seconds, manifest.ram_required_mb) == (7, 55, 99)
    done = subprocess.run(
        [sys.executable, manifest.entrypoint], cwd=workspace, capture_output=True, text=True
    )
    return done, workspace / "output/objective.json"


def test_a_trial_runs_on_its_own_and_writes_its_value(tmp_path):
    done, result = run_trial(tmp_path, "def objective(p):\n    return p['x'] ** 2")
    assert done.returncode == 0, done.stderr
    assert json.loads(result.read_text())["value"] == 9


def test_a_trial_without_a_usable_value_fails(tmp_path):
    done, result = run_trial(tmp_path, "def objective(p):\n    return float('nan')")
    assert done.returncode != 0 and not result.exists()
