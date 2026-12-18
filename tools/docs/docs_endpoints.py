"""Endpoint definitions for static/docs.html (tools/docs/build_docs.py turns
these into HTML). Each entry: (method, path, summary, details_html, request, response, errors)."""

E = []


def ep(group, method, path, summary, details="", request=None, response=None, errors=None, query=None):
    E.append({"group": group, "method": method, "path": path, "summary": summary, "details": details,
              "request": request, "response": response, "errors": errors or [], "query": query or []})


# ------------------------------------------------------------------ browser
G = "Browser and status"
ep(G, "POST", "/api/launch", "Start the automated Chrome and open Google Flow.",
   "Chrome starts by itself when the server starts (config <code>autoLaunchBrowser</code>). Use this after "
   "<code>/api/close</code>. The Chrome profile in <code>chromeProfilePath</code> keeps you signed in.",
   response='{"success": true, "message": "Browser successfully launched"}')
ep(G, "POST", "/api/close", "Close the automated Chrome.",
   response='{"success": true, "message": "Browser successfully closed"}')
ep(G, "GET", "/api/status", "Browser, page and queue status (or one queued job).",
   "Without <code>jobId</code>: the same object as the WebSocket <code>status</code> frame. With "
   "<code>?jobId=</code>: one job of the <code>/api/generate</code> queue.",
   query=[("jobId", "optional - a job id from POST /api/generate")],
   response='''{"success": true, "browserRunning": true, "activeUrl": "https://flow.google.com/project/…",
 "flowState": {"mode": "video", "subMode": "frames", "activeModel": "Veo 3.1 - Lite [Lower Priority]",
               "aspectRatio": "9:16", "seconds": "4s", "quantity": "x1", "promptText": "…", …},
 "location": {"area": "project", "projectId": "0396913d-…", "label": "project 0396913d…"},
 "queueSize": 0, "activeJob": null, "markedRegen": []}''')
ep(G, "GET", "/api/flow-location", "Where the generation tab and the scan tab are, and whether Flow's page is healthy.",
   response='{"success": true, "location": {...}, "health": {"state": "ok"}, "scanTab": {"open": true, "location": {...}}}')
ep(G, "POST", "/api/open-project", "Navigate the generation tab into a project (and switch it to batch view).",
   "Accepts a project id or a full project URL. A cold page that hangs on \"Loading…\" is retried, then opened "
   "by clicking its card on the home page.",
   request='{"projectId": "0396913d-0622-4e26-877f-48157020f1b0"}',
   response='{"success": true, "projectId": "0396913d-…", "url": "https://flow.google.com/project/…", "method": "url", "batchView": {"ok": true, "mode": "batch"}}',
   errors=[("400", "projectUrl or projectId is required"), ("502", "the project did not open (Flow's own reason)")])
ep(G, "GET", "/api/screenshot", "PNG of the generation tab, as it is now.")

# ------------------------------------------------------------------ account
G = "Account and warm-up"
ep(G, "GET", "/api/account", "The Google account signed in to Flow, with credits.",
   "Filled from Flow's own answers (its \"me\" and credits requests) as soon as a Flow page loads; the tier "
   "text comes from the page header. No clicks.",
   response='''{"success": true, "account": {"signedIn": true, "gaiaId": "100000000000000000001", "name": "Example User",
 "email": "user@example.com", "tier": "ULTRA", "tierCode": 2, "avatar": "https://…", "credits": 25011,
 "creditsText": "25,011 credits", "creditsAt": "2026-10-04T23:04:00Z", "renewsAt": "2026-11-04T12:06:52Z",
 "watermark": null, "creditsUrl": null, "upgradeUrl": null, "manageSubscriptionUrl": null, "switchAccountUrl": null,
 "confirmed": true, "knownAccounts": 1}}''')
ep(G, "POST", "/api/account/refresh", "Ask Flow for the credit balance now.",
   "One read request to Flow's credits endpoint. With <code>panel: true</code> it also opens Flow's account "
   "panel on the generation tab (about 2 s) for what only the panel shows: the plan links and the watermark "
   "setting.",
   request='{"panel": false}', response='{"success": true, "account": {...}, "panel": null}',
   errors=[("400", "Browser not active - launch it first.")])
ep(G, "GET", "/api/accounts", "Every Google account seen signed in to Flow on this PC.",
   response='''{"success": true, "current": "100000000000000000001", "confirmed": true, "unownedProjects": 0,
 "accounts": [{"gaiaId": "…", "email": "…", "name": "…", "credits": 25011, "projectCount": 258,
               "projectsKnown": 258, "projectsSyncedAt": "…", "projectsFullSyncAt": "…", "current": true}]}''')
ep(G, "GET", "/api/warmup", "State of the warm-up (start-up check of account, projects and archives).",
   "States: <code>idle</code>, <code>running</code>, <code>ready</code>, <code>signed-out</code>, "
   "<code>failed</code>. Steps: browser, account, credits, projects, archives - each with "
   "<code>status</code> (pending, running, done, failed, waiting, skipped) and a <code>detail</code> line.",
   response='''{"success": true, "warmup": {"state": "ready", "reason": "startup", "runId": 1,
 "startedAt": "…", "finishedAt": "…", "error": null,
 "steps": [{"key": "browser", "label": "Chrome and Google Flow", "status": "done", "detail": "Chrome is running"}, …],
 "summary": {"projects": {"mode": "incremental", "listed": 50, "total": 258, "added": [], "changed": [], "deleted": []},
             "archives": {"checked": 7, "stale": 1, "refreshed": [{"projectId": "…", "newOnFlow": 3, "newCount": 3}],
                          "leftStale": [], "failed": []}},
 "account": {...}}}''')
