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

## 2026-12-25 — T1.2 SvelteKit board, story workspace, storage bar

**Built**
- `nepatrix-data`: added `schemas/sources.v1.json` and `schemas/script.v1.json`, mapped `stories/<slug>/sources.json` and `stories/<slug>/scripts/script.vN.json` (N ≥ 1) in `scripts/validate_json.py`, and added valid/invalid fixtures and validator tests. Mirrored both schemas into Studio's `tests/fixtures/schemas/`.
- Studio backend:
  - `studio/core/scripts.py`: whitespace-token word count, speaking-time estimate (`round(word_count / 2.5, 1)`), version parsing/labels, readable script-lines conversion, and unified/structured diff helpers.
  - `studio/api/commits.py`: shared local git commit helper for API mutations.
  - `studio/api/routers/scripts.py`: `GET/POST /api/stories/{slug}/scripts` and `GET /api/stories/{slug}/diff?a=&b=`. POST always creates the next `script.vN.json`, validates against `script.v1.json`, and writes atomically without overwriting prior versions.
  - `studio/api/routers/sources.py`: `GET/PUT /api/stories/{slug}/sources` and `PUT /api/stories/{slug}/facts`; sources validate against `sources.v1.json`; facts are stored as `facts.md`.
  - Registered routers in `studio/api/app.py`, added `ScriptCreate`/`BeatIn`/`SourceItem`/`SourcesUpdate`/`FactsUpdate` request models, and published SSE events `story.script_created`, `story.sources_updated`, `story.facts_updated`.
- SvelteKit frontend (`web/`):
  - Pinned SvelteKit 2.5.0 / Svelte 4.2.19 / Vite 5.4.11 / Vitest 2.1.8 / Tailwind 3.4.17 / adapter-node 5.2.0. Client-only rendering (`ssr = false`) with relative `/api` calls; Vite dev and preview proxy `/api` to `http://127.0.0.1:8000`.
  - Shell layout with navigation, SSE subscription (`EventSource`), invalidation on events, and live event toasts.
  - Board route: all 11 workflow columns, priority ordering, series colours, platform badges, gate badges, per-card accessible move `<select>`, HTML5 drag-and-drop, create-story modal, blocked-move reason banner, and KILLED reason modal with preview.
  - Story workspace route (`/stories/[slug]`): title/status/series header; storage bar with hot/warm/cold segments and counts, asset list, Pull, Offload confirmation preview, and Pin/Unpin; Overview tab with metadata/gate editing; Sources & Facts tab with add/edit/remove source rows and facts.md editor; Scripts tab with version list, version selector + diff viewer, and editor with beat structure, live word count/duration estimate, and immutable next-version save.
  - Library modules for typed API calls/error detail formatting, board metadata, formatting, SSE event descriptions, and toast store; route loaders for board and workspace filtering storage entries to the story.
- CI: added a `web` job to `.github/workflows/tests.yml` (Node 22, `npm ci`, `npm run check`, `npm test`, `npm run build`); ignored `web/node_modules`, `web/.svelte-kit`, and `web/build`.

**Tests**
- `nepatrix-data`: `python -m pytest -q` → `65 passed` (`0.56s`); `python scripts/validate_json.py` → all mapped JSON validated.
- Studio Python: `python -m pytest -q` → `114 passed` (`82.07s`; local Python 3.12.1), including new `tests/test_api_scripts_sources.py` (4 tests covering script helpers, version creation/list, diff/validation, sources/facts roundtrip and SSE events).
- Frontend: `npm test` → `53 passed` across 11 test files; `npm run check` → `0 errors, 0 warnings`; `npm run build` → success.
- Frontend tests cover API URL/body/error handling, board helpers, route loaders, formatting, SSE descriptions, and component behavior for the board, overview, sources/facts, scripts/diff, and storage bar.
- End-to-end proxy smoke against a temporary data workspace: FastAPI on `:8000` + Vite dev server on `:5173`; loaded `/board` and `/stories/smoke-story`, created/patched a story, saved scripts v1/v2 and fetched a diff, saved sources/facts and read them back, and read storage status through the `/api` proxy. Temporary workspace was removed afterward; no production data was touched.

