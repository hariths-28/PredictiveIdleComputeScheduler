"""Errors the API turns into an ErrorResponse with the right status code (PRD Appendix B)."""

from __future__ import annotations


class ApiError(Exception):
    def __init__(self, status_code: int, error: str, message: str):
        super().__init__(message)
        self.status_code = status_code
        self.error = error
        self.message = message


def not_found(what: str) -> ApiError:
    return ApiError(404, "not_found", f"{what} not found")


def forbidden(message: str) -> ApiError:
    return ApiError(403, "forbidden", message)


def stale_attempt() -> ApiError:
    return ApiError(409, "stale_attempt", "This attempt is over; its job has moved on")
