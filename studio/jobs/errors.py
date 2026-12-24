"""Domain errors for the jobs/result contract."""

from __future__ import annotations


class JobError(RuntimeError):
    status_code = 400
    code: str | None = None

    def __init__(self, message: str, *, errors: list[str] | None = None):
        super().__init__(message)
        self.errors = errors


class JobNotFoundError(JobError):
    status_code = 404


class ResultNotFoundError(JobError):
    status_code = 404


class JobConflictError(JobError):
    status_code = 409


class ResultConflictError(JobError):
    status_code = 409


class JobValidationError(JobError):
    status_code = 422


class ResultImportError(JobError):
    status_code = 422


class ResultValidationError(JobError):
    status_code = 422

    def __init__(self, message: str, errors: list[str] | None = None):
        super().__init__(message, errors=errors or [])


class JobPushError(JobError):
    status_code = 502


class ConfidentialContentError(JobConflictError):
    code = "confidential"
