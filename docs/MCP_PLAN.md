# FlowPilot MCP — design and implementation plan

> **Addendum 2026-10-10:** the ad-production layer (kits, `flow_kit`, `flow_generate(kit=...)`, `flow_analyze`, `flow_captions`, the
> review page) is designed in [FLOW_SKILL_PLAN.md](FLOW_SKILL_PLAN.md); the tool count is now 16.

> Status: **approved and implemented (2026-10-09)** — see `docs/MCP_ACCEPTANCE.md` for what was verified. Originally: Written 2026-10-09 from a full read of the
> code (every endpoint, every error text, the submission/tracking pipeline, the archive, browser
> health), the MCP Python SDK 2.3.0 and the current Claude Code MCP rules, plus three independent
> designs scored by three reviewers, then a coverage review whose findings are folded in below.
> Execution: directly in this repo by one person/agent, no subagent-driven process, verified with
> the existing test suites. Approved by the user on 2026-10-09.

## 0. In one paragraph

Mount an MCP server **inside the existing FastAPI process** at `http://127.0.0.1:8001/mcp/`
(Streamable HTTP, official `mcp` 2.3.0 SDK). Claude Code connects with one command. **13 tools**
express agent intentions (status, project, recall, generate many, wait, view, download, upload,
annotate, cancel, recover, inspect, raw api). Everything mechanical — queueing beyond Flow's 6
slots, slot waiting, polling, retries with backoff, browser reload/relaunch, re-opening the project,
downloading finished files, de-duplicating uploads, reconciling after a restart — runs inside the
server. **Every failure comes back as one object with its meaning, a closed `next` action, what the
server already did, whether anything started/was charged, and a screenshot handle.** A durable
ledger (tags, prompts tried, refused prompts, outcomes, approvals, files) makes "this project was
worked on before" a one-call fact. Videos are reviewed as **one contact sheet** (6 frames per 5 s,
ffmpeg), images downscaled — token cost is bounded by construction.

Three decisions you already confirmed: in-process server over HTTP; frame extraction in the
server (ffmpeg); few high-level tools instead of mirroring the 98 endpoints.

---

## 1. What Claude Code must be able to do (acceptance scenarios)

| # | Scenario | Done when |
|---|----------|-----------|
| A | Start cold: find out if Flow is usable, pick/create a project | `flow_status` → `flow_project` in ≤ 2 calls; blockers name the exact human action (sign in / close other Chrome) |
| B | Put 20 generations in at once, track them all | one `flow_generate` call (items[]), a handful of `flow_wait` calls; every item ends in a terminal state with files or a classified error; never more than 6 running on Flow; no duplicate paid generation |
| C | See how much is done | `flow_wait`/`flow_status` show per-item status, Flow's % when available, elapsed and an ETA from history |
| D | Download videos | `flow_download(quality='original'\|'720p'\|'1080p')` → file paths; 4K video refused unless `allow_paid` |
| E | Images → 4K → re-upload → start frame → videos | `flow_download(quality='4k', as_frame=true)` returns the frame media id; `flow_generate(start='<tag>@4k')` does it inside the worker |
| F | View images and videos automatically | `flow_view` returns downscaled images / one contact sheet per video; `flow_wait(view='sheet')` attaches them on completion |
| G | Policy refusal → regenerate with another prompt | error `kind:'policy', next:'rephrase'`, refused prompt remembered, never resubmitted unchanged |
| H | Flow page stuck / Chrome dead → refresh or relaunch and continue in the same project | server does it first; `flow_recover(level)` for explicit control; `did[]` lists each step |
| I | New session, same project | `flow_status.session` + `flow_recall(history)` + `/mcp__flowpilot__continue` resume with tags, outcomes, refused prompts, unfinished items |
| J | Be told about errors | every tool result carries `notices[]` (new failures, pauses, blockers, done-unread) — not only `flow_wait` |
| K | Every API capability stays reachable | `flow_api` escape hatch (gated) for step-by-step prompt-box control, rename/delete, scans, archives, pipeline |

---

## 2. Facts about the current API that shape the design

(From the code; the MCP must respect these — they are not changeable by the MCP.)

1. **One prompt box, one settings panel.** `submit_lock` serializes a whole submission (open project →
   settings → clear → type prompt → attach references → Generate → wait for Flow's answer). A video
   submission holds it ~8–30 s; an **image submission holds it 20–120 s** because Flow answers only
   when the images are rendered (after 120 s: `submitStatus:'sent'`, outputs claimed later by prompt).
2. **Flow runs at most 6 generations** (`MAX_CONCURRENT_GENERATIONS`). The count includes sessions
   started by hand in Chrome (`external:true`, adopted after 4 s) and id-less `sent` sessions (up to
   900 s). Flow may still answer code 51. There is no cancel; nothing in the API can forget a session.
3. **`wait_for_slot` runs inside `submit_lock`** with a 600 s default — one waiter blocks every other
   submission. `generate-and-return` cannot change that timeout and resolves reference uploads inside
   the lock. → The MCP must **not** use `generate-and-return` per item; it calls
   `submit_generation(...)` in-process with its own lock-free pre-wait and a 30 s in-lock guard.
4. **The API never presses Generate twice.** "Flow sent no generation request within 35 s" is final
   on purpose; a caller must check `GET /api/generations` (external adoption) and the project's media
   list before resubmitting.
5. **Sessions, jobs, uploads and download batches live in memory** (pruned at 200/300/100/50, gone on
   restart → 404). Durable truth: `dataDir/registry/*.json`, `projects/<pid>/manifest.json`,
   `last_scan.json`, and Flow's own project contents (`GET /api/media-gallery`, RPC `Zzl0ze`, which
   carries per-media `state` and `error{code,name,message,category,reasons}`).
6. **Flow's error table** (`app/services/flow_errors.py`, 68 codes) classifies refusals/failures into
   `policy | quota | capacity | timeout | failed | canceled`. "Not charged" is known only when the
   error tile was on screen (`errors[].notCharged`). Refusals at submit start nothing.
7. **Screenshots**: `capture_failure()` + middleware attach `{url,path,file,tab,label,takenAt}` to
   every failed JSON answer (except 400/401/403/404/405) and to failed sessions/uploads/jobs/items.
8. **Files**: after a session ends `complete|partial` the API refreshes the project on the scan tab
   and archives outputs under `projects/<pid>/media/<mediaId>.<ext>` (best effort, 3 s delay; busy →
   one retry). `GET /api/clip` / `download_clip()` fetch on demand. 2K/4K image upscales run via Flow's
   `SPrCad` RPC in parallel (`download_jobs`), land in `downloads/<Title>_4K_<stamp>.jpg` and create a
   **new media** in the project (`source:'upscale'`, `upscaleOf`). Video 4K costs credits (menu text
   "4K Upscaled - 50 credits"); the API refuses priced entries unless `allowPaid`.
9. **Progress %** comes from the DOM only when the generation tab shows the session's project and the
   row is within the top 12; otherwise progress jumps 0 → 100 per output.
10. **Browser health** states: `ok | loading | error ("Something went wrong.") | auth (sign-in) |
    unknown | closed`; the API reloads up to 3× and falls back via the Flow home; `auth` is human-only.
    `POST /api/close` and `POST /api/launch` both take `engine_lock`; no lock has a timeout.
11. **Reload/navigation waits up to 240 s for in-flight upscales** in that tab (a reload cancels them).
12. **Free on this plan** (documentation knowledge, not enforced by code): Nano Banana Pro/2, Imagen 4,
    `Veo 3.1 - Lite [Lower Priority]`, 2K/4K image upscales. Paid: other Veo models, Omni 1.1 Flash,
    4K video. Flow's own `creditCost` is readable from the settings panel after settings are applied.
