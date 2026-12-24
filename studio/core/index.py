"""Rebuildable SQLite index of data-repo files.

The files are the source of truth. This index is a cache stored at
``<root>/.studio/index.sqlite`` and can always be rebuilt with ``studio reindex``.
"""

from __future__ import annotations

import json
import os
import re
import sqlite3
import tempfile
from contextlib import closing
from pathlib import Path
from typing import Any

from .config import Config
from .files import utc_now_iso
from .schemas import SchemaValidationError, validate_with_schema

INDEX_SCHEMA_VERSION = 1
SHA256_RE = re.compile(r"^[0-9a-f]{64}$")

SCHEMA_SQL = """
CREATE TABLE meta (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
);

CREATE TABLE assets (
    sha256 TEXT PRIMARY KEY,
    path TEXT NOT NULL,
    size INTEGER NOT NULL,
    mime TEXT NOT NULL,
    remote TEXT,
    state TEXT NOT NULL,
    pinned INTEGER NOT NULL,
    locked_by TEXT,
    duration_s REAL,
    fps TEXT,
    width INTEGER,
    height INTEGER,
    start_tc TEXT,
    permission TEXT,
    licence TEXT,
    ai_generated INTEGER NOT NULL,
    source_url TEXT,
    added_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    manifest_file TEXT NOT NULL
);
CREATE INDEX idx_assets_path ON assets(path);
CREATE INDEX idx_assets_state ON assets(state);

CREATE TABLE stories (
    slug TEXT PRIMARY KEY,
    title TEXT NOT NULL,
    series TEXT NOT NULL,
    status TEXT NOT NULL,
    priority INTEGER NOT NULL,
    platforms_json TEXT NOT NULL,
    owner TEXT NOT NULL,
    gates_json TEXT NOT NULL,
    confidential INTEGER NOT NULL,
    killed_reason TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    file_path TEXT NOT NULL
);
CREATE INDEX idx_stories_status ON stories(status);
CREATE INDEX idx_stories_series ON stories(series);

CREATE TABLE jobs (
    id TEXT PRIMARY KEY,
    type TEXT NOT NULL,
    story TEXT,
    status TEXT NOT NULL,
    prompt TEXT,
    output_schema TEXT NOT NULL,
    params_json TEXT NOT NULL,
    inputs_json TEXT NOT NULL,
    constraints_json TEXT NOT NULL,
    runner TEXT,
    claimed_at TEXT,
    error TEXT,
    created_at TEXT NOT NULL,
    file_path TEXT NOT NULL
);
CREATE INDEX idx_jobs_status ON jobs(status);
CREATE INDEX idx_jobs_story ON jobs(story);
CREATE INDEX idx_jobs_type ON jobs(type);

CREATE TABLE results (
    job_id TEXT PRIMARY KEY,
    runner TEXT NOT NULL,
    model TEXT NOT NULL,
    produced_at TEXT NOT NULL,
    cost_npr REAL NOT NULL,
    output_json TEXT NOT NULL,
    artifacts_json TEXT NOT NULL,
    notes TEXT,
    file_path TEXT NOT NULL
);
CREATE INDEX idx_results_produced_at ON results(produced_at);
"""


class IndexBuildError(RuntimeError):
    """Raised when the index cannot be rebuilt from the current data files."""


def index_path(config: Config) -> Path:
    return config.studio_dir / "index.sqlite"


def _connect(db_path: Path) -> sqlite3.Connection:
    conn = sqlite3.connect(str(db_path))
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def _read_document(
    path: Path, rel_path: str, data_dir: Path, schema_filename: str
) -> dict[str, Any]:
    try:
        with open(path, encoding="utf-8") as fh:
            document = json.load(fh)
    except (OSError, json.JSONDecodeError, UnicodeDecodeError) as exc:
        raise IndexBuildError(f"{rel_path}: invalid JSON: {exc}") from exc
    try:
        validate_with_schema(
            document, Path(data_dir) / "schemas" / schema_filename
        )
    except SchemaValidationError as exc:
        raise IndexBuildError(f"{rel_path}: {exc}") from exc
    if not isinstance(document, dict):
        raise IndexBuildError(f"{rel_path}: document must be a JSON object")
    return document