ep(G, "POST", "/api/warmup/run", "Run the warm-up again.",
   "Runs one at a time: a request while it runs queues one more run.", response='{"success": true, "warmup": {...}}')

# ------------------------------------------------------------------ projects
G = "Projects"
ep(G, "GET", "/api/project-list", "The cached project list (instant, no browser).",
   "By default only the projects of the Google account signed in to Flow now. Each row says whether the "
   "archive on this PC is behind Flow (<code>stale</code>, <code>newOnFlow</code>).",
   query=[("account", "current (default) · all · a gaia id")],
   response='''{"success": true, "account": {"gaiaId": "…", "email": "…", "projectsSyncedAt": "…"},
 "accountConfirmed": true, "otherAccountsProjects": 0,
 "projects": [{"projectId": "0396913d-…", "uid": "PRJ-0227", "name": "FlowPilot API tests", "isNamed": true,
   "owner": "100000000000000000001", "ownerEmail": "user@example.com", "exists": true, "deleted": false,
   "updatedAt": "2026-10-04T22:22:24Z", "syncedAt": "2026-10-04T23:35:14Z", "stale": false, "newOnFlow": 0,
   "flowMediaCount": 14, "checkedAt": "…", "archived": true, "generationCount": 9,
   "thumbnailUrl": "/api/project-thumbnail?projectId=…", "localThumbnail": "C:\\\\…\\\\0396913d-….png", …}]}''')
ep(G, "POST", "/api/sync-projects", "Bring the cached list in step with the account's project list on Flow.",
   "Reads Flow's own project-list endpoint page by page (no scrolling). <code>incremental</code> stops at the "
   "first project that has not changed since the last sync; <code>full</code> reads every page and marks this "
   "account's projects that are gone as deleted (never another account's). An account's first sync is always "
   "full, and an incremental sync becomes full once a day. Covers of new and changed projects are saved in "
   "the background. Falls back to the home-page sweep if the endpoint cannot be used.",
   request='{"mode": "incremental", "downloadThumbnails": true}',
   response='''{"success": true, "mode": "incremental", "source": "flow-endpoint", "account": {"gaiaId": "…", "email": "…"},
 "listed": 50, "complete": false, "pages": 1, "added": ["…"], "addedCount": 1, "changed": [], "deleted": [],
 "restored": [], "stale": [], "unchanged": 49, "thumbnails": {"queued": 1}, "durationMs": 4100, "projects": [...]}''',
   errors=[("409", "The signed-in Google account is not known yet - is Flow open and signed in?")])
ep(G, "GET", "/api/projects", "The account's whole project list, live from Flow.",
   response='{"success": true, "source": "flow-endpoint", "projects": [{"projectId": "…", "name": "…", "updatedAt": "…", "coverUrl": "…", "uid": "PRJ-0001", …}]}')
ep(G, "POST", "/api/project-check", "Is this project up to date? Refresh it if Flow has newer media.",
   "Reads the project's media list from Flow (one request, no page load) and compares the newest item with "
   "the last time this API read the project. When Flow has newer media, the new rows at the top of the grid "
   "are read (scan tab). More than 60 new items: <code>fullRescanSuggested</code> instead (run "
   "<code>/api/project-scan</code>). The dashboard calls this when a project page opens.",
   request='{"projectId": "0396913d-…", "refresh": true, "autoDownload": false}',
   response='''{"success": true, "projectId": "…", "flowMediaCount": 14, "newOnFlow": 2, "newest": "2026-10-04T23:35:10Z",
 "syncedAt": "…", "stale": false, "everRead": true, "archived": true, "refreshed": true, "newCount": 2, "fullRescanSuggested": false,
 "ownedByOtherAccount": false}''',
   errors=[("400", "projectId is required"), ("502", "Flow did not return the project's contents")])
ep(G, "POST", "/api/create-project", "Create one project; the generation tab ends up inside it.",
   "Single-flight: a second request while one runs gets 409 instead of a duplicate project.",
   response='{"success": true, "projectId": "…", "url": "https://flow.google.com/project/…", "stayedInProject": true}',
   errors=[("409", "A project is already being created")])
ep(G, "POST", "/api/rename-project", "Rename a project (runs on the scan tab).",
   request='{"projectId": "…", "name": "My project"}', response='{"success": true, "projectId": "…", "name": "My project", "verified": true}')
ep(G, "POST", "/api/delete-project", "Delete a project permanently (runs on the scan tab).",
   request='{"projectId": "…", "confirm": true}', response='{"success": true, "projectId": "…", "verified": true}',
   errors=[("400", "Refusing to delete without confirmation")])
