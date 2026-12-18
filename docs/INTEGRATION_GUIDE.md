# FlowPilot API: integration guide (written for an AI coding agent in another project)

FlowPilot is a local HTTP + WebSocket API (FastAPI, Python) that drives **Google Flow**
(`https://flow.google.com`) through a real, signed-in Chrome controlled by Playwright. It turns
Flow into calls: generate images and videos, reference images in the prompt with `@` as in Flow,
follow every output to the end, get Google Flow's own error text (and a screenshot) when something
fails, upload references in any mode, download several images at 4K at once, keep a local archive
of projects, and know which Google account and which projects are in use.

The full reference is `http://127.0.0.1:8001/docs.html` (the file `static/docs.html`): every
endpoint with its body, answer and errors, the WebSocket frames and Flow's error-code table. This
guide is the condensed contract you need to integrate from another codebase.

Everything below was verified against the running API on 2026-10-05.

---

> **Using Claude Code or another MCP agent?** Connect to `http://127.0.0.1:8001/mcp/` instead of calling these endpoints by hand - see
> `docs/MCP_GUIDE.md`. The MCP tools wrap everything below and classify every error for the agent.

## 1. Mental model

| Thing | What it is |
| --- | --- |
| **Server** | `python run.py` in the API folder → `http://127.0.0.1:8001` (localhost only). Config: `config.json` (`port`, `dataDir`, `autoLaunchBrowser`, `chromeProfilePath`). Never run it with `uvicorn --reload`. |
| **Chrome** | Launched automatically when the server starts. The profile in `user_data/` keeps the Google sign-in; a human signs in to Flow once, after that it runs unattended. |
| **Flow's own data** | The API reads Flow's own requests and answers (the same ones Flow's web page makes) for accounts, credits, project lists, media records, generation status and errors. It never reads pixels when the data exists. |
| **Generation tab / scan tab** | Two Chrome tabs. The generation tab does settings, prompt, Generate, uploads and references (one operation at a time). The scan tab reads projects, refreshes and downloads, so a scan never blocks a generation. |
| **Account** | The Google account signed in to Flow (`gaiaId`, `email`). Every project belongs to one account. The project list shows the current account's projects only. |
| **Warm-up** | What the API does at start and after an account switch: account → credits → project list → archived projects vs Flow. Wait for `ready` before trusting cached lists. |
| **Project** | Flow project (uuid `projectId`) with the API's own stable id (`PRJ-0001`). |
| **Generation** | One submission. Flow's answer to Generate gives one **media id per output**; the session (`gen_…`) follows exactly those ids. |
| **Media** | One image or video, identified by Flow's uuid (`mediaId`, also called `mediaName`). |
| **Local archive** | `dataDir/projects/<projectId>/manifest.json` + `media/` + `thumbs/`. Read it instead of asking Flow when you can. |
| **Envelope** | Every endpoint answers `{"success": true, …}` or `{"success": false, "error": "<why>", "screenshot": {url, path, tab, label, takenAt}}` with a 4xx/5xx status. Flow's own error text is passed through; failures other than 400/404 carry a screenshot of Flow at that moment (open `BASE + screenshot.url`). |

---

## 2. Start-up: wait until the API is current

```http
GET /api/warmup
→ { success, warmup: { state: "idle"|"running"|"ready"|"signed-out"|"failed",
     steps: [ {key:"browser"|"account"|"credits"|"projects"|"archives", status:"pending|running|done|failed|waiting|skipped", detail} ],
     summary: { projects:{total, added[], changed[], deleted[]}, archives:{checked, refreshed[], leftStale[]} },
     account: { email, gaiaId, credits, tier, … } } }
```

* `ready`: everything below is current. `signed-out`: a human must sign in to Flow in the Chrome
  window (the warm-up continues by itself afterwards). `failed`: read `error` and the failed step.
* `GET /api/status` gives the live page state: `browserRunning`, `location.area`
  (`project`/`home`/`other`/`offline`), `location.projectId`, `flowState` (mode, sub-mode, model,
  ratio, duration, quantity, prompt), `account`, `queueSize`.
* `GET /api/account` → `{signedIn, gaiaId, email, name, tier:"ULTRA", credits, creditsAt, renewsAt, …}`.
  Credits update by themselves from Flow's answers; `POST /api/account/refresh` asks Flow now.

---

## 3. The things you will actually do

### 3.1 Generate and get the files back (one call + poll)

```http
POST /api/generate-and-return
{
  "prompt": "A paper boat drifting on a calm pond, morning light",
  "projectId": "0396913d-0622-4e26-877f-48157020f1b0",            // optional: default is the open project
  "settings": { "mode": "video", "subMode": "frames", "modelName": "Veo 3.1 - Lite [Lower Priority]",
                "aspectRatio": "9:16", "quantity": "x1" },
  "references": [                                                  // optional: the final references wanted
    { "mediaName": "<existing media id>", "role": "start" },        // reuse media already in the project
    { "filename": "ref.png", "fileData": "data:image/png;base64,…", "role": "end" }     // or upload a new file
  ],
  "clientRequestId": "my-unique-key-123",       // idempotency: a retry with the same key returns the SAME job
  "callbackUrl": "http://localhost:9000/done",  // optional webhook: the finished job is POSTed there
  "waitForSlot": true                           // wait for a free slot (Flow runs at most 6 at once)
}
→ { success:true, accepted:true, jobId:"job_…", status:"queued" }
→ { success:true, accepted:false, valid:false, errors:{ "aspectRatio": "aspectRatio for video mode must be one of ['16:9', '9:16'] (got '1:1')." } }
```

```http
GET /api/generation-job?jobId=job_…
→ { success:true, job:{ jobId, status:"queued|preparing|generating|downloading|complete|failed", phase,
      projectId, generationId, mediaIds:[…],
      references:[{mediaName, deduped, uploaded, filename, sha256}],
      error, flowError,
      result:{ status, mediaIds, expectedCount, completedCount, failedCount, missingCount,
               errors:[ <Flow error, see §5> ],
               clips:[{ mediaName, mediaId, isVideo, localFile, downloadError,
                        clipUrl:"/api/clip?name=…&projectId=…", thumbUrl:"/api/media-image?…" }] } } }
```

* Poll every 3-5 s or listen for WebSocket `job` frames. Measured: a 4 s video on the free model
  ~30-60 s to finish plus a few seconds to download; an image ~20 s.
* `failed`: `job.error` is Google Flow's own message and `job.flowError` its code, name, category
  and filter reasons. A `complete` result can still have `failedCount > 0` with one entry per
  failed output in `result.errors`.
* References: frames mode uses `role:"start"`/`"end"`, ingredients and image mode use
  `role:"ingredient"` (`"add"` is accepted too). Only Omni 1.2 Flash in ingredients mode accepts
  **video** references. New files are uploaded once: the same bytes (sha256) are reused, not
  uploaded again. Flow's prompt box is cleared first (it keeps the previous generation's
  references), then the prompt is typed (its `@` references attach their images, §3.5) and the
  `references` are brought to exactly what you asked for.

