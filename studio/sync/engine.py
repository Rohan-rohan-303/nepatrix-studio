"""High-level sync operations used by the CLI and API."""

from __future__ import annotations

import getpass
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath
from typing import Any

from ..core import index as index_module
from ..core.config import Config
from ..core.files import atomic_copy_file, sha256_file, utc_now_iso
from .git import GitError, GitRepo
from .manifest import (
    ManifestError,
    TargetNotFoundError,
    entry_from_media_file,
    list_entries,
    load_entry,
    media_file_path,
    resolve_targets,
    safe_relative_path,
    save_entry,
)



class SyncError(RuntimeError):
    pass


@dataclass
class AddResult:
    entry: dict[str, Any]
    created: bool


@dataclass
class PushResult:
    uploaded: list[str] = field(default_factory=list)
    skipped_warm: list[str] = field(default_factory=list)
    skipped_cold: list[str] = field(default_factory=list)
    failed: dict[str, str] = field(default_factory=dict)
    commit_made: bool = False


@dataclass
class OffloadResult:
    offloaded: list[str] = field(default_factory=list)
    already_cold: list[str] = field(default_factory=list)
    failed: dict[str, str] = field(default_factory=dict)
    commit_made: bool = False


@dataclass
class PullResult:
    restored: list[str] = field(default_factory=list)
    already_warm: list[str] = field(default_factory=list)
    corrupt: list[str] = field(default_factory=list)
    failed: dict[str, str] = field(default_factory=dict)
    commit_made: bool = False


@dataclass
class MutationResult:
    changed: list[str] = field(default_factory=list)
    commit_made: bool = False


@dataclass
class SyncResult:
    pulled_output: str
    entries: int
    results: int
    pushed: bool


def default_git(config: Config) -> GitRepo | None:
    repo = GitRepo(config.data_dir)
    return repo if repo.is_repo() else None


def _commit(
    git: GitRepo | None, paths: list[Path], message: str
) -> bool:
    if git is None or not paths:
        return False
    try:
        return git.commit_paths(paths, message)
    except GitError as exc:
        raise SyncError(str(exc)) from exc


def _is_relative_to(path: Path, parent: Path) -> bool:
    try:
        path.resolve().relative_to(parent.resolve())
        return True
    except (ValueError, OSError):
        return False


def _save_entry(config: Config, entry: dict[str, Any]) -> Path:
    """Write a manifest entry, then update the SQLite cache when present."""
    path = save_entry(config.data_dir, entry)
    index_module.update_asset_if_indexed(config, entry)
    return path


def add_file(
    config: Config,
    source: Path | str,
    *,
    dest: str | None = None,
    rights: dict[str, Any] | None = None,
) -> AddResult:
    source_path = Path(source).expanduser().resolve()
    if not source_path.is_file():
        raise SyncError(f"File not found: {source}")

    sha = sha256_file(source_path)
    existing = load_entry(config.data_dir, sha)
    if existing is not None:
        return AddResult(entry=existing, created=False)

    media_root = config.media_dir
    media_root.mkdir(parents=True, exist_ok=True)
    media_root_resolved = media_root.resolve()

    if dest is not None:
        rel = safe_relative_path(dest)
        target = media_root_resolved.joinpath(*PurePosixPath(rel).parts)
    elif _is_relative_to(source_path, media_root_resolved):
        rel = source_path.relative_to(media_root_resolved).as_posix()
        target = source_path
    else:
        rel = safe_relative_path(source_path.name)
        target = media_root_resolved.joinpath(*PurePosixPath(rel).parts)

    if target.exists() and target.resolve() != source_path:
        if sha256_file(target) != sha:
            raise SyncError(
                f"Destination already exists with different content: {target}; "
                "use a different --dest path"
            )

    if not target.exists():
        if not _is_relative_to(target, media_root_resolved):
            raise SyncError(f"Destination is outside media root: {target}")
        try:
            atomic_copy_file(source_path, target)
        except OSError as exc:
            raise SyncError(f"Could not copy {source_path} to {target}: {exc}") from exc

    entry = entry_from_media_file(target, rel, rights=rights, sha256=sha)
    _save_entry(config, entry)
    return AddResult(entry=entry, created=True)


