"""Git + Hugging Face job runner (design §8.2, §10).

Safe by default:
- ``RUN_MODE`` defaults to ``dry_run`` (local commits only, no git push, no HF upload).
- Tokens are read from arguments or environment variables and never printed or committed.
- Every output is validated against ``job.output_schema`` before pushing.
- Every downloaded blob is verified against its manifest SHA-256 hash.
"""

from __future__ import annotations

import hashlib
import json
import os
import subprocess
import tempfile
from datetime import datetime, timezone
from pathlib import Path, PurePosixPath
from typing import Any, Callable, Iterable, Literal

from jsonschema import Draft202012Validator, FormatChecker

RunMode = Literal["dry_run", "resume", "overwrite"]
VALID_RUN_MODES: tuple[str, ...] = ("dry_run", "resume", "overwrite")


class RunnerError(RuntimeError):
    """Base error raised by :class:`Runner`."""


class RunnerValidationError(RunnerError):
    """Raised when a job output or result fails JSON Schema validation."""

    def __init__(self, message: str, errors: list[str] | None = None):
        super().__init__(message)
        self.errors = list(errors or [])


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _atomic_write_json(path: Path, data: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=".tmp-", suffix=".json", dir=str(path.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump(data, fh, ensure_ascii=False, indent=2)
            fh.write("\n")
        os.replace(tmp_name, path)
    except Exception:
        try:
            os.unlink(tmp_name)
        except OSError:
            pass
        raise


def _read_json(path: Path) -> Any:
    with open(path, encoding="utf-8") as fh:
        return json.load(fh)


def _normalize_run_mode(value: str | None) -> RunMode:
    raw = (value if value is not None else os.environ.get("RUN_MODE", "dry_run")).strip().lower()
    if raw not in VALID_RUN_MODES:
        raise RunnerError(
            f"Invalid RUN_MODE {raw!r}; expected one of {', '.join(VALID_RUN_MODES)}"
        )
    return raw  # type: ignore[return-value]


def _normalize_git_url(data_repo: str, github_token: str | None) -> str:
    repo = data_repo.strip()
    if repo.startswith(("http://", "https://", "git@", "file://")):
        url = repo
    elif "/" in repo and not Path(repo).exists():
        # Allow shorthand like "github.com/user/repo" or "user/repo".
        if repo.startswith("github.com/"):
            url = f"https://{repo}"
        else:
            url = f"https://github.com/{repo}"
    else:
        return repo
    if url.startswith("https://") and github_token and "@" not in url.split("/", 3)[2]:
        return url.replace("https://", f"https://x-access-token:{github_token}@", 1)
    return url


def _safe_rel_path(root: Path, rel: str) -> Path:
    normalized = rel.replace("\\", "/").strip()
    if not normalized or normalized.startswith("/"):
        raise RunnerError(f"Input path must be relative: {rel!r}")
    parts = PurePosixPath(normalized).parts
    if any(part == ".." for part in parts):
        raise RunnerError(f"Input path must not contain '..': {rel!r}")
    resolved_root = root.resolve()
    target = (root / normalized).resolve()
    try:
        target.relative_to(resolved_root)
    except ValueError as exc:
        raise RunnerError(f"Input path escapes data repository: {rel!r}") from exc
    return target


def validate_output(output: Any, schema_path: Path) -> list[str]:
    """Validate ``output`` against a JSON Schema file; raise on errors."""
    schema_path = Path(schema_path)
    if not schema_path.is_file():
        raise RunnerValidationError(
            f"Schema file not found: {schema_path}",
            errors=[f"schema file not found: {schema_path}"],
        )
    schema = _read_json(schema_path)
    validator = Draft202012Validator(schema, format_checker=FormatChecker())
    errors = sorted(validator.iter_errors(output), key=lambda e: (e.json_path, e.message))
    if errors:
        formatted = [f"{e.json_path}: {e.message}" for e in errors]
        raise RunnerValidationError(
            f"{schema_path.name}: {'; '.join(formatted)}",
            errors=formatted,
        )
    return []


class Runner:
    """Portable Nepatrix job runner for local, agentic, and Kaggle/Colab execution."""

    def __init__(
        self,
        *,
        data_repo: str | None = None,
        hf_repo: str | None = None,
        runner_id: str,
        data_dir: str | Path | None = None,
        work_dir: str | Path | None = None,
        github_token: str | None = None,
        hf_token: str | None = None,
        run_mode: str | None = None,
        hf_client: Any = None,
    ) -> None:
        clean_id = (runner_id or "").strip()
        if not clean_id:
            raise RunnerError("runner_id must be a non-empty string")
        self.runner_id = clean_id
        self.hf_repo = hf_repo
        self.run_mode: RunMode = _normalize_run_mode(run_mode)
        self._github_token = github_token or os.environ.get("GITHUB_TOKEN") or None
        self._hf_token = hf_token or os.environ.get("HF_TOKEN") or None
        self._hf_client = hf_client

        if data_dir is not None:
            self.data_dir = Path(data_dir).resolve()
        elif work_dir is not None:
            self.data_dir = Path(work_dir).resolve()
        else:
            self.data_dir = (Path.cwd() / "nepatrix-data").resolve()

        self.cache_dir = self.data_dir.parent / ".nepatrix_runner_cache"
        self.data_repo = data_repo

        if not (self.data_dir / ".git").exists():
            if not data_repo:
                raise RunnerError(
                    f"data_dir {self.data_dir} is not a git repo and no data_repo was given"
                )
            self._clone_repo(data_repo)

    def __repr__(self) -> str:
        return (
            f"Runner(runner_id={self.runner_id!r}, data_dir={str(self.data_dir)!r}, "
            f"hf_repo={self.hf_repo!r}, run_mode={self.run_mode!r})"
        )

    def _redact(self, text: str) -> str:
        out = text
        for secret in (self._github_token, self._hf_token):
            if secret:
                out = out.replace(secret, "***")
        return out

    def _git(self, *args: str, check: bool = True) -> subprocess.CompletedProcess[str]:
        proc = subprocess.run(
            ["git", *args],
            cwd=str(self.data_dir),
            capture_output=True,
            text=True,
        )
        if check and proc.returncode != 0:
            msg = self._redact((proc.stderr or proc.stdout or "").strip())
            raise RunnerError(f"git {' '.join(args)} failed: {msg}")
        return proc

    def _clone_repo(self, data_repo: str) -> None:
        self.data_dir.parent.mkdir(parents=True, exist_ok=True)
        url = _normalize_git_url(data_repo, self._github_token)
        proc = subprocess.run(
            ["git", "clone", url, str(self.data_dir)],
            capture_output=True,
            text=True,
        )
        if proc.returncode != 0:
            msg = self._redact((proc.stderr or proc.stdout or "").strip())
            raise RunnerError(f"git clone failed: {msg}")

    def _has_origin(self) -> bool:
        proc = self._git("remote", "get-url", "origin", check=False)
        return proc.returncode == 0 and bool((proc.stdout or "").strip())

    def _commit_paths(self, paths: list[Path], message: str) -> bool:
        rels: list[str] = []
        for path in paths:
            try:
                rels.append(path.resolve().relative_to(self.data_dir).as_posix())
            except ValueError:
                rels.append(str(path))
        if not rels:
            return False
        self._git("add", "-A", "--", *rels)
        staged = self._git("diff", "--cached", "--quiet", check=False)
        if staged.returncode == 0:
            return False
        identity: list[str] = []
        if not self._git("config", "--get", "user.email", check=False).stdout.strip():
            identity = ["-c", f"user.name={self.runner_id}", "-c", "user.email=runner@nepatrix.local"]
        self._git(*identity, "commit", "-m", message)
        return True

    def _push_if_enabled(self) -> bool:
        if self.run_mode == "dry_run" or not self._has_origin():
            return False
        self._git("push")
        return True

    def pull(self) -> str:
        """Pull latest changes from ``origin`` (no-op if no remote configured)."""
        if not self._has_origin():
            return ""
        proc = self._git("pull", "--rebase", check=False)
        if proc.returncode != 0:
            self._git("rebase", "--abort", check=False)
            msg = self._redact((proc.stderr or proc.stdout or "").strip())
            raise RunnerError(f"git pull --rebase failed: {msg}")
        return (proc.stdout or "").strip()

    def log_event(self, job_id: str, event: str, **data: Any) -> Path:
        """Append a structured log record to ``results/<job_id>.log.jsonl``."""
        log_path = self.data_dir / "results" / f"{job_id}.log.jsonl"
        log_path.parent.mkdir(parents=True, exist_ok=True)
        entry = {
            "at": _utc_now_iso(),
            "runner": self.runner_id,
            "run_mode": self.run_mode,
            "event": event,
            **data,
        }
        with open(log_path, "a", encoding="utf-8") as fh:
            fh.write(json.dumps(entry, ensure_ascii=False) + "\n")
        return log_path

    def validate(self, output: Any, schema_path: str) -> list[str]:
        """Validate ``output`` against a schema relative to the data repo."""
        return validate_output(output, _safe_rel_path(self.data_dir, schema_path))

    def _result_exists(self, job_id: str) -> bool:
        return (self.data_dir / "results" / f"{job_id}.json").is_file()

    def claim(
        self,
        types: Iterable[str] | None = None,
        limit: int = 1,
    ) -> list[dict[str, Any]]:
        """Claim up to ``limit`` open jobs using git optimistic locking."""
        if limit <= 0:
            return []
        type_filter = set(types) if types is not None else None
        if self._has_origin() and self.run_mode != "dry_run":
            self.pull()

        open_dir = self.data_dir / "jobs" / "open"
        if not open_dir.is_dir():
            return []

        claimed: list[dict[str, Any]] = []
        candidates = sorted(open_dir.glob("*.json"))
        for open_path in candidates:
            if len(claimed) >= limit:
                break
            if not open_path.is_file():
                continue
            job = _read_json(open_path)
            if type_filter is not None and job.get("type") not in type_filter:
                continue
            job_id = job["id"]
            if self.run_mode == "resume" and self._result_exists(job_id):
                continue

            claimed_path = self.data_dir / "jobs" / "claimed" / open_path.name
            updated = dict(job)
            updated["status"] = "claimed"
            updated["claim"] = {"runner": self.runner_id, "at": _utc_now_iso()}
            _atomic_write_json(claimed_path, updated)
            try:
                open_path.unlink()
            except FileNotFoundError:
                continue
            self._commit_paths([open_path, claimed_path], f"claim {job_id}")

            if self.run_mode != "dry_run" and self._has_origin():
                proc = self._git("push", check=False)
                if proc.returncode != 0:
                    # Another runner claimed first: reset our commit, pull, and try the next job.
                    self._git("reset", "--hard", "HEAD~1", check=False)
                    self.pull()
                    continue

            self.log_event(job_id, "claimed", job_type=job.get("type"))
            claimed.append(updated)
        return claimed

    def heartbeat(self, job: dict[str, Any]) -> dict[str, Any]:
        """Refresh ``claim.at`` on a claimed job."""
        job_id = job["id"]
        claimed_path = self.data_dir / "jobs" / "claimed" / f"{job_id}.json"
        if not claimed_path.is_file():
            raise RunnerError(f"Claimed job file not found: {claimed_path.name}")
        current = _read_json(claimed_path)
        current["claim"] = {"runner": self.runner_id, "at": _utc_now_iso()}
        _atomic_write_json(claimed_path, current)
        self._commit_paths([claimed_path], f"heartbeat {job_id}")
        self._push_if_enabled()
        self.log_event(job_id, "heartbeat")
        return current

    def _find_input(self, job: dict[str, Any], name_or_ref: str, *, kind: str) -> dict[str, Any]:
        for item in job.get("inputs") or []:
            if item.get("kind") != kind:
                continue
            if (
                item.get("name") == name_or_ref
                or item.get("ref") == name_or_ref
                or item.get("path") == name_or_ref
            ):
                return item
        raise RunnerError(f"Input {name_or_ref!r} (kind={kind}) not found on job {job.get('id')}")

    def fetch_text(self, job: dict[str, Any], name_or_ref: str) -> str:
        """Read a ``kind: text`` input from the data repo."""
        item = self._find_input(job, name_or_ref, kind="text")
        path = _safe_rel_path(self.data_dir, item["ref"])
        if not path.is_file():
            raise RunnerError(f"Text input file missing: {item['ref']}")
        return path.read_text(encoding="utf-8")

    def _download_hf_blob(self, sha256: str) -> Path:
        blob_path = f"blobs/sha256/{sha256[:2]}/{sha256}"
        if self._hf_client is not None:
            return Path(self._hf_client.download_blob({"sha256": sha256}))
        if not self.hf_repo:
            raise RunnerError("hf_repo is required to download blob inputs")
        from huggingface_hub import hf_hub_download

        self.cache_dir.mkdir(parents=True, exist_ok=True)
        local = hf_hub_download(
            repo_id=self.hf_repo,
            repo_type="dataset",
            filename=blob_path,
            token=self._hf_token,
            cache_dir=str(self.cache_dir),
        )
        return Path(local)

    def _upload_hf_blobs(self, uploads: dict[str, Path]) -> None:
        if not uploads or self.run_mode == "dry_run":
            return
        if self._hf_client is not None:
            self._hf_client.upload_blobs(uploads)
            return
        if not self.hf_repo:
            raise RunnerError("hf_repo is required to upload artifact blobs")
        from huggingface_hub import CommitOperationAdd, HfApi

        api = HfApi(token=self._hf_token)
        ops = [
            CommitOperationAdd(
                path_in_repo=f"blobs/sha256/{sha[:2]}/{sha}",
                path_or_fileobj=str(path),
            )
            for sha, path in sorted(uploads.items())
        ]
        api.create_commit(
            repo_id=self.hf_repo,
            repo_type="dataset",
            operations=ops,
            commit_message=f"runner {self.runner_id}: upload {len(ops)} artifact(s)",
        )

    def fetch_input(self, job: dict[str, Any], name_or_ref: str) -> Path:
        """Download a ``kind: blob`` input from HF and verify its SHA-256 hash."""
        item = self._find_input(job, name_or_ref, kind="blob")
        ref = str(item["ref"])
        if not ref.startswith("sha256:") or len(ref) != 7 + 64:
            raise RunnerError(f"Invalid blob ref: {ref!r}")
        expected_sha = ref.split(":", 1)[1]
        local_path = self._download_hf_blob(expected_sha)
        actual_sha = _sha256_file(local_path)
        if actual_sha != expected_sha:
            raise RunnerError(
                f"SHA-256 mismatch for blob {expected_sha}: got {actual_sha}"
            )
        self.log_event(job["id"], "input_fetched", input=name_or_ref, sha256=expected_sha)
        return local_path

    def submit(
        self,
        job: dict[str, Any],
        *,
        output: Any,
        artifacts: list[dict[str, Any]] | None = None,
        model: str,
        cost_npr: float = 0.0,
        notes: str | None = None,
    ) -> dict[str, Any]:
        """Validate output, write ``results/<id>.json``, and move job to ``done/``."""
        job_id = job["id"]
        result_path = self.data_dir / "results" / f"{job_id}.json"
        if result_path.is_file() and self.run_mode == "resume":
            raise RunnerError(
                f"Result already exists for {job_id} and RUN_MODE='resume'; use overwrite to replace"
            )

        self.validate(output, job["output_schema"])

        artifact_entries: list[dict[str, Any]] = []
        uploads: dict[str, Path] = {}
        for art in artifacts or []:
            sha = art["sha256"]
            local_file = art.get("local_path")
            if local_file is not None:
                uploads[sha] = Path(local_file)
            artifact_entries.append(
                {
                    "sha256": sha,
                    "path": art["path"],
                    "ai_generated": bool(art.get("ai_generated", False)),
                }
            )
        if uploads:
            self._upload_hf_blobs(uploads)

        result: dict[str, Any] = {
            "job_id": job_id,
            "schema": "result.v1",
            "runner": self.runner_id,
            "model": model,
            "produced_at": _utc_now_iso(),
            "output": output,
            "artifacts": artifact_entries,
            "cost": {"npr": float(cost_npr)},
            "notes": notes,
        }
        self.validate(result, "schemas/result.v1.json")

        _atomic_write_json(result_path, result)
        log_path = self.log_event(job_id, "submitted", model=model, cost_npr=float(cost_npr))

        claimed_path = self.data_dir / "jobs" / "claimed" / f"{job_id}.json"
        done_path = self.data_dir / "jobs" / "done" / f"{job_id}.json"
        done_job = dict(job)
        done_job["status"] = "done"
        _atomic_write_json(done_path, done_job)

        to_commit = [result_path, done_path, log_path]
        if claimed_path.is_file():
            claimed_path.unlink()
            to_commit.append(claimed_path)
        self._commit_paths(to_commit, f"result {job_id}")
        self._push_if_enabled()
        return result

    def fail(self, job: dict[str, Any], error: str) -> dict[str, Any]:
        """Move a job to ``jobs/failed/`` with an error message."""
        job_id = job["id"]
        clean_error = (error or "").strip() or "unknown error"
        failed_job = dict(job)
        failed_job["status"] = "failed"
        failed_job["error"] = clean_error

        claimed_path = self.data_dir / "jobs" / "claimed" / f"{job_id}.json"
        open_path = self.data_dir / "jobs" / "open" / f"{job_id}.json"
        failed_path = self.data_dir / "jobs" / "failed" / f"{job_id}.json"
        _atomic_write_json(failed_path, failed_job)
        log_path = self.log_event(job_id, "failed", error=clean_error)

        to_commit = [failed_path, log_path]
        for prev in (claimed_path, open_path):
            if prev.is_file():
                prev.unlink()
                to_commit.append(prev)
        self._commit_paths(to_commit, f"fail {job_id}")
        self._push_if_enabled()
        return failed_job

    def run_once(
        self,
        handler: Callable[[Runner, dict[str, Any]], tuple[Any, list[dict[str, Any]] | None] | Any],
        *,
        types: Iterable[str] | None = None,
        limit: int = 1,
        model: str = "custom",
    ) -> list[dict[str, Any]]:
        """Claim up to ``limit`` jobs, run ``handler(runner, job)``, and submit or fail each."""
        results: list[dict[str, Any]] = []
        for job in self.claim(types=types, limit=limit):
            try:
                raw = handler(self, job)
                if isinstance(raw, tuple) and len(raw) == 2:
                    output, artifacts = raw
                else:
                    output, artifacts = raw, None
                results.append(
                    self.submit(job, output=output, artifacts=artifacts, model=model)
                )
            except Exception as exc:
                self.fail(job, str(exc))
        return results