13. **Anti-abuse**: codes 49/50 ("unusual activity") exist; back-to-back automated submissions are the
    risk → pacing and pauses are mandatory.

---

## 3. Architecture

```
Claude Code ──HTTP(SSE)──▶ /mcp/  (MCPServer 'flowpilot', in the FastAPI process)
                              │
                              ├─ tools (13)  ─────────┐ thin: validate, read ledger/trackers, enqueue, answer
                              ├─ resources, prompts   │
                              ├─ errors.py  (classifier + catalogue, single source for docs)
                              ├─ ledger.py  (dataDir/mcp/*: durable memory)
                              ├─ dispatcher.py (queue → submit_generation → track → retry/pause → ledger)
                              ├─ media.py   (ffmpeg/ffprobe: sheets, frames, thumbs, audio summary)
                              └─ backend.py (calls the same service/engine functions the routes call,
                                             under the same locks, at the boundary — locks.py rule)
```

**Why in-process, direct calls (not HTTP to itself):** one process to start (`python run.py`), no
`httpx` self-calls, full access to `submit_generation()` parameters (slot timeout, hooks,
`keep_references=False`), to tracker internals (`lastAnsweredMs`, `inflight()`), to `UPSCALES`,
`registry.find_by_hash`, `download_clip`, `project_contents`. What the HTTP middleware adds for free
(failure screenshots, activity log) the MCP reproduces: it wraps every browser-bound action in
`collect_failure_shots()` (as `job_queue`/`integration` already do) and records one activity entry
per tool call so the dashboard Terminal/Activity show agent work.

**Package layout** (`app/mcp/`):

| File | Responsibility |
|------|----------------|
| `server.py` | `MCPServer("flowpilot", log_level="WARNING")`, tool/resource/prompt registration, `mcp_app = mcp.streamable_http_app(streamable_http_path="/", json_response=False, stateless_http=False, session_idle_timeout=2 h, max_sessions=500)` (2026-10-29: idle sessions now close; 100 never-closed sessions had locked new clients out with 503) |
| `tools_*.py` | one module per tool group (status/project/recall, generate/wait/cancel, media, recover/inspect/api) |
| `backend.py` | adapters over engine/services with lock acquisition at the boundary; lock-acquire timeouts; activity + screenshot collection |
| `dispatcher.py` | the single background worker: queue, admission, pacing, submission, tracking subscription, retries, pauses, reconciliation |
| `errors.py` | `classify(source, payload) -> ErrorObj`; catalogue built from `flow_errors.CODES` + API text regex table + state table; renders markdown/JSON for resources and docs |
| `ledger.py` | `dataDir/mcp/state.json`, `projects/<pid>.json`, `events.jsonl` (atomic tmp+replace, per-project lock, rotation) |
| `media.py` | ffmpeg/ffprobe via `asyncio.create_subprocess_exec`; sheet builder; cache under `dataDir/mcp/previews/` |
| `refs.py` | reference resolution: tag / `tag#n` / `tag@4k` / media id or ≥6-char prefix / file path → media id (uploads, 4K, dedup) |
| `recall.py` | project digest from registry + manifest + last_scan + ledger (precomputed per-project summary) |
| `resources.py`, `prompts.py` | static knowledge and workflows |

**Mount and lifespan (`app/main.py`)** — exact SDK rules (2.3.0):

```python
from app.mcp.server import mcp, mcp_app          # import after app.logger configured logging
# in lifespan(), around the existing body:
async with mcp.session_manager.run():            # REQUIRED: a mounted sub-app's lifespan never runs
    dispatcher_task = asyncio.create_task(dispatcher.run())
    ...existing startup...
    yield
    dispatcher_task.cancel()
# mounts, in this order:
app.mount("/debug/screenshots", ...)             # existing
app.mount("/mcp", mcp_app)                       # NEW — before the catch-all
app.mount("/", StaticFiles(..., html=True))      # existing dashboard, must stay last
```

Endpoint: **`http://127.0.0.1:8001/mcp/`** (trailing slash; bare `/mcp` answers 307 — verified on
starlette 1.3.1). Stateful + SSE keeps `ctx.report_progress` working (stateless/json modes drop
notifications). Default DNS-rebinding protection accepts `127.0.0.1:*`/`localhost:*` — fine.
`MCPServer()` calls `logging.basicConfig` on the root logger → construct it after `app.logger`.
All tools are `async def` (v2 runs plain `def` tools on worker threads; Playwright and the
`asyncio.Lock`s are loop-affine). `structured_output=False` on every tool (one compact text block,
and Claude Code drops images when `structuredContent` is also present). Imports:
`from mcp.server import MCPServer`, `from mcp.server.mcpserver import Context, Image`,
`from mcp.server.mcpserver.exceptions import ToolError`, `from mcp.types import ToolAnnotations,
TextContent, ImageContent`. New dependency: `mcp[cli]>=2.3,<3` (pulls `httpx2`, `sse-starlette`,
`pyjwt`, `pywin32`); ffmpeg/ffprobe found via `shutil.which` or `config.json.ffmpegPath`
(`C:\ffmpeg\bin` is on PATH; `drawtext`, `tile`, `volumedetect` filters and `arial.ttf` verified).

**Claude Code setup (documented in the guide):**

```
claude mcp add --transport http --scope user flowpilot http://127.0.0.1:8001/mcp/
# or .mcp.json: {"mcpServers":{"flowpilot":{"type":"http","url":"http://127.0.0.1:8001/mcp/"}}}
```
The server passes an **`instructions=` string** (~600 tokens) that Claude Code injects into every
session's system prompt — the only text an agent sees without a call: the loop (status → project →
generate → wait loop → view/annotate), "nothing wakes you: while work is in flight stay in
`flow_wait`", "every error carries `next`/`do`/`dont` — follow them, never resubmit a policy-refused
prompt unchanged", ref/tag conventions, the `allow_paid` rule, and "read `flowpilot://guide` for
details". Prompts (slash commands) are **human shortcuts**; the agent must work from
`flow_status`/`flow_recall` alone.

Recommended `allowedTools` for autonomy: all read tools **and** the write tools
`flow_generate, flow_upload, flow_download, flow_annotate, flow_cancel, flow_project, flow_recover`
(their own gates — `allow_paid`, `force`, `confirm` — are the safety net); `flow_api` stays prompted.
Env: `MCP_TOOL_TIMEOUT` (per call, ms) only if waits > default; waits are kept ≤ 110 s so nothing
crosses Claude Code's 2-minute auto-background. Phase 0 verifies these behaviours live.

---

## 4. Tool surface (13 tools)

Conventions: results are single-line compact JSON, nulls omitted, prompts cut to 60 chars, media
as 8-char prefixes (full ids via `include:['ids']`), ages in seconds, every result carries
`notices:[...]` when something happened since the last call (new failure, pause, blocker,
done-unread). `ref` = `b7.3` (batch 7, item 3) or the agent's `tag`. Annotations:
`read_only_hint=True` on status/recall/view/inspect/wait; `destructive_hint=False` elsewhere
except `flow_api(allow_dangerous)`.

### 4.1 `flow_status` — "can I work now, what is going on"
- **Params** `detail: 'brief'|'full'='brief'`, `project?`
- **Returns** `{ready, blockers:[{kind,msg,next,needs_human?}], browser:'ok'|'closed'|'loading'|'error'|'auth'|'unknown', warmup, account:{email,tier,credits,renews_h}, wrong_account?, project:{id8,name,on_tab,gens,worked_here}, slots:{in_flight,free,external}, queue:{queued,running,paused?:reason,others:{dashboard_jobs,external}}, work:{active_batches,done_unread,blocked}, tracking:{alive:bool,last_answer_age_s}, recent_errors:[{age_s,kind,code,msg60,ref}]≤5, session:{last_project,last_batch,unfinished,age_h}, notices}`; `full` adds both tabs' location/health, warm-up steps, processes, busy locks `{engine,scan,submit:{held_s,by}}`, `safe_to_restart`, disk usage, paths.
- **Side effects none** (reads cached status, `flow-location`, slots, account; never fronts Chrome, never launches). < 1 s.