ep(G, "GET", "/api/project-thumbnail", "A project's saved cover image.", query=[("projectId", "required")])
ep(G, "POST", "/api/download-project-thumbnails", "Save every project's cover again (background job).",
   "<code>refresh: true</code> re-reads the whole project list from Flow first; <code>force: true</code> "
   "replaces covers already on disk. Progress: WebSocket <code>thumbnails</code> frames.",
   request='{"refresh": false, "force": false}', response='{"success": true, "jobId": "thumbs_…", "status": {...}}')
ep(G, "GET", "/api/thumbnails-status", "The last cover job.")
ep(G, "GET", "/api/project-registry", "Every project record the API holds (all accounts).")

# ------------------------------------------------------------------ generation
G = "Settings and generation"
ep(G, "POST", "/api/validate-settings", "Check a settings request against Flow's rules (no browser).",
   request='{"mode": "video", "subMode": "frames", "modelName": "Veo 3.1 - Lite [Lower Priority]", "aspectRatio": "9:16", "seconds": "4s", "quantity": "x1"}',
   response='{"success": true, "valid": true, "errors": {}, "normalized": {...}}')
ep(G, "POST", "/api/set-settings", "Set Flow's prompt-box settings and verify them.",
   "Reads Flow's settings panel, changes only what differs, reads it again and compares every field. If Flow "
   "still shows something else after one retry, the call fails and names each field. "
   "Fields: <code>mode</code> (image|video), <code>subMode</code> (frames|ingredients), <code>modelName</code> "
   "(Flow's name; an older or looser one such as <code>Omni Flash</code> becomes Flow's <code>Omni 1.1 Flash</code>), "
   "<code>aspectRatio</code>, <code>seconds</code> (video: <code>8</code>, <code>\"8\"</code> or <code>\"8s\"</code>), "
   "<code>quantity</code> (x1-x4). When the model and sub-mode do not allow Flow's current duration and none "
   "was asked for, the allowed one is chosen (Veo ingredients need 8 s; with 4 s Flow disables every ingredient).",
   request='{"mode": "image", "modelName": "Nano Banana 2.1", "aspectRatio": "9:16", "quantity": "x2"}',
   response='{"success": true, "changed": true, "state": {"mode": "image", "activeModel": "Nano Banana 2.1", "aspectRatio": "9:16", "quantity": "x2", "creditCost": 0, …}}',
   errors=[("500", "Aspect ratio '1:1' is not available in video mode (allowed: 16:9, 9:16)."),
           ("500", "Google Flow did not take these settings: quantity: wanted x2, Flow shows x1 - with a screenshot"),
           ("500", "Google Flow did not take these settings: model: wanted …, Flow shows … (model '…' not offered (has: …)) - with a screenshot")])
ep(G, "POST", "/api/scan-flow-settings", "Read Flow's current settings from its settings panel.",
   response='{"success": true, "flowState": {...}}')
ep(G, "POST", "/api/inject-prompt", "Type a prompt into Flow's prompt box, with @ image references (no Generate).",
   "Mentions <code>@[Name.png]</code> / <code>@[Name.png](mediaId)</code> are picked through Flow's own \"@\" menu "
   "(see <a href=\"#mentions\">@ references</a>). The result is checked against Flow's box: the words between the "
   "chips and the chips themselves must be what was asked for. <code>clear: true</code> first empties the prompt "
   "box and takes off every frame / ingredient (Flow's own \"Clear prompt\"); <code>projectId</code> opens that "
   "project first.",
   request='{"prompt": "From @[Start shot.png](e2daee0d-…) to @[End shot.png], soft light", "projectId": "0396913d-…", "clear": true}',
   response='''{"success": true, "verifiedText": "From Start shot.png to End shot.png, soft light",
 "mentions": [{"mediaId": "e2daee0d-…", "name": "Start shot.png", "valid": true, "via": "enter"}, …],
 "promptState": {"text": "…", "segments": ["From", "to", ", soft light"], "mentions": [...],
                 "frames": {"start": "e2daee0d-…", "end": "871944ec-…", "startDisabled": false, "endDisabled": false},
                 "ingredients": [], "loading": 0}}''',
   errors=[("409", "Flow's prompt box is only inside a project - pass projectId or open one first"),
           ("422", "No image called \"x.png\" in this project's @ menu (it shows: …) - with a screenshot"),
           ("422", "Flow's prompt box does not read as the prompt: … - with a screenshot")])
ep(G, "POST", "/api/submit-generation-tracked", "Settings → prompt → Generate, tracked to the end.",
   "The main way to start a generation: settings → the prompt box → the prompt, its <a href=\"#mentions\">@ "
   "references</a> picked through Flow's own \"@\" menu → the <code>references</code> you ask for → Generate. "
   "Waits for a free slot (Flow runs at most 6 at once). Flow's answer to Generate decides: accepted → "
   "<code>generationId</code> and one media id per output; refused → <code>success:false</code> with Flow's message "
   "and <code>flowError</code>. <code>references</code> is the final state wanted: "
   "<code>[{mediaId, role: start|end|ingredient}]</code> or <code>{start, end, ingredients: [...]}</code>. "
   "Flow keeps the previous generation's frames / ingredients: a request that carries <code>references</code> "
   "or @ references starts from a clean prompt box; a request with neither uses what is attached now (e.g. by "
   "<code>/api/select-media</code>). <code>keepReferences: true</code> always keeps, <code>false</code> always clears.",
   request='''{"prompt": "A paper boat drifting from @[Pond.png](e2daee0d-…) towards @[Shore.png](871944ec-…)",
 "settings": {"mode": "video", "subMode": "frames", "modelName": "Veo 3.1 - Lite [Lower Priority]", "aspectRatio": "9:16", "quantity": "x2"},
 "references": null, "keepReferences": false,
 "projectId": "0396913d-…", "waitForSlot": true, "slotTimeoutSeconds": 600}''',
   response='{"success": true, "generationId": "gen_1791155477588_499", "status": "queued", "projectId": "…", "mediaIds": ["7fadac3a-…", "96fd52de-…"], "expectedCount": 2, "credits": 25011}',
   errors=[("409", "Timed out waiting for a free generation slot"), ("422", "Settings were not applied: …"),
           ("422", "Could not type the prompt: … / References were not attached: …"),
           ("502", "Flow refused: message in error, details in flowError")])
