# Progress Log

## 2026-12-25 — T0.1 `nepatrix-data` skeleton, schemas v1, JSON validation CI

**Built**
- Created the separate sibling repo `../nepatrix-data` (local git repo, branch `main`) following design §4.2.
- Added skeleton directories: `manifest/`, `prompts/`, `series/`, `stories/`, `radar/`, `jobs/{open,claimed,done,failed}/`, `results/`, `analytics/`, `ledger/`.
- Added `AGENTS.md` runner instructions from §10.
- Added JSON Schemas (Draft 2020-12):
  - `schemas/manifest_entry.v1.json`
  - `schemas/story.v1.json`
  - `schemas/job.v1.json`
  - `schemas/result.v1.json`
- Added `scripts/validate_json.py` mapping data paths to schemas:
  - `manifest/<2hex>/<sha256>.json` → `manifest_entry.v1.json` (also checks filename/prefix match the `sha256` field)
  - `stories/<slug>/story.json` → `story.v1.json`
  - `jobs/{open,claimed,done,failed}/<id>.json` → `job.v1.json`
  - `results/<job_id>.json` → `result.v1.json`
  - Unmapped JSON files fail validation; `schemas/` and `tests/` are skipped.
- Added `.github/workflows/validate.yml` running schema validation plus validator tests.
- Added `tests/test_validate_json.py` and valid fixtures for all four schemas.

**Tests**
- `python scripts/validate_json.py` → `All mapped JSON files validated successfully.`
- `python -m pytest -q` → `48 passed in 0.67s` (Python 3.12.1, jsonschema 4.26.0, pytest 8.4.2).

**Decisions / limitations**
- `manifest_entry.v1` allows `state: "corrupt"` from §16 even though §6.2 omits it. `remote` is nullable for `state: "local"`.
- `story.v1` uses `created_at` / `updated_at`, requires `killed_reason` when `status: "KILLED"`, and allows optional `confidential` (§15). `gates` is an open object because its shape is not specified; `platforms` items are non-empty strings because canonical platform IDs are not specified; `priority` is a non-negative integer.
- `job.v1` uses `status` enum `open|claimed|done|failed`; `open` requires `claim: null`, `claimed` requires a claim object. Optional `error` supports §10 failed jobs. Optional input `name` is allowed to support `fetch_input(job, "narration")` in §8.2. `prompt` and `story` are nullable.
- `result.v1` allows `output` as object or array (e.g. `radar_item[]`); review/rejection state is not stored in result yet because §7.3 defines no field for it.
- Only the 4 requested schemas exist. JSON files for series, sources, review, radar, scripts, analytics, ledger, etc. currently have no schema and will fail CI if added until their schemas are created.
- No tokens or paid services used.

## 2026-12-25 — Private storage setup

- Created private GitHub repos and pushed initial commits:
  - `github.com/Rohan-rohan-303/nepatrix-studio` (`main`)
  - `github.com/Rohan-rohan-303/nepatrix-data` (`main`, CI `validate-json` passed)
- Created private HF dataset `rohandhakal/nepatrix-media` with initial `README.md` dataset card.
- Local secrets file `~/Nepatrix/.env` created with `GITHUB_TOKEN` and `HF_TOKEN` (never committed).

## 2026-12-25 — T0.2 sync engine + `studio` CLI

