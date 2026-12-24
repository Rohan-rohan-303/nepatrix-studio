# NEPATRIX STUDIO — Design & Build Specification
*Internal, local-first content studio for Nepatrix ("भोलिको संसार, आज।")*

Version: 1.0 · Audience: you + OpenCode / any coding agent · Status: ready to build

---

## 0. TL;DR

- **The website is the central studio.** It runs on `localhost`. It is the control room for every story, from idea to export.
- **Local-first.** Files you're working on live on your disk (hot). Files you don't need right now are pushed to the cloud and removed locally (cold). You pull them back when you need them.
- **The cloud is the archive and handoff point.**
  - **GitHub** (private): small text/JSON state: manifest, stories, scripts, plans, jobs, results.
  - **Hugging Face dataset** (private): heavy media: footage, audio, generated assets, exports.
- **Intelligence runs anywhere.** Kaggle, Colab, OpenCode, GitHub Actions, or any free frontier chat model. These runners read **jobs** from the cloud and write **results** back. The studio pulls results and shows them to you for review.
- **The studio never depends on one model or API.** Every AI step is a job with a schema. Any runner that produces valid output is acceptable.
- **Humans control editorial decisions.** Nothing is published or overwritten without your approval.

```
 ┌───────────────────── LOCALHOST STUDIO ──────────────────────┐
 │  Web UI  ──►  API  ──►  Workers (ffmpeg, whisper, export)   │
 │                │                                            │
 │          Local cache (SQLite index + hot files)             │
 └───────┬───────────────────────────────▲─────────────────────┘
   push jobs / offload           pull results / restore
         ▼                               │
 ┌── GitHub (private) ──┐        ┌── HF dataset (private) ──┐
 │ manifest, stories,   │        │ raw/ proxies/ audio/     │
 │ jobs/, results/,     │◄──────►│ generated/ exports/      │
 │ schemas/, prompts/   │  refs  │ (content-addressed)      │
 └─────────┬────────────┘        └───────────┬──────────────┘
           └───────────────┬─────────────────┘
                           ▼
        RUNNERS: Kaggle · Colab · OpenCode · Claude/GPT/Gemini chat
                 GitHub Actions · local scripts
```

---

## 1. Goals and non-goals

### Goals
1. Make one story into a long YouTube video, Shorts, TikTok, FB Reels and FB posts, using one shared workspace.
2. Automate the repetitive work: news discovery, deduplication, ranking, research organisation, drafts, shot lists, transcripts, rough cuts, subtitles, platform exports, analytics.
3. Use **free frontier models** whenever available, without changing studio code.
4. Survive quota errors, API outages and Kaggle GPU limits. The daily Short must never be blocked.
5. Keep the laptop disk small through hot/cold storage.
6. Keep everything versioned and recoverable.

### Non-goals (for v1)
- Automatic publishing to platforms (export only; you upload).
- Multi-user accounts and permissions (single user; add later).
- Replacing DaVinci Resolve or CapCut. The studio makes rough cuts and EDL/FCPXML timelines; you finish the edit in those tools.
- Public website for the audience.

---

## 2. Core principles

| # | Principle | Meaning in practice |
|---|---|---|
| P1 | Local-first | Everything works offline except sync and remote runners |
| P2 | Files are the API | Every object is a file with a schema. The DB is only a rebuildable index. |
| P3 | One file per object | Each story, job and result is its own file, which avoids git merge conflicts |
| P4 | Provider-agnostic | Every AI step = job + schema. Runners and models can be swapped freely. |
| P5 | Human gates | Story approval, script approval, fact check and publish review are required steps |
| P6 | Never overwrite | Versioned files (`script.v3.json`); results are proposals until accepted |
| P7 | Verify before delete | Local copy is deleted only after the remote hash is verified |
| P8 | Cost guard | Paid providers are off by default, with a monthly NPR cap and estimates before calls |
| P9 | CLI parity | Every UI action has a CLI command, so the UI can never block production |
| P10 | Secrets never in repos | Tokens live in `.env` / Kaggle Secrets / Colab secrets only |

---

## 3. Tech stack (recommended)