**Decisions / limitations**
- `sources.json` item fields are fixed: `url`, `publisher`, `published_at` (non-empty string or null), `type` (`primary|secondary|discovery`), `verified` (bool), `notes` (string or null); no extra properties. Script fields are fixed: `platform`, `language`, `hook`, `beats[{name,text}]`, `text` (non-empty), `word_count` (int ≥ 0), `est_duration` (number ≥ 0), `based_on` (non-empty string or null); no extra properties.
- Script word count uses whitespace-token count of `text`; clients may override `word_count`/`est_duration` in the POST request, otherwise computed from text. Empty `based_on` is normalized to null.
- Diff output lines use kinds `meta`, `add`, `remove`, `equal` over readable script sections (platform, language, hook, beats, text, based_on, word_count, est_duration).
- Added `GET /api/stories/{slug}/sources`, `PUT /api/stories/{slug}/sources`, and `PUT /api/stories/{slug}/facts` beyond the §11 endpoint list because T1.2's Sources & Facts UI needs read/write access; these use `sources.json` + `facts.md`.
- Script/source/facts writes are file-first, schema-validated, and locally git-committed, but are not yet added to the SQLite index (`schema_version` remains `1` with the four existing tables). Add them when the index schema grows.
- Story workspace tabs are limited to T1.2 scope: Overview, Sources & Facts, Scripts. Shot list, Assets, Assembly, Review, Jobs, Notes, and the standalone Script editor / other pages are later tickets.
- Board columns show story counts but do not enforce WIP limits because the design does not define limit values. KILLED requires a reason; offload shows a confirmation preview. Offloaded assets can be restored with Pull; killed stories can be moved back subject to target gates (no dedicated undo API yet).
- Client-only UI uses `/api` relative to the same origin. Dev/preview proxies target `127.0.0.1:8000`; a production `npm start` deployment needs a reverse proxy or co-located API since the built Node server has no `/api` proxy.
- UI uses the Mukta / Noto Sans Devanagari font stack, loaded from Google Fonts in `app.html` with system fallback if offline.
- `ffmpeg`/`ffprobe` remain unavailable, so media metadata is still null until installed.
- No paid services, model calls, publishing, or token commits.


## 2026-12-25 — T2.1 Jobs: create, claim/submit via git, context packs, review

**Built**
- `nepatrix-data`:
  - Extended `schemas/result.v1.json` with optional `review` object (`status`: `accepted|rejected|rejected:schema`, `reason`, `errors`, `reviewed_at`, `accepted_path`) and updated validator tests. Mirrored schema into Studio's `tests/fixtures/schemas/result.v1.json`.
- Studio index & git helpers:
  - `studio/core/index.py`: added `JOB_UPSERT_SQL`, `RESULT_UPSERT_SQL`, `update_job_if_indexed`, and `update_result_if_indexed`.
  - `studio/sync/git.py`: added `has_remote` and `reset_hard` helpers used by optimistic claim locking.
- Jobs module (`studio/jobs/`):
  - `errors.py`: domain errors mapped to HTTP status codes (400/404/409/422/502) and `confidential` code.
  - `repository.py`: job/result path helpers, schema validation, listing, and atomic `persist_job` with index updates and optional git commit/push.
  - `create.py`: `create_job` with story lookup, auto-derived inputs (`facts.md`, `sources.json`, `series/<id>.json`), manifest validation, and batched HF push of blob inputs before writing the open job (failed uploads never create an open job).
  - `lifecycle.py`: `claim_job` (git mv + commit + push with optimistic-lock rollback & pull on rejection), `submit_job` (output schema validation + `results/<id>.json` + move to `jobs/done/`), `fail_job`, `reopen_job`, and `release_stale_claims`.
  - `context_pack.py`: `render_context_pack` (§8.3 markdown block), `extract_json_from_text` (raw, fenced, or prose-embedded JSON), and `import_result_text` (records `runner: "chat:<model>"`, marks schema-invalid outputs `review.status = "rejected:schema"` with errors).
  - `review.py`: `load_result`, `compute_result_diff` (uses `diff_scripts` against latest `script.vN.json` for script jobs, JSON unified diff otherwise), `accept_result` (supports edit-then-accept, writes next immutable `script.vN.json` with `based_on: <job_id>`), and `reject_result` (required reason, optional reopen).