ep(G, "POST", "/api/submit-generation", "Press Generate with whatever Flow shows now.",
   "For callers that set things up step by step (set-settings, inject-prompt, select-media). The submission is "
   "tracked like any other.",
   response='{"success": true, "generationId": "gen_…", "mediaIds": ["…"], "credits": 25011, "details": "batchexecute:YhhmEf"}',
   errors=[("502", "Flow refused (flowError) or no request left the page")])
ep(G, "POST", "/api/generate", "Queue a generation (settings → prompt → Generate) in the background.",
   "Returns a job id at once. Poll <code>GET /api/status?jobId=</code>: <code>completed</code> means Flow "
   "accepted it and the job carries <code>generationId</code> and <code>mediaIds</code>; <code>failed</code> "
   "carries Flow's message and <code>flowError</code>. Launches Chrome when it is closed.",
   request='{"prompt": "… @[Name.png] …", "settings": {...}, "projectId": "…", "references": null, "keepReferences": false}',
   response='{"success": true, "jobId": "job_1791156849428_539", "status": "pending"}')
ep(G, "GET", "/api/generations", "Every generation session, newest first.", response='{"success": true, "generations": [ <session>, … ]}')
ep(G, "GET", "/api/generation-status", "One generation session.", query=[("generationId", "required")],
   response='''{"success": true, "generation": {"generationId": "gen_…", "status": "failed", "progress": 100, "mode": "video",
 "prompt": "…", "projectId": "…", "mediaIds": ["bfd39489-…"], "expectedCount": 1, "completedCount": 0, "failedCount": 1,
 "tiles": [{"mediaId": "bfd39489-…", "mediaName": null, "state": "failed", "statusCode": 4, "isVideo": true, "progress": 100,
            "errorMessage": "This prompt might violate our policies about generating prominent people. …"}],
 "errors": [{"mediaId": "bfd39489-…", "code": 12, "name": "PUBLIC_ERROR_PROMINENT_PEOPLE_FILTER_FAILED",
             "message": "This prompt might violate our policies about generating prominent people. Please try a different prompt or send feedback.",
             "category": "policy", "kind": "video", "reasons": ["PROMINENT_PERSON"], "statusCode": 4,
             "title": "Failed", "disclaimer": "You have not been charged for this generation.", "notCharged": true}],
 "error": "This prompt might violate …", "external": false, "modelKey": "veo_3_1_t2v_lite_4s_low_priority",
 "elapsedSeconds": 21, "createdAt": "…", "updatedAt": "…", "completedAt": "…"}}''',
   errors=[("404", "Generation with ID '…' not found.")])
ep(G, "GET", "/api/generation-slots", "How many generations run on Flow now.", response='{"success": true, "inFlight": 1, "max": 6, "free": 5}')
ep(G, "POST", "/api/view-settings", "Switch the project grid between batch and grid view.",
   request='{"viewMode": "batch"}', response='{"success": true, "mode": "batch", "switched": false}')
ep(G, "POST", "/api/ensure-batch-view", "Force batch view (the scanners read batch view).", response='{"success": true, "mode": "batch", "switched": false}')

# ------------------------------------------------------------------ integration
G = "Generate and return"
ep(G, "POST", "/api/generate-and-return", "One call: references → settings → Generate → track → download → deliver.",
   "Runs in the background and returns a job id. References are uploaded first (a content hash already in the "
   "project's gallery index is reused instead of uploading again), attached after the settings (the sub-mode "
   "decides the slot), and old references are cleared. Pass <code>clientRequestId</code> to make retries safe "
   "(the same id returns the original job) and <code>callbackUrl</code> to get the finished job POSTed to you.",
   request='''{"prompt": "The colours slowly swirl and blend together", "projectId": "0396913d-…",
 "settings": {"mode": "video", "subMode": "frames", "modelName": "Veo 3.1 - Lite [Lower Priority]", "aspectRatio": "16:9", "quantity": "x1"},
 "references": [{"filename": "start.png", "fileData": "<base64>", "role": "start"}],
 "clientRequestId": "my-run-42", "callbackUrl": "http://localhost:9000/flowpilot-done", "waitForSlot": true}''',
   response='{"success": true, "accepted": true, "jobId": "job_1791156897634_45", "status": "queued"}',
   errors=[("200", "accepted:false, valid:false, errors:{field: message} when the settings are invalid")])
