"""All HTTP calls from a laptop to the dispatcher (PRD 10.1.8 and Appendix B.1).

Laptops only ever make outgoing calls, so they work behind any firewall that lets them browse the web.
"""

from __future__ import annotations

import hashlib
from pathlib import Path

import requests

from idlegrid.common.models import Heartbeat, HeartbeatResponse, JobResult, UsageBatch, UsageBatchResponse

UPLOAD_TIMEOUT_SEC = 120.0


class DispatcherUnavailable(Exception):
    """No answer, or the dispatcher has a problem of its own. Trying again later makes sense."""


class RequestRejected(Exception):
    """The dispatcher understood the request and refused it. Trying again won't help."""

    def __init__(self, status_code: int, message: str):
        super().__init__(f"{message} (HTTP {status_code})")
        self.status_code = status_code


class StaleAttemptError(RequestRejected):
    """The job has moved on without this attempt."""


class BundleIntegrityError(Exception):
    """The downloaded bundle is not the one the dispatcher sent."""


class DispatcherClient:
    def __init__(self, base_url: str, token: str, timeout_sec: float = 5.0):
        self.base_url = base_url.rstrip("/")
        self.timeout_sec = timeout_sec
        self._session = requests.Session()
        self._session.headers["Authorization"] = f"Bearer {token}"

    def _request(self, method: str, path: str, **kwargs) -> requests.Response:
        kwargs.setdefault("timeout", self.timeout_sec)
        try:
            response = self._session.request(method, self.base_url + path, **kwargs)
        except requests.RequestException as e:
            raise DispatcherUnavailable(f"{self.base_url} can't be reached: {type(e).__name__}") from e
        if response.ok:
            return response
        try:
            message = response.json().get("message", response.text)
        except (ValueError, AttributeError):
            message = response.text[:200]
        if response.status_code >= 500:
            raise DispatcherUnavailable(f"{message} (HTTP {response.status_code})")
        if response.status_code == 409:
            raise StaleAttemptError(409, message)
        raise RequestRejected(response.status_code, message)

    def heartbeat(self, hb: Heartbeat) -> HeartbeatResponse:
        response = self._request("POST", "/api/v1/heartbeat", json=hb.model_dump(mode="json"))
        return HeartbeatResponse.model_validate(response.json())

    def post_usage(self, batch: UsageBatch) -> UsageBatchResponse:
        body = batch.model_dump(mode="json")
        response = self._request("POST", "/api/v1/usage", json=body, timeout=UPLOAD_TIMEOUT_SEC)
        return UsageBatchResponse.model_validate(response.json())

    def download_bundle(self, url_path: str, dest: Path, expected_sha256: str) -> None:
        digest = hashlib.sha256()
        response = self._request("GET", url_path, stream=True)
        try:
            with response, open(dest, "wb") as f:
                for chunk in response.iter_content(chunk_size=1024 * 1024):
                    digest.update(chunk)
                    f.write(chunk)
        except requests.RequestException as e:
            raise DispatcherUnavailable("The download broke off") from e
        if digest.hexdigest() != expected_sha256:
            raise BundleIntegrityError(f"{dest.name} does not match its checksum")

    def post_logs(self, attempt_id: str, offset: int, text: str) -> int:
        """Returns the offset the dispatcher wants next."""
        body = {"offset": offset, "text": text}
        return self._request("POST", f"/api/v1/attempts/{attempt_id}/logs", json=body).json()["next_offset"]

    def post_result(self, attempt_id: str, result: JobResult, result_zip: Path | None) -> None:
        path = f"/api/v1/attempts/{attempt_id}/result"
        data = {"result_json": result.model_dump_json()}
        if result_zip is None:
            self._request("POST", path, data=data, timeout=UPLOAD_TIMEOUT_SEC)
            return
        with open(result_zip, "rb") as f:
            files = {"result_bundle": (result_zip.name, f, "application/zip")}
            self._request("POST", path, data=data, files=files, timeout=UPLOAD_TIMEOUT_SEC)