**Built**
- `studio/core/config.py`: `studio.toml` + local `.env` loading; root paths (`data/`, `media/`, `cache/`, etc.); sync settings and tokens (not shown in repr).
- `studio/core/files.py`: atomic writes (`*.tmp` → `os.replace`), atomic file copy, JSON helpers, streaming sha256, UTC timestamps.
- `studio/core/schemas.py`: JSON Schema validation against the data repo's `schemas/`.
- `studio/sync/manifest.py`: manifest path/lookup/save/validation, ffprobe media metadata parsing (gracefully null when `ffprobe` absent), safe relative paths, target resolution by exact path / folder prefix / story slug / absolute media path.
- `studio/sync/git.py`: git subprocess helpers (`pull --rebase` with conflict reporting + abort, path-scoped commits, push, unpushed/dirty counts).
- `studio/sync/hf.py`: `HFClient` using `HfApi.create_commit` (one batched commit per push), `get_paths_info` verification (size + LFS sha256; download+hash fallback for non-LFS files), resumable download via `hf_hub_download`.
- `studio/sync/policy.py`: `.studioignore` matching and auto-offload candidate preview helper.
- `studio/sync/engine.py`: `add`, `push`, `pull`, `offload`, `pin`/`unpin`, `lock`/`unlock`, `status`, `sync`, and placeholder `reindex`.
- `studio/cli.py`: Typer CLI with commands `add, push, pull, offload, pin, unpin, lock, unlock, status, sync, reindex`; `--config`; auto-push on ingest when configured; `--no-push`; `RUN_MODE=dry_run` skips auto-push.
- `pyproject.toml` with `studio` console entry point; `tests/` with 70 tests; `.github/workflows/tests.yml`.

**Tests**
- `python -m pytest -q` → `70 passed` (`52.73s`; local Python 3.12.1).
- Local initial setup: cloned `Rohan-rohan-303/nepatrix-data` into `~/Nepatrix/data`, wrote `~/Nepatrix/studio.toml`; `python -m studio.cli status|reindex|sync` work.
- Live HF smoke against private test dataset `rohandhakal/nepatrix-media-test`: uploaded 2 blobs in one batched commit (small non-LFS file + 11 MB LFS file), verified both, downloaded both with matching sha256.