def resolve_entries(config: Config, target: str) -> list[dict[str, Any]]:
    try:
        entries = list_entries(config.data_dir)
        return resolve_targets(entries, target, config.media_dir)
    except ManifestError as exc:
        raise SyncError(str(exc)) from exc


def push_entries(
    config: Config,
    entries: list[dict[str, Any]],
    hf: Any,
    git: GitRepo | None = None,
    *,
    commit: bool = True,
) -> PushResult:
    if hf is None:
        raise SyncError("Hugging Face client is required")
    git = git if git is not None else default_git(config)
    result = PushResult()
    by_sha: dict[str, dict[str, Any]] = {}
    to_upload: dict[str, Path] = {}

    for entry in entries:
        sha = entry["sha256"]
        if sha in by_sha:
            continue
        by_sha[sha] = entry
        state = entry["state"]
        if state == "warm":
            result.skipped_warm.append(sha)
            continue
        if state == "cold":
            result.skipped_cold.append(sha)
            continue
        local = media_file_path(config, entry)
        if not local.is_file():
            result.failed[sha] = f"local file missing: {entry['path']}"
            continue
        actual = sha256_file(local)
        if actual != sha:
            result.failed[sha] = f"local file changed (sha256 mismatch): {entry['path']}"
            continue
        to_upload[sha] = local

    if to_upload:
        try:
            hf.upload_blobs(to_upload)
        except Exception as exc:  # noqa: BLE001
            raise SyncError(f"HF upload failed: {exc}") from exc

        try:
            verification = hf.verify_blobs([by_sha[sha] for sha in to_upload])
        except Exception as exc:  # noqa: BLE001
            raise SyncError(f"HF verification failed: {exc}") from exc

        now = utc_now_iso()
        paths: list[Path] = []
        for sha, err in verification.items():
            if err is None:
                entry = by_sha[sha]
                entry["state"] = "warm"
                entry["remote"] = hf.remote_uri(sha)
                entry["updated_at"] = now
                paths.append(_save_entry(config, entry))
                result.uploaded.append(sha)
            else:
                result.failed[sha] = err
        for sha in to_upload:
            if sha not in verification and sha not in result.failed:
                result.failed[sha] = "remote verification returned no result"

        if commit and paths:
            result.commit_made = _commit(
                git,
                paths,
                f"sync: mark {len(paths)} blob(s) warm",
            )

    return result


def offload_entries(
    config: Config,
    entries: list[dict[str, Any]],
    hf: Any,
    git: GitRepo | None = None,
) -> OffloadResult:
    if hf is None:
        raise SyncError("Hugging Face client is required")
    git = git if git is not None else default_git(config)
    result = OffloadResult()

    unique: dict[str, dict[str, Any]] = {}
    for entry in entries:
        unique.setdefault(entry["sha256"], entry)

    protected = [
        e
        for e in unique.values()
        if e.get("pinned") or e.get("locked_by")
    ]
    if protected:
        details = ", ".join(
            f"{e['path']} ({'pinned' if e.get('pinned') else 'locked by ' + str(e.get('locked_by'))})"
            for e in protected
        )
        raise SyncError(f"Refusing to offload pinned/locked entries: {details}")

    to_process: list[dict[str, Any]] = []
    for entry in unique.values():
        if entry["state"] == "cold":
            result.already_cold.append(entry["sha256"])
        else:
            to_process.append(entry)
    if not to_process:
        return result

    push_result = push_entries(config, to_process, hf, git, commit=True)
    if push_result.failed:
        details = "; ".join(
            f"{sha}: {msg}" for sha, msg in sorted(push_result.failed.items())
        )
        raise SyncError(f"Offload aborted; push/verification failed: {details}")

    updated = [
        load_entry(config.data_dir, e["sha256"]) or e for e in to_process
    ]
    try:
        verification = hf.verify_blobs(updated)
    except Exception as exc:  # noqa: BLE001
        raise SyncError(
            f"HF remote verification failed; refusing to delete: {exc}"
        ) from exc
    defects = {sha: err for sha, err in verification.items() if err}
    if defects:
        details = "; ".join(f"{sha}: {msg}" for sha, msg in defects.items())
        raise SyncError(
            f"HF remote verification failed; refusing to delete: {details}"
        )

    now = utc_now_iso()
    paths: list[Path] = []
    for entry in updated:
        sha = entry["sha256"]
        local = media_file_path(config, entry)
        if local.exists():
            try:
                actual = sha256_file(local)
            except OSError as exc:
                result.failed[sha] = f"could not hash local file: {exc}"
                continue
            if actual != sha:
                result.failed[sha] = (
                    f"local file changed; not deleting: {entry['path']}"
                )
                continue
            try:
                local.unlink()
            except OSError as exc:
                result.failed[sha] = f"could not delete local file: {exc}"
                continue
        entry["state"] = "cold"
        entry["updated_at"] = now
        paths.append(_save_entry(config, entry))
        result.offloaded.append(sha)

    if paths:
        result.commit_made = _commit(
            git,
            paths,
            f"sync: offload {len(paths)} blob(s) to cold",
        )
    return result


