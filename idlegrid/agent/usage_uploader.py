"""Sends the usage CSV files to the dispatcher.

A small cursor file remembers how far we got, and moves only after the dispatcher has confirmed.
Rows logged while the dispatcher was off are therefore sent later, and rows sent twice are ignored there.
"""

from __future__ import annotations

import csv
import json
import logging
from pathlib import Path

from pydantic import ValidationError

from idlegrid.agent.client import DispatcherClient
from idlegrid.common.models import UsageBatch, UsageSample
from idlegrid.common.timeutil import parse_iso_utc

logger = logging.getLogger("idlegrid.agent.upload")

BATCH_ROWS = 2000


def parse_row(row: dict[str, str], node_id: str) -> UsageSample:
    """One CSV row as a UsageSample; empty fields mean 'unknown'."""
    values = {name: (value if value != "" else None) for name, value in row.items()}
    # The ID in the row may come from a run before the laptop's ID was saved. It is the same laptop.
    return UsageSample.model_validate(values | {"ts_utc": parse_iso_utc(row["ts_utc"]), "node_id": node_id})


class UsageUploader:
    def __init__(self, usage_dir: Path, node_id: str, client: DispatcherClient):
        self.usage_dir = usage_dir
        self.node_id = node_id
        self.client = client
        self.cursor_path = usage_dir / ".upload_cursor"

    def _read_cursor(self) -> tuple[str, int]:
        """(file name, number of its data rows already sent)"""
        try:
            cursor = json.loads(self.cursor_path.read_text(encoding="utf-8"))
            return cursor["file"], cursor["line"]
        except (OSError, ValueError, KeyError):
            return "", 0  # sending everything again is safe

    def _save_cursor(self, file: str, line: int) -> None:
        temporary = self.cursor_path.with_suffix(".tmp")
        temporary.write_text(json.dumps({"file": file, "line": line}), encoding="utf-8")
        temporary.replace(self.cursor_path)

    def upload_pending(self) -> int:
        """Sends everything new and returns the number of rows. Raises if the dispatcher can't be reached."""
        sent = 0
        last_file, done = self._read_cursor()
        for path in sorted(self.usage_dir.glob("*.csv")):
            if path.name < last_file:
                continue
            if path.name > last_file:
                done = 0
            rows = self._complete_rows(path)
            while done < len(rows):
                batch = rows[done : done + BATCH_ROWS]
                samples = self._parse(batch, path.name)
                if samples:
                    self.client.post_usage(UsageBatch(node_id=self.node_id, samples=samples))
                done += len(batch)
                sent += len(samples)
                self._save_cursor(path.name, done)
        return sent

    @staticmethod
    def _complete_rows(path: Path) -> list[dict[str, str]]:
        """All rows except a last one that is still being written."""
        text = path.read_text(encoding="utf-8")
        return list(csv.DictReader(text[: text.rfind("\n") + 1].splitlines()))

    def _parse(self, rows: list[dict[str, str]], file: str) -> list[UsageSample]:
        samples = []
        for row in rows:
            try:
                samples.append(parse_row(row, self.node_id))
            except (ValidationError, ValueError, KeyError, TypeError, AttributeError) as e:
                logger.warning("Skipping an unreadable row in %s: %s", file, e)
        return samples
