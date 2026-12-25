"""The dispatcher's API, as seen by gridctl. Every method returns plain JSON data."""

from __future__ import annotations

import requests

from idlegrid.cli.config import ClientConfig

TIMEOUT_SEC = 15.0
UPLOAD_TIMEOUT_SEC = 300.0


class CliError(Exception):
    """Something to tell the user. `exit_code`: 1 = wrong usage, 2 = refused, 3 = no connection."""

    def __init__(self, message: str, exit_code: int):
        super().__init__(message)
        self.exit_code = exit_code


class GridClient:
    def __init__(self, cfg: ClientConfig):
        self.cfg = cfg
        self._session = requests.Session()
        self._session.headers["Authorization"] = f"Bearer {cfg.token}"

    def request(self, method: str, path: str, **kwargs) -> requests.Response:
        kwargs.setdefault("timeout", TIMEOUT_SEC)
        try:
            response = self._session.request(method, f"{self.cfg.url}/api/v1{path}", **kwargs)
        except requests.RequestException as e:
            raise CliError(f"Can't reach the coordinator at {self.cfg.url} ({type(e).__name__})", 3) from e
        if response.ok:
            return response
        if response.status_code == 401:
            raise CliError("Not logged in. Run: gridctl login --url URL --token TOKEN", 2)
        try:
            message = response.json()["message"]
        except (ValueError, KeyError, TypeError):
            message = response.text[:300]
        raise CliError(f"{message} (HTTP {response.status_code})", 2)

    def get(self, path: str, **params):
        params = {name: value for name, value in params.items() if value is not None}
        return self.request("GET", path, params=params).json()

    def post(self, path: str, **kwargs):
        return self.request("POST", path, **kwargs).json()

    def upload(self, path: str, bundle: bytes, **form):
        files = {"bundle": ("job.zip", bundle, "application/zip")}
        return self.post(path, files=files, data=form, timeout=UPLOAD_TIMEOUT_SEC)

    def download(self, path: str) -> bytes:
        return self.request("GET", path, timeout=UPLOAD_TIMEOUT_SEC).content