| Layer | Choice | Why |
|---|---|---|
| Backend API | **Python 3.12 + FastAPI** | All media and ML tooling is Python |
| Frontend | **SvelteKit** (or Next.js) + Tailwind | Fast, simple; Next.js if you prefer React |
| Local index DB | **SQLite** (SQLModel / SQLAlchemy) | Zero ops; rebuilt from files |
| Job queue (local) | **SQLite-backed queue** (e.g. `huey` with SQLite, or a custom table) | No Redis required; can switch to Redis + RQ later |
| Realtime UI | Server-Sent Events (SSE) | Job progress, sync progress |
| Git | `git` CLI via subprocess (or GitPython) | Reliable, works with any auth |
| HF | `huggingface_hub` (`HfApi.create_commit`, `hf_hub_download`) | Batch commits, resumable downloads |
| Media | **ffmpeg / ffprobe** (system or `imageio-ffmpeg`) | Cutting, proxies, exports |
| ASR | **whisper.cpp** / faster-whisper locally; Whisper-large on Kaggle | Nepali transcripts |
| Validation | **JSON Schema** (+ Pydantic models generated from it) | Same contract for studio and runners |
| Packaging | `uv` / `pip`, `docker compose` optional | `studio up` starts everything |
| Tests | pytest + Playwright (UI smoke) | |

---

## 4. Repositories and storage layout

### 4.1 Three locations

| Name | Type | Visibility | Contents |
|---|---|---|---|
| `nepatrix-studio` | GitHub repo | private | **Code**: web app, API, workers, CLI, runner package |
| `nepatrix-data` | GitHub repo | private | **State**: manifest, stories, jobs, results, schemas, prompts |
| `<hf_user>/nepatrix-media` | HF dataset | private | **Heavy media**, content-addressed |

Keeping code and data in separate repos means data commits don't add noise to code history, and runners only need access to the data repo.

### 4.2 `nepatrix-data` layout
```
nepatrix-data/
├── AGENTS.md                  # instructions for any AI runner (see §10)
├── manifest/                  # one file per tracked media object (see §6)
│   └── ab/abcd1234….json
├── schemas/                   # JSON Schemas (versioned)
│   ├── story.v1.json  job.v1.json  result.v1.json
│   ├── radar_item.v1.json  script.v1.json  shotlist.v1.json
│   ├── edit_plan.v1.json  transcript.v1.json  manifest_entry.v1.json
├── prompts/                   # versioned prompt templates (markdown + front-matter)
│   ├── radar_rank.v1.md  script_draft_short.v2.md  script_draft_long.v1.md
│   ├── hooks.v1.md  fact_extract.v1.md  shotlist.v1.md
├── series/                    # series definitions: NOW, LABS, FUTURE, WARS, NEPAL, FILES, ANAUTHO
│   └── labs.json
├── stories/
│   └── 2026-12-momo-ad/
│       ├── story.json         # meta, status, series, platforms, gates
│       ├── sources.json       # URLs, dates, credibility, verification status
│       ├── facts.md           # verified facts + open questions
│       ├── scripts/           # script.v1.json, script.v2.json … (never overwritten)
│       ├── shotlist.v1.json
│       ├── plans/             # edit_plan.v1.json …
│       ├── notes.md
│       └── review.json        # publish checklist state
├── radar/
│   └── 2026-12-26.json        # daily ranked shortlist
├── jobs/
│   ├── open/   claimed/   done/   failed/      # job files move between folders
├── results/
│   └── <job_id>.json          # proposals awaiting review
├── analytics/
│   └── 2026-W52.json
└── ledger/
    └── 2026-12.json           # cost ledger
```

### 4.3 HF dataset layout (content-addressed)
```
nepatrix-media/
├── blobs/sha256/ab/abcd1234…          # actual bytes, path = hash (dedup for free)
└── README.md                          # private dataset card, no media listing
```
Human-friendly paths live in the manifest, not on HF. Renaming or moving a file never re-uploads it.

### 4.4 Local layout
```
~/Nepatrix/
├── studio.toml                 # config (see §13)
├── .env                        # GITHUB_TOKEN, HF_TOKEN (never committed)
├── data/                       # git clone of nepatrix-data (hot text files)
├── media/                      # hot media, human paths mirroring manifest
│   └── stories/2026-12-momo-ad/raw/real_01.mp4
├── cache/                      # proxies, thumbnails, waveforms (always local, rebuildable)
├── projects/                   # Resolve/CapCut projects (never synced unless exported)
├── exports/                    # renders before archiving
└── .studio/index.sqlite        # rebuildable index
```

`.studioignore` (gitignore syntax) excludes Resolve caches, render cache, `*.tmp`, `cache/**`.

---

## 5. Domain model

