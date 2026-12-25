"""Runs one trial on a laptop. Copied into every trial's bundle, so it uses only the standard library."""

import importlib
import json
import math
import os
import sys
import time
from pathlib import Path


def main() -> None:
    sys.path.insert(0, os.getcwd())  # the user's module sits in the job's folder
    params = json.loads(Path("params.json").read_text(encoding="utf-8"))
    print(f"[idlegrid-trial] params={params}")
    module = importlib.import_module(os.environ.get("IDLEGRID_OBJECTIVE_MODULE", "objective"))
    started = time.time()
    value = float(module.objective(params))
    if not math.isfinite(value):
        raise ValueError(f"objective returned non-finite value {value}")
    Path("output").mkdir(exist_ok=True)
    result = {"value": value, "params": params, "duration_sec": time.time() - started}
    Path("output/objective.json").write_text(json.dumps(result), encoding="utf-8")
    print(f"[idlegrid-trial] value={value}")


if __name__ == "__main__":
    main()