ep(G, "GET", "/api/generation-job", "A generate-and-return job.", query=[("jobId", "required")],
   response='''{"success": true, "job": {"jobId": "job_…", "status": "complete", "phase": "Complete", "projectId": "…",
 "generationId": "gen_…", "mediaIds": ["7136e8b6-…"], "references": [{"mediaName": "0fc76eae-…", "uploaded": true, "deduped": false, "sha256": "…"}],
 "error": null, "flowError": null,
 "result": {"status": "complete", "expectedCount": 1, "completedCount": 1, "failedCount": 0, "errors": [],
            "clips": [{"mediaName": "7136e8b6-…", "isVideo": true, "localFile": "C:\\\\…\\\\media\\\\7136e8b6-….mp4",
                       "clipUrl": "/api/clip?name=…&projectId=…", "thumbUrl": "/api/media-image?…"}]}}}''')
ep(G, "POST", "/api/pipeline/run", "The end-to-end test pipeline: image → 4K download → upload → videos.",
   request='{"imagePrompt": "…", "videoPrompt": "…", "projectId": "…", "imageModel": "Nano Banana 2.1", "aspectRatio": "9:16", "imageQuality": "4k", "videoModel": "Veo 3.1 - Lite [Lower Priority]", "videoCount": "x2", "seconds": "4s"}',
   response='{"success": true, "jobId": "pipe_…", "job": {...}}')
ep(G, "GET", "/api/pipeline/{jobId}", "One pipeline job (steps, result, error).")
ep(G, "GET", "/api/pipeline", "Every pipeline job.")
ep(G, "GET", "/api/download-file", "A file from dataDir/downloads by name (the pipeline's 4K image).", query=[("name", "file name, no path")])

# ------------------------------------------------------------------ uploads
G = "Uploads and references"
ep(G, "POST", "/api/upload-media", "Upload an image into a project (tracked), in any prompt-box mode.",
   "Works whatever Flow's prompt box is set to, without changing the settings or the attached references: image "
   "and ingredients modes use Flow's \"+\" menu, frames mode an empty Start / End slot's picker (nothing is "
   "picked), frames mode with both slots filled the prompt's \"@\" menu (the prompt text is put back exactly). "
   "An empty, brand-new project works too. <code>via</code> says which one was used; <code>started</code> how Flow "
   "showed it took the file. The upload completes when Flow's own upload answer names the file and its media id; "
   "Flow's refusal fails it with Flow's message. <code>projectId</code> opens that project first.",
   request='{"filename": "start.png", "fileData": "<base64 or data URL>", "projectId": "0396913d-…"}',
   response='{"success": true, "uploadId": "up_1791156345222_794", "filePath": "C:\\\\…\\\\uploads\\\\start.png", "filename": "start.png", "projectId": "0396913d-…", "via": "start slot", "started": "picker"}',
   errors=[("400", "Open a Flow project first … or pass projectId"), ("500", "Flow's message, with a screenshot")])
ep(G, "POST", "/api/upload-media-local", "Upload a file that is already on this PC.", request='{"filePath": "C:\\\\images\\\\start.png", "projectId": "optional"}')
ep(G, "GET", "/api/upload-status", "One upload.", query=[("uploadId", "required")],
   response='{"success": true, "upload": {"uploadId": "up_…", "filename": "start.png", "status": "complete", "progress": 100, "mediaName": "e163b840-…", "projectId": "…", "error": null, "flowError": null}}')
ep(G, "GET", "/api/uploads", "Every upload session, newest first.")
ep(G, "POST", "/api/select-media", "Attach a media item to the prompt box.",
   "<code>targetMode</code>: <code>start</code> / <code>end</code> (frames mode) or <code>add</code> "
   "(ingredient / image reference). Videos can only be attached with Omni 1.1 Flash in ingredients mode.",
   request='{"name": "e163b840-…", "targetMode": "start", "src": "e163b840-…", "label": "start.png"}', response='{"success": true}')
ep(G, "GET", "/api/prompt-state", "What Flow's prompt box holds now: text, @ chips, frames or ingredients.",
   "<code>mentions</code> are the @ chips in order, with Flow's own <code>valid</code> marking (a replaced start "
   "frame's chip turns invalid). <code>frames</code> (frames mode) or <code>ingredients</code> (image / ingredients "
   "mode, each with Flow's <code>disabled</code> flag - over the model's cap, or a duration that does not allow "
   "ingredients). <code>segments</code>: the typed words between the chips.",
   response='''{"success": true, "text": "A slow pan from Avatar (2).png to Avatar (3).png end.",
 "segments": ["A slow pan from", "to", "end."],
 "mentions": [{"mediaId": "51b626a2-…", "name": "Avatar (2).png", "valid": true}, {"mediaId": "5fddf477-…", "name": "Avatar (3).png", "valid": true}],
 "frames": {"start": "51b626a2-…", "end": "5fddf477-…", "startDisabled": false, "endDisabled": false}, "ingredients": [], "loading": 0}''')
ep(G, "POST", "/api/apply-references", "Attach exactly these frames / ingredients, through Flow's pickers.",
   "Only the roles given are touched; the prompt text stays. Frames mode: a filled slot is emptied (Flow's own "
   "remove) and the wanted image picked. Ingredients / image mode: missing ones are added, others taken off.",
   request='{"references": {"start": "e2daee0d-…", "end": "871944ec-…"}}',
   response='{"success": true, "changed": ["start", "end"], "promptState": {...}}',
   errors=[("422", "Start / end frames need video frames mode - Flow's prompt box shows ingredients.")])