- FastAPI router (`studio/api/routers/jobs.py`, registered in `studio/api/app.py`, models in `studio/api/schemas.py`):
  - `GET/POST /api/jobs`, `GET /api/jobs/{job_id}`, `POST /api/jobs/{job_id}/{claim,submit,fail,reopen}`
  - `GET /api/jobs/{job_id}/context-pack`, `POST /api/jobs/{job_id}/import-result`
  - `GET /api/results/{job_id}`, `GET /api/results/{job_id}/diff`, `POST /api/results/{job_id}/{accept,reject}`
  - SSE events: `job.created`, `job.claimed`, `job.submitted`, `job.failed`, `job.reopened`, `result.imported`, `result.accepted`, `result.rejected`.
- Tests: `tests/test_jobs.py` (7 tests, including real bare-remote two-runner git claim race) and `tests/test_api_jobs.py` (2 tests).

**Tests**
- `nepatrix-data`: `python -m pytest -q` → `69 passed in 0.70s`; `python scripts/validate_json.py` → `All mapped JSON files validated successfully.`
- `nepatrix-studio`: `python -m pytest -q` → `123 passed in 124.91s` (local Python 3.12.1).
- The two-runner git claim race test caught and fixed a bug where `_rollback_move` ran unconditionally after a successful `pull_rebase()` and reverted the winning runner's claim on disk.

**Decisions / limitations**
- T2.1 scope covers the backend jobs/results contract, git optimistic locking, context-pack export/import, review/diff, and FastAPI endpoints. The SvelteKit Jobs & Results review UI pages are not yet built.
- `confidential` error class is defined in `studio/jobs/errors.py`; initial export/API dispatch did not enforce it (enforced in the review-hardening entry below).
- `accept_result` currently auto-writes versioned files for `script.v1.json` jobs only; other job output schemas (`shotlist.v1`, `transcript.v1`, `edit_plan.v1`, etc.) record `review.status = "accepted"` with `accepted_path: null` until their schemas/handlers exist.
- Unverified factual claim tagging in results (§7.4 step 5) is not implemented yet.
- `ffmpeg`/`ffprobe` remain unavailable on this machine, so media metadata fields stay `null`.
- No paid services, model calls, publishing, or token commits.


## 2026-12-25 — T2.2 `nepatrix_runner` package + Kaggle notebook example

**Built**
- Standalone installable package under `runner/` (`runner/pyproject.toml`, `runner/nepatrix_runner/`):
  - Depends only on `huggingface_hub` and `jsonschema` (no dependency on `studio/`).
  - `Runner` with `RUN_MODE` (`dry_run` default | `resume` | `overwrite`, read from argument or `RUN_MODE` env var).
  - Methods per §8.2: `pull()`, `claim(types, limit)` (optimistic git mv + commit + push, resets/pulls/moves to next job on race loss), `heartbeat(job)`, `fetch_text(job, name_or_ref)` (path-traversal guarded), `fetch_input(job, name_or_ref)` (HF download + SHA-256 verification), `validate(output, schema_path)`, `log_event(...)` (`results/<id>.log.jsonl`), `submit(...)` (validates output + `result.v1.json`, batches artifact uploads, moves to `jobs/done/`), `fail(job, error)`, and `run_once(handler, types, limit, model)`.
  - Token safety: tokens are accepted via args or env vars, omitted from `repr()`, and redacted from git error messages.
- Kaggle notebook example: `runner/examples/kaggle_runner_example.ipynb` showing Kaggle Secrets (`GITHUB_TOKEN`, `HF_TOKEN`), `RUN_MODE`, claiming `asr.transcribe` jobs, sha256-verified narration download, placeholder transcription handler, and `submit()`/`fail()`.
- Tests: `tests/test_runner.py` (6 tests covering `dry_run` no-push/no-upload, real two-runner git claim race moving loser to next job, `fetch_text` + path traversal rejection, `fetch_input` sha256 verification + mismatch failure, `resume` vs `overwrite`, `heartbeat`, `run_once` failure routing, token redaction, and notebook JSON validity).

