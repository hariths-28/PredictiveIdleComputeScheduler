"""Where trained predictors are kept, and which one is live (PRD 10.4.7).

    python -m idlegrid.oracle.registry list
    python -m idlegrid.oracle.registry activate oracle-20270110-0300

A model is one .joblib file plus a .json file with its description. The active one is noted in the
`oracle_models` table, or in active.json next to the files when no database is used.
"""

from __future__ import annotations

import argparse
import json
import logging
import os
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from sqlalchemy import Engine

logger = logging.getLogger(__name__)
DEFAULT_MODEL_DIR = Path("data/models")


class ActivationRefused(RuntimeError):
    """The model may not go live."""


class ModelRegistry:
    def __init__(self, model_dir: Path | str = DEFAULT_MODEL_DIR, engine: Engine | None = None):
        self.model_dir = Path(model_dir)
        self.engine = engine
        self._active_file = self.model_dir / "active.json"

    def path(self, model_id: str) -> Path:
        return self.model_dir / f"{model_id}.joblib"

    def save(self, artifact: dict[str, Any]) -> Path:
        """Store a trained model and register it. It does not go live until it is activated."""
        import joblib

        model_id = artifact["model_id"]
        path = self.path(model_id)
        if path.exists():
            raise FileExistsError(f"{path} already exists; models are never overwritten")
        self.model_dir.mkdir(parents=True, exist_ok=True)
        joblib.dump(artifact, path)
        description = {k: v for k, v in artifact.items() if k != "models"}
        path.with_suffix(".json").write_text(json.dumps(description, indent=2), encoding="utf-8")

        if self.engine is not None:
            from idlegrid.db.repositories import models as repository

            with self.engine.begin() as conn:
                repository.register(
                    conn,
                    model_id=model_id,
                    path=path.name,
                    variant=artifact["variant"],
                    trained_at=artifact["trained_at"],
                    train_from=artifact["train_window"][0],
                    train_to=artifact["train_window"][1],
                    metrics=artifact["metrics"],
                    notes="trained on synthetic data" if artifact["synthetic"] else "",
                )
        return path

    def describe(self, model_id: str) -> dict[str, Any]:
        return json.loads(self.path(model_id).with_suffix(".json").read_text(encoding="utf-8"))

    def list_ids(self) -> list[str]:
        return sorted(p.stem for p in self.model_dir.glob("*.joblib"))

    def active_id(self) -> str | None:
        if self.engine is not None:
            from idlegrid.db.repositories import models as repository

            with self.engine.connect() as conn:
                row = repository.get_active(conn)
            return row.model_id if row else None
        if not self._active_file.exists():
            return None
        return json.loads(self._active_file.read_text(encoding="utf-8"))["model_id"]

    def load(self, model_id: str) -> dict[str, Any]:
        """Read a model file. Only load files you trained yourself: loading one can run code."""
        import joblib

        return joblib.load(self.path(model_id))

    def activate(self, model_id: str, force: bool = False) -> None:
        """Make a model live. Refused if it failed its tests or learned from made-up data."""
        about = self.describe(model_id)
        if about["synthetic"] and not force:
            raise ActivationRefused(f"{model_id} was trained on synthetic data")
        if not about["metrics"]["accepted"] and not force:
            raise ActivationRefused(f"{model_id} did not pass: {'; '.join(about['metrics']['problems'])}")

        if self.engine is not None:
            from idlegrid.db.repositories import models as repository

            with self.engine.begin() as conn:
                repository.set_active(conn, model_id)
        else:
            self._active_file.write_text(json.dumps({"model_id": model_id}), encoding="utf-8")
        logger.info("Active oracle model is now %s", model_id)


def engine_from_env() -> Engine | None:
    """The project database if IDLEGRID_DB_URL is set, otherwise None."""
    if not os.environ.get("IDLEGRID_DB_URL"):
        return None
    from idlegrid.db.engine import get_engine

    return get_engine()


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="List trained predictors or choose the live one.")
    parser.add_argument("action", choices=["list", "activate"])
    parser.add_argument("model_id", nargs="?")
    parser.add_argument("--dir", type=Path, default=DEFAULT_MODEL_DIR)
    parser.add_argument("--force", action="store_true", help="Activate even if synthetic or not accepted.")
    args = parser.parse_args(argv)
    registry = ModelRegistry(args.dir, engine_from_env())

    if args.action == "activate":
        if not args.model_id:
            parser.error("activate needs a model id")
        try:
            registry.activate(args.model_id, force=args.force)
        except ActivationRefused as refusal:
            print(f"Refused: {refusal}. Use --force to do it anyway.")
            return 1
        print(f"{args.model_id} is active. Restart the dispatcher or reload its oracle to use it.")
        return 0

    active = registry.active_id()
    for model_id in registry.list_ids():
        about = registry.describe(model_id)
        marks = [
            "accepted" if about["metrics"]["accepted"] else "not accepted",
            *(["SYNTHETIC"] if about["synthetic"] else []),
            *(["ACTIVE"] if model_id == active else []),
        ]
        print(f"{model_id}  {about['variant']}  {', '.join(marks)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