### 5.1 Entities
| Entity | Stored as | Key fields |
|---|---|---|
| Series | `series/<id>.json` | id, name, colour, template ids, default platforms, duration ranges |
| Story | `stories/<slug>/story.json` | slug, title, series, status, priority, platforms[], owner, gates{}, created/updated |
| Source | `stories/<slug>/sources.json` | url, publisher, published_at, type (primary/secondary/discovery), verified, notes |
| Script | `stories/<slug>/scripts/script.vN.json` | platform, language, hook, beats[], text, word_count, est_duration, based_on |
| ShotList | `shotlist.vN.json` | shots[]: id, beat_ref, description, kind (own/library/stock/ai), asset_ref?, ai_label |
| Asset | manifest entry | sha256, path, kind, licence, permission, ai_generated, source_url, duration, fps |
| Transcript | `transcript.vN.json` (+ media) | segments[]: start, end, text (Nepali), speaker, corrected |
| EditPlan | `plans/edit_plan.vN.json` | fps, cuts[]: reel, in, out (exclusive), note, beat_ref |
| Job | `jobs/<state>/<id>.json` | id, type, story, inputs[], prompt, output_schema, constraints, status, claim |
| Result | `results/<job_id>.json` | job_id, runner, model, produced_at, output (validated), artifacts[], cost |
| ReviewChecklist | `review.json` | facts_verified, sources_saved, ai_labelled, music_cleared, captions_proofread, approved_by |
| LedgerEntry | `ledger/YYYY-MM.json` | provider, job_id, est_cost, actual_cost, currency |

### 5.2 Story status workflow (Kanban columns)
```
IDEA → SHORTLISTED → RESEARCHING → [GATE: facts verified] → SCRIPTING
     → [GATE: script approved] → RECORDING → ASSEMBLY → EDITING
     → [GATE: publish review] → READY → PUBLISHED → ARCHIVED
                      ↘ KILLED (any time, with reason)
```
- Moving a card into a gated column is **blocked** until the gate's conditions are true.
- `PUBLISHED` + 14 days → offload is suggested (auto-offload is optional).

---

## 6. Sync engine (the most important module)

### 6.1 Manifest entry (`schemas/manifest_entry.v1.json`)
```json
{
  "sha256": "abcd1234…",
  "path": "stories/2026-12-momo-ad/raw/real_01.mp4",
  "size": 412000000,
  "mime": "video/mp4",
  "remote": "hf://<hf_user>/nepatrix-media/blobs/sha256/ab/abcd1234…",
  "state": "warm",
  "pinned": false,
  "locked_by": null,
  "media": {"duration_s": 63.2, "fps": "24/1", "width": 1920, "height": 1080, "start_tc": "00:00:00:00"},
  "rights": {"permission": "own", "licence": null, "ai_generated": false, "source_url": null},
  "added_at": "2026-12-26T08:00:00Z",
  "updated_at": "2026-12-26T08:00:00Z"
}
```
Path inside the repo: `manifest/<first2>/<sha256>.json`. There is one file per blob, so conflicts are rare.

### 6.2 States
| State | Local copy | Remote copy | Meaning |
|---|---|---|---|
| `local` | ✅ | ❌ | New, not yet pushed (risk of loss) |
| `warm` | ✅ | ✅ (verified) | Safe; runners can access it |
| `cold` | ❌ | ✅ (verified) | Offloaded; pull when needed |
| `missing` | ❌ | ❌ | Error: alert |

### 6.3 Commands (CLI = API = UI buttons)
| Command | Behaviour |
|---|---|
| `studio add <file…>` | Hash, ffprobe, create manifest entry (`local`) |
| `studio push <path|story>` | Upload blobs in one batched HF commit, verify remote hash/size, set `warm`, commit manifest to git |
| `studio offload <path|story>` | push (if needed) → verify → delete local → `cold`. Refuses if pinned/locked |
| `studio pull <path|story>` | Download from HF, verify sha256, restore to human path → `warm` |
| `studio pin / unpin <story>` | Exclude from auto-offload |
| `studio lock / unlock <path>` | Mark as being edited; runners must not write results that replace it |
| `studio status` | Table: local-only, changed, cold, disk usage, unpushed git commits |
| `studio sync` | `git pull --rebase` data repo → reindex → `git push`; fetch new results |
| `studio gc` | Remove cache files; never touches `local` state blobs |
| `studio reindex` | Rebuild SQLite from files |

