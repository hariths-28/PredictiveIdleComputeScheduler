"""Where the coordinator is and who you are (PRD Appendix E.3), in ~/.idlegrid/client.toml."""

from __future__ import annotations

import json
import os
import tomllib
from dataclasses import dataclass, field
from pathlib import Path

CLIENT_FILE = Path.home() / ".idlegrid" / "client.toml"


@dataclass
class ClientConfig:
    url: str = "http://127.0.0.1:8000"
    token: str = field(default="", repr=False)
    default_output_dir: str = "./results"


def load_client_config(
    path: Path | None = None, url: str | None = None, token: str | None = None
) -> ClientConfig:
    """The arguments win over IDLEGRID_URL and IDLEGRID_TOKEN, which win over the file."""
    path = path or CLIENT_FILE
    saved = tomllib.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
    known = {name: saved[name] for name in ("url", "token", "default_output_dir") if name in saved}
    cfg = ClientConfig(**known)
    cfg.url = (url or os.environ.get("IDLEGRID_URL") or cfg.url).rstrip("/")
    cfg.token = token or os.environ.get("IDLEGRID_TOKEN") or cfg.token
    return cfg


def save_client_config(cfg: ClientConfig, path: Path | None = None) -> Path:
    """The file holds your token, so only you may read it."""
    path = path or CLIENT_FILE
    path.parent.mkdir(parents=True, exist_ok=True)
    path.touch(mode=0o600)
    path.chmod(0o600)
    lines = [f"{name} = {json.dumps(getattr(cfg, name))}" for name in ("url", "token", "default_output_dir")]
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return path