**Tests**
- `python -m pytest -q tests/test_runner.py` → `6 passed in 14.96s` (local Python 3.12.1).
- Previous `studio/` (123 passed) and `nepatrix-data` (69 passed) code was untouched.

**Decisions / limitations**
- `nepatrix_runner` defaults `RUN_MODE` to `dry_run` for safety; callers must explicitly set `resume` or `overwrite` to push to git/HF.
- The Kaggle notebook uses a placeholder transcription function (`run_whisper_placeholder`) so no GPU model download or paid call is executed automatically; swap in `faster-whisper` / `whisper-large-v3` when running on Kaggle GPU.
- Live Kaggle/HF execution was not run in this environment; HF download/upload paths were tested against `FakeHF`.
- No paid services, model calls, publishing, or token commits.


## 2026-12-25 — T2.1 UI: SvelteKit Jobs & Results review page

**Built**
- `web/src/lib/types.ts`: added `JobState`, `JobInput`, `JobClaim`, `Job`, `JobResultReview`, `JobResult`, `JobDetail`, and `JobCreateInput`.
- `web/src/lib/events.ts`: added SSE event types and toast descriptions for `job.created`, `job.claimed`, `job.submitted`, `job.failed`, `job.reopened`, `result.imported`, `result.accepted`, and `result.rejected`.
- `web/src/lib/api.ts`: added `getJobs`, `getJob`, `createJob`, `reopenJob`, `getContextPack`, `importJobResult`, `acceptResult`, and `rejectResult`.
- `web/src/lib/format.ts`: added `formatDateTime`.
- `web/src/routes/+layout.svelte`: added `Jobs` link to main navigation.
- `web/src/lib/components/JobsView.svelte` + `web/src/routes/jobs/+page.{ts,svelte}`:
  - State filter tabs (`All`, `Open`, `Claimed`, `Done`, `Failed`) and job-type dropdown filter.
  - New job modal (type, optional story, optional output schema override, params JSON).
  - Job detail panel with `Export context pack` markdown viewer + clipboard copy, `Reopen` action, and `Import chat result` form (shows `rejected:schema` errors clearly).
  - Result review panel reusing `ScriptDiff.svelte`, showing review status badge, runner/model/cost metadata, schema validation errors, saved `accepted_path`, `Accept`, `Edit then accept` JSON editor, and `Reject` with reason + optional reopen checkbox.
- `web/src/lib/components/JobsView.test.ts`: 4 Vitest component tests covering state filtering, context-pack export + result import, diff display + reject-with-reopen + accept, and new job modal creation.

**Tests**
- `web`: `npm run check` → `0 errors and 0 warnings`.
- `web`: `npm test` → `12 passed (12)` files, `57 passed (57)` tests (`22.29s`).
- `web`: `npm run build` → succeeded.

**Decisions / limitations**
- T3.1 (`studio_demo/cut.py` port) was deferred because neither `studio_demo/cut.py` nor its `AGENTS.md` ticket exists in the workspace, parent folder, or `~/Nepatrix` (and `ffmpeg`/`ffprobe` are not installed).
- No keyboard shortcuts (`a`/`r`/`e`) wired on the Jobs review page yet.
- Unverified-claim highlighting in results (§7.4 step 5) is not yet implemented.
- No paid services, model calls, publishing, or token commits.


## 2026-12-25 — T3.1 Assembly worker (`studio/workers/assembly.py`)

**Built**
- Implemented `studio/workers/assembly.py` (and `studio/workers/__init__.py`) directly from design §14.3 (since `studio_demo/cut.py` and its `AGENTS.md` ticket were not present in the workspace):
  - Integer frame math with `out` exclusive: `seconds_to_frame`, `frame_to_seconds`, `frame_to_timecode` (`HH:MM:SS:FF`), `seconds_to_srt_timestamp` (`HH:MM:SS,mmm`).
  - Timebase checks (`check_timebase`): rejects `vfr: True`, mismatched `r_frame_rate`/`avg_frame_rate` (including decimal rates like `"29.4/1"`), mismatched project fps, and unsupported fps values (only `24, 25, 30, 50, 60`).
  - Input validation: `validate_transcript` (unique IDs, `end > start`, non-zero frame duration, non-overlapping segments) and `validate_shotlist` (unique IDs, valid source ranges).
  - `build_edit_plan`: aligns picture shots to speech segments without stretching speech; marks missing assets/unassigned shots into `missing_shots` (or raises `MissingMediaError` when `strict_media=True`).
  - Renderers: `render_edl` (CMX3600 non-drop-frame), `render_srt`, and `render_missing_shots_md`.
  - `write_assembly_outputs` / `assemble_story`: writes next immutable `edit_plan.vN.json`, `cuts.edl`, `subs.srt`, and `missing_shots.md`; reports `preview_status: "skipped:ffmpeg_unavailable"` when `ffmpeg` is absent.
