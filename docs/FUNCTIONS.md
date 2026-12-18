# FlowPilot: every function, in plain words

Written 2026-10-28 from the code of `<PROJECT_DIR>` (the copy). Its `app/` matched the
original app that morning. Read only: nothing was started or called while this was written.

Purpose. A list of everything FlowPilot does. A video editor can read it. A developer can tick it off, line by line,
when the browser engine is swapped (Playwright's own Chrome -> the user's Chrome through an extension).

How to read the "Browser?" column. Four answers, from least to most browser:

| Answer | Meaning |
|---|---|
| **Local** | Works from files and memory only. Chrome can be closed. |
| **Feed** | Needs a signed-in Flow tab, but clicks nothing. It sends one of Flow's own data calls from inside the page, or fetches a signed file URL through the browser's network (cookies). |
| **Page** | Reads Flow's page (runs JavaScript in it, reads the tab's address or takes a screenshot). Clicks nothing. |
| **UI** | Drives Flow's page: navigates, clicks, types, scrolls, opens menus, picks files, catches downloads. |

"A -> B" means it tries A first and falls back to B.

---

## 1. What FlowPilot is

- **Server.** A local Python FastAPI app (`run.py`, `app/main.py`) on `http://127.0.0.1:8001`. It runs under a supervisor (`supervise.py`, `start_flowpilot.bat`) that restarts it when it dies or on request (never on Flow's code 50 since 2026-10-29).
- **Chrome engine.** Playwright starts one persistent Chrome with the signed-in Google profile (`app/engine/*`). It drives Google Flow (`flow.google.com`) in several tabs: the generation tab, the scan tab and one lane tab per extra project.
- **MCP.** A Model Context Protocol server at `/mcp/` (`app/mcp/*`): 16 tools, 12 resources, 9 prompts. Claude Code sessions use it. A background dispatcher queues and submits the work.
- **Dashboard.** A single-page web app at `/` (`static/index.html`, `static/js/*`): Overview, Projects, Project, Generate, Downloads, Test, Activity (Terminal), Developer, Settings. Live updates come over a WebSocket at `/`. Settings holds "Flow safety and speed" (what happens on Flow's code 49 / 50, generations / uploads at once, seconds between submits, the Nano Banana Pro -> 2.1 switch); a banner above every page shows Flow's last warning with a countdown and Resume now / Pause N min / Wait for me (`static/js/components/safety.js`, 2026-10-29).
- **Desktop app.** The desktop shortcut "FlowPilot" (`launch_flowpilot.pyw` with `pythonw.exe`) starts the supervisor without a console window (output in `logs\flowpilot.log`) and opens the dashboard in its own Chrome app window; a second click only brings that window up. `stop_flowpilot.bat` stops it (docs/EXTENSION.md, "FlowPilot as an application").
- **Kit review pages.** `/kits/` and `/kits/<slug>` (`static/kit/*`, `app/api/kits.py`, `app/api/kit_ui.py`, `app/services/kit_*.py`). The user reviews an ad's frames, videos and lines, marks them, writes notes and asks for 4K. The old pages stay at `/kits/<slug>/classic` (`static/ugc_review.html` for UGC kits). Studies pages live at `/studies/`.
- **Data folder.** `<DATA_DIR>` (`config.json` `dataDir`). It holds kits, archived projects, the MCP ledger, the registry, uploads, downloads, thumbnails, studies and the library.

---

## 2. MCP tools

Source: `app/mcp/server.py` (the tools), `app/mcp/backend.py` (what they ask the engine), `app/mcp/dispatcher.py` (the queue).
Every tool returns one compact JSON text (empty fields dropped). Some also return pictures.
Every answer carries `notices[]`: what happened since the last call (done, error, pause, resume).
Every error is one error object (section 8). Every tool call is also logged in the dashboard's Terminal.

### 2.1 flow_status

- Says whether work can start now, and what is going on.
- Pure read.

| Param | Values | Meaning |
|---|---|---|
| detail | `brief` (default) / `full` | `full` adds location, warm-up steps, processes, locks, safe-to-restart, recent Flow errors, upscales in flight, paths, free disk. |
| project | id / name / prefix / URL | Adds this project's recall line and resume hints. |

- Returns: `ready`, `blockers[]` (each with `next` and `needs_human`), `browser` state, `warmup` state, `account` (email, tier, credits), `slots` (in flight / free / max / external), `queue`, `work` (active, unread), `session`, `project`, `last_error`.
- `queue` (here and in flow_wait): `queued`, `running`, `paused` (+ `paused_for_s`), `max_in_flight` (the user's "generations at once"), `slow_for_s`, `blocked_models`, and since 2026-10-29:
  - `flow_safety`: Flow's last code 49 / 50 - `code`, `event`, `at`, `action` (the user's choice: `wait`, `pause`, `refresh`, or `stop` after N warnings), `minutes`, `left_s` / `until` (a timed pause), `waits_for_you`, `refresh` (running / done / failed), `hits`, `text` (the plain sentence). Shown while it pauses and 15 min after.
  - `pro_fallback`: Nano Banana Pro is capped and its items go as 2.1 - `capped_at`, `probe_at` / `probe_in_s` (when one item tries Pro again), `probing`, `switched`, `fallback_blocked`, `text`.
- Browser: **Page** for the tab's health (`page_health.js`). Everything else **Local**. With Chrome closed it still answers (`browser: closed`).

### 2.2 flow_project

- Opens a project on the generation tab and makes it the session's project (`use`), or creates one (`create`).

| Param | Values | Meaning |
|---|---|---|
| action | `use` (default) / `create` | |
| project | id / URL / unique prefix / exact name | For `use`. Default: the session's current project. |
| name | text | For `create`: the new project's name. |
| brief | text | Saved as the project's brief in the ledger. |
| defaults | dict | Default item settings for this project (model, aspect_ratio...). |

- Returns: project id, name, URL, generation count, `created`, `renamed`, page health, recall line, resume hints.
- Remembers which Google account the project was worked with (`account_email`).
- Browser: **UI**. `use` navigates (direct URL, else via the home page card) and switches to batch view. `create` clicks "New project", renames it (home page card -> edit -> type -> Enter) and opens it. On a page error it runs a recovery first.

### 2.3 flow_recall

- What already exists. Disk first.

| Param | Values | Meaning |
|---|---|---|
| what | `projects` / `history` (default) / `media` / `shot` | |
| project | ref | Default: current project. |
| tag | text | For `shot`. |
| query | text | Filter on title / prompt. |
| type | `image` / `video` | Filter for `history` and `media`. |
| limit | int, 20 | |
| include | list | `ledger` (projects worked here only), `prompts`, `ids`, `events`, `errors`. |

- Returns: `projects`: the account's project list with "worked here" flags. `history`: shots, prompts, outcomes, refused prompts, tags. `shot`: every attempt of one tag. `media`: every media item (id8, type, source gen/upload/upscale, state, title, age, on disk?, upscale_of, error).
- Browser: `projects`, `history`, `shot` are **Local**. `media` is **Feed** (Flow's GetProjectContents) -> **Local** (registry titles, marked `stale`).

### 2.4 flow_generate

- Starts one or many generations in one call. Returns at once with a batch ref.

| Param | Values | Meaning |
|---|---|---|
| items | 1-50 dicts | Each: `prompt`, `tag?`, `mode?`, `model?`, `aspect_ratio?`, `seconds?`, `quantity?`, `resolution?`, `start?`, `end?`, `ingredients?`, `allow_paid?`, `force?`. |
| defaults | dict | Applied to every item. |
| project | ref | Default: current project. |
| allow_paid | bool, false | Needed for any model that costs credits, except the approved routine models (`Veo 3.1 - Lite [Lower Priority]`, `ROUTINE_MODELS`). |
| on_policy | `skip` (default) / `stop_batch` | A policy refusal stops the rest of the batch with `stop_batch`. |
| auto_retry | bool, true | Server resubmits once on free and approved-routine models after some failures. |
| max_parallel | int, 25 | Running generations per batch, at most Flow's 25 (until 2026-10-29 capped at 6). The account as a whole runs at most the user's "generations at once" (dashboard; default 25). |
| priority | `normal` / `high` | `high` goes ahead of the normal items, behind earlier high items (first in, first out). |
| wait_seconds | int, 0 | > 0 waits like flow_wait afterwards (max 600). |
| kit, stage, ids | slug / `sheet` `frame` `end` `video` `avatar` `line` / list | Kit mode: items are built from `kit.py` (section 4). |

- Offline checks before anything is queued: prompt lint, settings rules, mode inference, paid guard, tag format, one unfinished take per tag, refused-prompt memory (section 5).
- One unfinished take per tag (2026-10-29): a tag whose take is still queued or working is refused (`TAG_IN_FLIGHT`, `next: wait_retry`), and so is a tag given twice in one batch (`DUPLICATE_TAG`). A second take = the same tag after the first ends (it becomes take n+1); a parallel take = a new tag such as `<tag>.r2` (or quantity x2).
- Rejected items come back in `rejected[]` with an error each. Nothing was started for them.
- Videos are queued before images (they fill Flow's slots faster).
- Kit mode refuses ids still in flight, ids whose dependencies are not approved, and more than 50 ids (the rest is `deferred`).
- UGC kit mode first uploads every picture the items need under its standard name (section 6.2).
- Returns: `batch` (e.g. `b7`), `queued`, `rejected`, `items` (ref, tag, status, warnings, refs), `slots`, `next`, `kit`.
- Browser: the call itself is **Local**. The dispatcher's submission is **UI** (section 5). References: a tag or media id is **Local** (a short prefix may need **Feed**); a file path means an upload (**UI**); `tag@4k` means an upscale (**Feed** or **UI**) plus an upload (**UI**).

### 2.5 flow_wait

- Waits for a batch, tags, items or everything, then returns each item's status.
- Streams progress every 5 s while it waits.

| Param | Values | Meaning |
|---|---|---|
| batch / tags / items / all | | What to wait for. Nothing given = everything active plus unread results. |
| timeout_seconds | int, 90 | 0 = snapshot. Max 600. Over 110 risks Claude Code backgrounding it. |
| return_when | `all` (default) / `any` / `change` | |
| changes_only | bool, true | Only items that changed since the last call; `unchanged` counts the rest. |
| view | `none` (default) / `thumb` / `sheet` | Attach small pictures (max 8) of newly finished outputs. |
| download | `d3` | Waits for a download batch started by flow_download. |
| recovery | `r2` | Waits for a recovery started by flow_recover. |
| project | ref | |

- Returns: `done`, `counts`, `items` (status, progress, eta_s, outputs id8 + on disk?, error; `model_requested` + `model_switch` when Nano Banana Pro's cap sent it as 2.1), `blockers`, `credits`, `queue` (with `flow_safety` / `pro_fallback`, see 2.1), `next`, notices.
- Browser: **Local** (it waits on the dispatcher). `view='thumb'` fetches thumbnails (**Feed**). `view='sheet'` needs the video file: **Local** -> **Feed**, then ffmpeg.

### 2.6 flow_view

- Shows outputs as pictures sized for tokens.
- Images: one downscaled JPEG. Videos: one contact sheet (6 frames per 5 s), or chosen frames.

| Param | Values | Meaning |
|---|---|---|
| targets | list | Tags, `tag#n`, `b7.3`, media ids / prefixes, file paths, `screen` (the generation tab), `error:<tag>` (its failure screenshot). |
| latest | int | The last N finished outputs of the project. |
| layout | `auto` / `sheet` / `frames` / `first_last` / `thumb` / `image` | |
| frames_per_5s | int, 6 | |
| at | list of seconds | Exact video moments (max 12). |
| max_px, limit (6, max 12), audio (true: mean dB), wait_seconds (60), crop (`none` / `4:5` centre crop), project | | |

- Caps: about 12,000 tokens per call; skipped items are listed with a reason.
- Browser: files on disk are **Local**. Missing files come by signed URL (**Feed**), never by clicking. `latest` reads the project from Flow (**Feed**). `screen` is a screenshot (**Page**).

### 2.7 flow_download

- Puts files on disk at a quality.

| Param | Values | Meaning |
|---|---|---|
| targets | list | Same forms as flow_view. |
| quality | `original` (default) / `2k` / `4k` / `720p` / `1080p` | |
| as_frame | bool | Re-uploads the 2K/4K image into the project and returns its media id (for a start frame). |
| dest | folder | Also copies the file there. |
| allow_paid | bool | 4K video costs 50 credits. |
| wait_seconds | int, 110 | Time box. |
| browser_fallback | bool, false | Lets `original` use the scan tab (hover / menu) when no signed URL works. |
| project | ref | |

- `original`: the archive file, else Flow's signed URL. Copies to `dest` named after the label.
- `2k` / `4k` images: a download-jobs batch (parallel). Reuses a 4K file already made. Returns `download: d3`; continue with `flow_wait(download='d3')`.
- `4k` video without `allow_paid`: refused (`PAID_REFUSED`).
- `720p` / `1080p` video: Flow's tile menu, one at a time.
- Returns: `files[]` (path, bytes, quality, upscaled_media8, frame_media), `failed[]`, `pending`, `next`.
- Browser: `original` is **Local** -> **Feed** (-> **UI** only with `browser_fallback`). `2k`/`4k` images are **Feed** (direct upscale call) or **UI** (the first upscale of a quality goes through the menu). `720p`/`1080p`/4K video are **UI** (scan tab menu + browser download). `as_frame` is an upload (**UI**).

### 2.8 flow_upload

- Uploads local images (1-10) into the project as media ids.

| Param | Values | Meaning |
|---|---|---|
| files | 1-10 absolute paths | |
| project | ref | |
| tag | text | Registers the upload as a shot, so start/end/ingredients can name it. |
| wait_seconds | int, 110 | |
| names | list, one per file | Standard file names (`DCT1376_H1-1_start.jpg`): the picture goes into Flow under that name. |

- De-duplicated by content hash (sha256). An upload still in the project is reused.
- A file Flow refused is remembered and never sent again.
- Several named files go up in one pick of Flow's file chooser; other files go up at the same time (2026-10-29), at most the user's "uploads at once" travelling together (section 6.2).
- Returns: `uploaded[]` (path, media8, media, deduped, name), `failed[]`, `elapsed_s`.
- Browser: **UI** (picker + file chooser, on the project's own tab). Completion is read from Flow's answer to the upload and the project listing (**Feed**).

### 2.9 flow_annotate

- Memory that outlives the session. Writes the ledger only.

| Param | Meaning |
|---|---|
| target | A tag or `b7.3` ref. |
| approve / reject | Media prefixes or `tag#n`. |
| best | One output. |
| labels / note | On the shot. |
| adopt | Media made outside the MCP, attached to the tag (creates the shot if needed). |
| brief | The project brief. |
| rename_tag | New tag name. |

- Returns the fields it set.
- Browser: **Local**. Resolving an unknown media prefix may read the project from Flow (**Feed**).

### 2.10 flow_cancel

- Drops queued items that were not submitted yet.

| Param | Meaning |
|---|---|
| batch / tags / all | What to cancel. One is required. |
| forget_running | Also stops tracking running items and frees their slots. Flow keeps generating them. |

- Returns: `canceled_queued`, `not_cancellable[]`, `forgotten_running`, `still_running`.
- Browser: **Local**.

### 2.11 flow_recover

- Fixes a stuck environment and keeps working in the same project. Runs as a job (`r2`).

| level | What it does | Browser |
|---|---|---|
| `auto` (default) | `refresh`; if that fails, `relaunch`. | UI |
| `refresh` | Re-opens the project, clears the prompt box. | UI |
| `hard_refresh` | Hard refresh every project tab (cache bypassed), wait 15 s, hard refresh again, back into each project. Resumes a `human` / `browser` pause; never a code-49 pause or the `flow49_stop` (2026-10-29). | UI (CDP) |
| `relaunch` | Close Chrome, launch, wait for the page, warm-up account step, re-open the project. Refused while uploads, downloads or upscales run, unless `force`. Max 2 per 15 min unless `force`. | UI |
| `resume` | Lifts every model's quota block (and makes the next Nano Banana Pro item try Pro again), reconciles the ledger with Flow's records and resumes the queue: also a code 49 / 50 pause that waits for the user and the `flow49_stop` - only when the user says so (the dashboard's Resume now does the same). | Feed |
| `forget_stuck` | Abandons tracker sessions that stalled (no ids, or no news for 5 min). | Local |

- Params: `level`, `project`, `force`, `wait_seconds` (100).
- Returns: `recovery`, `status` (running / done / blocked / failed), `did[]`, page state, `blocker`, `resumed`, `next`.

### 2.12 flow_inspect

- Raw detail.

| what | Returns | Browser |
|---|---|---|
| `item` (id=tag or ref) | The ledger attempt + its tracker session. | Local |
| `generation` (id) | The tracker session, else the ledger hit. | Local |
| `batch` (id) | The batch and its items. | Local |
| `upload` (id) | The upload session. | Local |
| `media` (id) | Flow's record from the data feed, local file, local thumb. | Local (a prefix may need Feed) |
| `screenshot` | `now`: the generation tab. A file name: that failure screenshot. | Page / Local |
| `page` | Location, health, the prompt box (text, chips, frames, ingredients). | Page |
| `flow_errors` | Flow's recent errors (from the network log). | Local |
| `processes` | Requests, queue, running generations. | Local |
| `settings` | Flow's settings incl. `creditCost`, read with the panel open. | UI (opens the panel) |
| `account` | The account record. | Local |
| `locks` | Which browser locks are held, by what, for how long. | Local |
| `error` (id=code or text) | Catalogue rows that match. | Local |
| `selftest` | Are the prompt box, editor, Generate and Settings controls there? Missing ones = `UI_CHANGED`. | Page |
| `session` | The ledger's session state. | Local |

- Large answers are written to `mcp/dumps/` and truncated.

### 2.13 flow_api

- Escape hatch to any `/api/...` route of FlowPilot (section 3). Called in-process, not over the network.
- Params: `method` (GET / POST), `path`, `body`, `query`, `allow_dangerous`, `max_chars` (4000).
- Refuses `/api/reset-local-data`, `/api/delete-project`, `/api/close`, `/api/debug-*` unless `allow_dangerous`.
- Returns: HTTP status, body (truncated), mapped error, screenshot URL.
- Browser: whatever the route needs.

### 2.14 flow_kit

- One ad = one kit folder with `kit.py` written once by the agent. Section 4 has the page; this is the tool.

| action | What it does | Browser |
|---|---|---|
| `new` | Kit folder + example `kit.py` (or a seed from `kits_seed/`: `ugc`, `dct1356`) + a Flow project (created, renamed) or `project=`. A shared project prefixes the kit's tags. `force` replaces seed files (old ones go to `_replaced/`). | UI (project create) |
| `use` | Makes it the current kit; `project=` re-binds it (refused once it has generations). | Local |
| `list` | Every kit. | Local |
| `validate` | VO slices rebuild the script word for word; refs and style keys exist; prompts unique and under limits; filter-risk words flagged. | Local |
| `render` | Shows the rendered prompts of ids (max 20). | Local |
| `plan` | Per stage: ready, awaiting review, in flight, blocked; `next`. | Local |
| `status` | One row per item: states per stage, the user's redo notes. | Local |
| `page` | The review page URL. | Local |
| `mark` | approve / redo / clear ids of a stage, with a note. | Local |
| `approve_unmarked` | Approves every unmarked item of a stage. | Local |
| `texts` | Writes `deliver/prompts.txt` and `deliver/edit_spec.md`. | Local |
| `think` (UGC) | Claude's reasoning shown live on one card. | Local |
| `check` (UGC) | Word checks of finished takes (lead-in end, cut-off, product name...), max 24 per call; `force` re-checks. | Local -> Feed (missing takes fetched by signed URL) |
| `refs` (UGC) | Every reference and approved frame into the Flow project under its standard name. | UI (uploads) |
| `collect` | Animation: approved outputs -> `deliver/<ID>.jpg` or `.mp4`, `<ID>_end.jpg`, `manifest.json`, texts; `quality` for videos (original / 720p / 1080p). UGC: raw and lead-in-cut lines, a review cut, `edit_list.csv`. | Local -> Feed -> UI (menu for 720p/1080p, browser fallback allowed) |

- Other params: `kit`, `title`, `project`, `stage`, `ids`, `mark`, `note`, `detail`, `quality`, `which` (`approved` / `all`), `wait_seconds` (100), `text`, `force`, `seed`.
- Stages: animation kits `sheet -> frame -> end -> video`; UGC kits `avatar -> line`.
- Tags in Flow: sheets and frames use the id (`B07`), end frames `B07_end`, videos `B07_v`; UGC frames `AV-<id>`, lines their own id (`P3-L02`). A kit in a shared project prefixes its tags with `<slug>.`.

### 2.15 flow_analyze

- Tears a reference ad (a local video) down.
- Steps: ffprobe facts; scene cuts (threshold so shots average 1-3 s, or `shots=` / `threshold=`); one labelled frame per shot on contact sheets; word-timed transcript (faster-whisper, CPU) aligned to the shots; a beat table `[n, start, dur, VO]`.
- Params: `video` (absolute path), `kit`, `out_dir`, `shots`, `threshold`, `transcribe`, `sheets`, `show_sheets`, `language`.
- Files: `<kit>/reference/analysis.json`, `transcript.txt`, `shots_N.jpg` (or `mcp/analysis/<name>/` without a kit).
- Returns the summary plus the sheets as pictures.
- Browser: **Local**.

### 2.16 flow_captions

- SRT captions for a finished voice track (or video).
- Word-timed ASR aligned to the script (the script's spelling wins). 3-4 meaningful words per caption. Compound terms, brand names and number+unit are one word. Never across a full stop. Contiguous unless the pause is over 0.6 s.
- Params: `audio`, `script`, `kit` (adds cast names and brand as terms), `out`, `terms`, `max_words` (4), `language`.
- Default output: `<kit>/deliver/<name>.srt`, else next to the audio.
- Browser: **Local**.

### 2.17 MCP resources (all Local)

| URI | Content |
|---|---|
| `flowpilot://guide` | Short operating manual. |
| `flowpilot://errors`, `flowpilot://errors/{code}` | The error catalogue, or one code. |
| `flowpilot://models` | Models, ratios, durations, quantities, resolutions, reference rules, free vs paid, typical times. |
| `flowpilot://session` | Current project, pause, unread results, last error / recovery, last 10 batches. |
| `flowpilot://projects/{project}/history` | History digest. |
| `flowpilot://batches/{batch}` | One batch snapshot. |
| `flowpilot://timings` | Slots, pacing, submit confirm 35 s, tracker poll 3 s, generation timeout 40 min, lost after 180 / 900 s, upload timeout 5 min, upscale timeout 600 s, relaunch cap 2 per 15 min. |
| `flowpilot://api-map` | Routes reachable through flow_api, with side effects. |
| `flowpilot://paths` | Where files land. |
| `flowpilot://kits`, `flowpilot://kits/{slug}` | Kits, one kit's status. |

### 2.18 MCP prompts (text only)

`produce_ad(kit)`, `start`, `continue_project`, `storyboard(concept, shots, aspect)`, `batch_videos(brief, count)`, `review(batch)`, `triage`, `recover`, `handoff`.

---

## 3. The HTTP API

Source: `app/api/*.py` (150 routes), `app/main.py`, `app/ws.py`. Every `/api/*` call is recorded as an activity event
(dashboard Terminal) unless it is a quiet poll. A failed answer gets a failure screenshot attached.

### 3.1 Browser and project navigation

| Route | What it does | Browser? |
|---|---|---|
| POST /api/launch | Starts Chrome (persistent profile) and opens Flow. | launches Chrome |
| POST /api/close | Closes Chrome. | closes Chrome |
| POST /api/open-project | Opens a project (URL or id) on the generation tab. | UI |
| GET /api/flow-location | Home, inside a project, or elsewhere (from the tab's URL). | Page (URL only) |
| GET /api/screenshot | PNG of the generation tab. | Page |
| GET /api/status | Browser state, Flow's settings summary, job queue (same as the WS status frame). A `jobId` returns that job. | Page |
| POST /api/ensure-batch-view | Switches the project grid to batch view. | UI |
| POST /api/view-settings | Switches the grid view (batch / grid). | UI |
| GET /api/tabs | The generation tab, the scan tab and each lane tab. | Page (URL only) |
| POST /api/tabs/open | Opens (or finds) a lane tab per project and places the windows side by side. | UI (new tabs, CDP) |

### 3.2 Generating

| Route | What it does | Browser? |
|---|---|---|
| POST /api/validate-settings | Checks settings against Flow's rules. | Local |
| POST /api/set-settings | Applies settings and verifies them. | UI |
| POST /api/scan-flow-settings | Reads Flow's settings with the panel open. | UI |
| POST /api/inject-prompt | Types a prompt (with @ mentions) without generating. | UI |
| POST /api/submit-generation | Presses Generate with whatever Flow shows now. | UI |
| POST /api/submit-generation-tracked | One full tracked generation (settings, references, prompt, Generate). | UI |
| POST /api/generate | Queues a job in the in-memory job queue (launches Chrome if needed). | UI |
| POST /api/generate-and-return | Whole pipeline in the background: validate, upload references (sha dedup), settings, prompt, Generate, track, download; optional webhook. | UI |
| GET /api/generation-job | One generate-and-return job. | Local |
| GET /api/generations | Every tracked generation session. | Local |
| GET /api/generation-status | One session. | Local |
| GET /api/generation-slots | Slots in use / free. | Local |
| POST /api/pipeline/run | Test pipeline: image -> 4K -> upload back -> start frame of videos -> batch download. | UI |
| GET /api/pipeline, GET /api/pipeline/{job_id} | Pipeline jobs. | Local |

### 3.3 Prompt box and references

| Route | What it does | Browser? |
|---|---|---|
| GET /api/prompt-state | Text, @ chips, frames, ingredients of the prompt box. | Page |
| GET /api/references | Attached reference chips. | Page |
| POST /api/apply-references | Brings the attached references to exactly `{start, end}` or `{ingredients}`. | UI |
| POST /api/select-media | Attaches one media item through Flow's picker. | UI |
| POST /api/clear-prompt | Flow's own "Clear prompt" (text + every reference). | UI |
| POST /api/clear-references | Detaches every reference. | UI |
| POST /api/remove-reference | Detaches one reference (by name or index). | UI |

### 3.4 Uploads

| Route | What it does | Browser? |
|---|---|---|
| POST /api/upload-media | Upload from base64 (`filename`, `fileData`, `projectId?`). Returns an `uploadId`. | UI |
| POST /api/upload-media-local | Upload a file on this PC. | UI |
| GET /api/uploads | Every upload session. | Local |
| GET /api/upload-status | One upload session. | Local |

### 3.5 Media, downloads, upscales

| Route | What it does | Browser? |
|---|---|---|
| GET /api/media-gallery | Every media of a project as Flow knows it (GetProjectContents). | Feed |
| GET /api/gallery | Batch rows of the project grid (scroll sweep). | UI (scan tab) |
| GET /api/media-items | Visible tiles; `full=true` scroll-sweeps the grid. | Page (+ scrolling) |
| GET /api/clip | Serves a clip, fetching it on first access (range requests). | Local -> Feed -> UI |
| POST /api/download-clip | Copies a clip to the archive and marks it downloaded. | Feed -> UI |
| POST /api/download-image | Downloads one image. | Feed -> UI |
| GET /api/media-image | An image or thumbnail (local first). | Local -> Feed |
| GET /api/download-options | What Flow's Download submenu offers for a tile (and the prices). | UI (scan tab) |
| POST /api/download-media | One media at a quality through Flow's menu (2K/4K images upscale). | UI (scan tab) |
| POST /api/download-batch | A row's "Download batch" button (zip unpacked). | UI (scan tab) |
| POST /api/download-jobs | A batch of downloads at one quality, in parallel for 2K/4K images. | Feed (direct upscale) / UI (menu) |
| GET /api/download-jobs | Download batches. | Local |
| GET /api/auto-downloads | Takes saved as they finished that are still on their way, or that Flow did not hand over (with the reason). | Local |
| GET /api/download-file | One file from `downloads/` by name. | Local |
| POST /api/download-liked-video | One liked clip. | Feed -> UI |
| POST /api/download-all-liked-videos | Sweeps the project for liked clips, downloads them. | UI (scan tab) |

### 3.6 Projects, scans, archives

| Route | What it does | Browser? |
|---|---|---|
| GET /api/projects | The account's project list, live (GetProjects). | Feed -> UI (home sweep) |
| POST /api/sync-projects | Brings the registry in step with Flow's list (incremental / full). | Feed -> UI |
| GET /api/project-list | Cached project list. | Local |
| POST /api/create-project | Creates a project; the generation tab stays in it. | UI |
| POST /api/rename-project | Renames a project. | UI (scan tab) |
| POST /api/delete-project | Deletes a project (dangerous). | UI (scan tab) |
| POST /api/project-check | Is the project up to date (Flow's media vs our last read)? | Feed (may start a refresh: UI) |
| POST /api/project-refresh | Scans only the new rows at the top, downloads them. | UI (scan tab) |
| POST /api/project-scan | Full scroll scan of a project; optional id badges. | UI (scan tab) |
| POST /api/inject-ids | Stamps uid badges onto Flow's rows. | UI (writes into Flow's page) |
| GET /api/project-registry, GET /api/generation-registry | Registry records. | Local |
| POST /api/download-project | Archives a whole project (or liked clips). | UI (scan) + Feed (files) |
| GET /api/archive-status, GET /api/archives, GET /api/archive-manifest | Archive progress, archives on disk, a manifest. | Local |
| GET /api/project-local-status | What this PC holds for a project. | Local |
| POST /api/restore-missing | Re-downloads files missing on disk. | Feed -> UI |
| POST /api/gallery-sync | Full scan + download + hash of a project's gallery. | UI (scan) + Feed |
| GET /api/project-gallery | The archived gallery (manifest + hashes). | Local |
| POST /api/download-project-thumbnails | Saves every project's cover image. | Feed |
| GET /api/thumbnails-status | That job. | Local |
| GET /api/project-thumbnail | One project cover. | Local |

### 3.7 Account and warm-up

| Route | What it does | Browser? |
|---|---|---|
| GET /api/account | The signed-in account (email, tier, credits, renewal). | Local |
| POST /api/account/refresh | Asks Flow's credits endpoint; `panel=true` also opens the account panel. | Feed (+ UI) |
| GET /api/accounts | Every account seen. | Local |
| GET /api/warmup | Warm-up state. | Local |
| POST /api/warmup/run | Runs the warm-up again. | Feed + UI |

### 3.8 Kits and studies (section 4)

| Route | What it does | Browser? |
|---|---|---|
| GET /kits, /kits/, /kits/{slug} | The kit app (`static/kit/index.html`). | Local |
| GET /kits/{slug}/classic | The old page (`static/ugc_review.html` for UGC). | Local |
| GET /api/kits, /api/kits/index | Kit list. | Local |
| GET /api/kits/{slug}/state | Old page state; starts word checks of new UGC takes. | Local -> Feed |
| GET /api/kits/{slug}/model | The page model (`?since=` gives only changes). | Local |
| GET /api/kits/{slug}/analysis | `analysis.md` rendered + `analysis.json`. | Local |
| POST /api/kits/{slug}/marks | One mark (old page). | Local |
| POST /api/kits/{slug}/review/batch | Several marks, with the previous mark for undo. | Local |
| GET /api/kits/{slug}/brolls, POST .../brolls/marks | B-roll track and its marks. | Local |
| GET /api/kits/{slug}/media/{id} | A take's file or 512 px thumbnail. | Local -> Feed |
| GET /api/kits/{slug}/thumb/{name} | Cached 360 px WebP thumbnail. | Local |
| GET /api/kits/{slug}/thumbf/{kind}/{key} | Thumbnail of a frame file or reference picture. | Local |
| GET /api/kits/{slug}/file, /frame/{fid}, /ref/{key}, /kfile/{path} | Pictures inside the kit folder (paths come from kit.py or the kit). | Local |
| GET /api/kits/{slug}/requests, POST same | Requests to Claude ("videos from frames"). | Local |
| POST /api/kits/{slug}/library | Saves / unsaves takes to the library. | Local |
| GET/POST /api/kits/{slug}/prompt_notes | Edited prompts and prompt comments. | Local |
| GET/POST /api/kits/{slug}/instructions | Standing instructions to Claude. | Local |
| GET /api/kits/{slug}/document, POST .../document/requests | Document tab. | Local |
| GET /api/kits/{slug}/scenes, /scenes/{vid}, /source, /f/{path}, /shot/{name} | Scenes tab (SceneScope packages). | Local |
| POST /api/kits/{slug}/scenes/{vid}/shots | Cuts a full-resolution screenshot at `t` with ffmpeg (or removes one). | Local |
| GET /api/kits/{slug}/brollrefs | B-roll reference frames. | Local |
| GET /api/kits/{slug}/upscales | 4K jobs: done, running, failed. | Local |
| POST /api/kits/{slug}/upscale | 4K of one image take. | UI (scan tab menu) |
| GET /api/kits/{slug}/4k/{mid} | The 4K file. | Local |
| GET /api/kits/thumbs/status | Thumbnail workers. | Local |
| GET /studies, /studies/, /studies/{name}; GET /api/studies, /api/studies/{name}, /file | Study pages and data. | Local |

### 3.9 Developer, debug, legacy

| Route | What it does | Browser? |
|---|---|---|
| GET /api/inspect/generation, /api/inspect/project | Everything known about one generation / project. | Local |
| GET /api/ws-history | Last WebSocket frames. | Local |
| GET /api/flow-traffic | Flow's generation-API traffic log. | Local |
| GET /api/flow-errors | Flow's recent errors. | Local |
| POST /api/debug/flow-error | Simulates a Flow error code on our own submission: `{"code": 49}` / `{"code": 50}` do what the user chose (3.11: wait for them, pause N min, or refresh and go on; a 49 also one refresh; never a restart); `{"restart": true}` asks the supervisor for a restart. | Local (49: UI refresh) |
| GET /api/processes | Everything running now (jobs, uploads, downloads, archives, generations). | Local |
| GET /api/activity | Recent activity events. | Local |
| GET /api/paths | Data paths. | Local |
| GET /api/debug | Failure screenshots. | Local |
| GET /api/scan-ui-structure | Interactive elements of the generation tab. | Page |
| POST /api/debug-eval | Runs JS on a tab. | Page |
| GET /api/debug-dom | outerHTML of matching nodes. | Page |
| POST /api/debug-act | A script of real input steps (click, type, press, file chooser). | UI |
| POST /api/debug-capture | Records network responses matching a pattern (optional reload). | UI + listening |
| POST /api/debug-media-probe | How Flow delivers one media's bytes now (hover, responses). | UI + listening |
| POST /api/open-path | Opens a folder / file of the data folder in Explorer. | Local |
| POST /api/reset-local-data | Deletes everything under dataDir except the Chrome profile (dangerous). | Local |
| POST /api/sync-active-manifest, GET /api/active-manifest, POST /api/mark-regen, POST /api/clear-regen | ClipPilot-compatible clip list and regeneration marks (memory). | Local |

### 3.10 Mounts and the WebSocket

- `/mcp/` the MCP server (Streamable HTTP, stateful, SSE).
- `/debug/screenshots/` failure screenshots (static files from `<app>/debug/screenshots`).
- `/` the dashboard (static files, last mount). `static/docs.html` documents the API.
- **WebSocket `/`.** The dashboard connects with no path. On connect: `history` (last 300 log lines), `activity-history`, one `status`. Clients never send.
- Frames: `log`, `status` (every 4 s while a socket is open), `generation`, `upload`, `download`, `warmup`, `account`, `job`, `pipeline`, `archive`, `progress`, `thumbnails`, `projects`, `activity`, `activity-start`.
- The `status` frame reads Flow's settings summary and the account header from the generation tab when it is free (**Page**). While the tab is busy it repeats the last snapshot.

### 3.11 Flow safety and speed (2026-10-29)

The user's rules for Flow's warnings and for speed (`app/api/flow_safety.py`, `app/mcp/safety.py`), saved in
`<dataDir>/mcp/flow_safety.json`. The dashboard's Settings page and banner use these routes; a desktop app can too.
All **Local**. `GET /api/flow-safety` is a quiet poll (not in the Terminal).

| Route | What it does |
|---|---|
| GET /api/flow-safety | `settings`, `defaults`, `limits` (max_in_flight 25 = Flow's, uploads 10, minutes 1440), `actions` (each rule in plain words), `event` (the banner: Flow's last 49 / 50 while it pauses and 15 min after, else null), `last_event` (the last one ever), `pro_fallback`, `queue` (paused, queued, running, max_in_flight, in_flight, flow_slots, slow_for_s, blocked_models), `uploads` (in_flight, at_once). |
| PUT /api/flow-safety | Changes any subset of the settings (body = the settings, or `{"settings": {...}}`); a bad value is refused with 400 and a plain sentence, nothing written. Answers like GET. |
| POST /api/flow-safety/action | The banner's buttons: `{"action": "resume"}` (Resume now), `{"action": "pause", "minutes": N}` (Pause N min; also on purpose without a warning), `{"action": "wait"}` (Wait for me), `{"action": "dismiss"}` (hide a finished event). 409 when the queue is paused for something else (sign-in, account, ...). Answers like GET plus `did`. |

The settings:

| Key | Default | Meaning |
|---|---|---|
| flow49 | `{"action": "wait", "minutes": 10}` | Code 49 "unusual activity" on our submission: `wait` (until Resume), `pause` (`minutes`, then go on), `refresh` (go on at once). Every 49 gets ONE refresh of FlowPilot's Flow tabs first. |
| flow50 | `{"action": "wait", "minutes": 15}` | Code 50 "too much traffic" on our submission: the same choices; no refresh unless `refresh`; never a restart. |
| slow_minutes | 0 | After the queue goes on: one generation at a time (30 s apart) for N minutes; 0 = off. |
| stop_after_hits, stop_window_minutes | 3, 30 | Stop and wait for the user after N warnings (49s and 50s) within M minutes of work (paused time not counted); N = 0 is off. Pause `flow49_stop`. |
| pro_fallback | true | Nano Banana Pro's daily cap sends its items as Nano Banana 2.1 (8.6). |
| max_in_flight | 25 (`flowMaxConcurrent`) | Generations in flight on the account at once, every project together (1-25). |
| pacing_seconds | 8 (`mcpPacingSeconds`) | Seconds between two Generate clicks, account-wide (1-300). |
| uploads_at_once | 5 | MCP uploads travelling to Flow at the same time (1-10). |

---

## 4. Kit review pages

The user's review room. One kit = one ad = one folder `<dataDir>/kits/<slug>/`.
The page never calls Flow, except the 4K button. Marks, notes and requests are files Claude reads.

### 4.1 Pages

- `/kits/` lists every kit folder (one with only `analysis.md` counts).
- `/kits/<slug>` is one app for every category (`static/kit/index.html`, `kit.css`, `js/*.js`).
- `/kits/<slug>/classic` is the previous page. For UGC kits it is `static/ugc_review.html` (uses `/state`, `/marks`, `/brolls`, `/brolls/marks`).
- A desktop shortcut "FlowPilot Kits" / `open_kits_app.bat [slug]` opens it in a Chrome `--app` window.

### 4.2 Tabs (sections)

The server builds the sections from the kit (`app/services/kit_model.py`). The page has no category code.

| Tab | Where its data comes from | Marks go to |
|---|---|---|
| **Document** (always first) | the script, `document.json`, requests, instructions | `requests/broll_requests.json` |
| Characters / Faces (UGC avatar frames) | `kit.py` AVATAR + ledger | `state.json` |
| Avatar track (UGC lines, grouped by script section) | `kit.py` LINES + ledger + `checks.json` | `state.json` |
| B-rolls / Scenes (any kit) | `broll/broll_page.json` (written by the agent's b-roll scripts) | `broll/broll_marks.json` |
| Sheets, Clips (animation kits) | `kit.py` + ledger | `state.json` |
| Any future section | `<kit>/sections.json` in the model shape | `review_marks.json` |
| **Scenes** (always last when present) | `reference/videos.json` or `reference/*_scenescope` folders | screenshots only |

- Categories and their sections (KIT_STANDARD): UGC = Characters, Avatar talking, B-rolls; B-rolls only = Faces, B-rolls; Song animation = Characters, Scenes; Cinematic story = Cast, Places, Shots; Animation = Sheets, Frames, Videos.
- On top of the list: "Instructions for Claude" (autosaved) and "How I read this video" (`analysis.md` + `analysis.json` tiles, collapsible).

### 4.3 What the list and viewer do

- One card per row (virtual list: only the rows in view are in the page).
- A card: id, status chip, markers ("edited", "note", saved), action buttons, the words, the description, the prompt in use, then the takes per kind of media (Frames, End frame, Videos).
- The grid shows posters only (no videos). Thumbnails are cached WebP files made once.
- The viewer on the right shows the cursor take (picture or video). Enter enlarges it.
- Compare (C) plays up to 4 takes of one part in sync.
- Filters: All, To review, Redo, Approved, In progress, Saved (with counts). A status strip shows every item's colour.
- The page polls the model every 3 s (`?since=<rev>`), paused while hidden. A card being edited is never redrawn.
- The full keyboard map is `static/kit/js/keymap.js` (`docs/KEYBOARD.md`).

### 4.4 Marks and notes

- Marks: approve (A), redo with a note (R), redo with the same prompt (Shift+R), clear (U). Shift+1..4 approve take 1-4.
- A redo with no note means: make it again with the same prompt. A redo with a note means: Claude changes the prompt.
- Marks are sent in batches (`POST /review/batch`) with each previous mark: undo / redo up to 50 steps (Z / Shift+Z).
- A redo never erases an approval (2026-10-29). Every mark write - the page's `/review/batch` (b-roll, kit and generic marks), the old `/brolls/marks` route and `Kit.set_mark` (flow_kit too) - keeps the approval it replaces on the new record as `was` (`{mark, mediaId, attempt, at}`; a later redo note carries it along; approving again drops it), and appends one line to `<kit>/review_log.jsonl`: `{at, part, old, new, media, note, by, was}` (append-only, never rewritten). Before, the page route replaced the record with no history.
  - The ledger keeps the approved ids of a redone item as `approved_before` (its `approved` list is emptied, as before). `flow_recall(what='shot')` shows it, `stage_state` has `approved_before` (8 chars) on a redo, and the page model gives the part `approvedBefore` (the page does not show it yet).
  - A plain clear (U) removes the record; the old approval stays in the log and in `approved_before`.
- Never approved for the user by Claude (rule).
- Change a prompt in place: double-click it or E. Saved as `edited_prompt` in `prompt_notes.json`. The card shows "Your edit" and "Was: ...".
- An optional prompt for Claude: the pencil or Shift+E. Saved as `comment` in `prompt_notes.json`.
- Both also work for a part not made yet (the planned video prompt).
- The plan files (`kit.py`, `broll_page.json`) are never written by the page.

### 4.5 Requests

- "Make videos from both frames" (Shift+V, 5 s countdown, Z or Esc cancels): writes `requests/<yyyymmdd-hhmmss>-videos-from-frames.json`. Claude picks it up.
- Document tab: select words, "B-roll here" (B), a note: adds a request to `requests/broll_requests.json` (`status: new`). Changing a note sets it back to `new`; withdraw sets `withdrawn` (never deleted). Claude turns it into a span and sets `done`.
- `GET /requests` lists the requests not done yet.

### 4.6 The Document tab

- Sub-tabs: Script and Instructions (keys 1, 2).
- Script: the kit's script (`document.json` `script_file`, default `brief/script.txt`) with Claude's spans highlighted. Colour = status: idea (dashed grey), planned (grey), frame / video (orange), approved (green).
- A margin picture per span. Hover shows a quick card. Click fills the viewer with the title, the words, Claude's thinking (Markdown), reference frames (with clean copies side by side) and frames made.
- Filters: All, B-rolls, Hooks, Product, Graphics, Avatar, Your requests. Search with `/`.
- Spans whose offsets no longer hold their quote are found again by the quote; unplaceable ones are listed.
- Offsets: Python code points on the server, UTF-16 on the page; the server converts both ways.
- Instructions: `claude_instructions.md`, autosaved 0.7 s after typing (the same file as the box on other tabs).

### 4.7 The Scenes tab

- The kit's reference videos as SceneScope shows them. Nothing is copied; packages are served from where SceneScope wrote them.
- The viewer plays the whole source video. A full-width timeline shows scenes, timed words and marks; zoom, scrub, resize.
- Filters: All, Avatar, B-roll, Hooks, Product, With refs, Screenshots. A filter also limits what plays.
- B-roll refs view (B): `reference/broll_refs.json` as cards, grouped by family or by our script's order, with "The sheet" (`broll_refs_sheet.jpg`). Clean copies come from Flow shot tags `CLEAN-<id>` in the MCP ledger.

### 4.8 Screenshots

- In the Scenes tab, S (or the button) cuts the frame on screen from the source video with ffmpeg at full resolution.
- File: `<kit>/reference/screenshots/<video id>/<video>_<m>m<ss.sss>s_f<frame>.jpg`. Index: `shots.json` `[{id, t, frame, scene, file, size, at}]`. The same frame twice is one file.
- The x on a screenshot moves the file to `_removed/`.
- Separate thing: FlowPilot's own failure screenshots of Flow (section 8) are linked from 4K errors.

### 4.9 The 4K button

- On every image take (card, viewer caption) and key Q (also on a selection).
- `POST /api/kits/<slug>/upscale {mid, item, part, take}` -> `app/services/kit_4k.py`.
- It does what a person does: the image's tile in the Flow project (scan tab) -> Download -> "4K Upscaled" -> wait for Flow -> the file. It always uses the menu, never the direct upscale call.
- One at a time (a queue of one).
- A 4K file FlowPilot already has of the same picture is copied instead: the ledger (`flow_download 4k`, `@4k`), `broll/frames4k/frames4k.json`, or a finished download job.
- File: `<kit>/4k/<item>_<part>_t<n>_<media8>.<ext>`. Index: `<kit>/4k/index.json` `{mediaId: {file, item, part, take, size, bytes, at, source, by, reused, upscaledMediaId}}`.
- Also remembered in the ledger, so `@4k` and flow_download reuse it.
- The page polls `GET /upscales` every 3 s while one runs. A badge shows running (orange) or failed (red-orange).
- The viewer shows the original and the 4K side by side, zoomed and moved together, with pixel sizes.
- On an error the take shows Flow's own words, the code and a link to FlowPilot's screenshot. "Try again" asks at once. A code 49 is flagged.

### 4.10 Library

- Save (S) copies each take plus a JSON note (kit, item, part, prompt, words) to `<dataDir>/library/<slug>/` (`index.json`).
- Unsave moves the files to `_removed/` (nothing is deleted).

### 4.11 Files the kit pages read and write

| File in the kit folder | Written by | Read by |
|---|---|---|
| `kit.py` | Claude (agent) | server (`flow_kit`, page model) |
| `state.json` (marks, project, events, flow_names, thinking, brand, category) | server: page marks, flow_kit | page, flow_kit |
| `checks.json` (UGC word checks per media) | server (`check`) | page |
| `broll/broll_page.json`, `broll_config.json` (`video_project`, `extra_projects`) | Claude's b-roll scripts | page |
| `broll/broll_marks.json` (+ `broll_marks_log.jsonl` from the old route) | page | Claude |
| `sections.json` / `review_marks.json` | Claude / page | page / Claude |
| `review_log.jsonl` (every mark write, append-only) | server: page marks, `Kit.set_mark` | Claude, the user |
| `prompt_notes.json` | page | Claude |
| `claude_instructions.md` | page (and Claude) | Claude, page |
| `document.json` | Claude | page |
| `requests/*.json`, `requests/broll_requests.json` | page | Claude |
| `analysis.md`, `analysis.json` | Claude | page |
| `reference/videos.json`, `reference/*_scenescope/`, `reference/broll_refs.json` | Claude / SceneScope | page |
| `reference/screenshots/<vid>/` + `shots.json` | page (via server ffmpeg) | page, Claude |
| `4k/` + `index.json` | server (4K button) | page |
| `deliver/` | server (`collect`, `texts`, captions) | the user |
| `<dataDir>/library/<slug>/` | page | the user, Claude |
| `<dataDir>/thumbs/<mediaId>.webp` | server thumbnail workers | page |

---

## 5. Generation

Source: `app/services/submit.py`, `app/engine/settings.py`, `app/engine/prompt.py`, `app/engine/mentions.py`, `app/engine/media.py`.

### 5.1 The submission path (one generation)

1. Wait for a free generation slot (max `flowMaxConcurrent`, 25; the dispatcher waits 30 s).
2. Open the right project on this tab (direct URL, else via the home page) and switch to batch view.
3. Apply the settings and verify them.
4. Credit gate: Flow's `creditCost` from the panel. A paid cost without `allow_paid` stops here (nothing was clicked yet on Generate).
5. Clear the prompt box when the request has references or @ mentions (Flow keeps the last generation's references otherwise).
6. Type the prompt; each @ mention is picked through Flow's @ menu.
7. Attach the wanted references (start / end frames, or ingredients).
8. Press Generate and read Flow's own answer.
9. Create a tracking session that follows the answer's media ids.

- The whole path holds the tab's `submit_lock`; each browser step holds the tab's `engine_lock` (both are per tab).
- Callers: the MCP dispatcher, `/api/submit-generation-tracked`, `/api/generate` (job queue), `/api/generate-and-return`, the pipeline.

### 5.2 Settings

- Mode: `image` or `video`.
- Sub-mode (video only): `frames` (start / end frames) or `ingredients` (reference images).
- Image models: Nano Banana Pro, Nano Banana 2.1, Nano Banana 2 Lite, Nano Banana 3 (in Flow since 2026-12-10; Flow's menu marks Pro "Leaving Dec 22"). Old names accepted: "Nano Banana 2", "Imagen 4" -> 2.1. A bare "Nano Banana" stays Pro, as before Nano Banana 3.
- Video models: Veo 3.1 - Lite [Lower Priority], Veo 3.1 - Lite, Veo 3.1 - Fast, Veo 3.1 - Quality, Omni 1.2 Flash (Flow's menu on 2026-12-11 lists only Omni 1.2 Flash and the two Lite ones). Old names accepted: "Omni 1.1 Flash" (retired by Flow 2026-12-05), "Omni Flash", "Gemini Omni 1.1 Flash" - all run as Omni 1.2 Flash.
- A model name is matched loosely (letters and digits; the shortest model holding every word asked for).
- Free models (this plan): the four Nano Banana models (`FREE_MODELS`; Nano Banana 3: "Generating will use 0 credits" on 2026-12-10; `config.json freeModels` overrides). Unknown names count as paid.
- Approved routine models (`ROUTINE_MODELS`, `config.json routineModels`): Veo 3.1 - Lite [Lower Priority]. It costs credits (about 10 per clip on 10-22, about 5 per x2 on 10-24; Flow's panel shows 0), so it is no longer counted as free (2026-10-29), but the user approved it for routine use: `is_routine()` lets it run without `allow_paid` and gives it the free models' automatic resubmit. Its items show `cost: credits`.
- Image ratios: 16:9, 4:3, 1:1, 3:4, 9:16 with every image model; since 2026-12-04 also 4:5, 2:3, 3:2, 5:4, 21:9, 4:1, 1:4, 8:1, 1:8, but ONLY with Nano Banana 2.1 and (since 2026-12-10) Nano Banana 3 (`NEW_RATIO_MODELS`; `image_ratio_problem` refuses the other models). On 2026-12-05 Flow switched Pro / 2 Lite to 2.1 for them and hid the model picker; on 2026-12-10 the picker stays, offers only 2.1 and 3 under those ratios, and picking one under Pro switches to Nano Banana 3. Video ratios: 16:9, 9:16.
- Nano Banana 3's panel (2026-12-10) also has "Image resolution" (1k / 2k, 2k picked) and "Thinking level" (Low / Medium / High, High picked): FlowPilot leaves both as Flow sets them.
- Quantity: x1-x4 (1x, 2, "x2" all accepted).
- Seconds: frames + Veo 4/6/8; ingredients + Veo 8 only; Omni 1.2 3 to 15 (a slider, 1 s apart). Images take no seconds.
- Omni 1.2 is made at 720p unless an item says `resolution` (Flow keeps the last one used; `estimated_credits`: 3 credits a second up to 10 s, 6 above; 360p a third).
- Video resolution setting: 360p or 720p.
- MCP defaults: image Nano Banana 2.1, video Veo 3.1 - Lite [Lower Priority], 16:9, x1, 8 s.
- MCP inference: a model decides the mode; start/end means video frames; ingredients without start means video ingredients; Veo ingredients are forced to 8 s and cut to 3; an end frame needs a start frame; frames in image mode are refused.
- Kit defaults (config): sheets / frames Nano Banana Pro, videos Veo 3.1 - Lite [Lower Priority], realistic clips Omni 1.2 Flash.
- How they are set: a real click opens Flow's settings panel. Inside it, `apply_settings.js` clicks the labelled toggle groups and the model menu. The panel is closed. The panel is read back and every field compared. One retry. Still different = `SETTINGS_REJECTED` naming each field and what Flow offered.
- A duration the new model or sub-mode does not allow is changed to an allowed one (Veo ingredients need 8 s).

### 5.3 Prompts

- Offline lint (MCP): empty = error; over 4000 characters = error; over 2000 = warning; line breaks become spaces; a bare `@` after a space is dropped (warning); mostly non-Latin letters = warning (Flow code 7: English only).
- Refused-prompt memory: the key is the normalized prompt + the sorted reference ids + the mode. A prompt Flow refused for policy is refused offline next time, unless `force`. Checked again after references are resolved.
- Typing: the prompt box (ProseMirror editor) is emptied (Ctrl+A, Backspace, verified empty), then typed with real keystrokes (12 ms per key).
- After typing, the box is read back: the words between the chips and the chips' media ids must match exactly, or nothing is generated.
- Clear: Flow's own "Clear prompt" button; else text cleared and references removed one by one.

### 5.4 Start and end frames

- Video frames mode only.
- Each slot is set through its own picker (Start / End button in the prompt box).
- A filled slot is emptied first (click its chip).
- After attaching, the slot's media id is checked. Another picture = taken off and the item fails ("nothing was submitted").
- In the MCP a frame can be a tag, `tag#n`, `tag@4k`, a media id / prefix, or a file path (uploaded first).

### 5.5 @ references (Flow's @ menu)

- Written inline in the prompt: `@[Name.png]` (by Flow's name) or `@[Name.png](<media id>)` (exact).
- How one is typed: a space if needed, then `@`. Flow's asset menu opens with its search box focused.
- Ctrl+A in the search box, then the name is typed (20 ms per key). The list is given about 3 s to settle.
- The entry is found by media id or thumbnail tokens first, then by title. A shortened title ("...") is tried too.
- If it is the highlighted entry: Enter. Otherwise: a real click on the entry, then a real click on "Add to prompt".
- Flow makes a chip `<span class="mention-chip" data-mention-id=...>` and attaches the image the way it does for a person.
- What the chip attaches depends on the mode: image / ingredients = one more ingredient; frames = the Start frame if empty, else the End frame if empty, else it replaces the Start frame.
- The chip's media id is checked against the wanted one. Not found or wrong = `MENTION_NOT_FOUND` / error, and the stray `@` is removed.
- UGC kits use this for every reference: pictures go up under standard names first (`Tavio_Bottle.jpg`, `DCT1356_A1.png`), then prompts carry `@[name](id)`.

### 5.6 Ingredients

- Image mode and video ingredients mode.
- Veo uses 3 ingredients; extra ones are shown disabled by Flow (and all are disabled with a duration other than 8 s). The MCP cuts the list to 3 for Veo.
- `apply_references` removes unwanted ingredients (from the end), then adds the missing ones through the "+" picker.
- A picker that added another picture = taken off, item fails.
- The picker has its own project selector (defaults to the most recent project). `select_in_picker.js` switches it to our project (name from the registry), searches the title, and matches by thumbnail token / id, then title.

### 5.7 How a submission is matched to Flow's answer

- Before the click, the prompt box is read: the typed segments and the chips' media ids. They become "keys": squashed letters and digits, in 48-character pieces covering the whole text, plus each chip id.
- The network log positions (`NET.seq`, `NET.req_seq`) are noted, and the time of the click.
- The Generate button is found, checked visible and enabled, and clicked with a real pointer.
- "Sent": a request of one of Flow's generation RPCs (`SUBMIT_RPCS`) leaves the page carrying every key.
- "Answered": the answer of such a request. It decides: accepted (media ids, workflow ids, credits) or refused (Flow's error code and message).
- A toast Flow shows meanwhile is read too (refusals like "usage limit" appear there).
- No request within 35 s = the click did not register (`CLICK_UNCONFIRMED`). Never clicked again blindly.
- Sent but not answered within 8 s (`imageAnswerWaitSeconds` / `videoAnswerWaitSeconds`) = status `sent`. The tracker reads the late answer from the network log later. This lets the next submission start (images are answered only when done).
- Long prompts: request bodies of generation RPCs are kept up to 20,000 characters for this matching.
- The tracker then polls Flow's status endpoint every 3 s for those ids. When an answer had no ids, outputs are claimed by prompt and time.
- Generations started by hand in Chrome are adopted as `external` sessions and count toward the slots.

---

## 6. Uploads, downloads, upscales

Source: `app/engine/media.py`, `app/mcp/refs.py`, `app/mcp/backend.py`, `app/engine/batch_download.py`, `app/services/download_jobs.py`, `app/engine/media_source.py`, `app/engine/media_tracker.py`, `app/services/upload_tracker.py`.

### 6.1 One upload

The dashboard's and the raw API's uploads (`/api/upload-media`, `/api/upload-media-local`). The MCP's own uploads take the path of 6.2 since 2026-10-29.

- The file is copied to `uploads/<name>`.
- The tab opens the target project if needed.
- The tile ids at the top of the grid are noted (fallback matching).
- A picker that offers "Upload media" is opened without changing settings or references: the "+" menu (image / ingredients), an empty Start/End slot (frames), or the @ menu when both slots are full (the `@` is taken back after).
- A real click on "Upload media" opens the OS file chooser. Playwright answers it with the file.
- "Flow took it" = its UploadImage request (`maseQ`) left the page, or was answered, or the picker lists the file.
- Completion = Flow's UploadImage answer names the file and its media id. Fallback: the new tile at the top of the grid.
- Upload session states: dispatching -> uploading (%) -> processing -> complete / failed / lost / timeout (5 min).
- The tracker reads the top of the grid every second while an upload runs.

### 6.2 MCP uploads (references and flow_upload)

- `upload_once`: sha256 of the file. A media of the same content in this project (ledger, or the registry's image-hash index) is reused if it is still in the project.
- Unnamed uploads go up as `uploads/ref_<sha12>.<ext>` (Flow matches the answer by file name, so the name is the content's).
- **Several at once (2026-10-29; before: one at a time, a lock held until Flow had finished each).** The hand-over to Flow's file chooser takes turns per project (`backend.upload_lock`, then `backend.upload_files` on the project's own tab, one pick of up to 10 files); the waits for Flow overlap, at most the user's `uploads_at_once` (3.11) pictures travelling together. `flow_upload`, a UGC kit's pictures and an item's references go up together.
- **Matched by something unique.** One upload per file name at a time, in any project (two pictures under one name go one after the other, each in its own pick). Flow's own answer to the upload (UploadImage `maseQ`: file name + media id) is read first. Else the project listing (GetProjectContents, one shared read every 4 s per project): a picture counts only when it is NEW - not in the listing read just before the hand-over, not an upload the ledger knows, never matched before; when that "before" listing could not be read (two tries), only a picture Flow made after the hand-over (2 min clock slack). A refusal that names no file goes to an upload only when it is the only one waiting in that project. (The audit of 2026-10-29 found the name matching outside the lock: two uploads of one name could swap ids, and any picture of that title was taken when the "before" listing failed.)
- A refused image is stored in `rejected_assets` and never sent again (`UPLOAD_REFUSED`, `next: change_image`).
- Not found within the call's time: failed with "<name> did not appear in the project within N s".
- MCP uploads in flight count as uploads for the relaunch guard (`processes_counts`, `refs.uploads_in_flight`).
- **Standard-name uploads** (`name=`): the name must be a plain image file name. Staged at `uploads/named/<sha12>/<name>`. Reused only while the same content under the same name is still in the project. Otherwise uploaded again.
- **Batch uploads** (`upload_named_many`, flow_upload with several names): picks of up to 10 files (and at most `uploads_at_once`), a name at most once per pick; several picks overlap (one by one without waiting if the chooser takes one file). Done through the target project's own tab and matched as above.
- UGC kits: frames and references go up under `<PREFIX>_<id>.png` or the `@name`; a changed picture goes up as `<name>_v2`. Records live in the kit's `state.json` `flow_names`. `flow_generate` does this before a UGC stage; `flow_kit(action='refs')` does it alone; all of one call's pictures go up together (2026-10-29); one call stops preparing new uploads after its time budget.

### 6.3 Downloads: the media ladder (original files)

1. A signed URL from Flow's data feed (`https://flow-content.google/<kind>/<uuid>?Expires=...`). A plain GET through the browser's network. No page, no lock.
2. None known or expired: ask Flow's GetMedia (`as29s`) for this media.
3. Still none: one project-wide GetProjectContents (`Zzl0ze`), at most once a minute per project.
4. Browser rungs (only when allowed): scan tab, project open, records ensured, tile scrolled into view, real hover. The media response is captured, or the signed URL learned after the hover is used.
5. Flow's tile menu "More options -> Download" (browser download captured; never a paid option).

- The browser pass runs at most twice (the second only after a transient menu failure).
- A video is never answered with a picture (Flow also signs a poster image URL for a video).
- Archive file: `projects/<pid>/media/<mediaId>.<ext>`; thumbnails `projects/<pid>/thumbs/`.
- `flow_view` and the kit page never use the browser rungs. `flow_download(original)` uses them only with `browser_fallback=true`. `flow_kit collect`, `/api/clip`, archives and restores may. Every use is logged as "last resort".
- **Saved when made** (`services/auto_download.py`, 2026-10-29): every output the tracker reports `complete` is fetched at once by rung 1 only and saved in `projects/<pid>/media/`. Failures are tried again after 4, 15, 45 and 120 s, then kept with their reason (`mcp/auto_downloads.json`). The kit page shows that reason, and asking for the take tries again at most every 5 min. `config.json` `autoDownloadFinished` turns it off.

### 6.4 Quality downloads

- Flow's tile menu on the scan tab: tile options -> Download -> the submenu entry for the quality.
- The tile is scrolled into view; a stale scan tab is reloaded once.
- Entries with a price (credits, coins, a number) are refused unless `allow_paid`.
- After the click, Playwright waits up to 90 s for the browser download. If Flow says "Upscaling your image, download will start automatically", it waits up to 8 more minutes.
- A click that started nothing opens the menu again once.
- Saved as `downloads/<base>_<quality>.<ext>`. `original` and `720p` are also stored in the archive.
- "Download batch": one click on a row's button gives every clip of that generation (a zip is unpacked; files matched by media id in the name, else by order).

### 6.5 Upscales (2K / 4K images)

- Free on this plan for images. 4K video costs 50 credits (the menu shows the price; refused unless `allow_paid`).
- **The answer.** Flow's UpsampleImage call (RPC `SPrCad`) answers with the upscaled picture itself (base64) next to the record of the upscaled copy. FlowPilot takes the picture from that answer, matched by the source media id. Kept 30 min.
- Saved as `downloads/<Title>_<4K>_<yyyymmddhhmmss>.<ext>` (never overwritten).
- Flow also keeps an upscaled copy in the project (`source: upscale`, `upscaleOf`). Flow also hands the picture to the browser as a download; that copy is deleted when its size matches an answer already saved.
- **Way 1, the menu** (`request_upscale`): scan tab tile -> Download -> "2K/4K Upscaled". Success = an `SPrCad` request with this media id left the page within about 10 s. Two tries. The tile is reached directly (`reach_tile`): the tab is reloaded first for a picture made after it loaded; otherwise the grid jumps to the picture's place among the project's records and looks around it; the sweep from the top is the last resort. Every scroll is logged. The only way in extension mode.
- **Way 2, the direct call** (`request_upscale_rpc`): replays the request the menu sent, with this image's media id (and project id) swapped in. No menu, no grid. Sent from inside a Flow tab (`call_rpc_action`). `SPrCad` is the only write call FlowPilot sends itself.
- **`mcp/upscale_templates.json`**: `{quality: {inner: <request arguments>, media, project}}`. Written each time a menu upscale's request is seen. The direct call needs it; until it exists, the first upscale of that quality goes through the menu. The arguments include an opaque token string captured from Flow's request.
- **Who uses which.** `download_jobs` (flow_download 2k/4k, `@4k`, `/api/download-jobs`): the direct call, else the menu. The kit page's 4K button and `/api/download-media`: always the menu.
- **Parallel.** Download jobs run up to `concurrency` items (default 6, max 8). The scan tab is held only for the menu clicks. The kit page runs one at a time.
- **Retries.** A request the browser dropped (its tab reloaded or navigated) is marked retryable and asked again (3 tries). A Flow refusal is final for that call.
- **Reload guard.** Every reload or navigation of a Flow tab first waits until no upscale is in flight in that tab (up to 240 s, 60 s inside page recovery).
- **4K reuse.** A 4K file already recorded in the ledger (kind `4k`), an upscale copy already in the project, a download job already running, or `broll/frames4k` is reused instead of asking Flow again.
- **`tag@4k`** (start frame): the 4K file is uploaded back into the project and that upload's id is used. Flow's own upscale copy is not used: its picker does not list it.
- **`as_frame`** (flow_download): the same upload, returned as `frame_media`.
- **Daily quota.** FlowPilot keeps no upscale counter of its own. If Flow refuses an upscale (a daily or usage limit included), its own message and code come back (`UPSCALE_REFUSED` / the Flow code) and the kit page shows Flow's words. Flow's per-model daily caps (codes 32, 34) and usage limit (2) pause or redirect generation (section 8).

### 6.6 Browser downloads Flow starts by itself

- Every tab has a download handler. A download the user (or Flow) starts by hand is saved under its real name in `downloads/` (numbered if it exists).
- Engine functions that catch a download themselves raise a counter (`capturing_downloads`) so the handler leaves it alone.

---

## 7. Flow's own data feed

Source: `app/services/flow_rpc.py`. FlowPilot learns what Flow knows from Flow's own network traffic.

### 7.1 The listener

- Attached once to the whole browser context at launch (every tab, including tabs Flow opens).
- `request`: every `/data/batchexecute` POST (except quiet ones and FlowPilot's own) is logged as "sent" with its body (4,000 chars; 20,000 for generation RPCs; none for uploads). An `SPrCad` request marks an upscale in flight in that tab.
- `requestfailed`: a dropped `SPrCad` marks that upscale retryable.
- `response` on `/data/batchexecute`: errors extracted, logged in the network log (unless quiet), upscale answers taken, then every payload parsed into the store.
- `response` on `aisandbox-pa.googleapis.com` (Flow's generation API host): logged with Flow's errors.
- Network log (`NET`): last 400 answers, last 200 errors, last 200 sent requests. Code 50 in any error asks for a restart.
- Answers to read-only calls that say "not found" are not counted as generation errors.

### 7.2 The store (`STORE`)

- Media records per project: media id, project id, edit id, status, created time, prompt, thumbnail token, model key, references, upload or not, upscale source, error name and reasons.
- Indexes: thumbnail token -> media id (Flow signs tokens per request; up to 8 per media), edit id -> media id, media id -> title (workflow titles: an upload's file name).
- Signed URLs per media and kind (image / video) with their expiry.
- Thumbnail URL rebuilt from the token: `https://flow.google.com/asb/<token>` (+ size suffix).
- Events for listeners: `account`, `credits`, `projects`, `media` (a record in flight or whose status changed). The generation tracker and the accounts service listen.
- After a server restart, a tab may be reloaded once to hear a project's records (`ensure_records`).

### 7.3 RPC ids

| RPC | What it is | FlowPilot's use |
|---|---|---|
| `jwpduf` | BatchCheckAsyncVideoGenerationStatus `[null, null, [[mediaId], ...]]` | Called every 3 s by the tracker (20 ids per call). Read-only. Carries credits. |
| `UpteDb` | GetProjects `["projects/*", pageSize, pageToken, ...]` | Project list (pages of 50; 21 for a quick look). Read-only. |
| `as29s` | GetMedia `[mediaId]` | A fresh signed URL for one media (max 4 at once). Read-only. |
| `nzlxg` | GetCredits `[]` | Credit balance, tier, renewal. Read-only. |
| `Zzl0ze` | GetProjectContents `["projects/<id>", null, null, null, [1]]` | Every media record of a project (60 s timeout). Read-only. |
| `SPrCad` | UpsampleImage | The image upscale (direct call). The only write call FlowPilot sends. |
| `maseQ` | UploadImage | Watched only (upload started / answered / refused). Body never decoded. |
| `YhhmEf`, `eb1hJf`, `nprQif`, `MZZa6b`, `IJhj9c`, `fZytfe`, `jIps6`, `p0UkFb`, `ogiZ0b` | Flow's generation endpoints (video from text / start frame / start+end / ingredients, experimental, extend, edit, upscale, images) | Watched only: matched to a submission by the prompt keys. All but `ogiZ0b` carry the credit balance. |
| `WuwhI` | Flow's event log ("MEDIA_GENERATION") | Carries the prompt but is never taken for the submission. |
| Quiet: `o30O0e`, `nzlxg`, `UpteDb`, `cPZSdc`, `Yizz8d`, `NfrxTb`, `KV2T2d`, `xI9TVb`, `Zzl0ze` | Frequent large reads | Not logged in the network log; still parsed into the store. |

### 7.4 Read-only calls FlowPilot makes itself

- `call_rpc(rpc, args)` accepts only `jwpduf`, `UpteDb`, `as29s`, `nzlxg`, `Zzl0ze`.
- It runs `flow_rpc_call.js` inside a signed-in Flow tab (the scan tab first, then the generation tab): a `fetch` to `/_/AiSandboxAngularFrontend/data/batchexecute` with the page's own tokens from `window.WIZ_global_data` (`SNlM0e`, `cfb2h`, `FdrFJe`), `X-Same-Domain: 1`, cookies included.
- Its request id is marked as FlowPilot's own, so the listener does not ingest the answer twice.
- Returns `{ok, status, payload, errors}`. The answer is also fed to the store.
- No Flow tab open = "No Google Flow tab is open".

### 7.5 Credits

- From `nzlxg`: `[credits, tierCode, ?, ?, null, credits, [renewSec, nanos]]` -> credits, tier code, renewal time.
- From every generation answer and status answer (`payload[1]`): the balance only.
- Pushed to the account record and the dashboard (`account` frame, at most once a second).
- The settings panel's `creditCost` (per model and settings) is cached per project for a day and shown per item (`cost`, `cost_credits`).

### 7.6 Account

- Flow's people record `["me", 1, [gaiaId, ..., names, photos, emails]]` is found in any payload (searched, not indexed): gaia id, email, name, avatar.
- The first answer of a run "confirms" the account. A different account than before = account switched: logged, pushed, warm-up runs again, old credits cleared.
- `flow_account_header.js` reads the tier chip and avatar button of the header (Page, free).
- The account panel (`read_panel`) is opened only on request: plan links, watermark toggle, credits text (UI).

---

## 8. Dispatcher, pacing, pause and error handling

Source: `app/mcp/dispatcher.py`, `app/mcp/errors.py`, `app/services/flow_errors.py`, `app/restart.py`, `supervise.py`.

### 8.1 Queue, priorities and slots

- One background worker ticks every second.
- The queue is a list of ATTEMPTS: (project, tag, attempt n). The running list maps a generation id to (project, tag, attempt n); a generation id that moved finds its attempt with `ledger.find_by_generation`. Before 2026-10-29 both were keyed by (project, tag) and looked at the newest attempt only, so a tag sent twice left its first take queued for ever or dropped its finish.
- Three sections, first in, first out inside each: retries and reconciles, then `priority='high'`, then the rest (before 2026-10-29 each high item went to the very front, so a high batch came out backwards). Items of the current project are tried first.
- Item states: queued, preparing, submitting, submitted, generating, reconciling, blocked; terminal: complete, partial, failed, canceled, lost, retried.
- Admission rules: a free Flow slot (`flowMaxConcurrent`, 25, counts API and external sessions); at most the user's `max_in_flight` (3.11, default 25; a fixed 6 on the morning of 2026-10-29) generations in flight on the account, every project lane together (the tracker's in-flight sessions, hand-made ones included, plus lanes still submitting; 1 in the user's one-at-a-time minutes); the pacing gap; the item's `not_before` time; its model not blocked by a quota (a Nano Banana Pro item is switched to 2.1 here while Pro is capped, 8.6); per batch at most `max_parallel` running (up to 25). A reconcile (it never submits) skips the in-flight and batch caps.
- The tracker counts submissions, not outputs (an x4 is one); a submission Flow took but never answered with ids keeps its place up to 15 min (`LOST_AFTER_NO_IDS_S`).
- Finished generations still counted as running are pruned every tick.
- After a server restart the queue is rebuilt from the ledger. First `ledger.fail_orphans()` marks unfinished attempts that sit behind a newer take of their tag `failed` (code `ORPHANED`, "orphaned after restart": nothing could ever finish them). In-flight items become `reconciling` (30 s wait) and go first. `high` items keep their place and order.

### 8.2 Pacing

- At least the user's `pacing_seconds` (3.11; default `mcpPacingSeconds`, config 8 s) between two Generate clicks, account-wide.
- The gap is reserved when a lane starts.
- Slow mode: the user's `slow_minutes` (3.11, default 0 = off) after the queue goes on from a code 49 / 50: one generation in flight at a time and at least 30 s between Generate clicks (`queue.slow_for_s`). Until 2026-10-29 afternoon: a fixed 60 min after every 49 / 50. While a warning's pause lasts and during slow mode the generation tracker polls Flow every 15 s (not 3) and re-reads a project's records at most every 120 s (not 30) (`GenerationTracker.quiet`). Slow mode survives a restart.

### 8.3 Per-project lane tabs

- One item is prepared and submitted per project at a time. Different projects submit side by side.
- The first project uses the generation tab. Every other project gets a tab of its own (`lane_page`), opened once and kept (`STATE.project_pages`).
- New lane windows are placed side by side, one column each (CDP), because Chrome slows covered windows.
- Engine and submit locks are per tab. The scan lock is one for the whole app.
- The lane is freed once Flow accepted the submission; generating does not hold it.

### 8.4 One item

1. Preflight: browser running (else recover), page health, signed in, right account (pauses otherwise).
2. Resolve references (tags, files, `@4k`) to media ids. A failure fails the item.
3. Refused-prompt check with the resolved ids.
4. Submit (section 5), with the credit gate.
5. Track: the session's status is copied onto the attempt; terminal states finish it.
6. Classify the outcome and retry, pause, requeue or fail (8.6).

### 8.5 Pauses

| Reason | Trigger | Ends |
|---|---|---|
| `signed_out` | Page asks for sign-in / warm-up signed out | Checked every ~30 s; resumes by itself once signed in |
| `wrong_account` | Flow's account differs from the project's `account_email` | Checked every ~30 s |
| `human` | Profile locked; the refresh after a code 49 did not bring the page back | `flow_recover` (the latter also the dashboard's Resume) |
| `ui_changed` | 3 prompt-box failures in a row | `flow_recover(refresh)` |
| `unusual_activity` | Code 49 or code 50 on our submission, as the user chose (3.11): "wait for me" (no timer, `needs_human`), "pause N min", or "refresh and go on" (paused only while the refresh runs). Also the banner's Pause N min / Wait for me. | Resume (dashboard banner, `POST /api/flow-safety/action`, or `flow_recover(resume)`), or the timer; never `hard_refresh` |
| `flow49_stop` | The user's N warnings (49s and 50s) within M minutes of working time (default 3 in 30; paused minutes do not count) | Resume only; `needs_human`, with a plain sentence for the user; the warnings are then counted afresh |
| `browser` | Relaunch cap reached | 10 min |
| `flow_down` | Flow's home does not render | 5 min |

- A quota no longer pauses the queue (2026-10-29): it blocks only its model (8.6). A `quota` pause saved by an older server is still ended by `flow_recover(resume)`.
- Items a pause stopped are `blocked` and go back to the front when it ends (except those blocked by `on_policy='stop_batch'` and those whose model is quota-blocked).
- A 49 / 50 that answers a submission sent before the warning it caused counts once (while its pause lasts, and after it by the submission's time).
- The pause is saved in `mcp/state.json` and survives a restart, with the last warning (`safety`), the hits, slow mode, the model blocks and the Pro -> 2.1 switch. A code 49 / 50 "wait for me" and the `flow49_stop` are restored too (a restart is not the user's Resume); other pauses without a timer (sign-in, `human`) are not.

### 8.6 What happens per error kind

| Kind | Server action |
|---|---|
| policy | Remembers the refused prompt + references; fails the item; `stop_batch` blocks the rest of the batch. |
| quota | Item blocked (phase `blocked: model quota: <model>`); ONLY its model is blocked for 6 h (`QUOTA_BLOCK_S`; `queue.blocked_models`, a `model_blocked` notice); every other model keeps running. The block ends by itself or with `flow_recover(resume)`. On an output: the item fails and the model is blocked. |
| quota on Nano Banana Pro (`pro_fallback` on, the default) | No block (2026-10-29): the item goes again as a new attempt with Nano Banana 2.1 - same prompt, settings and references -, every Pro item waiting is switched, and Pro takes the cap failed in the last 30 min go again as 2.1; new Pro items go as 2.1 until one item tries Pro again after 6 h or at local midnight, whichever is sooner (`_pro_probe_at`). The probe finishing ends the switch (waiting switched items go back to Pro); hitting the cap again waits for the next try. Attempts carry `model_requested`, `model_used`, `model_switch`; a `model_switched` notice; `queue.pro_fallback`. If 2.1 is capped too it is blocked like any model and the notice says so plainly. |
| unusual_activity, code 49 | Item blocked; ONE hard refresh of every project tab (`hard_reload(times=1)`), back into each project; then the user's choice (8.5): wait for Resume, pause N min, or go on once the refresh is done; after the queue goes on, the user's one-at-a-time minutes (8.2). N within M min of work = `flow49_stop`. A refresh that fails = `human` pause. |
| unusual_activity, code 50 | Item blocked; the user's choice (no refresh unless "refresh and go on"). Never a restart. |
| capacity | Code 51: requeue in 60 s (no retry counted). Others: backoff 60 / 180 / 600 s, then fail. |
| slot | Requeue in 10 s. |
| click_unconfirmed | Look for what Flow started (tracker sessions by prompt; project media by ids, then by prompt + time, never media other attempts own). Found = adopted. Else one resubmit on free models. Else fail. |
| prompt / settings / references / generate_blocked | Clear the prompt box and retry once; 3 in a row = `ui_changed` pause. `next: fix_input` errors (a mode mismatch, `REFERENCES_REJECTED`) are not retried. A media-picker flake (`PICKER_FAILED`: "media picker did not open", "No picker entry matched", "No media trigger", "Media picker is not open") first gets Esc on the lane's tab (`backend.dismiss_overlays`), and the retry opens the picker again; a second failure fails with Flow's own message. |
| page / browser / flow_down | Recover the environment, then requeue (max 2). |
| signed_out / profile_locked / wrong_account | Item blocked; pause; needs a human. |
| paid_guard / project / input | Fail. |
| busy | Requeue in 15 s. |
| timeout / flow_failed / canceled on an output | One resubmit on free models. |
| lost / timeout of tracking | Look in Flow's records first; adopt if found; else one resubmit on free models. |

- Automatic resubmits happen only on free and approved-routine models (`is_routine`: `FREE_MODELS` + `ROUTINE_MODELS`), and only with `auto_retry`.
- Every mechanical action is written into the attempt's `server_did`.
- Credits per submission: `panel_cost` (Flow's settings panel; 0 for Veo Lite LP), `credits_before` (the balance just before the click), `credits_after` (the balance in Flow's answer), `balance_drop` (their difference), `credits_at_end` (the balance when the take ends), `cost` (`free` only for a free model whose panel shows no cost; else `credits`). The balance moves with every charge on the account, so with several generations in flight these are approximate.

### 8.7 Restarts (no longer on code 50)

- Until 2026-10-29 any Flow error with code 50 (network log - Flow's own page requests included - or a FlowPilot call) called `request_restart`. Now `restart.on_flow_error` only notes a 50 (at most once a minute); the dispatcher handles a 50 on our own submission (8.6).
- `request_restart` stays for the debug simulator: `POST /api/debug/flow-error {"restart": true}`. `{"code": 49}` / `{"code": 50}` run the dispatcher's 49 / 50 handling with the user's settings (`Dispatcher.simulate_flow_code`).
- Under the supervisor (`FLOWPILOT_SUPERVISED=1`): writes `mcp/restart_request.json`, exits with code 75 after 2 s. The supervisor kills the server's process tree and other `run.py` of this folder (never the user's Chrome), then starts `run.py` again. It also restarts a server that died.
- Wait before restarting: 5 s; 60 s after 3 restarts in 15 min; 300 s after 5.
- Exit code 0 or Ctrl+C stops both. Without the supervisor only a warning is logged.

### 8.8 Environment recovery (inside the dispatcher)

- Browser running: re-open the project (with page-health reloads, then via the home page) and clear the prompt box.
- Project deleted or another account's: blocker (no relaunch). Flow home not rendering: `flow_down` pause.
- Otherwise relaunch, max 2 per 15 minutes (`mcp/state.json relaunches`), refused while uploads, downloads or upscales run (unless forced).
- After launch: wait for page health (30 s), run warm-up, wait for the account step (60 s), re-open the project.
- Page health itself (`wait_page_healthy`): states ok / loading / error / auth; a crash page or a splash stuck 12 s is reloaded, up to 3 times.

### 8.9 The error object

- One object for everything the agent sees: `code`, `kind`, `flow{code, name, category, reasons, source}`, `msg`, `meaning`, `next`, `do`, `dont`, `started`, `charged`, `retry_after_s`, `needs_human`, `server_did`, `retries`, `shot` (screenshot URL), `ref`.
- `kind` (closed set): policy, quota, capacity, unusual_activity, timeout, flow_failed, canceled, lost, click_unconfirmed, generate_blocked, flow_refused_unknown, prompt, settings, references, upload, download, upscale, page, browser, profile_locked, signed_out, wrong_account, project, paid_guard, ui_changed, busy, flow_down, slot, input, server.
- `next` (closed set): rephrase, change_reference, change_image, convert_image, resize_image, switch_model, stop_quota, wait_retry, retry_once, pause, human_signin, human_close_other_chrome, human_switch_account, recover_browser, check_outputs_then_retry, fix_input, set_allow_paid, retry_later, give_up.
- Flow codes: `flow_errors.py` holds Flow's own 68 codes with Flow's own messages (read from its front-end bundle). `errors.py` maps each to kind / next / meaning / do / dont.
- API texts: a regex table maps engine error texts to codes (BROWSER_CLOSED, SIGNED_OUT, PROJECT_NOT_FOUND, PAGE_NOT_READY, SETTINGS_REJECTED, MENTION_NOT_FOUND, PROMPT_MISMATCH, PICKER_FAILED, REFERENCES_REJECTED, GENERATE_BLOCKED, CLICK_UNCONFIRMED, SLOT_TIMEOUT, PAID_REFUSED, NO_FREE_QUALITY, UPSCALE_REFUSED, UPSCALE_FAILED, MEDIA_NOT_FETCHABLE, DOWNLOAD_FAILED, UPLOAD_FAILED, UPLOAD_LOST, UPLOAD_REFUSED, LOST, TIMEOUT, CANCELED, FLOW_REFUSED_UNKNOWN, FLOW_DATA, PROJECT_UI, MEDIA_TOOL, BUSY, ...).
- The same tables build `flowpilot://errors` and the error chapter of `docs/MCP_GUIDE.md`.

### 8.10 Failure screenshots

- Every browser failure takes a screenshot of the tab into `<app>/debug/screenshots/fail_<action>_<ms>.png` (served at `/debug/screenshots/`).
- A failed API answer gets the latest one attached (or a fresh one for a failed action).
- Kept 30 days, at most 1000 files (pruned at start).

---

## 9. Projects, registry, archive, warm-up, accounts

### 9.1 Projects

- **List.** Flow's GetProjects, page by page (Feed). Fallback: the old home-page sweep on the scan tab (UI).
- **Sync.** Incremental: read pages until the first unchanged project (the list is sorted by last-modified). Full: every page; the account's projects missing from the list are marked deleted. Full on an account's first sync and once a day.
- **Ownership.** A project belongs to the Google account whose list contained it.
- **Covers.** New or changed covers download in the background to `project_thumbnails/<projectId>.<ext>`.
- **Create.** Home page, real click on "New project" (generation tab), wait for the editor.
- **Rename.** Scan tab: home, hover the card, click edit, Ctrl+A, Backspace, type the name, Enter, verify.
- **Delete.** Scan tab: home, hover the card, click delete, click the dialog's confirm.
- **Open.** Direct URL with health checks; fallback: home page, scroll the card into view, click it.
- **Check.** GetProjectContents; compares Flow's newest media time with our last read (`stale`, `newOnFlow`).
- **Refresh.** Scan tab: only the new rows at the top of the grid; download them; rebuild the manifest. One per project at a time; coalesced after many finishes. The automatic ones (after an upload, after a batch, the warm-up) read the first screen only and never scroll (2026-10-29).
- **Scan.** Scan tab: scroll sweep of every generation row (batch view required); optional id badges written into Flow's page.

### 9.2 Registry (`registry/`)

- `projects.json`: one record per project (uid, name, owner, Flow's updated time, our synced time, Flow's newest media time, cover, counts, deleted / exists flags).
- `generations/<projectId>.json`: generations (stable uid from the set of clip ids in the row), `clipIndex`, `downloads`, `order`, `imageHashes` (sha256 -> media, for upload dedup).
- `meta.json`: id counters (`projectSeq`, `genSeq`).
- `accounts.json`: `{current, accounts: {gaiaId: {email, name, avatar, credits, tierCode, renewsAt, first/last seen, sync watermarks, projectCount}}}`.

### 9.3 Archive (`projects/<projectId>/`)

- A background job: scan sweep on the scan tab, then download every video / image and thumbnail, then `manifest.json`.
- Incremental: files already on disk are skipped.
- `manifest.json`: project meta, every generation, local paths, integrity (missing flags), counts.
- `last_scan.json`: the untrimmed rows of the last scan (for developers).
- At start every archive's files are verified on disk; missing files are flagged; `restore-missing` fetches them again.
- Downloads use the media ladder (signed URLs, wide in parallel; browser rungs one at a time).

### 9.4 Warm-up

- Runs at start and whenever the signed-in account changes. One extra run may queue; never two at once.
- Steps: (1) Chrome and a Flow tab; (2) the signed-in account (Flow's "me"; the tab is reloaded once if it was missed); (3) credits; (4) project list sync; (5) archived projects: one content read per project (max 25), the top of the grid refreshed for up to 3 changed ones, others flagged stale.
- States: idle, running, ready, signed-out, failed. Progress streams as `warmup` frames.

### 9.5 Accounts

- Filled from Flow's own traffic (section 7.6).
- The MCP pauses (`wrong_account`) when a project was worked with another email.
- Sign-in is human-only. FlowPilot never types a password.

---

## 10. Data folder

`<DATA_DIR>` (config `dataDir`). Folder listing of 2026-10-28.

| Path | What lives there | Written by |
|---|---|---|
| `kits/<slug>/` (24 kits) | One ad per folder (section 4.11): `kit.py`, `state.json`, `checks.json`, `analysis.*`, `document.json`, `brief/`, `broll/`, `reference/`, `refs/`, `4k/`, `deliver/`, `requests/`, `prompt_notes.json`, `claude_instructions.md`, `assets/`, `timeline/`, `RESUME.md`, `_replaced/` | Claude (kit.py, plans, scripts); `app/mcp/kit.py`, `ugc.py` (state, checks, deliver); kit page routes (marks, notes, requests, screenshots, 4K) |
| `projects/<projectId>/` (23) | `manifest.json`, `last_scan.json`, `media/<mediaId>.<ext>`, `thumbs/` | `project_archive.py`, `media_tracker.store_media_file`, `scan_history.py`, `batch_download.download_batch` |
| `mcp/state.json` | Current project and kit, batch / recovery counters, batches, dispatcher pause, unread results, relaunch log, projects worked, last error / recovery | `app/mcp/ledger.py` (dispatcher, tools) |
| `mcp/projects/<projectId>.json` | Shots (tag -> attempts -> outputs), approvals, best, labels, notes, refused prompts, rejected assets, uploaded assets (sha256, name, kind upload / 4k), credit-cost cache, durations (ETA), events, brief, defaults, account email | `ledger.py` |
| `mcp/events.jsonl` | Append-only log of what happened (rotated at 20 MB) | `ledger.event` |
| `mcp/upscale_templates.json` | The learned `SPrCad` request per quality | `batch_download.save_upscale_template` |
| `mcp/auto_downloads.json` | Takes the save-when-made fetch could not get, with the reason | `services/auto_download.py` |
| `mcp/download_errors.jsonl` | One dated line per failed take fetch, failed or re-asked 2K / 4K, kit-page 4K failure | `services/auto_download.log_failure` |
| `mcp/restart_request.json` | Why the app asked for a restart (read and deleted at start) | `app/restart.py` |
| `mcp/flow_safety.json` | The user's Flow-safety and speed settings (3.11); missing = the defaults | the dashboard's Settings (`PUT /api/flow-safety`, `app/mcp/safety.py`) |
| `mcp/previews/` | Cached preview pictures and contact sheets; `screen.png` | `app/mcp/media.py`, flow_view / flow_inspect |
| `mcp/asr/` | Cached transcripts | `app/mcp/analyze.py` |
| `mcp/analysis/<name>/` | flow_analyze output without a kit | `server.flow_analyze` |
| `mcp/dumps/` | Long flow_inspect answers | `server._trim` |
| `registry/` | `projects.json`, `generations/<pid>.json`, `meta.json`, `accounts.json` | `registry.py`, `accounts.py` |
| `uploads/` (848) | Every file handed to Flow: `<name>`, `ref_<sha12>.<ext>`, `named/<sha12>/<standard name>` | upload routes, `backend.upload_file(s)`, `refs.py` |
| `downloads/` (433) | Quality downloads `<base>_<q>.<ext>`, upscales `<Title>_4K_<stamp>.jpg`, browser downloads, unmatched batch files | `batch_download.py`, browser download handler |
| `thumbs/` (3856) | Kit page thumbnails `<mediaId>.webp` (360 px) | `kit_thumbs.py` workers |
| `project_thumbnails/` (494) | Project covers `<projectId>.webp` | `project_sync.py`, `project_thumbnails.py` |
| `studies/<name>/` | `study.json`, frames, reference, style (animation studies) | Claude; read by `/studies` |
| `library/<slug>/` | Saved takes + `index.json`, `_removed/` | kit page library route |
| `tools/flow49_guard.py` | An old external code-49 watcher (2026-10-22); the server now handles 49 itself | the user / an earlier session |
| `clips/`, `screenshots/` | Empty (legacy ClipPilot clips; failure shots live in `<app>/debug/screenshots`) | |

Outside the data folder:

- `<app>/debug/screenshots/`: failure screenshots.
- `config.json` `chromeProfilePath` (today `<LEGACY_FLOWPILOT_DIR>\user_data`): the Chrome profile with the Google sign-in.
- `<app>/kits_seed/`: seed kits for `flow_kit(new, seed=...)`.

---

## 11. Config keys

`config.json` next to `run.py`, camelCase. Defaults from `app/config.py`.

| Key | Default | Meaning |
|---|---|---|
| port | 8001 | Server port. |
| flowUrl | https://flow.google.com | What a new Chrome opens. |
| chromeProfilePath | `<app>/user_data` | Persistent Chrome profile (signed in). |
| useActualChromeChannel | false | Use installed Chrome instead of Playwright's Chromium. |
| headless | false | |
| chromeExtensionPath | null | An unpacked extension loaded into the automated Chrome. |
| dataDir | `<DATA_DIR>` | The data folder. |
| debugScreenshotsDir | `debug/screenshots` | Failure screenshots (relative to the app). |
| autoLaunchBrowser | true | Launch Chrome at server start. |
| mcpEnabled | true | Mount `/mcp/` and run the dispatcher. |
| ffmpegPath | null | ffmpeg / ffprobe (null = PATH). |
| freeModels | null | Overrides the free-model list. |
| routineModels | null | Overrides the approved-routine list (paid models allowed without `allow_paid`; default Veo 3.1 - Lite [Lower Priority]). |
| mcpPacingSeconds | 5.0 | The default of the user's "seconds between submits" (3.11). |
| flowMaxConcurrent | 25 | Generations Flow may run at once (slots). |
| mcpMaxParallel | 25 | Default per-batch cap. |
| mcpMaxInFlight | 6 | No longer read (2026-10-29): generations at once is the user's setting `max_in_flight` (3.11, default `flowMaxConcurrent`). |
| imageAnswerWaitSeconds | 8.0 | Wait for Flow's answer to an image submit before moving on. |
| videoAnswerWaitSeconds | 8.0 | Same for videos. |
| mcpAutoRetry | true | Automatic resubmits on free models. |
| kitsDir | null | Kits root (null = `<dataDir>/kits`). |
| whisperModel | small | faster-whisper model (tiny / base / small / medium). |
| scenescopeDir | null | SceneScope folder for exact word timing (null = search; env `SCENESCOPE_DIR`). |
| kitSheetModel | Nano Banana Pro | Kit sheets. |
| kitFrameModel | Nano Banana Pro | Kit frames. |
| kitVideoModel | Veo 3.1 - Lite [Lower Priority] | Kit videos. |
| kitRealisticModel | Omni 1.2 Flash | Kit realistic clips ("Omni 1.1 Flash" runs as 1.2). |

Today's `config.json` in the copy sets: port 8001, flowUrl, chromeProfilePath (the original's `Api\user_data`), useActualChromeChannel false, headless false, chromeExtensionPath null, dataDir, debugScreenshotsDir, scenescopeDir `<SCENESCOPE_DIR>`, flowMaxConcurrent 25, mcpMaxParallel 25, mcpPacingSeconds 8.

Environment: `FLOWPILOT_SUPERVISED=1` (set by the supervisor), `SCENESCOPE_DIR`.

Keys already added by the extension work in this copy (seen 2026-10-28, not part of the original): `engine` ("extension" | "playwright"), `extensionTabUrl`, `dataMode` ("auto" | "shared" | "test"), `sharedDataDir`, `testDataDir`, `originalAppDir`, `originalPort`, `takeOverOriginalPort` (`app/datalock.py`, `app/bridge/relay.py`, a new `run.py`).

---

## 12. Browser-engine touch points (checklist for the engine swap)

Every place FlowPilot talks to Playwright, by kind. `file:function` and why. Tick each off when the new engine covers it.
In-page JavaScript lives in `app/engine/js/*.js` and is loaded by `app/engine/js_assets.py` (`// #include` partials).

### 12.1 Lifecycle and state

| Where | Why |
|---|---|
| `engine/browser.py:_launch_browser` | `async_playwright().start()`, `chromium.launch_persistent_context(profile, args --disable-blink-features=AutomationControlled --start-maximized [+ --load-extension], channel chrome?)`, first page `goto(flowUrl)`. |
| `engine/browser.py:_launch_browser` | `context.on("page")` (download handler per tab), `context.on("close")` (user closed Chrome -> state cleared). |
| `engine/browser.py:launch_browser` | One launch at a time (lock). |
| `engine/browser.py:close_browser`, `main.py:lifespan` | `context.close()`, `playwright.stop()`. |
| `engine/state.py:EngineState` | Holds `playwright`, `context`, `active_page`, `scan_page`, `project_pages`, `capturing_downloads`. |
| `mcp/backend.py:browser_running` | "Running" = context and active page exist. |
| `supervise.py:kill_everything` | Kills every `chrome.exe` whose command line has the profile path. |

### 12.2 Tabs and windows

| Where | Why |
|---|---|
| `engine/browser.py:refresh_active_page` | Picks the generation tab from `context.pages` (project page first, never the scan or lane tabs); `bring_to_front()`; respects the lane installed by `use_page`. |
| `engine/browser.py:get_scan_page` | `context.new_page()` for the scan tab, once. |
| `mcp/backend.py:lane_page` | `context.new_page()` per extra project (lane tab), kept in `STATE.project_pages`. |
| `mcp/backend.py:arrange_windows` | Places every project window side by side (screen size by evaluate, CDP window bounds). |
| `services/scanner.py:scan_scope` | Fronts the scan tab while it works (Chrome pauses hidden tabs' animation frames), re-fronts the generation tab after. |
| `engine/pagectx.py:current_page/use_page` | Which tab an engine function drives (contextvar). |
| `services/locks.py:PageLock` | Engine / submit locks keyed by tab object (`id(page)`). |
| `page.is_closed()` checks | `pagectx`, `flow_rpc.call_rpc`, `generation_tracker._dom_hints`, `main._failure_screenshot`, `backend.hard_reload`. |
| `api/developer.py:tabs_route`, `api/media_tracking.py:flow_location_route` | Tab URLs (`page.url`). |

### 12.3 Navigation and reloads

| Where | Why |
|---|---|
| `engine/navigate.py:open_project_page` | `goto(project URL)`; fallback `goto(home)` + card click (evaluate `click_project_card.js`). |
| `engine/health.py:wait_page_healthy._recover` | `goto(url)` or `reload()` on a crash page or stuck splash (3 times). |
| `engine/projects.py:_go_home` | `goto(home)`. |
| `services/flow_rpc.py:ensure_records` | `reload()` once to hear a project's records. |
| `engine/batch_download.py:reach_tile` | `reload()` a stale scan tab once. |
| `services/project_refresh.py:refresh_project` | Reload of the scan tab. |
| `services/warmup.py:_run_once` | `active_page.reload()` to hear the account answer. |
| `mcp/backend.py:hard_reload` | Code 49: CDP `Page.reload {ignoreCache: true}` on every project tab, twice, 15 s apart; fallback `page.reload()`; `wait_for_load_state`. |
| `services/flow_rpc.py:wait_upscales_done` | Every reload / navigation waits for that tab's upscales first (keyed by page object). |
| `api/debug_dom.py:debug_capture` | Optional reload while recording responses. |

### 12.4 UI clicks and typing (real pointer and keyboard)

The real pointer is `engine/human.py:human_move_and_click`: element `bounding_box()`, 8-12 `mouse.move` steps from a random corner, hover, `mouse.down`/`mouse.up`; fallback `element.click()`. Angular Material only opens overlays on real pointer events.

| Where | Why |
|---|---|
| `engine/prompt.py:generate_prompt` | Generate button: evaluate_handle `find_gen_btn.js`, `is_visible`, `is_enabled`, `aria-disabled`, real click. |
| `engine/settings.py:open_settings_panel`, `close_settings_panel` | Settings trigger (`find_settings_btn.js`), real click; confirm open/closed by evaluate. |
| `engine/settings.py:_close_model_menu` | `keyboard.press("Escape")`. |
| `engine/settings.py:apply_view_settings` | "Tile grid settings" trigger and menu item (real clicks), Escape. |
| `engine/mentions.py:_type_text` | `keyboard.type(text, delay=12)`. |
| `engine/mentions.py:_type_mention` | `keyboard.type(" ")`, `"@"`, Ctrl+A, `type(query, delay=20)`, Enter, or real click on the entry + "Add to prompt". |
| `engine/mentions.py:_back_to_editor` | `locator(editor).focus()`, Ctrl+End. |
| `engine/mentions.py:_close_menu`, `type_prompt` | Escape; Backspace fixes after chips. |
| `engine/mentions.py:clear_text` | `wait_for_selector(editor)`, `focus()`, `click(position)`, Ctrl+A, Backspace, verify. |
| `engine/mentions.py:clear_prompt_box` | Locator "Clear prompt" button + real click. |
| `engine/media.py:_open_picker` | Start / End / add trigger (`find_media_trigger.js`), real click. |
| `engine/media.py:remove_reference`, `_remove_frame` | Chip cancel control: `hover()` + real click. |
| `engine/media.py:_open_upload_picker` | Upload trigger (`find_upload_trigger.js`) real click; or `editor.click()`, Ctrl+End, `type("@")`. |
| `engine/media.py:_close_upload_picker` | Escape, editor click, Backspace to take the `@` back. |
| `engine/media.py:upload_media`, `upload_media_many` | Locator "Upload media" button `wait_for(visible)` + `click()` inside the file-chooser wait. |
| `engine/projects.py:create_project` | "New project" (`find_new_project_button.js`) real click. |
| `engine/projects.py:rename_project` | Card hover, edit button click, Ctrl+A, Backspace, `type(name, delay=25)`, Enter. |
| `engine/projects.py:delete_project` | Card hover, delete button click, confirm dialog click (`find_delete_confirm.js`). |
| `engine/account.py:read_panel` | Account button (`query_selector`) real click; close button click or Escape. |
| `engine/batch_download.py:_open_download_submenu` | Tile options button (`find_tile_menu_btn.js`) real click; "Download" item (`find_menu_item.js`) real click; `query_selector_all` + `inner_text` of entries. |
| `engine/batch_download.py:_click_menu_entry` | Straight `mouse.move/down/up` on a submenu entry (a swept pointer would close the submenu). |
| `engine/batch_download.py:request_upscale`, `download_with_quality`, `download_batch` | The menu clicks above; "Download batch" button (`find_batch_download_btn.js`) + quality entry (`find_download_quality.js`). |
| `engine/downloads.py:_download_via_tile_menu`, `download_all_liked_videos` | Tile menu download on the scan tab; liked-clip sweep. |
| `engine/media_source.py:_hover_and_sniff`, `fetch_media` | `locator.hover()` on a tile; `mouse.move(5, 5)` parks the pointer. |
| `api/debug_dom.py:debug_act` | Scripted clicks, typing, key presses, file chooser. |

### 12.5 Page `evaluate` calls

Clicks and edits done INSIDE the page (synthetic, no real pointer):

| JS file | Used by | What it does |
|---|---|---|
| `apply_settings.js` | `settings.set_settings` | Clicks toggle buttons and the model menu inside the open panel. |
| `flow_state_scan.js` | `flow_state.get_flow_state` | Reads the settings; with `force_open_dropdown` it clicks the settings trigger open and closed. |
| `select_in_picker.js` | `media.select_media_by_name` | Switches the picker's project selector, types the search (input / keyup events), clicks the entry and confirm. |
| `click_project_card.js` | `navigate.open_project_page` | Clicks a project card on the home page. |
| `close_popovers.js` | many | Clicks overlay backdrops, sends Escape keydown. |
| `prosemirror_dispatch_input.js` | `mentions.type_prompt` | Fires input / change on the editor. |
| `scroll_to_media.js`, `scroll_sweep_step.js`, `grid_scroll_to.js`, `scroll_to_top.js` | scans, menus, hover | Scrolls Flow's virtualized grid. |
| `inject_generation_ids.js` | `project_scan.inject_ids` | Writes uid badges into Flow's rows. |
| `flow_rpc_call.js` | `flow_rpc.call_rpc`, `call_rpc_action` | `fetch` to Flow's batchexecute with the page's tokens (Feed). |

Pure reads:

| JS / inline | Used by |
|---|---|
| `page_health.js` | `health.page_health` (ok / loading / error / auth) |
| `prompt_state.js` | `mentions.prompt_state`: text, chips, frames, ingredients, loading |
| `mention_menu.js` | `mentions._menu`: state / find / item handle / add handle |
| `scan_references.js` | `media.get_references` |
| `flow_notice.js` | `prompt.read_flow_notice` (toasts) |
| `detect_view_mode.js`, `view_settings_find_btn.js`, `find_menu_item.js`, `list_overlay_items.js` | `settings.apply_view_settings`, `ensure_batch_view` |
| `find_gen_btn.js`, `find_settings_btn.js`, `find_media_trigger.js`, `find_upload_trigger.js`, `find_reference_cancel.js`, `find_tile_menu_btn.js`, `find_batch_download_btn.js`, `find_download_quality.js`, `find_new_project_button.js`, `find_project_button.js`, `find_delete_confirm.js`, `find_tile.js` | `evaluate_handle` -> element handle for a real click |
| `scan_media_tiles.js` | `media_tracker.scan_media_tiles/scan_top_tiles`, `generation_tracker._dom_hints_page` (progress %, error tiles), `backend.upload_file` |
| `scan_batches.js` | `batches.scan_batch_items` |
| `scan_project_generations.js` | `project_scan.*` |
| `scan_projects.js` | `projects.list_projects`, rename / delete verify |
| `grid_scroll_state.js`, `tile_ready.js` | grid sweeps, menus |
| `flow_account_header.js`, `flow_account_panel.js` | `account.read_header`, `read_panel` |
| `scan_ui_structure.js` | `ui_scan.scan_ui_structure` |
| inline: `PANEL_OPEN_JS`, `MENU_OPEN_JS` | `settings` |
| inline: `PICKER_OPEN_JS`, picker row text | `media._picker_open`, `_upload_started` |
| inline: `_EDITOR_TEXT`, `_IN_EDITOR`, prompt box innerHTML | `mentions` |
| inline: `_HAS_PROMPT_BOX` | `health.ensure_editor` |
| inline: `_FRAME_CHIP_JS` | `media._remove_frame` |
| inline: control presence | `backend.selftest` |
| inline: `screen.availWidth/Height` | `backend.arrange_windows` |
| inline: "upscaling / download will start" text | `batch_download.download_with_quality` |
| arbitrary | `api/debug_dom.py:debug_eval`, `debug_dom`, `element` |
| — | `prosemirror_read_back.js` exists but is unused. |

Every evaluate goes through the tab chosen by `current_page()` and its lock.

### 12.6 Network listening

| Where | Why |
|---|---|
| `services/flow_rpc.py:attach` | `context.on("request" / "requestfailed" / "response")` on every tab: the whole data feed, submission matching, upload signs, upscale answers, Flow's errors, code 50. Reads `resp.text()`, `req.post_data`, `req.method`, `req.url`, `req.failure`, `req.frame.page`. |
| `services/flow_rpc.py:_record_gen_response` | Answers from `aisandbox-pa.googleapis.com`. |
| `engine/media_source.py:_hover_and_sniff` | `page.on("response")` while hovering a tile: captures the video preview bytes (`resp.body()`; re-fetches a 206 partial). |
| `api/debug_dom.py:debug_capture`, `debug_media_probe` | `page.on("response")` recording for developers. |

### 12.7 Requests sent through the browser

| Where | Why |
|---|---|
| `services/flow_rpc.py:call_rpc` | Flow's read-only RPCs from inside a signed-in tab (evaluate + `fetch`). Used by the tracker (every 3 s), project lists, project contents, GetMedia, credits. |
| `services/flow_rpc.py:call_rpc_action` | The direct upscale (`SPrCad`). |
| `engine/media_tracker.py:fetch_url_via_context` | `STATE.context.request.get(url)`: Playwright's HTTP client sharing the browser's cookies. Signed media URLs, thumbnail URLs (`/asb/`), project covers. Concurrency-limited, 2 retries. |

### 12.8 New tabs and windows

- `engine/browser.py:_launch_browser` (first page), `get_scan_page` (scan tab), `mcp/backend.py:lane_page` (lane tabs) call `context.new_page()`.
- Tabs Flow opens itself are covered by the context-wide listener and download handler.
- `mcp/backend.py:arrange_windows` places windows (CDP).
- `api/developer.py:tabs_open_route` opens lanes on request.

### 12.9 File choosers

- `engine/media.py:upload_media`: `page.expect_file_chooser(timeout=15000)` around the "Upload media" click; `chooser.set_files(path)`.
- `engine/media.py:upload_media_many`: same; `chooser.is_multiple()`; `set_files([up to 10])`.
- `api/debug_dom.py:debug_act`: a file-chooser step.

### 12.10 Browser downloads

| Where | Why |
|---|---|
| `engine/browser.py:_attach_download_handler._on_download` | Every tab's `download` event: saves hand-made downloads to `downloads/` (`suggested_filename`, `save_as`); deletes Flow's duplicate of an upscale already saved (`download.path()`, size check, `download.delete()`); skips while `capturing_downloads > 0`. |
| `engine/batch_download.py:download_with_quality` | `page.expect_download(90 s, predicate: not an upscale file)`, then up to 480 s while Flow upscales; `download.path()`, `suggested_filename`. |
| `engine/batch_download.py:download_batch` | `expect_download(240 s)` for "Download batch" (zip). |
| `engine/downloads.py:_download_via_tile_menu` | `expect_download` for the media ladder's menu rung and liked videos. |

### 12.11 CDP sessions

| Where | Why |
|---|---|
| `mcp/backend.py:hard_reload.hard` | `context.new_cdp_session(page)`, `Page.reload {ignoreCache: true}` (code 49), `detach()`. |
| `mcp/backend.py:arrange_windows` | `new_cdp_session`, `Browser.getWindowForTarget`, `Browser.setWindowBounds` (normal, then left / top / width / height). |

### 12.12 Screenshots

| Where | Why |
|---|---|
| `engine/human.py:capture_failure` | `page.screenshot(path, full_page=False, timeout 8000)` for every browser failure (tab "gen" or "scan"). |
| `mcp/backend.py:screenshot_png` | flow_view `screen`, flow_inspect `screenshot`. |
| `api/media_tracking.py:screenshot_route` | `/api/screenshot`. |
| `main.py:_failure_screenshot` | A fresh shot for a failed API action. |
| `services/generation_tracker.py:_failure_shot`, `services/upload_tracker.py:_failure_shot` | The failed row / tile, when the tab shows its project. |

### 12.13 Background loops that touch the browser

| Loop | Interval | What it touches |
|---|---|---|
| `ws.WsManager.status_loop` | 4 s while a dashboard socket is open | `flow_state_scan.js` + `flow_account_header.js` on the generation tab (skipped while the tab is busy). |
| `generation_tracker._loop` | 3 s | `call_rpc("jwpduf")`; `scan_media_tiles.js` on the generation and lane tabs that show a tracked project. |
| `upload_tracker._loop` | 1 s while uploads run | `scan_top_tiles` under the engine lock. |
| `mcp/dispatcher._tick` | 1 s | Everything in section 5 through the lanes; ~30 s checks of page health during sign-in / browser pauses. |
| `warmup` | at start, on account change | Reload, `call_rpc` (credits, projects, contents), scan-tab refreshes. |
| `project_archive.verify_all_on_startup` | at start | Disk only. |

### 12.14 What the swap must keep (short list)

- A real pointer and real keystrokes for Angular Material overlays (settings panel, pickers, @ menu, tile menus, Generate).
- Element handles found by in-page JS, then clicked for real (`evaluate_handle` + `bounding_box`).
- Context-wide request / response / requestfailed listening with request bodies and response text, on every tab, including tabs Flow opens.
- A same-origin `fetch` from a signed-in Flow tab with `WIZ_global_data` tokens (read-only RPCs + `SPrCad`).
- A cookie-sharing HTTP GET for signed URLs and `/asb/` thumbnails.
- The OS file chooser answered with up to 10 files.
- Browser downloads caught per click (with a filename filter), and a default handler for the rest.
- Several tabs (generation, scan, lanes) driven concurrently, one operation per tab at a time; tab fronting.
- Hard reload without cache; window placement.
- Tab screenshots.
- Launch / close / "the user closed Chrome" events, and the profile-lock error text.