### 3.2 Step by step (when you need control)

```http
POST /api/submit-generation-tracked
{ "prompt": "… @[Name.png](mediaId) …", "settings": {…}, "projectId": "…", "waitForSlot": true,
  "references": [{"mediaId": "…", "role": "start"}],     // optional: the final references wanted
  "keepReferences": false }                              // optional: true keeps what Flow's prompt box has, false clears it;
                                                         // default: cleared when the request has references or @ mentions
→ { success:true, generationId:"gen_…", status:"queued", mediaIds:["7fadac3a-…","96fd52de-…"], expectedCount:2, credits:25011 }
→ { success:false, error:"<Flow's message>", flowError:{code, name, message, category, httpStatus, …} }   // Flow refused at once

GET /api/generation-status?generationId=gen_…
→ { success:true, generation:{ generationId, status, progress, mode, prompt, projectId, mediaIds,
      expectedCount, completedCount, failedCount, missingCount,
      tiles:[{ mediaId, mediaName (set when complete), state:"queued|generating|complete|failed|canceled", statusCode, isVideo, progress }],
      errors:[ <Flow error> ], error, external, modelKey, elapsedSeconds, createdAt, completedAt } }
```

An image submission is answered only when the images are done; if Flow has not answered within
2 minutes the call still succeeds with `submitStatus:"sent"` and empty `mediaIds`, and the session
picks up its outputs by prompt when Flow reports them.