### 6.4 Safety rules
1. **Verify before delete**: after upload, call `HfApi.get_paths_info` / file metadata and compare size + LFS sha256. Delete locally only if they match.
2. **Atomic writes**: write `*.tmp` then `os.replace`.
3. **Batch HF commits**: one `create_commit` per push/offload, never one per file (HF rate limits).
4. **Content addressing** prevents duplicate uploads and makes moves/renames free.
5. **Auto-offload policy** (optional): `published_days > 14 AND not pinned` or `free_disk < threshold`. It always shows a preview first.
6. **Ingest safety**: on import, footage can be auto-pushed (`ingest.auto_push = true`) so a dead disk doesn't lose a shoot.

---

## 7. Job / result contract (lets intelligence run anywhere)

### 7.1 Job file (`schemas/job.v1.json`)
```json
{
  "id": "2026-12-26T0815_script.draft_momo-ad_7f3a",
  "schema": "job.v1",
  "type": "script.draft",
  "story": "stories/2026-12-momo-ad",
  "inputs": [
    {"kind": "text", "ref": "stories/2026-12-momo-ad/facts.md"},
    {"kind": "text", "ref": "series/labs.json"},
    {"kind": "blob", "ref": "sha256:abcd1234…", "path": "transcripts/owner_interview.json"}
  ],
  "prompt": "prompts/script_draft_short.v2.md",
  "params": {"platform": "tiktok", "language": "ne", "target_seconds": 45},
  "output_schema": "schemas/script.v1.json",
  "constraints": {"no_new_facts": true, "max_cost_npr": 0, "needs_gpu": false},
  "created_at": "2026-12-26T08:15:00Z",
  "status": "open",
  "claim": null
}
```

### 7.2 Job lifecycle
```
jobs/open/ ──claim (git mv + commit)──► jobs/claimed/ ──submit──► jobs/done/ + results/<id>.json
                         │ timeout (stale claim > N hours) → back to open
                         └──error──► jobs/failed/ (with error log)
```
- **Claim** = `git mv jobs/open/X jobs/claimed/X`, set `claim: {runner, at}`, then commit and push. If the push is rejected (someone else claimed it first), pull and choose another job. This is optimistic locking through git.
- The studio automatically **pushes job inputs** (blobs → HF, text → git) before marking a job `open`.

### 7.3 Result file (`schemas/result.v1.json`)
```json
{
  "job_id": "…7f3a",
  "schema": "result.v1",
  "runner": "kaggle:nepatrix-runner-gpu",
  "model": "free-frontier-chat:<name>",
  "produced_at": "2026-12-26T09:02:00Z",
  "output": { "...": "validated against job.output_schema" },
  "artifacts": [{"sha256": "…", "path": "generated/momo_ad_frame_01.png", "ai_generated": true}],
  "cost": {"npr": 0},
  "notes": "Two claims in facts.md were ambiguous; flagged in output.uncertain[]"
}
```

### 7.4 Review in the studio
1. `studio sync` pulls new results.
2. Validate the result against its schema. If it's invalid, mark it `rejected:schema` and show the errors.
3. Show a **diff view** (e.g. script v2 vs proposed v3).
4. Buttons: **Accept** (writes `script.v3.json`, `based_on: result id`) · **Edit then accept** · **Reject** (with reason, optionally re-open the job).
5. Any new factual claim in a result is tagged `unverified` until you check it.

### 7.5 Job types (v1 catalogue)
| Type | Input | Output schema | Typical runner |
|---|---|---|---|
| `radar.fetch` | source list | `radar_item[]` | GitHub Actions (cron), local |
| `radar.rank` | radar items | ranked items + scores | any LLM |
| `story.research` | URLs | sources + facts + open questions | LLM with browsing |
| `script.hooks` | facts, series | 10 hooks | any LLM |
| `script.draft` | facts, series, platform | `script.v1` | any LLM |
| `script.adapt` | script + target platform | `script.v1` | any LLM |
| `shotlist.make` | script | `shotlist.v1` | any LLM |
| `asr.transcribe` | narration WAV | `transcript.v1` | local whisper / Kaggle GPU |
| `asset.generate.image` | prompts | artifacts (AI-labelled) | Kaggle GPU (FLUX etc.) |
| `asset.generate.video` | prompts / images | artifacts | Kaggle GPU (Wan / LTX) |
| `assembly.rough_cut` | transcript + shotlist + assets | `edit_plan.v1` + preview + EDL + SRT | local worker |
| `export.platforms` | final master | per-platform renders | local worker |
| `analytics.summarise` | CSV exports | weekly insights | any LLM |

---

## 8. Runners

