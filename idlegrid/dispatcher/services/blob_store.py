"""Files the Dispatcher keeps on disk: job bundles, results and logs."""

from __future__ import annotations

import hashlib
import os
import secrets
from pathlib import Path
from typing import BinaryIO

from idlegrid.dispatcher.errors import ApiError

COPY_CHUNK = 1024 * 1024
LOG_READ_BYTES = 256 * 1024


def decode_whole_chars(data: bytes) -> str:
    """Decodes UTF-8, leaving out a character that is cut off at the end."""
    try:
        return data.decode("utf-8")
    except UnicodeDecodeError as e:
        if len(data) - e.start < 4 and e.reason == "unexpected end of data":
            return data[: e.start].decode("utf-8")
        return data.decode("utf-8", errors="replace")


class BlobStore:
    def __init__(self, data_dir: Path):
        self.root = data_dir.resolve()
        for folder in ("bundles", "results", "logs"):
            (self.root / folder).mkdir(parents=True, exist_ok=True)

    def path(self, relative: str) -> Path:
        return self.root / relative

    def save(self, relative: str, source: BinaryIO, max_bytes: int) -> tuple[str, int]:
        """Stores a stream and returns (sha256, size). Readers never see a half-written file."""
        target = self.path(relative)
        temporary = target.with_name(f"{target.name}.{secrets.token_hex(4)}.tmp")
        digest, size = hashlib.sha256(), 0
        try:
            with open(temporary, "wb") as f:
                while chunk := source.read(COPY_CHUNK):
                    size += len(chunk)
                    if size > max_bytes:
                        raise ApiError(413, "too_large", f"The file is over {max_bytes // 1024**2} MB")
                    digest.update(chunk)
                    f.write(chunk)
            os.replace(temporary, target)
        finally:
            temporary.unlink(missing_ok=True)
        return digest.hexdigest(), size

    # Logs: one file per job, holding all of its attempts one after the other.
    def _log_path(self, job_id: str) -> Path:
        return self.path(f"logs/{job_id}.log")

    def append_log(self, job_id: str, data: bytes) -> None:
        with open(self._log_path(job_id), "ab") as f:
            f.write(data)

    def read_log(self, job_id: str, offset: int) -> tuple[str, int, bool]:
        """Returns (text, next offset, whether that reaches the end of the file). Offsets count bytes."""
        path = self._log_path(job_id)
        if not path.exists():
            return "", 0, True
        with open(path, "rb") as f:
            f.seek(offset)
            data = f.read(LOG_READ_BYTES)
            size = f.seek(0, os.SEEK_END)
        text = decode_whole_chars(data)
        whole = len(text.encode("utf-8")) if "\ufffd" not in text else len(data)
        next_offset = offset + whole
        return text, next_offset, next_offset >= size