Session status: `submitted` → `queued` → `generating` → `complete` | `partial` | `failed` | `lost`
(Flow never reported the outputs, 3 minutes) | `timeout` (40 minutes). Status comes from Flow's own
status endpoint every 3 s, wherever the browser is; progress is Flow's own percentage when the
project is on screen.

Lower-level calls: `POST /api/set-settings` (verified against Flow, fails naming each field Flow
did not take), `POST /api/clear-prompt` (Flow's own "Clear prompt": text, frames and ingredients),
`POST /api/inject-prompt {prompt, projectId?, clear?}` (types the prompt with its `@` references,
verified against Flow's box), `POST /api/apply-references {references}` (exactly these frames /
ingredients), `GET /api/prompt-state` (what Flow's box holds), `POST /api/select-media`,
`POST /api/submit-generation` (press Generate as Flow is set up now; also tracked),
`POST /api/generate` (queued job with the same body as submit-generation-tracked; poll
`GET /api/status?jobId=`).

### 3.3 The full loop: image → 4K → upload → videos (one job)

```http
POST /api/pipeline/run
{ "imagePrompt": "…", "videoPrompt": "…", "projectId": "…",
  "imageModel": "Nano Banana 2.1", "aspectRatio": "9:16", "imageQuality": "4k",
  "videoModel": "Veo 3.1 - Lite [Lower Priority]", "videoCount": "x2", "seconds": "4s", "allowPaid": false }
→ { success:true, jobId:"pipe_…" }
GET /api/pipeline/pipe_…   → { job:{ status, step, steps:[…], result:{image, image4k, upload, videos[]}, error } }
```

### 3.4 Several 4K downloads at once

```http
POST /api/download-jobs
{ "projectId": "…", "mediaIds": ["75b7ce70-…", "343df9e4-…", "…"], "quality": "4k", "concurrency": 6 }
→ { success:true, batchId:"dlb_…", status:"running", counts:{queued, requesting, upscaling, saving, downloading, done, failed},
    items:[{ itemId, mediaId, title, quality, status:"queued|requesting|upscaling|saving|done|failed", phase,
             chosen:"4K Upscaled", path, filename, bytes, upscaledMediaId, error, flowError, screenshot, seconds }] }
GET /api/download-jobs?batchId=dlb_…     (or WebSocket "download" frames)
```

Images at `2k` / `4k` are upscaled by Flow in parallel (the scan tab is held only for the menu
click; Flow's answer carries the picture, matched by id). Measured: 6 fresh images at 4K in
~80 s, 4 upscaling at the same moment, each file 3072×5504. Other qualities (`original`, video
`720p` / `1080p`) are downloaded one after another. Files: `dataDir/downloads/<Title>_4K_<time>.jpg`.

### 3.5 Referencing images with "@" in the prompt

Write a reference inline: `@[Name.png]` (Flow's name for the image: its upload file name or its
caption) or `@[Name.png](<mediaId>)` (exact - two images can share a name). Each one is typed
through Flow's own "@" menu, so Flow attaches the image as it does for a person:

| Mode | What each `@` reference does |
| --- | --- |
| video · frames | 1st → start frame, 2nd → end frame, 3rd and later **replace the start frame**; the replaced image's chip stays in the text, marked invalid. An end frame is used only with a start frame (`endDisabled: true` otherwise) |
| video · ingredients | one more ingredient; Veo uses the first 3 (needs 8 s; the API picks 8 s when you did not ask for a duration) |
| image | one more reference image |

`"@"` opens Flow's menu only at the start of the prompt or after a space / line break; an `@`
inside a word (`mail@example.com`) is plain text; a lone `@` after a space is left out (Flow
deletes it). An unknown name fails the call with Flow's menu contents and a screenshot. The typed
result is verified (the words between the chips and the chips themselves); a mismatch fails
before anything is generated. `GET /api/prompt-state` shows Flow's box: `mentions[]` with
`valid`, `frames {start, end}` or `ingredients [{mediaId, disabled}]`.

```json
{"prompt": "Smooth camera move from @[Pond.png](e2daee0d-4df3-49fa-b5b3-c5cfdedaf84f) into @[Shore.png](871944ec-945e-4069-ba9e-93ada269d911), soft light",
 "settings": {"mode": "video", "subMode": "frames", "modelName": "Veo 3.1 - Lite [Lower Priority]", "aspectRatio": "9:16", "seconds": "4s", "quantity": "x1"}}
```

### 3.6 Projects and the local archive

```http
GET  /api/project-list                     → the current account's projects (instant): [{projectId, uid, name, owner, ownerEmail,
                                              archived, stale, newOnFlow, updatedAt, syncedAt, generationCount, thumbnailUrl}]
GET  /api/project-list?account=all         → every project ever seen, each with its owner
POST /api/sync-projects {"mode":"incremental"|"full"}   → read the account's project list from Flow (seconds, no scrolling)
POST /api/project-check {"projectId":"…"}  → asks Flow for the project's media; reads the new rows if Flow has newer media
GET  /api/media-gallery?projectId=…        → every media item of the project, from Flow (ids, type, prompt, model, state, error, signed url)
POST /api/project-refresh {"projectId":"…"}  → read only the new rows at the top
POST /api/project-scan {"projectId":"…"}   → read the whole project; rewrites manifest.json
POST /api/download-project {"projectId":"…"} → archive every file (background; GET /api/archive-status?projectId=)
GET  /api/archive-manifest?projectId=…&ifHash=<hash>   → {manifest, hash} or {unchanged:true}
GET  /api/project-gallery?projectId=…      → flat list from the archive: [{mediaName, type, source, generationUid, prompt, localFile, clipUrl, thumbUrl, sha256}]
GET  /api/clip?name=<mediaId>&projectId=…  → the file (fetched from Flow on first access, then from disk)
GET  /api/media-image?name=<mediaId>&thumbnail=true&projectId=…   → a thumbnail
```

`manifest.json`: `{ projectId, projectUid, name, archivedAt, updatedAt, generationCount,
generations:[{ uid, mode:"image"|"video"|"upload", prompt, model, aspectRatio, duration, created,
references:[{mediaId, slot}], tiles:[{ mediaName, isVideo, state, liked, errorMessage, mediaFile,
thumbFile, missing }] }] }`. `references[].mediaId` is the media a generation was made from.

---

## 4. Accounts

* The account comes from Flow itself on every page load. `GET /api/accounts` lists every account
  seen on this PC with its project count; `current` is the signed-in one.
* When the user signs in to Flow with another Google account, the API pushes
  `{"type":"account","data":{…, "switched":true, "previous":"<old gaia id>"}}`, hides the old
  account's projects from `/api/project-list` and runs the warm-up again. Re-read your project
  list on that frame.
* A project of another account cannot be opened by Flow: `POST /api/project-check` answers
  `ownedByOtherAccount:true` with the owner's email.

---

## 5. Errors from Google Flow

Every failed output carries Flow's own words:

```json
{"mediaId": "bfd39489-…", "code": 12, "name": "PUBLIC_ERROR_PROMINENT_PEOPLE_FILTER_FAILED",
 "message": "This prompt might violate our policies about generating prominent people. Please try a different prompt or send feedback.",
 "category": "policy", "kind": "video", "reasons": ["PROMINENT_PERSON"], "statusCode": 4,
 "title": "Failed", "disclaimer": "You have not been charged for this generation.", "notCharged": true}
```

* `category`: `policy` (rephrase the prompt), `quota` (usage limit: wait), `capacity` (Flow is
  busy: retry later), `timeout`, `failed` (generic).
* A refusal at submission (before any output exists) comes back from the submit call:
  `success:false`, `error` = Flow's message, `flowError` = `{code, name, message, category,
  httpStatus, rpc, notice}`.
* `GET /api/flow-errors` lists recent Flow errors with context; `GET /api/flow-errors?table=true`
  returns Flow's whole error table (68 codes); `GET /api/flow-traffic` shows the raw answers.
* Screenshots: a failed answer carries `screenshot.url` (Flow at the failure); failed generation
  sessions, uploads, download items and jobs carry `screenshot` too.
* "Flow sent no generation request within 35 s": the Generate click did not register. The API
  never presses Generate again by itself (a blind retry could start a duplicate paid generation).

---

## 6. Settings rules (checked by `/api/validate-settings` and every generate call)

| Field | Image mode | Video mode |
| --- | --- | --- |
| `mode` | `"image"` | `"video"` |
| `modelName` | `Nano Banana 2.1` · `Nano Banana 3` (since 2026-12-10) · `Nano Banana 2 Lite` · `Nano Banana Pro` (Flow: "Leaving Dec 22") (old names `Nano Banana 2` / `Imagen 4` are mapped to 2.1) | `Veo 3.1 - Lite [Lower Priority]` (a few credits per clip, though Flow's panel shows 0; the MCP allows it without `allow_paid`) · `Veo 3.1 - Lite` · `Veo 3.1 - Fast` · `Veo 3.1 - Quality` · `Omni 1.1 Flash` (the old name `Omni Flash` works too) |
| `aspectRatio` | `16:9` `4:3` `1:1` `3:4` `9:16` (every model) · `4:5` `2:3` `3:2` `5:4` `21:9` `4:1` `1:4` `8:1` `1:8` (Nano Banana 2.1 and Nano Banana 3 only) | `16:9` `9:16` |
| `quantity` | `x1`-`x4` | `x1`-`x4` |
| `subMode` | - | `frames` (start/end image) or `ingredients` |
| `seconds` | not allowed | frames + Veo: `4s 6s 8s` · ingredients + Veo: `8s` · Omni 1.2 Flash: `3s` to `15s`, 1 s apart (a slider on Flow since 2026-12-05; `8`, `"8"` and `"8s"` all work) |

On this plan every image model and `Veo 3.1 - Lite [Lower Priority]` cost nothing; other video
models use credits - use them only when the user explicitly wants to.
`POST /api/set-settings` answers with Flow's state, including `creditCost` (what Flow says
Generate will cost).

---

## 7. Uploads and downloads

* `POST /api/upload-media {filename, fileData, projectId?}` → `uploadId`; it completes when Flow's
  own upload answer names the file and its media id (`GET /api/upload-status?uploadId=` or WS
  `upload` frames; `complete` carries `mediaName`). Flow's refusal fails it with Flow's message.
  It works in every prompt-box mode without touching settings or references: `via` is
  `add menu` (image / ingredients), `start slot` / `end slot` (frames, nothing gets picked) or
  `@ menu` (frames with both slots filled; the prompt text is put back).
* Files come from Flow's signed URLs (fresh ones are asked from Flow when needed), so downloads
  are plain HTTP fetches. `POST /api/download-media {projectId, mediaName, quality}` downloads
  through Flow's Download menu at `original`, `720p`, `1080p`, `4k` …; priced entries are refused
  unless `allowPaid:true`. `GET /api/download-options` lists what Flow offers. Several at once:
  `POST /api/download-jobs` (§3.4).
* `POST /api/download-batch {projectId, uid}` uses Flow's row "Download" button for a whole row.

---

## 8. WebSocket (`ws://127.0.0.1:8001/`)

Frames are `{"type": "<t>", "data": {…}}`; clients never send.

| type | when | payload |
| --- | --- | --- |
| `status` | every ~4 s and after changes | same as `GET /api/status` |
| `warmup` | every warm-up step | same as `GET /api/warmup` |
| `account` | credits changed, account switched (`switched:true`) | the account |
| `generation` | any change of a generation session (also `external:true` ones started by hand in Chrome) | the session |
| `upload` | upload lifecycle | `{uploadId, filename, status, progress, mediaName, error, flowError, screenshot}` |
| `download` | any item of a download batch changed | the batch (same as `GET /api/download-jobs?batchId=`) |
| `job` | generate-and-return job changes | the job |
| `pipeline` | pipeline job changes | the job |
| `archive` / `progress` | archive, scan, refresh and restore progress | progress objects |
| `projects` | project covers saved | `{thumbnails}` |
| `activity` / `activity-start` | one per API request | request summary |
| `log` | engine log line | `{timestamp, level, message}` |

Late joiner: `GET /api/ws-history?limit=1000` replays the last frames.

---

## 9. Gotchas

1. **Sign-in is manual, once.** If the warm-up says `signed-out`, a human logs in to Flow in the Chrome window. Never automate Google login.
2. **Wait for the warm-up** (`ready`) before trusting `/api/project-list` after a start or an account switch.
3. **Pass `projectId`** on generate calls; the API opens the project. Without it the project on the generation tab is used.
4. **References persist** in Flow's prompt box. `generate-and-return` always clears them first; `submit-generation-tracked` and `generate` clear them when the request carries `references` or `@` mentions, otherwise they use what is attached (e.g. by `select-media`). `keepReferences` true / false forces either way; step-by-step callers use `/api/clear-prompt`.
5. **Concurrency:** one submission is prepared at a time (one prompt box); Flow runs at most 6 generations at once; `waitForSlot:true` queues instead of failing.
6. **After a batch or an upload finishes**, the API reads the project's new rows by itself (scan tab) and the archive and gallery show them within seconds.
7. **Restarts:** stop the server only when `GET /api/generations` shows nothing unfinished; in-memory sessions and jobs are lost on restart (the archive on disk is not).
8. **Never** `git init` in the API folder, run it with `--reload`, or delete `user_data/` (the sign-in).

---

## 10. Minimal client (Python)

```python
import json, time, urllib.request, urllib.error

BASE = "http://127.0.0.1:8001"

def api(path, method="GET", body=None, timeout=600):
    req = urllib.request.Request(BASE + path, method=method,
        data=json.dumps(body).encode() if body is not None else None,
        headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return json.loads(r.read())
    except urllib.error.HTTPError as e:            # the envelope survives on 4xx/5xx
        return json.loads(e.read())

def wait_ready():
    while True:
        w = api("/api/warmup")["warmup"]
        if w["state"] == "ready":
            return w["account"]
        if w["state"] in ("signed-out", "failed"):
            raise RuntimeError(f"warm-up {w['state']}: {w.get('error')}")
        time.sleep(3)

def generate(prompt, settings, project_id=None, references=None, key=None):
    r = api("/api/generate-and-return", "POST", {"prompt": prompt, "settings": settings, "projectId": project_id,
                                                 "references": references or [], "clientRequestId": key})
    if not r.get("accepted"):
        raise RuntimeError(f"rejected: {r.get('errors') or r.get('error')}")
    while True:
        job = api(f"/api/generation-job?jobId={r['jobId']}")["job"]
        if job["status"] == "complete":
            return job["result"]                        # result.clips[].clipUrl / localFile
        if job["status"] == "failed":
            fe = job.get("flowError") or {}
            raise RuntimeError(f"{job['error']} ({fe.get('name')}, {fe.get('category')})")   # Flow's own words
        time.sleep(4)

account = wait_ready()
projects = api("/api/project-list")["projects"]           # this account's projects
res = generate("A paper boat on a calm pond",
               {"mode": "video", "subMode": "frames", "modelName": "Veo 3.1 - Lite [Lower Priority]",
                "aspectRatio": "9:16", "quantity": "x1"},
               project_id=projects[0]["projectId"], key="demo-1")
video = urllib.request.urlopen(BASE + res["clips"][0]["clipUrl"]).read()
```

---

## 11. Checklist

- [ ] The user started the server in a terminal (`python run.py`); Chrome opened; Flow is signed in.
- [ ] `GET /api/warmup` → `ready` before using cached project lists.
- [ ] Every generate call passes `projectId` and `clientRequestId`; settings checked with `/api/validate-settings`; free models (image models) or the approved Veo 3.1 - Lite [Lower Priority] (a few credits) unless the user wants to spend more.
- [ ] Image references written as `@[Name](mediaId)` in the prompt, or passed as `references`.
- [ ] Failed answers: show `error` and open `screenshot.url` (Flow at the moment of the failure).
- [ ] Results read from `job.result.clips[]`; failures from `job.error` + `job.flowError` / `result.errors[]` (Flow's own messages).
- [ ] WebSocket used for live progress; HTTP polling no faster than every 3-5 s.
- [ ] The project list re-read after an `account` frame with `switched:true`.
- [ ] Full reference: `http://127.0.0.1:8001/docs.html`.