### 8.1 Three runner types
| Type | How it works | Good for |
|---|---|---|
| **Agentic** (OpenCode, Claude Code, Codex, this Kaggle agent) | Reads `AGENTS.md` and runs pull → claim → work → submit by itself | Research, scripting, coding tasks |
| **Notebook** (Kaggle, Colab) | `pip install nepatrix-runner`; `run_once(job_types=[…])` | GPU: Whisper-large, FLUX, Wan |
| **Chat-only** (any free frontier model in a browser) | Studio **"Export context pack"** → paste into chat → paste answer back → **"Import result"** | Using free frontier models with no API key |

### 8.2 `nepatrix_runner` Python package (in `nepatrix-studio/runner/`)
```python
from nepatrix_runner import Runner

r = Runner(data_repo="github.com/<you>/nepatrix-data",
           hf_repo="<hf_user>/nepatrix-media",
           runner_id="kaggle:gpu-1")               # tokens from env / Kaggle secrets

for job in r.claim(types=["asr.transcribe"], limit=3):
    wav = r.fetch_input(job, "narration")          # downloads blob, verifies sha256
    out = my_whisper(wav)                          # any model / provider
    r.submit(job, output=out, artifacts=[], model="whisper-large-v3", cost_npr=0)
```
API: `claim()`, `fetch_input()`, `fetch_text()`, `submit()`, `fail(job, error)`, `heartbeat(job)`, plus `validate(output, schema)` locally before pushing.

Runners also follow these rules: RUN_MODE (`dry_run` = no pushes), batch commits, logs to `results/<id>.log.jsonl`.

### 8.3 Context pack (for chat-only models)
A single markdown block that the studio generates:
```
# NEPATRIX JOB <id>  (type: script.draft)
## Instructions
<prompt template rendered with params>
## Inputs
<facts.md>, <series/labs.json>, <transcript excerpt>
## Output format
Return ONLY a JSON object valid against this schema:
<schema>
## Rules
- Do not invent facts. Put doubts in "uncertain".
- Nepali conversational style, English tech terms allowed.
```
Import accepts pasted text. The studio extracts the JSON, validates it, and saves `results/<id>.json` with `runner: "chat:<model name you type>"`.

### 8.4 Provider adapters (inside the studio, optional direct calls)
```python
class LLMProvider(Protocol):
    name: str
    def available(self) -> bool: ...
    def estimate_cost(self, job) -> float: ...       # NPR
    def run(self, job, rendered_prompt) -> dict: ...  # returns output JSON
```
Config gives a fallback chain per job type, e.g. `script.draft = ["local:qwen", "free:hf-inference", "chat:manual", "paid:<x>"]`.
- On **403 quota / 429 / 5xx**, move to the next provider and record it in the job log (this covers the quota errors seen during this session).
- `paid:*` providers require `ledger` headroom and, in v1, an explicit click.

---

## 9. Website (localhost) — pages and UX

### 9.1 Navigation
```
┌ NEPATRIX STUDIO ─────────────────────────────── sync ● | disk 62% | ₨ 1,200/6,000 ┐
│ Today │ Radar │ Board │ Stories │ Jobs │ Assets │ Calendar │ Analytics │ Settings │
└─────────────────────────────────────────────────────────────────────────────────────┘
```

### 9.2 Pages
| Page | Purpose | Key components |
|---|---|---|
| **Today** | Morning cockpit | Top 5 radar items, today's publishing slots, results awaiting review, failed jobs, buffer count (finished videos in reserve) |
| **Radar** | News discovery | Ranked list with score breakdown, source credibility, "seen elsewhere" dedup cluster, buttons: *Make story* / *Skip* / *Watch* |
| **Board** | Kanban of stories | Columns per §5.2, series colour tags, platform icons, gate status badges, drag-and-drop (blocked moves show reasons), WIP limits |
| **Story workspace** | Everything for one story | Tabs: Overview · Sources & Facts · Scripts (versions + diff) · Shot list · Assets · Assembly · Review · Jobs · Notes. Storage bar: hot/warm/cold with Pull / Offload / Pin buttons |
| **Script editor** | Write Nepali scripts | Beat structure (Hook / Context / Twist / Nepal / Close), word count → estimated duration, per-platform variants, "Create job: hooks / adapt", version diff |
| **Assembly** | Rough cut | Transcript-aligned timeline, shot slots coloured by missing/own/stock/AI, preview player, buttons: *Build preview* / *Export EDL / FCPXML / SRT*, missing-shot list |
| **Jobs** | Job centre | Filters by state/type/runner, create job, export context pack, import result, re-open, logs |
| **Results review** | Accept/reject proposals | Diff, schema validation status, unverified claims highlighted |
| **Assets** | Media library | Grid with thumbnails (from local cache, or HF for cold files), filters: kind, licence, AI-generated, state; rights editor; bulk offload/pull |
| **Calendar** | Publishing plan | Week view across YT long, Shorts, TikTok, FB Reels, FB posts; drag stories into slots |
| **Analytics** | Learning loop | Import CSVs (YouTube Studio, TikTok, FB), per-series retention/CTR/shares, "questions from comments" → idea queue |
| **Settings** | Config | Repos, tokens status (never shown), providers + fallback chains, budget cap, auto-offload policy, ignore rules |

