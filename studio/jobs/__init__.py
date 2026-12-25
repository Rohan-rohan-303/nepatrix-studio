"""Jobs and results contract implementation (design §7, §8.3)."""

from .context_pack import (
    extract_json_from_text,
    import_result_text,
    render_context_pack,
)
from .create import create_job
from .errors import (
    ConfidentialContentError,
    JobConflictError,
    JobError,
    JobNotFoundError,
    JobPushError,
    JobValidationError,
    ResultConflictError,
    ResultImportError,
    ResultNotFoundError,
    ResultValidationError,
)
from .lifecycle import (
    claim_job,
    fail_job,
    release_stale_claims,
    reopen_job,
    submit_job,
    validate_output_against_job,
)
from .repository import (
    JOB_STATES,
    JOB_TYPES,
    list_jobs,
    load_job,
)
from .review import (
    accept_result,
    compute_result_diff,
    load_result,
    reject_result,
    update_claim_verified,
)

__all__ = [
    "JOB_STATES",
    "JOB_TYPES",
    "ConfidentialContentError",
    "JobConflictError",
    "JobError",
    "JobNotFoundError",
    "JobPushError",
    "JobValidationError",
    "ResultConflictError",
    "ResultImportError",
    "ResultNotFoundError",
    "ResultValidationError",
    "accept_result",
    "claim_job",
    "compute_result_diff",
    "create_job",
    "extract_json_from_text",
    "fail_job",
    "import_result_text",
    "list_jobs",
    "load_job",
    "load_result",
    "reject_result",
    "release_stale_claims",
    "render_context_pack",
    "reopen_job",
    "submit_job",
    "update_claim_verified",
    "validate_output_against_job",
]