def _asset_values(entry: dict[str, Any]) -> tuple[Any, ...]:
    media = entry.get("media") or {}
    rights = entry.get("rights") or {}
    sha = entry["sha256"]
    return (
        sha,
        entry["path"],
        int(entry["size"]),
        entry["mime"],
        entry.get("remote"),
        entry["state"],
        1 if entry.get("pinned") else 0,
        entry.get("locked_by"),
        media.get("duration_s"),
        media.get("fps"),
        media.get("width"),
        media.get("height"),
        media.get("start_tc"),
        rights.get("permission"),
        rights.get("licence"),
        1 if rights.get("ai_generated") else 0,
        rights.get("source_url"),
        entry["added_at"],
        entry["updated_at"],
        f"manifest/{sha[:2]}/{sha}.json",
    )


ASSET_COLUMNS = (
    "sha256, path, size, mime, remote, state, pinned, locked_by, "
    "duration_s, fps, width, height, start_tc, permission, licence, "
    "ai_generated, source_url, added_at, updated_at, manifest_file"
)

ASSET_UPSERT_SQL = f"""
INSERT INTO assets ({ASSET_COLUMNS})
VALUES ({', '.join(['?'] * 20)})
ON CONFLICT(sha256) DO UPDATE SET
    path = excluded.path,
    size = excluded.size,
    mime = excluded.mime,
    remote = excluded.remote,
    state = excluded.state,
    pinned = excluded.pinned,
    locked_by = excluded.locked_by,
    duration_s = excluded.duration_s,
    fps = excluded.fps,
    width = excluded.width,
    height = excluded.height,
    start_tc = excluded.start_tc,
    permission = excluded.permission,
    licence = excluded.licence,
    ai_generated = excluded.ai_generated,
    source_url = excluded.source_url,
    added_at = excluded.added_at,
    updated_at = excluded.updated_at,
    manifest_file = excluded.manifest_file
"""


STORY_COLUMNS = (
    "slug, title, series, status, priority, platforms_json, "
    "owner, gates_json, confidential, killed_reason, "
    "created_at, updated_at, file_path"
)

STORY_UPSERT_SQL = f"""
INSERT INTO stories ({STORY_COLUMNS})
VALUES ({', '.join(['?'] * 13)})
ON CONFLICT(slug) DO UPDATE SET
    title = excluded.title,
    series = excluded.series,
    status = excluded.status,
    priority = excluded.priority,
    platforms_json = excluded.platforms_json,
    owner = excluded.owner,
    gates_json = excluded.gates_json,
    confidential = excluded.confidential,
    killed_reason = excluded.killed_reason,
    created_at = excluded.created_at,
    updated_at = excluded.updated_at,
    file_path = excluded.file_path
"""


def _story_values(story: dict[str, Any], file_path: str) -> tuple[Any, ...]:
    return (
        story["slug"],
        story["title"],
        story["series"],
        story["status"],
        int(story["priority"]),
        json.dumps(story["platforms"], ensure_ascii=False),
        story["owner"],
        json.dumps(story["gates"], ensure_ascii=False),
        1 if story.get("confidential") else 0,
        story.get("killed_reason"),
        story["created_at"],
        story["updated_at"],
        file_path,
    )


JOB_COLUMNS = (
    "id, type, story, status, prompt, output_schema, "
    "params_json, inputs_json, constraints_json, "
    "runner, claimed_at, error, created_at, file_path"
)