**Decisions / limitations**
- Simulated upload failure tested: local file and manifest remain `local`, nothing deleted; simulated verification failure also leaves local copy intact and refuses offload.
- Push/offload/pull use one batched HF commit; push verifies remote size + sha256 before marking `warm`; offload re-verifies and hashes local before deleting.
- Pull retries once on hash mismatch (with `force_download=True`), then marks state `corrupt`; refuses to overwrite a local file whose hash differs from the manifest.
- `add` copies external files into `media/<filename>` (or `--dest` path); idempotent by content hash.
- `studio reindex` currently validates/counts manifest entries only; full SQLite index is T0.3 per §19.
- `ffmpeg`/`ffprobe` are not installed on this machine, so media metadata fields are null until installed.
- `studio.exe` is installed under `C:\Users\LENOVO\AppData\Roaming\Python\Python312\Scripts\` (not currently on PATH); use `python -m studio.cli` or add that folder to PATH.
- Auto-offload command/UI not wired yet (policy helper exists; settings default disabled).
- No production data was pushed during the smoke test; test blobs live only in `nepatrix-media-test`.

## 2026-12-25 — T0.3 SQLite index + `reindex` from files + status table

**Built**
- `studio/core/index.py`: rebuildable SQLite index at `<root>/.studio/index.sqlite` with schema version in `meta`.
- Tables: `assets` (manifest entries), `stories` (`stories/<slug>/story.json`), `jobs` (`jobs/<state>/<id>.json`), `results` (`results/<job_id>.json`), plus lookup indexes on path/state/story/type.
- `reindex` builds into a temp file in `.studio/` and atomically replaces the old DB; validates each indexed JSON against `schemas/`; validates manifest hash/path consistency; failures preserve the previous index and clean up temp files.
- `studio reindex` CLI now rebuilds the database and reports asset/story/job/result counts plus the DB path.
- `studio sync` now performs pull --rebase → real SQLite reindex → push (with retry after rejection).
- `studio status` now reads asset rows from the index; auto-builds/rebuilds when the DB is missing, corrupt, or has an old schema version; still verifies local file hashes for `changed`/`missing-local`, disk usage, and unpushed git commits.
- Existing manifest mutations (`add`, `push`, `offload`, `pull`, `pin/unpin`, `lock/unlock`) incrementally upsert the asset row when a valid index exists.
- Test fixtures now include all four schema files; added `tests/test_index.py` and CLI coverage.

**Tests**
- `python -m pytest -q` → `79 passed` (`69.94s`; local Python 3.12.1).
- Local `~/Nepatrix`: `python -m studio.cli reindex|status|sync` all pass; `.studio/index.sqlite` created; `nepatrix-data` remains clean.

**Decisions / limitations**
- Indexed entities are limited to the four schema-backed types currently in `nepatrix-data` (assets, stories, jobs, results). Series, sources, scripts, transcripts, edit plans, review, radar, analytics, and ledger tables will be added alongside their schemas in later tickets.
- `status` trusts the cache; external edits made directly to data files require `studio reindex` or `studio sync` unless the index is missing/corrupt (then it is rebuilt automatically).
- `status` still hashes every local media file to detect `changed`/`missing-local`; for very large libraries this may be slow later (can be optimized with mtime/size caching).
- No paid services, model calls, publishing, or token commits.

## 2026-12-25 — T1.1 FastAPI app: stories, gates, storage endpoints, SSE

**Built**
- `studio/core/gates.py`: story workflow statuses and gate checks. `facts_verified` gates `SCRIPTING`, `script_approved` gates `RECORDING`, `publish_review` gates `READY`; moving to `KILLED` requires a non-empty reason.
- `studio/api/app.py`: FastAPI app factory (`create_app`) with lazy config loading, exception handlers, and a module-level `app` for `uvicorn studio.api.app:app`.
- `studio/api/routers/stories.py`:
  - `GET /api/stories` (optional `status` / `series` filters), `POST /api/stories`, `GET /api/stories/{slug}`, `PATCH /api/stories/{slug}`, `POST /api/stories/{slug}/move`.
  - Stories validate against `story.v1.json`; writes are atomic, update the SQLite `stories` row when an index exists, and commit locally in `nepatrix-data`.
  - Create enforces gates for directly created gated statuses; PATCH rejects status changes; `/move` enforces gates and records `killed_reason` for `KILLED`.
- `studio/api/routers/storage.py`: `GET /api/storage/status`, `POST /api/storage/{push,pull,offload,pin,unpin,lock,unlock}` accepting `{paths}` or `{story}`; reuses the T0.2 sync engine and maps failures to 404/409/502 responses.
- `studio/api/routers/sync.py`: `POST /api/sync` runs pull → reindex → push.
- `studio/api/events.py` + `studio/api/routers/events.py`: thread-safe event broker and `GET /api/events` SSE stream (`connected` event, heartbeats, live story/storage/sync events).
- Updated `studio/core/index.py` with incremental `update_story_if_indexed`.
- Added `fastapi`, `uvicorn` dependencies and `httpx` dev dependency.
- Added `tests/test_gates.py`, `tests/test_api_stories.py`, `tests/test_api_storage.py`, `tests/test_api_events.py`.

**Tests**
- `python -m pytest -q` → `110 passed` (`93.61s`; local Python 3.12.1).
- Covers story CRUD, local git commits, schema rejection, gate blocking/allowance, KILLED reason, index updates, storage push/pull/offload/pin/lock flows, simulated upload/download/verification failures, corrupt remotes, sync endpoint, SSE broker and live streaming.

**Decisions / limitations**
- Gate key names concretized in `story.gates`: `facts_verified`, `script_approved`, `publish_review` (design only showed `gates{}` without a shape). Values must be JSON boolean `true`.
- Gate check applies to the target column's gate only (per §5.2 wording); earlier gates are not re-checked when jumping columns.
- No DELETE story endpoint: §5.2 uses `KILLED` instead of deletion, and the design API list does not define delete.
- Additional convenience endpoints `unpin`, `unlock`, and `GET /api/stories/{slug}` were added beyond the §11 list.
- API server is run directly with `uvicorn studio.api.app:app --host 127.0.0.1 --port 8000`; no Studio SvelteKit UI yet (T1.2).
- No paid services, model calls, publishing, or token commits.
