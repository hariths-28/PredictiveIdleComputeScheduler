"""Builds the job bundle for one trial out of the study's objective bundle."""

from __future__ import annotations

import io
import json
import zipfile
from pathlib import Path

from idlegrid.common.models import HpoTrialRef, JobKind, JobManifest, StudySpec
from idlegrid.hpo import trial_entry

TRIAL_ENTRYPOINT = "__idlegrid_trial__.py"
REPLACED = {"manifest.json", "params.json", TRIAL_ENTRYPOINT}


def build_trial_bundle(
    objective_bundle: bytes,
    params: dict,
    study_id: str,
    trial_number: int,
    spec: StudySpec,
    estimated_runtime_sec: float | None = None,
) -> bytes:
    buffer = io.BytesIO()
    with (
        zipfile.ZipFile(io.BytesIO(objective_bundle)) as source,
        zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as trial,
    ):
        study_manifest = JobManifest.model_validate_json(source.read("manifest.json"))
        files = [name for name in source.namelist() if name not in REPLACED]
        for name in files:
            trial.writestr(name, source.read(name))
        manifest = JobManifest(
            job_name=f"{spec.name} #{trial_number}",
            kind=JobKind.HPO_TRIAL,
            entrypoint=TRIAL_ENTRYPOINT,
            timeout_seconds=spec.trial_timeout_sec,
            estimated_runtime_sec=max(1, round(estimated_runtime_sec or spec.estimated_trial_runtime_sec)),
            ram_required_mb=study_manifest.ram_required_mb,
            env_vars=study_manifest.env_vars | {"IDLEGRID_OBJECTIVE_MODULE": spec.objective_module},
            files=files,
            hpo=HpoTrialRef(study_id=study_id, trial_number=trial_number),
        )
        trial.writestr("manifest.json", manifest.model_dump_json(indent=2))
        trial.writestr("params.json", json.dumps(params))
        trial.write(Path(trial_entry.__file__), TRIAL_ENTRYPOINT)
    return buffer.getvalue()