JOB_UPSERT_SQL = f"""
INSERT INTO jobs ({JOB_COLUMNS})
VALUES ({', '.join(['?'] * 14)})
ON CONFLICT(id) DO UPDATE SET
    type = excluded.type,
    story = excluded.story,
    status = excluded.status,
    prompt = excluded.prompt,
    output_schema = excluded.output_schema,
    params_json = excluded.params_json,
    inputs_json = excluded.inputs_json,
    constraints_json = excluded.constraints_json,
    runner = excluded.runner,
    claimed_at = excluded.claimed_at,
    error = excluded.error,
    created_at = excluded.created_at,
    file_path = excluded.file_path
"""

RESULT_COLUMNS = (
    "job_id, runner, model, produced_at, cost_npr, "
    "output_json, artifacts_json, notes, file_path"
)

RESULT_UPSERT_SQL = f"""
INSERT INTO results ({RESULT_COLUMNS})
VALUES ({', '.join(['?'] * 9)})
ON CONFLICT(job_id) DO UPDATE SET
    runner = excluded.runner,
    model = excluded.model,
    produced_at = excluded.produced_at,
    cost_npr = excluded.cost_npr,
    output_json = excluded.output_json,
    artifacts_json = excluded.artifacts_json,
    notes = excluded.notes,
    file_path = excluded.file_path
"""


def _job_values(job: dict[str, Any], file_path: str) -> tuple[Any, ...]:
    claim = job.get("claim") or {}
    return (
        job["id"],
        job["type"],
        job.get("story"),
        job["status"],
        job.get("prompt"),
        job["output_schema"],
        json.dumps(job["params"], ensure_ascii=False),
        json.dumps(job["inputs"], ensure_ascii=False),
        json.dumps(job["constraints"], ensure_ascii=False),
        claim.get("runner") if isinstance(claim, dict) else None,
        claim.get("at") if isinstance(claim, dict) else None,
        job.get("error"),
        job["created_at"],
        file_path,
    )


def _result_values(result: dict[str, Any], file_path: str) -> tuple[Any, ...]:
    return (
        result["job_id"],
        result["runner"],
        result["model"],
        result["produced_at"],
        float(result["cost"]["npr"]),
        json.dumps(result["output"], ensure_ascii=False),
        json.dumps(result["artifacts"], ensure_ascii=False),
        result.get("notes"),
        file_path,
    )


def _insert_assets(conn: sqlite3.Connection, data_dir: Path) -> int:
    manifest_dir = Path(data_dir) / "manifest"
    if not manifest_dir.is_dir():
        return 0
    count = 0
    for path in sorted(manifest_dir.glob("*/*.json")):
        rel_path = path.relative_to(data_dir).as_posix()
        if not SHA256_RE.match(path.stem) or path.parent.name != path.stem[:2]:
            raise IndexBuildError(f"{rel_path}: invalid manifest filename")
        entry = _read_document(
            path, rel_path, data_dir, "manifest_entry.v1.json"
        )
        if entry.get("sha256") != path.stem:
            raise IndexBuildError(
                f"{rel_path}: filename hash does not match sha256 field"
            )
        conn.execute(ASSET_UPSERT_SQL, _asset_values(entry))
        count += 1
    return count


def _insert_stories(conn: sqlite3.Connection, data_dir: Path) -> int:
    stories_dir = Path(data_dir) / "stories"
    if not stories_dir.is_dir():
        return 0
    count = 0
    for path in sorted(stories_dir.glob("*/story.json")):
        rel_path = path.relative_to(data_dir).as_posix()
        story = _read_document(path, rel_path, data_dir, "story.v1.json")
        conn.execute(STORY_UPSERT_SQL, _story_values(story, rel_path))
        count += 1
    return count


def _insert_jobs(conn: sqlite3.Connection, data_dir: Path) -> int:
    jobs_dir = Path(data_dir) / "jobs"
    if not jobs_dir.is_dir():
        return 0
    count = 0
    for path in sorted(jobs_dir.glob("*/*.json")):
        rel_path = path.relative_to(data_dir).as_posix()
        job = _read_document(path, rel_path, data_dir, "job.v1.json")
        conn.execute(JOB_UPSERT_SQL, _job_values(job, rel_path))
        count += 1
    return count