def pull_entries(
    config: Config,
    entries: list[dict[str, Any]],
    hf: Any,
    git: GitRepo | None = None,
) -> PullResult:
    if hf is None:
        raise SyncError("Hugging Face client is required")
    git = git if git is not None else default_git(config)
    result = PullResult()
    paths: list[Path] = []
    now = utc_now_iso()

    seen: set[str] = set()
    for entry in entries:
        sha = entry["sha256"]
        if sha in seen:
            continue
        seen.add(sha)
        local = media_file_path(config, entry)

        if local.exists():
            try:
                actual = sha256_file(local)
            except OSError as exc:
                result.failed[sha] = f"could not hash local file: {exc}"
                continue
            if actual != sha:
                result.failed[sha] = (
                    f"local file exists but hash differs; refusing to overwrite: {entry['path']}"
                )
                continue
            if entry["state"] == "warm":
                result.already_warm.append(sha)
                continue
            if entry["state"] == "local":
                result.failed[sha] = (
                    f"local-only blob has not been pushed: {entry['path']}"
                )
                continue
            entry["state"] = "warm"
            entry["updated_at"] = now
            paths.append(_save_entry(config, entry))
            result.restored.append(sha)
            continue

        if entry["state"] == "local":
            result.failed[sha] = (
                f"local-only blob has not been pushed: {entry['path']}"
            )
            continue
        if not entry.get("remote"):
            result.failed[sha] = f"no remote copy recorded: {entry['path']}"
            continue

        downloaded: Path | None = None
        last_error = "download failed"
        hash_mismatch = False
        for attempt in (1, 2):
            try:
                candidate = Path(
                    hf.download_blob(entry, force_download=(attempt == 2))
                )
            except Exception as exc:  # noqa: BLE001
                last_error = f"download failed: {exc}"
                continue
            actual = sha256_file(candidate)
            if actual == sha:
                downloaded = candidate
                break
            hash_mismatch = True
            last_error = f"hash mismatch (got {actual})"

        if downloaded is None:
            if hash_mismatch:
                entry["state"] = "corrupt"
                entry["updated_at"] = now
                paths.append(_save_entry(config, entry))
                result.corrupt.append(sha)
                result.failed[sha] = f"corrupt remote blob: {last_error}"
            else:
                result.failed[sha] = last_error
            continue

        try:
            atomic_copy_file(downloaded, local)
        except OSError as exc:
            result.failed[sha] = f"could not restore local file: {exc}"
            continue
        entry["state"] = "warm"
        entry["updated_at"] = now
        paths.append(_save_entry(config, entry))
        result.restored.append(sha)

    if paths:
        result.commit_made = _commit(
            git,
            paths,
            f"sync: pull {len(result.restored)} blob(s) to warm",
        )
    return result


def pin_entries(
    config: Config,
    entries: list[dict[str, Any]],
    pinned: bool,
    git: GitRepo | None = None,
) -> MutationResult:
    git = git if git is not None else default_git(config)
    result = MutationResult()
    now = utc_now_iso()
    paths: list[Path] = []
    seen: set[str] = set()
    for entry in entries:
        sha = entry["sha256"]
        if sha in seen:
            continue
        seen.add(sha)
        if bool(entry["pinned"]) == pinned:
            continue
        entry["pinned"] = pinned
        entry["updated_at"] = now
        paths.append(_save_entry(config, entry))
        result.changed.append(sha)
    if paths:
        verb = "pin" if pinned else "unpin"
        result.commit_made = _commit(
            git, paths, f"sync: {verb} {len(paths)} blob(s)"
        )
    return result