### 9.3 UX rules
- Every destructive action (offload, reject, kill) shows a preview and can be undone where possible.
- Every page works on a laptop screen (1366×768) and degrades on a phone (read-mostly).
- Keyboard shortcuts on the board and in review (`a` accept, `r` reject, `e` edit).
- Devanagari font: Mukta / Noto Sans Devanagari; UI colours from the Nepatrix palette (`#080D18`, `#00E5FF`, `#F4F7FB`, `#FF404D`, `#875CFF`, `#FFB547`).
- Live sync/job progress through SSE toasts.

---

## 10. `AGENTS.md` for the data repo (runner instructions)

Put this in `nepatrix-data/AGENTS.md`:
```
You are a Nepatrix runner.
1. git pull. Read schemas/ and the job file you claim.
2. Claim: git mv jobs/open/<id>.json jobs/claimed/<id>.json, set claim {runner, at}, commit "claim <id>", push.
   If push is rejected: git pull --rebase; if the job is gone, choose another.
3. Fetch inputs: text from repo; blobs via hf_hub_download using manifest sha256; verify hash.
4. Do the work. Never modify stories/, manifest/, or any file outside results/ and jobs/.
5. Output must validate against job.output_schema. Never invent facts; list doubts in "uncertain".
6. Write results/<id>.json (+ artifacts to HF blobs/sha256/..., batched commit).
7. git mv jobs/claimed/<id>.json jobs/done/<id>.json; commit "result <id>"; push.
8. On failure: move to jobs/failed/ with an "error" field. Never retry a paid call automatically.
9. Never print or commit tokens.
```

---

## 11. API (FastAPI) — main endpoints

```
GET    /api/today
GET    /api/radar?date=           POST /api/radar/{id}/promote
GET    /api/stories               POST /api/stories            PATCH /api/stories/{slug}
POST   /api/stories/{slug}/move   (enforces gates)
GET    /api/stories/{slug}/scripts            POST …/scripts (new version)
GET    /api/stories/{slug}/diff?a=v2&b=v3
POST   /api/jobs                  GET /api/jobs?state=&type=
GET    /api/jobs/{id}/context-pack            POST /api/jobs/{id}/import-result
POST   /api/results/{job_id}/accept|reject
GET    /api/assets?state=&kind=   POST /api/assets/ingest
POST   /api/storage/push|pull|offload|pin|lock   {paths|story}
GET    /api/storage/status
POST   /api/sync                  GET /api/events   (SSE)
POST   /api/assembly/{slug}/build                 GET …/preview.mp4
GET    /api/assembly/{slug}/export?fmt=edl|fcpxml|srt
POST   /api/analytics/import      GET /api/analytics/summary?series=
GET    /api/ledger
```
All mutating endpoints write files first, then update the index, then (optionally) commit.

---

## 12. Backend code structure (`nepatrix-studio`)
```
nepatrix-studio/
├── studio/
│   ├── api/            # FastAPI routers (today, radar, stories, jobs, assets, storage, assembly, analytics)
│   ├── core/
│   │   ├── config.py   # studio.toml + env
│   │   ├── files.py    # atomic read/write, versioning helpers
│   │   ├── schemas.py  # load JSON Schemas, validate, Pydantic models
│   │   ├── index.py    # SQLite index + reindex
│   │   └── gates.py    # workflow rules
│   ├── sync/
│   │   ├── manifest.py # hashing, entries, states
│   │   ├── git.py      # pull/rebase/commit/push, conflict reporting
│   │   ├── hf.py       # batched upload, verify, download
│   │   └── policy.py   # auto-offload, ignore rules
│   ├── jobs/
│   │   ├── create.py   # job creation + input push
│   │   ├── context_pack.py
│   │   ├── results.py  # validate, diff, accept/reject
│   │   └── providers/  # llm_local.py, hf_inference.py, chat_manual.py, paid_*.py, base.py
│   ├── workers/
│   │   ├── radar.py  asr.py  assembly.py  export.py  thumbs.py  analytics.py
│   ├── ledger.py
│   └── cli.py          # `studio …` (Typer)
├── runner/             # nepatrix_runner package (pip-installable)
├── web/                # SvelteKit app
├── tests/
│   ├── fixtures/       # studio_demo clips (REAL/AD/OWNER), sample transcript
│   └── test_*.py
├── docker-compose.yml  # optional
└── pyproject.toml
```