def _insert_results(conn: sqlite3.Connection, data_dir: Path) -> int:
    results_dir = Path(data_dir) / "results"
    if not results_dir.is_dir():
        return 0
    count = 0
    for path in sorted(results_dir.glob("*.json")):
        rel_path = path.relative_to(data_dir).as_posix()
        result = _read_document(path, rel_path, data_dir, "result.v1.json")
        conn.execute(RESULT_UPSERT_SQL, _result_values(result, rel_path))
        count += 1
    return count


def rebuild(config: Config) -> dict[str, Any]:
    """Rebuild the whole SQLite index atomically from files."""
    dest = index_path(config)
    dest.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(
        prefix=dest.name + ".", suffix=".tmp", dir=str(dest.parent)
    )
    os.close(fd)
    tmp_path = Path(tmp_name)
    conn: sqlite3.Connection | None = None
    try:
        conn = _connect(tmp_path)
        conn.executescript(SCHEMA_SQL)
        assets = _insert_assets(conn, config.data_dir)
        stories = _insert_stories(conn, config.data_dir)
        jobs = _insert_jobs(conn, config.data_dir)
        results = _insert_results(conn, config.data_dir)
        rebuilt_at = utc_now_iso()
        conn.executemany(
            "INSERT INTO meta(key, value) VALUES (?, ?)",
            [
                ("schema_version", str(INDEX_SCHEMA_VERSION)),
                ("rebuilt_at", rebuilt_at),
            ],
        )
        conn.commit()
        conn.close()
        conn = None
        os.replace(tmp_path, dest)
    except sqlite3.Error as exc:
        if conn is not None:
            conn.close()
            conn = None
        try:
            tmp_path.unlink()
        except FileNotFoundError:
            pass
        raise IndexBuildError(f"Could not build index: {exc}") from exc
    except BaseException:
        if conn is not None:
            conn.close()
            conn = None
        try:
            tmp_path.unlink()
        except FileNotFoundError:
            pass
        raise

    with closing(_connect(dest)) as verify_conn:
        state_rows = verify_conn.execute(
            "SELECT state, COUNT(*) AS n FROM assets GROUP BY state"
        ).fetchall()
    by_state = {row["state"]: int(row["n"]) for row in state_rows}
    return {
        "entries": assets,
        "by_state": by_state,
        "stories": stories,
        "jobs": jobs,
        "results": results,
        "sqlite": True,
        "index_path": str(dest),
        "indexed_at": rebuilt_at,
    }


def _read_meta(db_path: Path) -> dict[str, str]:
    with closing(_connect(db_path)) as conn:
        rows = conn.execute("SELECT key, value FROM meta").fetchall()
    return {row["key"]: row["value"] for row in rows}


def ensure_index(config: Config) -> bool:
    """Create/rebuild the index if it is missing, corrupt, or older schema.

    Returns True when a rebuild happened.
    """
    path = index_path(config)
    if not path.is_file():
        rebuild(config)
        return True
    try:
        meta = _read_meta(path)
    except sqlite3.Error:
        rebuild(config)
        return True
    if meta.get("schema_version") != str(INDEX_SCHEMA_VERSION):
        rebuild(config)
        return True
    return False


def list_assets(config: Config) -> list[dict[str, Any]]:
    """Return indexed asset rows ordered by path."""
    ensure_index(config)
    with closing(_connect(index_path(config))) as conn:
        rows = conn.execute(
            f"SELECT {ASSET_COLUMNS} FROM assets ORDER BY path, sha256"
        ).fetchall()
    result = []
    for row in rows:
        item = dict(row)
        item["pinned"] = bool(item["pinned"])
        item["ai_generated"] = bool(item["ai_generated"])
        result.append(item)
    return result