- Tests: `tests/test_assembly.py` (6 tests covering frame/timecode math, `out`-exclusive alignment, VFR/timebase rejection, invalid ranges & duplicate IDs, missing media + strict mode, EDL/SRT rendering, and versioned outputs).

**Tests**
- `python -m pytest -q tests/test_assembly.py` → `6 passed in 1.18s` (local Python 3.12.1).
- Caught and fixed `_parse_rate` handling for fractional strings with decimal numerators (e.g. `"29.4/1"`).

**Decisions / limitations**
- `ffmpeg`/`ffprobe` are not installed on this machine, so `preview.mp4` rendering and decode-based frame-count verification against real video files are deferred until installed.
- `timeline.fcpxml` export is explicitly "later" per §14.3 and not included yet.
- Assembly FastAPI endpoints (`/api/assembly/{slug}/build`, `/api/assembly/{slug}/export`) and SvelteKit Assembly tab are not wired yet.
- No paid services, model calls, publishing, or token commits.


## 2026-12-25 — T2.1 review hardening (post-audit fixes)

**Built**
- Enforced the §15 confidential-story gate on context-pack export:
  - `render_context_pack(..., confirm_confidential=False)` raises `ConfidentialContentError` for confidential stories.
  - `GET /api/jobs/{job_id}/context-pack?confirm_confidential=true` is required to override.
  - Jobs UI shows an explicit confirmation prompt and only retries with the confirm flag after user approval.
- Context-pack prompt templates now substitute `{{param}}` placeholders from `job.params`; all prompt/input/schema paths resolve safely inside the data repo.
- Result review fixes:
  - Rejecting an already accepted result now returns 409 instead of overwriting review state.
  - Invalid script results with an existing script version render a JSON diff instead of crashing the diff endpoint.
  - Invalid edited output is persisted with `rejected:schema`; accepting a script result requires a valid story reference and existing story.
- Added regression tests in `tests/test_jobs.py`, `tests/test_api_jobs.py`, and `web/src/lib/components/JobsView.test.ts`.

**Tests**
- `nepatrix-studio`: `python -m pytest -q` → `138 passed in 139.03s`.
- `web`: `npm test` → `58 passed` across 12 files; `npm run check` → 0 errors/0 warnings; `npm run build` → success.
- `nepatrix-data`: `python -m pytest -q` → `69 passed`; `python scripts/validate_json.py` → all mapped JSON valid.

**Remaining limitations (unchanged)**
- Unverified factual claim tagging (§7.4 step 5) is not implemented.
- T2.2 Kaggle notebook uses a placeholder transcription handler; live Kaggle/HF execution was not run.
- T3.1 preview rendering and decode-based frame verification require `ffmpeg`/`ffprobe` (not installed); Assembly API/UI endpoints are not wired yet.
- No paid services, model calls, publishing, or token commits.


## 2026-12-26 — Remaining limitations closed (claims, real ASR handler, Assembly preview/API/UI)

**Built**
- T2.1 unverified factual claim tagging (§7.4 step 5):
  - `nepatrix-data`: optional `uncertain[]` in `script.v1.json`; optional `claims[]` (`id`, `text`, `status: unverified|verified`, optional `verified_at`) in `result.v1.json`; validator path/tests extended.
  - `studio/jobs/claims.py`: extracts explicit `output.uncertain`/`output.claims` plus script sentences not present in story `facts.md`; deterministic `claim_<sha1(normalized)[:10]>` IDs; recomputes on submit/import/editable accept while preserving `verified` status for unchanged claim text.
  - API `POST /api/results/{job_id}/claims/{claim_id}` with `{ "verified": true|false }`; returns updated result, commits result file, publishes `result.claims_updated`.
  - Jobs UI shows a Factual claims panel with unverified count and per-claim check/uncheck action; frontend API/types/SSE types updated.