def default_lock_owner() -> str:
    try:
        return getpass.getuser() or "local"
    except Exception:  # noqa: BLE001
        return "local"


def lock_entries(
    config: Config,
    entries: list[dict[str, Any]],
    locked: bool,
    *,
    owner: str | None = None,
    git: GitRepo | None = None,
) -> MutationResult:
    git = git if git is not None else default_git(config)
    owner = owner or default_lock_owner()
    result = MutationResult()
    now = utc_now_iso()
    paths: list[Path] = []
    seen: set[str] = set()
    for entry in entries:
        sha = entry["sha256"]
        if sha in seen:
            continue
        seen.add(sha)
        current = entry.get("locked_by")
        if locked:
            if current == owner:
                continue
            if current:
                raise SyncError(
                    f"{entry['path']} is already locked by {current}"
                )
            entry["locked_by"] = owner
        else:
            if not current:
                continue
            entry["locked_by"] = None
        entry["updated_at"] = now
        paths.append(_save_entry(config, entry))
        result.changed.append(sha)
    if paths:
        verb = "lock" if locked else "unlock"
        result.commit_made = _commit(
            git, paths, f"sync: {verb} {len(paths)} blob(s)"
        )
    return result


def status_report(config: Config, git: GitRepo | None = None) -> dict[str, Any]:
    git = git if git is not None else default_git(config)
    assets = index_module.list_assets(config)
    rows: list[dict[str, Any]] = []
    for asset in assets:
        local = media_file_path(config, asset["path"])
        exists = local.is_file()
        matches: bool | None = None
        changed = False
        if exists:
            try:
                matches = sha256_file(local) == asset["sha256"]
            except OSError:
                matches = False
            changed = matches is False
        rows.append(
            {
                "sha256": asset["sha256"],
                "path": asset["path"],
                "state": asset["state"],
                "size": asset["size"],
                "local_exists": exists,
                "local_hash_matches": matches,
                "changed": changed,
                "missing_local": asset["state"] in ("local", "warm") and not exists,
                "pinned": bool(asset.get("pinned")),
                "locked_by": asset.get("locked_by"),
            }
        )

    def _dir_bytes(path: Path) -> int:
        if not path.is_dir():
            return 0
        total = 0
        for child in path.rglob("*"):
            if child.is_file():
                try:
                    total += child.stat().st_size
                except OSError:
                    pass
        return total

    state_counts: dict[str, int] = {}
    for asset in assets:
        state = asset["state"]
        state_counts[state] = state_counts.get(state, 0) + 1
    summary = {
        "entries": len(assets),
        "local_only": state_counts.get("local", 0),
        "warm": state_counts.get("warm", 0),
        "cold": state_counts.get("cold", 0),
        "missing": state_counts.get("missing", 0),
        "corrupt": state_counts.get("corrupt", 0),
        "changed": sum(1 for r in rows if r["changed"]),
        "missing_local": sum(1 for r in rows if r["missing_local"]),
        "disk_usage_bytes": _dir_bytes(config.media_dir),
        "cache_usage_bytes": _dir_bytes(config.cache_dir),
        "unpushed_commits": git.unpushed_count() if git is not None else 0,
        "dirty_files": git.dirty_count() if git is not None else 0,
    }
    return {"entries": rows, "summary": summary}


def reindex(config: Config) -> dict[str, Any]:
    """Rebuild the SQLite index from data-repo files."""
    return index_module.rebuild(config)


def sync_data(config: Config, git: GitRepo | None = None) -> SyncResult:
    git = git if git is not None else default_git(config)
    if git is None or not git.is_repo():
        raise SyncError(f"data directory is not a git repository: {config.data_dir}")
    try:
        pulled = git.pull_rebase()
        index_info = reindex(config)
        try:
            git.push()
        except GitError:
            # Remote may have moved between pull and push: pull --rebase once and retry.
            git.pull_rebase()
            index_info = reindex(config)
            git.push()
    except GitError as exc:
        raise SyncError(str(exc)) from exc
    return SyncResult(
        pulled_output=pulled,
        entries=index_info["entries"],
        results=index_info["results"],
        pushed=True,
    )