def update_asset_if_indexed(config: Config, entry: dict[str, Any]) -> bool:
    """Update one asset row when a valid index already exists.

    Files remain the API: if the index is absent or unusable we do nothing and
    let the next status/reindex rebuild it from files.
    """
    path = index_path(config)
    if not path.is_file():
        return False
    conn: sqlite3.Connection | None = None
    try:
        conn = _connect(path)
        meta_row = conn.execute(
            "SELECT value FROM meta WHERE key = 'schema_version'"
        ).fetchone()
        if meta_row is None or meta_row["value"] != str(INDEX_SCHEMA_VERSION):
            return False
        conn.execute(ASSET_UPSERT_SQL, _asset_values(entry))
        conn.commit()
        return True
    except sqlite3.Error:
        return False
    finally:
        if conn is not None:
            conn.close()


def update_story_if_indexed(config: Config, story: dict[str, Any]) -> bool:
    """Upsert one story row when a valid index already exists."""
    path = index_path(config)
    if not path.is_file():
        return False
    conn: sqlite3.Connection | None = None
    try:
        conn = _connect(path)
        meta_row = conn.execute(
            "SELECT value FROM meta WHERE key = 'schema_version'"
        ).fetchone()
        if meta_row is None or meta_row["value"] != str(INDEX_SCHEMA_VERSION):
            return False
        file_path = f"stories/{story['slug']}/story.json"
        conn.execute(STORY_UPSERT_SQL, _story_values(story, file_path))
        conn.commit()
        return True
    except sqlite3.Error:
        return False
    finally:
        if conn is not None:
            conn.close()


def update_job_if_indexed(
    config: Config, job: dict[str, Any], file_path: str | None = None
) -> bool:
    """Upsert one job row when a valid index already exists."""
    path = index_path(config)
    if not path.is_file():
        return False
    rel_path = file_path or f"jobs/{job['status']}/{job['id']}.json"
    conn: sqlite3.Connection | None = None
    try:
        conn = _connect(path)
        meta_row = conn.execute(
            "SELECT value FROM meta WHERE key = 'schema_version'"
        ).fetchone()
        if meta_row is None or meta_row["value"] != str(INDEX_SCHEMA_VERSION):
            return False
        conn.execute(JOB_UPSERT_SQL, _job_values(job, rel_path))
        conn.commit()
        return True
    except sqlite3.Error:
        return False
    finally:
        if conn is not None:
            conn.close()


def update_result_if_indexed(
    config: Config, result: dict[str, Any], file_path: str | None = None
) -> bool:
    """Upsert one result row when a valid index already exists."""
    path = index_path(config)
    if not path.is_file():
        return False
    rel_path = file_path or f"results/{result['job_id']}.json"
    conn: sqlite3.Connection | None = None
    try:
        conn = _connect(path)
        meta_row = conn.execute(
            "SELECT value FROM meta WHERE key = 'schema_version'"
        ).fetchone()
        if meta_row is None or meta_row["value"] != str(INDEX_SCHEMA_VERSION):
            return False
        conn.execute(RESULT_UPSERT_SQL, _result_values(result, rel_path))
        conn.commit()
        return True
    except sqlite3.Error:
        return False
    finally:
        if conn is not None:
            conn.close()


def counts(config: Config) -> dict[str, int]:
    """Return per-table row counts from the index (building it if needed)."""
    ensure_index(config)
    with closing(_connect(index_path(config))) as conn:
        assets = int(conn.execute("SELECT COUNT(*) FROM assets").fetchone()[0])
        stories = int(conn.execute("SELECT COUNT(*) FROM stories").fetchone()[0])
        jobs = int(conn.execute("SELECT COUNT(*) FROM jobs").fetchone()[0])
        results = int(conn.execute("SELECT COUNT(*) FROM results").fetchone()[0])
    return {
        "assets": assets,
        "stories": stories,
        "jobs": jobs,
        "results": results,
    }