ep(G, "POST", "/api/clear-prompt", "Flow's own \"Clear prompt\": empty text, no frames, no ingredients.",
   response='{"success": true, "via": "clear button"}')
ep(G, "GET", "/api/references", "References attached to the prompt box now.", response='{"success": true, "references": [{"index": 0, "mediaName": "6b81cc26-…", "src": "https://flow-content.google/image/…"}]}')
ep(G, "POST", "/api/remove-reference", "Detach one reference.", request='{"mediaName": "…", "index": 0}')
ep(G, "POST", "/api/clear-references", "Detach every reference (they persist between generations).", response='{"success": true, "removed": 1}')

# ------------------------------------------------------------------ content
G = "Project content"
ep(G, "GET", "/api/media-gallery", "Every media item of a project, from Flow's own project contents.",
   "One request to Flow (no scrolling): generated images and videos, uploads, failed outputs with Flow's "
   "error, model, prompt, creation time and a signed URL when Flow gave one. <code>title</code> is Flow's name "
   "for the item (an upload's file name, a generation's caption) - the name <code>@[Name]</code> references use. "
   "<code>source</code>: generated, upload, or upscale (the 2K / 4K copy Flow keeps after an upscale; "
   "<code>upscaleOf</code> names the original). <code>referenceMediaIds</code>: the images a generation was made "
   "from (slot 1 start frame / image reference, 2 end frame, 4 ingredient).",
   query=[("projectId", "default: the project on the generation tab")],
   response='''{"success": true, "projectId": "…", "count": 14, "media": [{"mediaId": "…", "title": "Lighthouse at dawn", "type": "image",
 "source": "generated", "upscaleOf": null, "state": "complete", "prompt": "…", "modelKey": null, "createdAt": "…", "workflowId": "…",
 "referenceMediaIds": [{"slot": 1, "mediaId": "…"}], "error": null, "url": "https://flow-content.google/image/…?Expires=…", "thumbUrl": "/api/media-image?…"}]}''')
ep(G, "POST", "/api/project-refresh", "Read only the new rows at the top of a project (scan tab).",
   "Stops at the first row the API already knows. Downloads the new media unless <code>autoDownload:false</code>. "
   "Finished batches and uploads trigger this by themselves.",
   request='{"projectId": "…", "autoDownload": true}',
   response='{"success": true, "projectId": "…", "newGenerations": [...], "newCount": 2, "reachedBoundary": true, "downloaded": {...}, "jobId": "refresh-…"}',
   errors=[("409", "A refresh of this project is already running.")])
ep(G, "POST", "/api/project-scan", "Read the whole project (scan tab) and rebuild its manifest.",
   "Every row gets a stable id (<code>GEN-00042</code>). Thumbnails are saved in the background. Progress: "
   "<code>progress</code> frames with kind <code>scan</code>.",
   request='{"projectId": "…", "inject": false, "thumbnails": true}',
   response='{"success": true, "projectId": "…", "project": {...}, "generations": [...], "complete": true, "restored": {...}, "thumbnails": "started", "jobId": "scan-…"}')
ep(G, "GET", "/api/gallery", "The project's grid rows as Flow shows them (scan tab).", query=[("projectId", "default: the open project")])
ep(G, "GET", "/api/media-items", "The grid tiles of the open project (generation tab).",
   query=[("full", "true (default) sweeps the whole grid; false reads only what is on screen")])
ep(G, "POST", "/api/inject-ids", "Stamp the stored GEN ids onto Flow's page as badges.", response='{"success": true, "stamped": 12}')
ep(G, "GET", "/api/generation-registry", "Stored generations of a project (registry).", query=[("projectId", "required")])
ep(G, "GET", "/api/project-gallery", "The project's gallery from the local archive (no browser).",
   "Every media item with its local file, type, generation id, prompt, liked flag and content hash.",
   query=[("projectId", "default: the open project")],
   errors=[("404", "Project not archived yet - run /api/gallery-sync or /api/download-project first.")])
ep(G, "POST", "/api/gallery-sync", "Archive the whole project and index image hashes (background).", request='{"projectId": "…"}')

# ------------------------------------------------------------------ bytes
G = "Media files and downloads"
ep(G, "GET", "/api/media-image", "Image or thumbnail bytes (local first).",
   "Order: the archived thumbnail on disk, an in-memory cache, Flow's thumbnail URL, the signed picture URL "
   "(asked from Flow's GetMedia endpoint when not known). Header <code>X-Source</code>: local or flow.",
   query=[("name", "media id"), ("projectId", "recommended"), ("thumbnail", "true for a thumbnail"), ("size", "e.g. s512")])
ep(G, "GET", "/api/clip", "A video or image file from the PC, fetched from Flow on first access.",
   "Fetch order: signed URL (fresh one from Flow's GetMedia when needed), then the scan tab (hover, then Flow's "
   "Download menu). Supports HTTP range requests. Header <code>X-Media-Source</code> says where it came from.",
   query=[("name", "media id"), ("projectId", "required")])