---

## 13. Configuration (`studio.toml`)
```toml
[paths]
root = "~/Nepatrix"

[repos]
data_git = "git@github.com:<you>/nepatrix-data.git"
hf_media = "<hf_user>/nepatrix-media"

[sync]
auto_sync_minutes = 10
ingest_auto_push = true
auto_offload = { enabled = false, published_days = 14, min_free_gb = 50 }

[budget]
currency = "NPR"
monthly_cap = 6000
paid_providers_enabled = false

[providers]
"script.draft"   = ["local:qwen", "free:hf-inference", "chat:manual"]
"radar.rank"     = ["local:qwen", "chat:manual"]
"asr.transcribe" = ["local:whisper-cpp", "kaggle:whisper-large"]
"asset.generate.image" = ["kaggle:flux-schnell", "manual"]

[assembly]
fps = 24
record_start_tc = "01:00:00:00"
```

---

## 14. Key workers (details)

### 14.1 Radar
- Sources configured in `radar/sources.yaml` (official blogs, research, tech press, Nepali tech press, HN, Reddit, GitHub/HF trending).
- Steps: fetch (feedparser, polite rate limit) → normalise → dedupe (URL canonicalisation + embedding similarity clustering) → score (rules + optional LLM job) → write `radar/YYYY-MM-DD.json`.
- Scoring weights (from the content plan): fascination 20, visual potential 20, human impact 15, Nepal relevance 15, source credibility 15, timeliness 10, feasibility 5.
- Discovery sources only produce leads; an item marked `verified=false` cannot be promoted past RESEARCHING.
- Runs locally or on a **GitHub Actions cron** in the data repo (free), which commits the daily file.

### 14.2 ASR
- Input: one continuous narration WAV + optional script for prompting.
- Output: `transcript.v1` with segment timings; the UI lets you correct the Nepali text; corrected text becomes the subtitle source.

### 14.3 Assembly (grows from `studio_demo/cut.py`)
- Inputs: corrected transcript, shot list with beat → time mapping, asset manifest.
- Rules: **align picture to speech; never stretch speech**; frame-accurate integer frames; `out` exclusive; reject unsupported timebases (VFR → transcode proxy first).
- Outputs: `edit_plan.vN.json`, `preview.mp4` (with narration muxed), `cuts.edl` (CMX3600), `timeline.fcpxml` (later), `subs.srt`, `missing_shots.md`.
- Tests: off-by-one frames, invalid ranges, duplicate IDs, missing media, VFR rejection, frame counts verified by decoding.

### 14.4 Export
- From a final master: 16:9 YouTube, 9:16 Shorts/TikTok/Reels (smart crop or reframed edit), burned-in Nepali captions option, loudness normalisation (−14 LUFS), per-platform metadata JSON (title, description, tags, AI-content disclosure flag).

### 14.5 Analytics
- v1: CSV import from YouTube Studio / TikTok / Meta exports → `analytics/YYYY-Www.json`.
- Summaries per series: views, avg % viewed, first-30s retention, CTR, shares, follows; comment questions → new radar/idea items.

---

## 15. Security and privacy
- Private GitHub repo + private HF dataset. Fine-grained GitHub token scoped to `nepatrix-data` only; HF token with write access to `nepatrix-media` only.
- Tokens in `.env` (local), Kaggle Secrets / Colab secrets (runners). `.env` is in `.gitignore`. The studio never displays token values.
- The local server binds to `127.0.0.1` only. If you later expose it (VPS / phone access), add auth (single-user password + HTTPS through Caddy or Tailscale).
- Client/sponsor material is tagged `confidential: true` → never included in context packs sent to external chat models unless you confirm.

---

## 16. Failure handling
| Failure | Behaviour |
|---|---|
| API quota (403/429) or outage | Next provider in chain; job stays open if none left; Today page shows it |
| Kaggle GPU unavailable | GPU jobs wait in `open`; local CPU fallback where possible |
| Git push rejected | Auto `pull --rebase`; if conflict in the same file → show a conflict resolver in the UI |
| HF upload fails | Retry with backoff; state stays `local`; never delete |
| Hash mismatch on pull | Re-download once, then mark `corrupt` and alert |
| Invalid result JSON | `rejected:schema` with errors; you can re-open the job |
| Disk low | Banner + offload suggestions (published, unpinned, largest first) |