### 4.2 `flow_project` — choose or create the working project
- **Params** `action:'use'|'create'='use'`, `project?` (id, URL, ≥8-char prefix or exact name), `name?` (create → rename), `brief?`, `defaults?` (stored in the ledger)
- **Returns** `{project:{id,id8,name,url,gens,images,videos,failed,archived,on_tab}, created?, renamed?, health, recall:'<one line>', resume:[hints]}`
- Opens the project on the generation tab (API's reload/via-home recovery), sets the session default, writes the ledger. 1–40 s (create 5–60 s).

### 4.3 `flow_recall` — what exists already (disk first)
- **Params** `what:'projects'|'history'|'media'|'shot'='history'`, `project?`, `tag?`, `query?`, `type?`, `limit=20`, `include?:['ids','prompts','errors','files','gallery','events']`
- **Returns** projects → `[{id8,name,gens,age_h,archived,worked_here}]`; history → counts, models, recent `[{tag|uid,age_h,mode,model,ratio,secs,prompt60,outcome,media:[id8],files}]`, `refused_prompts`, `approved`, `brief`, `notes`; media → live `GET /api/media-gallery` view (falls back to disk, marked `stale`); shot → one tag's attempts/outputs/errors.
- Instant for disk; 1–5 s for live media.

### 4.4 `flow_generate` — start one or many generations
- **Params** `items:[{prompt, tag?, mode?, model?, aspect_ratio?, seconds?, quantity?, resolution?, start?, end?, ingredients?, allow_paid?}]` (1–50), `defaults?` (same keys), `project?`, `allow_paid=false`, `on_policy:'skip'|'stop_batch'='skip'`, `auto_retry=true`, `max_parallel=6` (1–6), `priority:'normal'|'high'`, `wait_seconds=0` (>0 behaves like `flow_wait` afterwards, ≤110)
- **Inference**: `model` decides `mode` (Nano/Imagen → image, Veo/Omni → video); `start`/`end` → video **frames**; `ingredients` + video → **ingredients** and 8 s for Veo; neither `mode` nor `model` → instant `input` error. Defaults: image `Nano Banana 2`, video `Veo 3.1 - Lite [Lower Priority]`, 16:9, 8 s, quantity 1. References accept `tag`, `tag#2`, `tag@4k` (fetch 4K upscale → re-upload → use), media id / unique ≥6-char prefix, or an absolute file path (uploaded once per project, sha256 dedup). Offline checks before anything touches the browser: `validate_settings`, prompt lint (bare `@` dropped, line breaks → spaces, > 2000 chars warned, > 4000 rejected, non-Latin-heavy prompt warned — Flow code 7 is English-only), reference existence, paid guard, rejected-asset check, and a **refused-prompt check**: the key
(normalized prompt, sorted reference ids, mode) found in the ledger's `refused_prompts` → the item is
rejected instantly with the original policy error (`force:true` per item overrides, since Flow's
filters are not perfectly deterministic). Uploads in the preparing phase run one at a time per
project with content-hash file names (`ref_<sha256[:12]>.<ext>`) because Flow's upload answer is
matched by file name.
- **Returns** `{batch:'b7', project:id8, queued:n, rejected:[{i,tag?,error}], items:[{ref,tag?,mode,model,ratio,secs,q,prompt40,refs?,position,cost:'free'|'credits'|'unknown'}], slots, eta_s, next:"flow_wait(batch='b7')"}`. Returns in < 1 s; work continues in the dispatcher.

### 4.5 `flow_wait` — wait for generations/uploads/downloads
- **Params** `batch?`, `tags?`, `items?`, `all=false`, `timeout_seconds=90` (0 = snapshot; max 600 with a warning that Claude Code backgrounds calls after 120 s), `return_when:'all'|'any'|'change'='all'`, `changes_only=true`, `view:'none'|'thumb'|'sheet'='thumb'` (≤ 8 × 256-px thumbs of newly finished outputs, ~90 tokens each — "view automatically" without a second call)
- **Returns** `{done, counts:{queued,preparing,running,complete,partial,failed,canceled,blocked,lost}, items:[{ref,tag?,status,progress?,eta_s?,age_s,outputs:[{id8,file?,w,h,dur_s}],error?,retry?:{attempt,in_s}}], blockers, credits, elapsed_s, notices, next}` + ImageContent when `view≠none` (≤8, 256 px thumbs or sheets).
- Progress notification every 5 s with a strictly increasing `progress` (elapsed seconds, `total=None`) and the summary in `message` (`b7: 3/8 done · 2 generating 45% · 3 queued · slots 5/6`). Never fails because of Flow — those are per-item errors. Also accepts download batch refs (`d3`), upload refs and recovery refs (`r2`).
- **There is no push channel in MCP.** While anything is in flight the agent stays in a `flow_wait` loop; `notices[]` are delivered on the next call. Low-priority videos take minutes to tens of minutes, so a 20-video batch means roughly one `flow_wait` per 90–110 s per wave (≈ 15–40 calls, each < 200 tokens with `changes_only`). Phase 0 tests whether a backgrounded `flow_wait(timeout_seconds=600)` result (text and images) is delivered when it finishes; if it is, the documented loop becomes `return_when='change', timeout_seconds=600` (one call per event) and the default rises.

### 4.6 `flow_view` — look at results
- **Params** `targets:[ref|tag|tag#n|media|'screen'|'error:<ref>'|path]`, `latest?:n`, `layout:'auto'|'sheet'|'frames'|'first_last'|'thumb'|'image'='auto'`, `frames_per_5s=6` (1–10), `max_px=1024` (256–1568; images default 768), `limit=6`, `audio=true`
- **Returns** per target: caption text (`s03 · video 8 s 9:16 Veo-Lite-LP · 10 frames @0.4,1.2,…,7.6 s · audio: yes, −18 dB mean · C:\…\media\<id>.mp4`) + one `ImageContent` (sheet/image/thumb) or N frames; final `{shown, skipped:[{ref,why}], tokens_est}`.
- Caps: ≤ 12 items, ≤ 12k estimated tokens per call (Claude Code's result limit is 25k), `wait_seconds=60` time box: clips not archived yet are fetched signed-URL-only (after a media-gallery refresh); the scan-tab hover/menu rungs never run from `flow_view` — unreachable items come back in `skipped` with `next:"flow_wait(..., view='sheet')"`. Cached under `dataDir/mcp/previews/`.

### 4.7 `flow_download` — files on disk at a chosen quality
- **Params** `targets`, `quality:'original'|'2k'|'4k'|'720p'|'1080p'='original'`, `as_frame=false`, `dest?`, `allow_paid=false`, `wait_seconds=110`
- **Returns** `{batch:'d3', files:[{ref,id8,quality,path,bytes,w,h,dur_s,upscaled_media8?,frame_media8?,deduped?}], failed:[{ref,error}], pending:n, next?}`
- Paths: original → archive file or `download_clip()`; 2K/4K image → `download_jobs` batch (parallel, Flow upscales server-side), **4K dedup**: reuse an existing upscale (`media-gallery source:'upscale', upscaleOf`) or a recorded file instead of upscaling again; 720p/1080p video → Flow's menu (serialized on the scan tab); 4K video → `paid_guard` unless `allow_paid`; `as_frame` → upload the file back (sha256 dedup) and return the frame media id.

### 4.8 `flow_upload` — local images as project media
- **Params** `files:[path]` (1–10), `project?`, `tag?`, `wait_seconds=110`
- **Returns** `{uploaded:[{path,media8,deduped,w,h,bytes}], failed:[{path,error}]}`; refused images are remembered by sha256 and never re-sent.

### 4.9 `flow_annotate` — memory that outlives the session
- **Params** `target` (tag/ref), `approve?`, `reject?`, `best?`, `labels?`, `note?`, `adopt?:[media]`, `brief?` (project-level), `rename_tag?`
- Instant ledger write; feeds `flow_recall`, the `continue`/`handoff` prompts and `tag@4k` resolution (best → approved → first complete).

### 4.10 `flow_cancel`
- **Params** `batch?`, `tags?`, `all=false`, `forget_running=false`
- Queued items are dropped instantly; `forget_running` calls the new `generation_tracker.abandon()` (frees one of the 6 slots; Flow keeps generating — outputs still appear in `flow_recall(media)`).

### 4.11 `flow_recover` — fix the environment, keep the project
- **Params** `level:'auto'|'refresh'|'relaunch'|'resume'|'forget_stuck'='auto'`, `project?`, `force=false`, `wait_seconds=100` (a relaunch can take ~200 s: when not finished the result is `{pending:true, recovery:'r2', next:"flow_wait(recovery='r2')"}`)
- `refresh`: re-open the project (API's reloads + via-home) and clear the prompt box. `relaunch`: refuse while uploads/downloads/upscales are in flight unless `force`; close → launch → wait page health → `POST /api/warmup/run` (the API does not re-run warm-up after close+launch) → wait until the warm-up's **account step is done** (not `ready`: the archive step can scan for a minute and is not needed) → re-open the ledger's project → resume the dispatcher; `state.warmup_steps[]` is reported. `force` also breaks a wedged `engine_lock` (lock-acquire timeout 20 s → emergency `context.close()`). `resume`: reconcile the ledger with Flow after an API/MCP restart (adopt finished outputs, re-queue never-submitted items). `forget_stuck`: abandon id-less/stalled sessions holding slots. Relaunch cycles capped at 2 per 15 min.
- **Returns** `{did:[...], state:{browser,warmup,project_on_tab,slots}, blockers, needs_human?, resumed?:{adopted,requeued,lost}}`

### 4.12 `flow_inspect` — raw detail and the eyes
- **Params** `what:'item'|'generation'|'batch'|'upload'|'media'|'screenshot'|'page'|'flow_errors'|'processes'|'settings'|'account'|'locks'|'error'|'selftest'`, `id?`, `max_px=1024`, `limit=20`
- `screenshot` → generation tab now, or a failure shot by handle (downscaled ImageContent + caption). `error` → explain any code/name/pasted text (meaning, do, dont, retry, charged, needs_human). `settings` → authoritative panel read incl. `creditCost`. `selftest` → page health + presence of the key selectors (prompt box, Start generation, Settings trigger, Clear prompt) → detects **UI drift** (`kind:'ui_changed'`). Raw objects trimmed to 8k chars with a dump file path.

### 4.13 `flow_api` — gated escape hatch (every endpoint stays reachable)
- **Params** `method:'GET'|'POST'`, `path`, `body?`, `query?`, `allow_dangerous=false`, `max_chars=4000`
- Calls the FastAPI app in-process (ASGI), so the real middleware runs (screenshots, activity). Refuses `/api/reset-local-data`, `/api/delete-project`, `/api/close`, `/api/debug-*` without `allow_dangerous`. Failed answers are mapped through the catalogue; screenshot objects become `error:` handles. Covers step-by-step control (`set-settings`, `inject-prompt`, `apply-references`, `submit-generation`), rename/delete, scans, archives, pipeline, liked downloads. `flowpilot://api-map` lists the agent-relevant endpoints with durations and side effects.

---

## 5. Resources and prompts

| Resource | Content | Why |
|----------|---------|-----|
| `flowpilot://guide` | ~1.5k-token operating manual (bring-up, loop, decisions the agent owns, id/tag conventions, never-twice rule, costs) | tool descriptions stay short |
| `flowpilot://errors` | the generated catalogue (markdown table: kind · codes/texts · Flow's message · meaning · next · server does · charged) | loaded only when needed |
| `flowpilot://errors/{code}` | one code as JSON | cheap lookup of the `code` in an error object |
| `flowpilot://models` | models, ratios, durations, quantities, reference rules, free/paid, typical durations | no trial-and-error settings |
| `flowpilot://session` | current project, last batch, unfinished, done_unread, pause state | resume |
| `flowpilot://projects/{project}/history` | the recall digest as markdown | plan without a tool call |
| `flowpilot://batches/{batch}` | snapshot = `flow_wait(timeout_seconds=0)` | re-read without a call |
| `flowpilot://timings`, `flowpilot://api-map`, `flowpilot://paths` | limits/timings table; endpoint map for `flow_api`; where files land | |

Prompts (slash commands): `start` (orient and pick a project), `continue` (resume this project),
`storyboard` (images → review → 4K → frames → videos), `batch_videos` (N varied prompts in one
call, review, re-prompt failures), `review` (view and judge a batch), `triage` (apply playbooks to
failed shots), `recover` (stuck playbook incl. the sign-in wait), `handoff` (write a 5-line brief
into the ledger for the next session).

---

## 6. Error model — "what happened, what it means, what to do"

**Shape** (every failure, everywhere — tool-level `is_error` results, per-item `error`, `blockers`):

```json
{"code":"FLOW_12","kind":"policy","flow":{"code":12,"name":"PUBLIC_ERROR_PROMINENT_PEOPLE_FILTER_FAILED","category":"policy","reasons":["PROMINENT_PERSON"],"source":"output"},
 "msg":"This prompt might violate our policies about generating prominent people. …",
 "meaning":"Flow's filter saw a famous person in the prompt or a reference image.",
 "next":"rephrase","do":"Change the prompt (or drop the reference), then generate again under the same tag.",
 "dont":"Do not resubmit unchanged; Flow repeats this refusal. The prompt is now in refused_prompts.",
 "started":true,"charged":false,"retry_after_s":null,"needs_human":false,
 "server_did":["read the error tile: 'You have not been charged for this generation.'"],"retries":0,
 "shot":"/debug/screenshots/fail_generation_gen_…png","ref":{"item":"b7.2","tag":"s03","gen":"gen_…"}}
```

`next` is a **closed set**: `rephrase | change_reference | change_image | convert_image |
resize_image | switch_model | stop_quota | wait_retry | retry_once | pause | human_signin |
human_close_other_chrome | human_switch_account | recover_browser | check_outputs_then_retry |
fix_input | set_allow_paid | retry_later | give_up`. `charged` is `false` when nothing started or the
tile disclaimer was captured, `true` only when the balance dropped, otherwise absent (= unknown —
the API has no per-code charge table).

**Kinds and mapping** (summary; the generated catalogue has every row):

| kind | source | examples | server does | agent `next` |
|------|--------|----------|-------------|--------------|
| policy | Flow codes 1,8,12,14–25,33,41,47,53,61,68,73 | prominent people, violence, sexual, minors, IP, audio filtered, unsafe upload | nothing (never retried); remembers refused prompt / rejected sha256 | `rephrase` / `change_reference` / `change_image` |
| quota | 2,32,34,48,70,71; toast "usage limit" | "You've reached your usage limit." | blocks only that model for 6 h (2026-10-29; was: pauses the queue) | `stop_quota` (renewsAt) / `switch_model` (32/34) / `give_up` (71) |
| capacity | 3,4,5,28,72; toast "high demand"; 51 | "Flow is experiencing high demand." / "Too many generations are running." | backoff 60/180/600 s ×3; 51 → wait for a free slot | surfaced after 3 failures: `wait_retry` |
| unusual_activity | 49, 50 | "We noticed some unusual activity…" | 2026-10-29: 49: one refresh, pause 10/20/40 min, 3 within 30 min of work stop for a human; 50 on our submission: pause 15/20 min, never a restart; both: one at a time, 30 s apart, for an hour | `pause` + `needs_human` (49) |
| timeout / flow_failed / canceled | 27; 0/35/9/11/7/26/31/44/63/64/69…; status 5 | "Generation timed out." / "Sorry, this video failed to generate." | one automatic resubmit **only on free models** | `retry_once` / `fix_input` / `switch_model` / `give_up` per code |
| lost | session `lost`/`timeout` | "Google Flow never reported this generation's outputs." | searches the project's media by prompt+time (excl. trashed); adopts if found | `retry_once` (free: automatic) |
| click_unconfirmed | "Flow sent no generation request within 35 s…" | | checks `/api/generations` (external) + media list; adopts; free → resubmits once; paid → asks | `check_outputs_then_retry` with candidates |
| prompt / settings / references | "Could not type the prompt…", "Settings were not applied: … (has: …)", "References were not attached…", "No image called … in this project's @ menu (it shows: …)" | | clears the box and retries once | `fix_input` with `offered` |
| upload / download / upscale | upload failed/lost/timeout; "offers no '4k' download… Offered: …"; "refused the upscale"; "did not deliver … within 600 s" | | gallery check before re-upload; upscale retried 3× by the API | `retry_later` / `fix_input` / `set_allow_paid` |
| page | health `loading`/`error`, "did not finish loading", "Could not open the project" | | reopen (3 reloads + via-home) → relaunch (≤2/15 min) | `recover_browser` only after that |
| browser | "Browser not active…", health `closed` | | launch → health → warm-up → reopen → resume | `recover_browser` if launch fails |
| profile_locked | "The Chrome profile is currently locked…" | | pause | `human_close_other_chrome` |
| signed_out | health `auth`, warm-up `signed-out`, "no request token" | | pause; auto-resume when warm-up reaches `ready` | `human_signin` |
| wrong_account | account email ≠ ledger's account (checked only once `account.confirmed` is true — after a server start the cached account is the previous run's) | | pause | `human_switch_account` |
| project | "Could not find project … (deleted, or belongs to another account)", `ownedByOtherAccount` | | candidates from the registry | `fix_input` |
| paid_guard | model not free / 4K video / priced menu entry / `creditCost>0` | | refused before Generate | `set_allow_paid` |
| flow_down | "The Flow home did not render either…" | | nothing | `wait_retry` (300 s) |
| generate_blocked | "Generate button … not found", "The Generate button is disabled…" (nothing started) | | reads the prompt box, clears it, retries once, then treats as `page` | `retry_once` → `recover_browser` |
| flow_refused_unknown | toast with unknown text; "Google Flow refused the request (RPC status N)."; "Flow answered HTTP N." (no code) | | one retry | `retry_once`, `rawMessage` inline, hint `flow_inspect(what='error')` |
| ui_changed | health `ok` but key selectors missing, or **3 consecutive** prompt/settings/picker/click flakes on one item | | stops retrying (a code change is needed) | `give_up` + tell the user |
| busy | lock not acquired within 20 s | | reports who holds it | `wait_retry` / `recover_browser(force)` |
| input / server | bad arguments, ambiguous prefix, unexpected exception | | | `fix_input` / `retry_once` |

The catalogue is **one Python table** (`app/mcp/errors.py`) that produces: the inline objects, the
`flowpilot://errors` resource, the MCP guide's chapter, and `flow_inspect(what='error')`. Unit tests
assert every `flow_errors.CODES` entry and every API error text in the maps has a row.

---

## 7. Recovery model

**Server, automatically (always listed in `server_did`):**
1. Preflight before any browser-bound action: cached status + `flow-location`; closed → launch →
   health `ok` (≤ 30 s) → warm-up `ready` (≤ 120 s; credits/archive step failures are non-fatal) →
   open the ledger's project. `auth`/`signed-out` → pause, `human_signin`, re-check every 30 s,
   resume alone. Launch text with "locked" → `profile_locked`.
2. Page trouble → `open_project_page` (the API's reloads + via-home) → if still failing and not
   "deleted/other account": close → launch → warm-up → open. Max 2 relaunch cycles per 15 min, then
   `recover_browser`. Flow home not rendering → `flow_down`, `wait_retry` 300 s.
3. Submission failures per kind (table above). Pacing ≥ 5 s between Generate clicks always.
4. Click unconfirmed / lost: verify first (external sessions adopted after 4 s; media list by
   prompt + time ≥ submit − 30 s, excluding `notShownInGrid`), wait 30 s for records, then resubmit
   once only for free models; paid → the agent decides with the candidates listed.
5. Partial batches are final: finished outputs are reported with per-output errors and
   `missing`; before suggesting a top-up the server re-reads the media list for same-prompt records
   created after submission (the "sent"/claim-grace trap).
6. Chrome closed by the user mid-batch: tracking stalls (no `lost`); the dispatcher's loop notices,
   relaunches, polling resumes from any Flow tab. Any item whose last ledger phase is `submitting`
   when the browser dies or the server restarts is treated exactly like click-unconfirmed (verify,
   wait 30 s for records, adopt, free-only resubmit) — never resubmitted blind.
7. API/MCP restart: `state.json` + ledger → items with media ids reconciled from the media list;
   `submitting` items reconciled before any resubmit; `queued` re-queued; dispatcher pause state kept.
8. Downloads: `clip` ladder failures retried 3× (20 s apart); "no fresh signed URL" → media-gallery
   refresh then retry; upscales re-asked by the API up to 3×.
9. Prompt-box hygiene: every MCP submission uses `keep_references=False`; `refresh` clears the box.
10. Scan-tab churn: `refresh_after_upload` becomes debounced per project (one refresh per ≥ 20 s,
    coalescing) so 20 completions do not produce minutes of `scan_lock` contention.

**Agent decides (the only things the server will not):** new prompt or other reference after a
policy refusal (`on_policy` decides whether the batch continues); stop or switch model on quota;
set `allow_paid` deliberately; wait when told; ask the human to sign in / close another Chrome /
switch account; accept/top-up a partial; retry paid items after `check_outputs_then_retry`.

**Human only:** Google sign-in (never automated, `user_data/` never touched), unlocking the profile,
Flow's "unusual activity" (49), switching accounts, spending credits.

**Cancellation safety:** tool calls only enqueue/observe; browser work runs in server tasks, so a
Claude Code stop/disconnect never leaves a half-typed prompt box or an unrecorded Generate click.
`flow_upload`/`flow_download`/`flow_project` await their task under a shield with a time box.

---

## 8. Concurrency model

- **Dispatcher** = one asyncio task: FIFO across batches (priority `high` first; consecutive items
  grouped by project), admission when `inflight() + admitted_not_yet_counted < 6` and
  `< batch.max_parallel` and not paused; pacing ≥ 5 s between Generate clicks; one submission at a
  time (the prompt box is one). Pre-wait for a slot is **lock-free**; `submit_generation(…,
  slot_timeout_s=30)` is only a race guard.
- Order heuristic documented and applied by default: **videos first** (accepted in seconds, fill
  the 6 slots), **images after** (hold the prompt box up to 120 s but free their slot at once).
  Image items with identical normalized prompts are never in the `sent` path together.
- Reference work (uploads, `tag@4k`) runs in a `preparing` phase **outside** `submit_lock`.
- Tracking: in-process subscription to tracker events (new `generation_tracker.subscribe()`), plus
  a 3 s sweep; `flow_wait` is a condition wait on this cache, never agent polling.
- Downloads: originals via signed URLs 4-wide; 2K/4K as one `download_jobs` batch (concurrency 6);
  720p/1080p serialized on the scan tab; no project switch while a 4K batch is in flight
  (`wait_upscales_done` would stall navigation for up to 240 s).
- Coexistence: external generations (a human in Chrome) and dashboard jobs (`queueSize`,
  `activeJob`, integration jobs) are read and shown as `others`; the dispatcher waits politely and
  `flow_status(detail='full')` explains stalls with the busy-lock report.
- ETA: median duration per `modelKey`/duration from the ledger's own history, shown as `eta_s`
  (estimate) when Flow's % is unavailable.

---

## 9. Memory and recall

**Location** `dataDir/mcp/` (next to the API's data, outside `projects/<pid>/` so nothing collides
with the API's `thumbs/<id>.*` glob; `"mcp"` is added to `RESET_DIRS` so `reset-local-data` wipes the
ledger together with the registry and files it points at — API change #11):

- `state.json` — current project, batch counter, dispatcher state (`paused_until`, reason,
  `max_parallel`), relaunch history, `done_unread`, last error/recovery, projects worked here.
- `projects/<pid>.json` — `brief`, `defaults`, `account_email`, `shots{tag: {kind, attempts[{n,
  prompt, settings, refs, generationId, mediaIds, submitStatus, status, progress, credits_after,
  outputs[{mediaId,state,file,upscales}], error, retries[], server_did[]}], approved[], rejected[],
  best, labels, note}}`, `refused_prompts`, `rejected_assets{sha256}`, `assets{mediaId: {sha256,
  title, from}}`, `cost_cache{settings_signature: {creditCost, at}}`, `events[last 100]`.
- `events.jsonl` — append-only, rotated at 20 MB; `previews/`, `dumps/`.

**Recall sources already on disk** (no browser): `registry/projects.json`, `projects/<pid>/
manifest.json` (prompts, settings, outcomes, Flow's failure text, files), `registry/generations/
<pid>.json` (downloads, sha256 index), `last_scan.json` (ISO times, modelKey, trashed items);
live complement `media-gallery`. `flow_recall` merges them with the ledger into a precomputed
digest (hundreds of KB never reach the agent). Tags are stable across sessions; `b7.3` refs are
session counters.

---

## 10. Viewing media

- **Images**: archive file (or fetch via `download_clip`) → `ffmpeg -vf scale='min(768,iw)':-2
  -q:v 6` → one JPEG `ImageContent`. ~ (w×h)/750 tokens: 768×768 ≈ 790, 768×1365 ≈ 1400, 256-px
  thumb ≈ 90.
- **Videos**: `ffprobe` (duration, size, audio stream) → `n = ceil(duration/5 × frames_per_5s)`
  (default 6 per 5 s → 5 frames for 4 s, 10 for 8 s, 12 for 10 s), timestamps `(i+0.5)·d/n`, one
  `-ss t -frames:v 1` extraction per frame, then a `tile=CxR` grid chosen from the clip's aspect
  ratio to **maximise tile size under a pixel budget** (≈ 1.1 MP, long side ≤ 1568): 10 frames
  16:9 → 3×4 at ≈ 413×232 px per tile (sheet ≈ 1240×928, ≈ 1.5k tokens); 10 frames 9:16 → 5×2 at
  ≈ 300×533 (≈ 1.4k tokens); 5 frames 16:9 → 2×3 at ≈ 620×349. Tiles are never smaller than
  ~300 px wide — above that the frames are split over two sheets. Timestamps drawn with `drawtext`
  (arial.ttf) else in the caption; `tile_px` and `tokens_est` (from the real pixel count) in the
  caption. Separate frames would cost 5–14k tokens. `frames` layout for detail, `first_last` for
  start-frame adherence, `thumb` = Flow's poster.
- **Audio** (Veo outputs carry sound; code 33 is an audio filter): caption gets `audio: yes/no,
  mean/max dB` from `volumedetect`. Transcripts are out of scope (no STT on the PC) — noted as a
  later option.
- Per call ≤ 12 items, ≤ 12k estimated tokens, byte cap 3 MB; `skipped` says what was left out.
  Previews cached (LRU, 500 MB cap).

---

## 11. Credits and safety

- `FREE_MODELS` becomes code (`app/engine/settings.py`, overridable via `config.json.freeModels`):
  Nano Banana Pro, Nano Banana 2, Imagen 4, Veo 3.1 - Lite [Lower Priority]; 2K/4K image upscales
  free; 4K video paid.
- **creditCost gate**: `submit_generation` gets `before_prompt(project, settings_state)` (the hook
  exists but has no caller and no state today); the MCP reads `state.creditCost` after settings are
  applied, inside the same `submit_lock` section, and aborts with `paid_guard` when `> 0` and
  `allow_paid` is false. Cost per settings signature is cached 24 h in the ledger, so the panel read
  costs nothing on repeats. `credits_after` is recorded per attempt; a balance drop on a "free"
  model raises a notice.
- Automatic resubmits (timeout/generic/lost/click-unconfirmed) only for free models.
- No tool deletes a project or resets local data except `flow_api(allow_dangerous=true)`.
- The endpoint binds to 127.0.0.1 only (as the API does); no auth — same trust as the dashboard.

---

## 12. Changes to the existing API (small, each its own task)

| # | Change | File | Why |
|---|--------|------|-----|
| 1 | `abandon(generationId)`; `'abandoned'` in `TERMINAL`; `subscribe(cb)` event hook; `trackingAgeS` (from `lastAnsweredMs`) in `public()` | `app/services/generation_tracker.py` | free a wedged slot; in-process tracking; heartbeat |
| 2 | `before_prompt(project, state)` receives the settings state | `app/services/submit.py` | creditCost gate before Generate |
| 3 | Extract `resolve_reference()` / `upload_and_wait()` into `app/services/references.py`, used by `integration.py` and the MCP | `app/services/integration.py` | one sha256-dedup upload path |
| 4 | Debounce `refresh_after_upload` per project (≥ 20 s, coalescing) | `app/services/project_refresh.py` | scan-tab churn on 20 completions |
| 5 | `FREE_MODELS` + `is_free()`; `config.json`: `freeModels`, `ffmpegPath`, `mcp:{pacingSeconds:5, maxParallel:6, autoRetry:true}` | `app/engine/settings.py`, `app/config.py` | documentation knowledge → code |
| 6 | Mount `/mcp`, lifespan `session_manager.run()` + dispatcher task; `QUIET_PATHS` += `/api/generation-job`, `/api/archive-status`; activity entries for MCP calls | `app/main.py`, `app/services/activity.py` | |
| 7 | Prune `debug/screenshots` (> 30 days or > 1000 files) at startup; disk usage in `flow_status(full)` | `app/engine/human.py` / startup | the API never prunes |
| 8 | Lock-acquire helper with timeout (20 s) + busy-lock report (who/since when) | `app/services/locks.py` | deadlock visibility; `force` relaunch |
| 9 | `requirements.txt`: `mcp[cli]>=2.3,<3` | | |
| 10 | Docs: `tools/docs/docs_endpoints.py` + `build_docs.py` get an "MCP" section (endpoint, setup, tools list, link to the guide); README; INTEGRATION_GUIDE pointer | | repo rule: docs in sync |
| 11 | `"mcp"` in `RESET_DIRS`; reset clears the dispatcher queue and ledger cache | `app/api/local_fs.py` | ledger must not outlive the files it points at |

Nothing else in the API changes; existing tests must keep passing (unit 109, live 00–13, smoke
97, dashboard 72).

---

## 13. Documentation deliverables (for Claude Code)

`docs/MCP_GUIDE.md` (also served as `flowpilot://guide` in short form), chapters:

1. **Quick start** — `python run.py`, the `claude mcp add` line, `.mcp.json`, allow-list, env vars, the first three calls.
2. **Mental model** — one Chrome, two tabs, one prompt box (why submissions serialize); 6 slots; batches/items/tags/outputs; the server does the mechanics, you decide creative/credit/human things; free vs paid.
3. **Tool reference** — 13 tools: params, defaults, return shapes, timings, side effects, one worked example each (call + exact result).
4. **Workflows** — 20 videos at once and tracking them; images → review → 4K → start frame → videos; re-prompting after refusals; ingredients mode and the 8 s rule; resuming after a restart; close Chrome and continue in the same project; working while a human also uses Flow.
5. **Status and progress semantics** — item statuses, Flow's % vs ETA, `sent` images, partial batches, external generations, slots, typical durations.
6. **Error catalogue** (generated) — *error → meaning → what to do*: all 68 Flow codes with Flow's exact text, every API/browser text, human-only states; per row: server already retried?, started?, charged?, `next`.
7. **Recovery** — what happens automatically, `flow_recover` levels, the never-twice rule and how click-unconfirmed is verified, relaunch caps, what only you can do, what only the human can do.
8. **Viewing media** — layouts, token cost table, caps, caching, when to use which layout, audio line.
9. **Files and paths** — archive layout, downloads naming, uploads, `dataDir/mcp`, screenshots; handing files to the user.
10. **Costs and safety** — free models, `allow_paid`, creditCost gate, 4K video, idempotency, "not charged".
11. **Limits and timings** — Flow's 6 slots, API timeouts, MCP defaults, Claude Code's 2-minute backgrounding and env vars.
12. **Resources and prompts** — `@flowpilot:flowpilot://…`, `/mcp__flowpilot__…`.
13. **Troubleshooting the MCP** — connection refused (API down), 307 on `/mcp`, 421 Host header, "Task group is not initialized", long calls in `/tasks`, result too large, ffmpeg missing, UI drift (`selftest`).
14. **Appendix** — tool → endpoint/function map, status mapping table, glossary.

Plus: `static/docs.html` MCP section (generated), README "MCP" paragraph, `tests/README.md` rows.

---

## 14. Testing and acceptance

**Phase 0 — spike against the real client (before anything else):** a 2-tool test server
(`echo` returning text + a JPEG; `slow` reporting progress for 150 s) mounted exactly as planned.
Verify with Claude Code: URL with trailing slash connects; SSE survives the two
`BaseHTTPMiddleware` layers; images render inline for the model; progress notifications arrive;
what happens at 120 s (auto-background) and how the result comes back; the 25k-token result limit;
`allowedTools` auto-approval; resources (`@flowpilot:…`) and prompts (`/mcp__flowpilot__…`); the
`instructions` text appearing in the session's system prompt; progress values resetting the
2-minute timer; whether a backgrounded (> 120 s) result with an image is delivered to the model;
whether Flow's reference picker lists the 4K upscale copy (`upscaledMediaId`) — if yes, `tag@4k`
needs no re-upload. The transport parameters and `flow_wait` defaults are fixed from these findings.

**Phase 0 findings (2026-10-09):** the real Claude Code client (2.1.251) connected through the project `.mcp.json`
(`http://127.0.0.1:8001/mcp/`), called `flow_status` and quoted the server `instructions` back - so the HTTP mount, the
trailing-slash URL and the instructions channel work; the SDK's own `Client` receives progress notifications from
`flow_wait`; `flow_view` returns inline JPEG content (a 9:16 image + a 3x2 contact sheet ≈ 1.9k tokens together).
Not yet observed: how Claude Code presents a backgrounded (> 120 s) `flow_wait` result - defaults stay at 90 s.
Flow renamed its image models on 2026-10-09 (`Nano Banana 2.1`, `Nano Banana 2 Lite`; `Nano Banana 2`/`Imagen 4`
gone): `MODEL_ALIASES` maps the old names, `FREE_MODELS` was re-verified from Flow's `creditCost` (all image models 0).

**Unit** (`tests/unit/`): `test_mcp_errors.py` (every Flow code and API text has a row; classifier on
real fixtures; `next` ∈ closed set), `test_mcp_dispatcher.py` (fake backend: admission ≤ 6, pacing,
backoff schedule, pauses for 49/50/quota/signed-out, free-only auto-retry, click-unconfirmed
verification, restart reconciliation, no duplicate submission), `test_mcp_ledger.py` (atomic
writes, rotation, tags, `tag@4k` resolution), `test_mcp_media.py` (sheet from a real mp4 in the
archive: frame count by duration, size cap, audio line; skipped if ffmpeg missing), `test_mcp_mount.py`
(TestClient: `POST /mcp/ initialize` → 200, `/mcp` → 307, tools/list has 13 tools, all
`structured_output=False`, annotations).

**Live** (`tests/test_14_mcp.py`, in-memory `Client(mcp)` against the running API, project
"FlowPilot API tests", free models): status → project → generate 3 images + 2 Veo-Lite videos in
one call → wait(all) → view sheets → download 4K as_frame → generate a frames-mode video with
`tag@4k` → policy refusal ("Barack Obama waving at a crowd" → `kind:'policy'`, `code:'FLOW_12'`,
`next:'rephrase'`, prompt in refused_prompts) → cancel a queued item → recover(refresh) → recall
history shows tags/outcomes → restart the server mid-batch and `recover(resume)` reconciles. Smoke:
`smoke_all.py` gets an MCP initialize check. Dashboard checks unchanged (activity shows MCP calls).

**Acceptance run with Claude Code** (manual, scripted checklist): scenarios A–K of §1 in one
session, recorded as a transcript in `docs/MCP_ACCEPTANCE.md`.

---

## 15. Implementation phases and tasks

Each task ends with its tests green; the whole suite (unit, live 00–14, smoke, dashboard) runs at
the end of phases 2, 3 and 5. Estimated total: 5 focused working days.

**Phase 0 — Spike (½ day)**: install `mcp[cli]`; test server; Claude Code verification; write findings into §3/§4 of this plan (transport params, wait default, image behaviour).

**Phase 1 — Foundations (1 day)**
1. `app/mcp/` skeleton, `server.py`, mount + lifespan, `test_mcp_mount.py`.
2. `errors.py` catalogue + classifier (+ unit test over `flow_errors.CODES` and the API text table).
3. `ledger.py` + `state.json` (+ unit test).
4. `backend.py` (lock boundary, lock timeout helper, screenshot/activity collection) — API change #8.
5. `flow_status`, `flow_project`, `flow_recall` (projects/history), `flow_inspect` (page, screenshot, settings, account, flow_errors, processes, locks, error, selftest).
6. Resources `guide`, `errors`, `errors/{code}`, `models`, `session`, `paths`, `timings`; prompts `start`, `continue`, `recover`.

**Phase 2 — Generation engine (1½ days)**
7. API changes #1 (tracker `abandon`, `subscribe`, `trackingAgeS`), #2 (`before_prompt` state), #3 (`references.py`), #5 (`FREE_MODELS`, config).
8. `refs.py` (tags, prefixes, paths, `tag@4k` placeholder), prompt lint, settings inference.
9. `dispatcher.py`: queue, admission, pacing, `submit_generation` call, tracking, retries/backoff, pauses, click-unconfirmed verification, credit gate, ETA, notices, `done_unread` (+ fake-backend unit tests).
10. `flow_generate`, `flow_wait` (progress notifications), `flow_cancel`; resources `batches/{batch}`; prompts `batch_videos`, `triage`.
11. Restart reconciliation + `flow_recover(level='resume')`; API change #4 (refresh debounce).
12. Live test 14 part 1 (images + videos + policy refusal + cancel).

**Phase 3 — Media (1 day)**
13. `media.py` (ffprobe/ffmpeg, sheet, frames, thumbs, audio summary, cache) + unit test on archive media.
14. `flow_view` (all layouts, `screen`, `error:` handles), `flow_wait(view=…)`.
15. `flow_download` (original, 2K/4K via `download_jobs`, 4K dedup, 720p/1080p, `as_frame`), `flow_upload` (dedup, rejected assets, `tag`), download refs in `flow_wait`.
16. `tag@4k` end to end; prompt `storyboard`, `review`; live test 14 part 2 (4K → frame → video).

**Phase 4 — Recovery and memory (½ day)**
17. `flow_recover` levels (`auto`, `refresh`, `relaunch` with `force`/busy refusal/`warmup/run`, `forget_stuck`), relaunch caps, wrong-account guard, `ui_changed` detection.
18. `flow_annotate`, `handoff` prompt, `flow_recall(shot)`, `projects/{project}/history` resource.
19. `flow_api` escape hatch + `api-map` resource; API change #7 (screenshot pruning).
20. Live test 14 part 3 (restart mid-batch → resume; recover levels).

**Phase 5 — Docs and hardening (½ day)**
21. `docs/MCP_GUIDE.md` with the generated catalogue; `build_docs` MCP section → `static/docs.html`; README; `tests/README.md`; `INTEGRATION_GUIDE.md` pointer.
22. Permission allow-list + `.mcp.json` sample; acceptance run with Claude Code (`docs/MCP_ACCEPTANCE.md`).
23. Full suite run; stop my server; hand over.

---

## 16. Risks and how the plan handles them

| Risk | Handling |
|------|----------|
| Claude Code behaviours (2-min background, image rendering, progress visibility, 307 following) differ from the docs | Phase 0 verifies against the real client before design details are frozen |
| Flow UI drift (Angular rewrite) breaks selectors silently | `selftest` + `ui_changed` kind stop retry storms; `/api/debug-*` reachable via `flow_api` |
| Anti-abuse codes 49/50 under bursts | pacing ≥ 5 s, max_parallel, pauses, lowered parallelism after 50, human after 49 |
| Duplicate paid generations after lost clicks/restarts | verify-before-resubmit, 30 s record wait, auto-resubmit only for free models, per-attempt ids |
| "sent" images with identical prompts mis-assigned | never two identical normalized image prompts in flight; `claimed_by:'prompt'` marker; media-list re-check before top-ups |
| In-process coupling: a wedged Playwright call blocks `engine_lock` forever | lock-acquire timeouts, busy report, `force` emergency close |
| Credit knowledge drifts (Flow changes pricing) | creditCost gate on the panel value; `credits_after` drift notice; `freeModels` configurable |
| Result/token blow-ups from images | sheets by default, caps per call, estimates in the summary |
| Ledger/previews/screenshots growth | rotation, LRU cap, pruning, disk usage in status |
| SDK v2 specifics (renamed classes, mount lifespan, trailing slash, Host rule) | pinned version, mount unit test, documented troubleshooting |

Open points for you (defaults chosen; say if you want them different):
- Tags are optional (server assigns `b7.3` refs when absent) — recommended for storyboards, not required.
- Default `max_parallel` 6 with 5 s pacing; at most 6 in flight on the account (`mcpMaxInFlight`), 1 for an hour after a code 49 / 50 (2026-10-29).
- Automatic resubmits only on free models; paid items always ask first.
- Video 4K and paid models always need `allow_paid=true` per call.

---

## 17. Token optimizations — summary

1. **13 always-loaded tools** (~4k tokens of definitions) instead of ~98 endpoints; one-line descriptions, enum parameters, examples live in resources/prompts — stays well under Claude Code's tool-deferral threshold.
2. **One call per intention**: `flow_generate` takes up to 50 items with batch defaults; `flow_wait(return_when='all', changes_only)` returns one result per batch; `flow_view`/`flow_download` take batch/tag refs — no per-item calls, no agent-side polling loops.
3. **Server-side waiting and recovery**: slot waits, retries, backoff, relaunch, reconciliation and downloads happen inside the server; liveness goes through progress notifications (zero context tokens).
4. **Compact results**: single-line JSON, nulls omitted, prompts truncated (full text only on request), ages in seconds, short model names, 8-char media prefixes (~5 tokens vs ~20 for a UUID), `b7.3`/tag refs instead of `gen_…`+`job_…` pairs, lists paged with `more:n`.
5. **Self-contained errors**: `meaning`, `next`, `do/dont`, `offered` values and `server_did` inline, so the agent acts without a second call; the 2k-token catalogue is a resource loaded only for unfamiliar codes.
6. **Images only when asked and always downscaled**: 768-px images (~0.8–1.4k tokens), **one contact sheet per video** (~1–1.4k tokens for 5–12 frames instead of 5–14k), 256-px thumbs (~90), per-call caps with an explicit `skipped` list; previews cached on disk.
7. **`structured_output=False` everywhere**: no duplicated `structuredContent`, no auto-generated output schemas in `tools/list`, no image-dropping bug.
8. **Offline validation first**: settings rules, prompt lint, reference existence, paid guard and rejected-asset checks fail in milliseconds (~100 tokens) instead of a 10–120 s browser round trip plus screenshot.
9. **Screenshots by handle**: errors carry a URL; the image (~1.4k tokens) is rendered only via `flow_inspect(screenshot)`/`flow_view('error:…')`.
10. **Durable ledger + precomputed recall digest**: a new session learns the project in one ~300-token call instead of reading manifests (hundreds of KB) or the full media list; refused prompts and rejected assets are never retried.
11. **`notices` on every result**: no separate "did anything fail?" calls; `done_unread` replaces re-reading finished batches.
12. **Dedup saves whole round trips**: uploads by sha256 (one upload per project per file), existing 4K upscales reused, `tag@4k` and `as_frame` return the frame media id directly.
13. **Sensible defaults** (free models, 16:9, 8 s, quantity 1, mode inferred from the model) so an item can be just `{prompt}`; `defaults` avoids repeating settings per item.
14. **Read-only annotations + a documented allow-list** remove approval turns; **prompts (slash commands)** encode the standard loops so the agent does not re-derive them each session.
15. **Raw Flow payloads never appear** unless `flow_inspect` is called, and then trimmed to 8k chars with a dump-file path.
16. **Server `instructions`** carry the operating rules for free in every session, so the agent never starts by reading documentation.
17. **`flow_generate(wait_seconds>0)`** folds the submit and the first wait into one call; `flow_wait(view='thumb')` folds the first look into the completion result.
18. **Resources instead of trial and error**: `flowpilot://models` (what is allowed) and `flowpilot://batches/{batch}` (re-read a batch without a call) avoid failed submissions and status calls.
19. **Field tiering**: `detail:'brief'|'full'` and `include:[...]` keep every result at the size the moment needs; `tokens_est` on media results lets the agent budget before asking for more.
20. **Refused-prompt and rejected-asset checks run offline**, so a repeated policy refusal costs one short rejected row instead of a 60–120 s browser round trip and another refusal.
21. **`flow_api(max_chars=4000)`** keeps even raw endpoint answers small and turns screenshot objects into handles.