ep(G, "POST", "/api/download-clip", "Copy one clip to the PC and mark it downloaded.", request='{"mediaName": "…", "projectId": "…"}')
ep(G, "POST", "/api/download-image", "Save an image to disk.", request='{"mediaName": "…", "filename": "optional", "downloadDir": "optional"}')
ep(G, "GET", "/api/download-options", "The download qualities Flow offers for one media item.", query=[("projectId", ""), ("mediaName", "")])
ep(G, "POST", "/api/download-media", "Download one item at a chosen quality through Flow's Download menu.",
   "Qualities: <code>original</code>, <code>720p</code>, <code>1080p</code>, <code>4k</code>, <code>8k</code>, "
   "or any word of Flow's menu entry (for images e.g. <code>2k</code>). A paid option is never chosen unless "
   "<code>allowPaid: true</code>. Files land in dataDir/downloads with real names; <code>original</code> also "
   "lands in the project archive. <code>GET /api/download-options</code> lists what Flow offers. An image at "
   "<code>2k</code> / <code>4k</code> is taken straight from Flow's upscale answer (as in <code>/api/download-jobs</code>).",
   request='{"projectId": "…", "mediaName": "…", "quality": "1080p", "allowPaid": false, "filename": "optional"}')
ep(G, "POST", "/api/download-batch", "Download a whole row with Flow's batch Download button.", request='{"projectId": "…", "uid": "GEN-00042"}')
ep(G, "POST", "/api/download-jobs", "Several downloads at once, each one followed to the end.",
   "Images at 2K / 4K run in parallel: the scan tab is held only for the few seconds of the menu click "
   "(<em>Download → 4K Upscaled</em>), then Flow upscales on its side and its answer carries the picture, "
   "matched to the image by its id. Up to <code>concurrency</code> (1-8, default 6) run at the same time. Other "
   "qualities (an image's original, videos) are downloaded one after another. Each item: "
   "<code>queued → requesting → upscaling → saving → done | failed</code>, with timings, the file, Flow's error and "
   "a screenshot when it failed. WebSocket frames: <code>download</code> (the whole batch).",
   request='{"projectId": "0396913d-…", "mediaIds": ["75b7ce70-…", "343df9e4-…", "…"], "quality": "4k", "concurrency": 6}',
   response='''{"success": true, "batchId": "dlb_1791173955306_532", "projectId": "…", "quality": "4k", "concurrency": 6, "status": "running",
 "counts": {"queued": 4, "requesting": 1, "upscaling": 1, "saving": 0, "downloading": 0, "done": 0, "failed": 0},
 "items": [{"itemId": "dl_…_0", "mediaId": "75b7ce70-…", "title": "Lighthouse at dawn", "quality": "4k", "status": "done",
            "phase": "Saved", "chosen": "4K Upscaled", "path": "C:\\\\…\\\\downloads\\\\Lighthouse_at_dawn_4K_20261005091947.jpg",
            "filename": "Lighthouse_at_dawn_4K_20261005091947.jpg", "bytes": 9551991, "upscaledMediaId": "44ee6d0b-…",
            "error": null, "flowError": null, "screenshot": null, "seconds": 34.3, …}, …]}''',
   errors=[("400", "projectId and mediaIds are required / quality must be one of …")])
ep(G, "GET", "/api/download-jobs", "Download batches and their items (all, or one).", query=[("batchId", "optional")])
ep(G, "POST", "/api/download-liked-video", "Download one clip by media id.", request='{"tileId": "<media id>", "resolution": "720p"}')
ep(G, "POST", "/api/download-all-liked-videos", "Find every liked clip of the open project (scan tab) and download them.",
   request='{"resolution": "720p", "downloadDir": "optional"}')

# ------------------------------------------------------------------ archive
G = "Archive on this PC"
ep(G, "POST", "/api/download-project", "Archive a project: every file, thumbnail and the manifest (background).",
   "Progress: WebSocket <code>archive</code> frames and <code>GET /api/archive-status</code>.",
   request='{"projectId": "…", "likedOnly": false}', response='{"success": true, "started": true, "projectId": "…", "status": {...}}')
ep(G, "GET", "/api/archive-status", "Progress of the last archive of a project.", query=[("projectId", "required")])
ep(G, "GET", "/api/archives", "Every archived project with file counts.")
ep(G, "GET", "/api/archive-manifest", "A project's manifest.json.",
   "Pass <code>ifHash</code> from an earlier call to get <code>{unchanged:true}</code> when nothing changed.",
   query=[("projectId", "required"), ("ifHash", "optional")])
ep(G, "GET", "/api/project-local-status", "What this PC holds for a project (no browser).", query=[("projectId", "required"), ("verify", "re-check every file now")])
ep(G, "POST", "/api/restore-missing", "Download again the files the manifest says are missing.", request='{"projectId": "…"}')

# ------------------------------------------------------------------ diagnostics
G = "Diagnostics"
ep(G, "GET", "/api/flow-errors", "Errors Google Flow reported recently, with its own code, name and message.",
   query=[("limit", "default 50"), ("table", "true: Flow's whole error-code table")],
   response='{"success": true, "errors": [{"rpc": "jwpduf", "code": 12, "name": "PUBLIC_ERROR_PROMINENT_PEOPLE_FILTER_FAILED", "message": "…", "httpStatus": 200, "status": 4, "context": {"mediaId": "…", "projectId": "…", "prompt": "…"}}]}')
