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