---

## 17. Build roadmap (publish every week while you build)

| Phase | Weeks | Deliverables | Done when |
|---|---|---|---|
| **0 — Foundations** | 1–2 | Repos, schemas v1, `studio` CLI: add/push/pull/offload/status/sync, SQLite index, tests | You can offload and restore the momo pilot footage with verified hashes |
| **1 — Studio shell** | 2–3 | FastAPI + SvelteKit: Board (gates), Story workspace (Overview, Sources, Scripts with versions), storage buttons | The momo pilot runs through the board end to end |
| **2 — Jobs everywhere** | 3–4 | Job/result contract, Jobs page, context-pack export/import, `nepatrix_runner` package, `AGENTS.md` | A script draft is done by a free chat model and a transcript by Kaggle, both accepted in the UI |
| **3 — Assembly v1** | 4–6 | Transcript editor, assembly worker, preview with audio, EDL + SRT + missing shots | 30-second voiceover → rough cut imports into Resolve correctly |
| **4 — Radar** | 6–7 | Sources, fetch, dedupe, scoring, Radar + Today pages, GitHub Actions cron | You pick your daily story from the Today page |
| **5 — Assets & GPU** | 7–9 | Asset library, rights fields, Kaggle GPU runner for image/video generation | AI visuals arrive AI-labelled in the library |
| **6 — Export & Analytics** | 9–11 | Platform exports, loudness, metadata; CSV analytics + series dashboard | One master → 4 platform files in one click; weekly report |
| **7 — Polish** | 12+ | Calendar, provider chains with direct APIs, ledger UI, auto-offload, keyboard UX | — |
| Later | — | Multi-user, auto-publishing, agent that runs a story end to end, commercial version | — |

---

## 18. Testing strategy
- **Unit**: manifest hashing, state transitions, gates, schema validation, timecode maths, job claim race (simulate two runners).
- **Integration**: real round trip against a *test* private HF repo and a test GitHub repo (`RUN_MODE=dry_run` skips pushes).
- **Media**: decode-based frame verification (like the studio_demo check: decode frames around every cut and compare source frame numbers).
- **UI smoke**: Playwright: create story → move through gates → create job → import result → accept.
- **CI**: GitHub Actions on `nepatrix-studio` (lint, tests); data repo CI validates every JSON file against its schema on push.

---

## 19. First tickets for OpenCode (copy as-is)

1. **T0.1** Create `nepatrix-data` skeleton (§4.2) with schemas `manifest_entry.v1`, `story.v1`, `job.v1`, `result.v1`, plus a CI workflow validating all JSON against schemas.
2. **T0.2** In `nepatrix-studio`, implement `studio/sync/` + `studio` CLI: `add, push, pull, offload, pin, lock, status, sync, reindex`. Content-addressed HF blobs, batched commits, verify-before-delete, atomic writes. Tests incl. simulated upload failure (must not delete).
3. **T0.3** SQLite index + `reindex` from files; `studio status` table.
4. **T1.1** FastAPI app with stories CRUD, move-with-gates, storage endpoints, SSE events.
5. **T1.2** SvelteKit: Board + Story workspace (Overview, Sources, Scripts with version diff) + storage bar.
6. **T2.1** Jobs: create (auto-push inputs), claim/submit via git, context-pack export/import, results accept/reject with diff.
7. **T2.2** `nepatrix_runner` package + Kaggle notebook example with `RUN_MODE` (`dry_run`/`resume`/`overwrite`).
8. **T3.1** Port `studio_demo/cut.py` into `workers/assembly.py` following the existing `AGENTS.md` ticket (transcript alignment, SRT, missing shots, tests).

Rules for every ticket: no paid services, publishing or model calls without approval; never overwrite versions; report tests and remaining limitations.

---

## 20. Definition of success (3 months)
- Daily Shorts and weekly long videos published without the studio ever blocking them.
- Research-to-script time reduced by more than 50% (measured by timing the manual momo pilot vs later stories).
- Rough cut ready within 30 minutes of recording narration.
- Laptop holds only active stories; everything else is recoverable from the cloud with verified hashes.
- At least three different models/runners have completed jobs with no studio code changes.

---
*NEPATRIX — भोलिको संसार, आज।*