ep(G, "GET", "/api/flow-traffic", "Flow's own generation requests and answers as the browser saw them.",
   query=[("limit", "default 30"), ("path", "filter, e.g. batchexecute:YhhmEf"), ("since", "sequence number")])
ep(G, "GET", "/api/processes", "Everything running now (requests, generations, uploads, archives, jobs, warm-up).")
ep(G, "GET", "/api/activity", "Recent API activity events (one per request).", query=[("limit", "default 200")])
ep(G, "GET", "/api/ws-history", "The last WebSocket frames (all types except status and log).", query=[("limit", ""), ("type", "")])
ep(G, "GET", "/api/inspect/project", "Every record the API holds for a project.", query=[("projectId", "required")])
ep(G, "GET", "/api/inspect/generation", "Every record the API holds for one generation.", query=[("projectId", ""), ("uid", "GEN id")])
ep(G, "GET", "/api/debug", "Failure screenshots taken by the engine.")
ep(G, "GET", "/api/scan-ui-structure", "Dump of the interactive elements on the generation tab.")
ep(G, "GET", "/api/debug-dom", "outerHTML of the nodes matching a selector.", query=[("selector", "CSS selector"), ("tab", "gen|scan")])
ep(G, "POST", "/api/debug-eval", "Evaluate JavaScript on a tab (development only).", request='{"tab": "gen", "js": "() => document.title"}')
ep(G, "POST", "/api/debug-act", "Run real input on a tab, step by step (development only).",
   "How Flow's UI is probed when it changes: Angular overlays and Flow's \"@\" menu react only to genuine "
   "pointer and keyboard events. Steps: <code>click</code> / <code>hover</code> (a script returning an element), "
   "<code>type</code>, <code>press</code>, <code>wait</code> (ms), <code>eval</code>, <code>shot</code> (a "
   "screenshot under /debug/screenshots), <code>upload</code> + <code>files</code> (answer the file chooser).",
   request='{"tab": "gen", "steps": [{"click": "() => document.querySelector(\'flow-prompt-box .ProseMirror\')"}, {"type": " @"}, {"wait": 1200}, {"shot": "menu"}, {"press": "Escape"}]}',
   response='{"success": true, "steps": [{"step": {...}, "ok": true}, …, {"step": {"shot": "menu"}, "ok": true, "url": "/debug/screenshots/act_menu_….png"}]}')
ep(G, "POST", "/api/debug-capture", "Record Flow's data traffic while reloading the page.")
ep(G, "POST", "/api/debug-media-probe", "Show how Flow delivers one media item.")
ep(G, "GET", "/api/paths", "Where the API reads and writes.")
ep(G, "POST", "/api/open-path", "Open a folder or reveal a file inside the data directory (Windows).", request='{"path": "C:\\\\…"}')
ep(G, "POST", "/api/reset-local-data", "Delete everything under dataDir (archives, registry, thumbnails, downloads). Keeps the Chrome profile.",
   request='{"confirm": true}', errors=[("400", "Refusing to delete without confirmation")])

# ------------------------------------------------------------------ compat
G = "Ad-production kits (MCP flow_kit)"
ep(G, "GET", "/kits/", "HTML list of the ad-production kits on this PC (one kit = one ad; created by the MCP tool flow_kit).")
ep(G, "GET", "/kits/{slug}", "The kit's review page: every sheet, start frame and video with Approve / Redo buttons and a note box. "
   "Marks are stored server-side (state.json in the kit folder), so the agent reads them with flow_kit(action='status'); nothing to paste.")
ep(G, "GET", "/api/kits", "The kits as JSON.", response='{"success": true, "kits": [{"slug": "example", "title": "…", "project8": "0396913d", "updated": "…", "path": "…"}]}')
ep(G, "GET", "/api/kits/{slug}/state", "Everything the review page shows: clips with VO, rendered prompts, outputs per attempt, stage states and marks.")
ep(G, "POST", "/api/kits/{slug}/marks", "Approve or redo one id of a stage (with an optional note and the chosen output), or approve every unmarked generated id of a stage.",
   request='{"stage": "frame", "id": "B07", "mark": "redo", "note": "make him older"}  |  {"approve_unmarked": "frame"}',
   response='{"success": true, "mark": {"mark": "redo", "note": "…", "at": "…", "attempt": 2}, "state": {"state": "redo", …}, "counts": {…}}')
ep(G, "GET", "/api/kits/{slug}/media/{mediaId}", "The local file of one of the kit's outputs (fetched from Flow when it is not on disk yet).",
   query=[("thumb", "1: a 512-px JPEG (videos: a poster frame)")])

G = "ClipPilot compatibility"
ep(G, "POST", "/api/sync-active-manifest", "Store the client's clip list in memory.", request='{"clips": [...]}')
ep(G, "GET", "/api/active-manifest", "The stored clip list.")
ep(G, "POST", "/api/mark-regen", "Mark a line for regeneration.", request='{"key": "line-12"}')
ep(G, "POST", "/api/clear-regen", "Clear a regeneration mark.", request='{"key": "line-12"}')