- T2.2 real Whisper transcription handler:
  - `runner/nepatrix_runner/whisper.py`: lazy `load_whisper_model` (optional `faster-whisper` dependency, no import at package load) and `transcribe_audio` converting segments to `transcript.v1` shape with rounded timings, deterministic `seg_###` IDs, language/initial_prompt support, and invalid-timing rejection.
  - Kaggle notebook now installs `faster-whisper`, lazily loads `large-v3` on GPU, downloads narration via `runner.fetch_input`, optionally passes script text as `initial_prompt`, and submits/fails `asr.transcribe` jobs with `transcript.v1` validation.
  - `nepatrix-data`: added `schemas/transcript.v1.json` and path mapping; default output schema for `asr.transcribe` jobs is now `schemas/transcript.v1.json`.
- T3.1 Assembly completion:
  - `studio/workers/assembly.py`: `find_ffmpeg` (env override → PATH → optional `imageio-ffmpeg` fallback); `render_preview_mp4` renders exact-frame clips with black fallback for missing shots/gaps, scales/pads to preview size, muxes narration WAV, and verifies decoded video frame count plus decodable audio (`verify_preview_frames`, `verify_preview_audio`); rejects media/narration path traversal or absolute paths; writes `preview.mp4` alongside versioned plan/EDL/SRT/missing list.
  - Added `shotlist.v1` and `edit_plan.v1` schemas + data-validator mappings/fixtures; edit plan clips preserve shot `kind` (own/library/stock/ai) for UI colouring.
  - Assembly FastAPI router: `GET /api/assembly/{slug}`, `POST /api/assembly/{slug}/build`, `PUT /api/assembly/{slug}/transcript` (immutable `transcript.vN.json` versions), `GET /api/assembly/{slug}/preview.mp4`, `GET /api/assembly/{slug}/export?fmt=edl|srt`; `fmt=fcpxml` returns 501 explaining the design's deferred status. Build loads latest transcript/shotlist and manifest assets when not supplied inline, commits outputs, and publishes SSE `assembly.built` / `story.transcript_updated`.
  - SvelteKit story workspace adds the Assembly tab (`AssemblyPanel.svelte`): loads state, edits corrected Nepali transcript segments, saves transcript versions, edits shot list JSON/narration/fps, builds preview, displays transcript-aligned colour-coded timeline and missing-shot list, plays verified preview, and exports EDL/SRT (FCPXML disabled as later).
  - CI workflow installs `ffmpeg` for decode tests; local tests use `imageio-ffmpeg`'s binary fallback.

**Tests**
- `nepatrix-data`: `python -m pytest -q` → `98 passed`; `python scripts/validate_json.py` → all mapped JSON valid.
- `nepatrix-studio`: `python -m pytest -q` → `151 passed` (includes claims, Whisper helper with fake model, real ffmpeg preview render/mux/decode verification, traversal rejection, Assembly API/export/transcript-version tests).
- `web`: `npm run check` → `0 errors and 0 warnings`; `npm test` → `13 passed` files / `61 passed` tests; `npm run build` → success.

**Decisions / limitations**
- `timeline.fcpxml` remains explicitly deferred per §14.3 ("later"); the UI shows a disabled FCPXML button and endpoint returns 501.
- Preview rendering falls back to `imageio-ffmpeg` when `ffmpeg` is not on PATH (as on this machine); `ffprobe` is still not installed locally, so manifest media metadata stays `null` until `ffprobe` is available.
- No live Kaggle GPU/Whisper model run was executed (no model calls/downloads or HF pushes); handler behavior is unit-tested with fake models. Live `faster-whisper` installation remains an external Kaggle requirement.
- Assembly previews are committed as binary files to the local data repo because file-first commits include build outputs.
- No paid services, model calls, publishing, or token commits.