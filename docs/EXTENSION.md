# FlowPilot-Extension: how the extension version works

This folder is a copy of FlowPilot (`<LEGACY_FLOWPILOT_DIR>`, 2026-10-28). Its engine drives Google Flow in the
user's own Chrome through the FlowPilot extension, instead of launching a Chrome of its own (`user_data`).

- The MCP tools and the HTTP API are the same, and so are the kit pages and the data formats.
- Install steps for the user: `INSTALL-EXTENSION.md`.
- The full list of functions: `docs/FUNCTIONS.md`.

## The pieces

```
Claude sessions (MCP)  ─┐
kit pages, dashboard   ─┼─>  FlowPilot server (this folder, port 8002 [+8001])
                        │       engine (Playwright, unchanged)
                        │         └─ connect_over_cdp ws://127.0.0.1:8002/ext/cdp?token=...   app/bridge/engine.py
                        │              └─ CdpRelay: looks like a whole Chrome                  app/bridge/relay.py
                        │                   └─ /ext/ws  ExtensionLink (one WebSocket)
                        │                        └─ extension service worker                  extension/background.js
                        │                             └─ chrome.debugger on FlowPilot's OWN tabs
                        └──────────────────────────────── user's Chrome, signed in to Flow
```

### extension/
A Manifest V3 extension: `background.js`, the `popup.html`/`popup.js`/`popup.css` popup (the same page serves as the side panel), and the Geist font.

- The service worker keeps a WebSocket to `ws://127.0.0.1:8002/ext/ws`. It reconnects every 5 s and is woken by an alarm every 30 s.
- What it runs:
  - **jobs:** `createTab` (a new unfocused window, tab group "FlowPilot"), `closeTab`, `attach`/`detach`, `listTabs`, `activateTab`, `focusTab`, `windowForTab`, `setWindowBounds`, `eraseDownload`;
  - **cmds:** DevTools commands sent to one FlowPilot tab, or to a child session of that tab.
- What it pushes back: the DevTools events of those tabs, tab url/title changes, detach reasons, and finished downloads (`chrome.downloads`).
- It only works on tabs it created itself (`owned`, kept in `chrome.storage.session`). The user's other tabs are never attached.

### app/bridge/relay.py
- `ExtensionLink` is the extension's WebSocket.
- `CdpRelay` is the engine's DevTools endpoint. It answers these browser-level commands itself:
  - `Browser.getVersion`;
  - `Target.setAutoAttach` / `createTarget` / `closeTarget` / `attachToTarget` / `attachToBrowserTarget`;
  - `Browser.getWindowForTarget` / `setWindowBounds` (done through `chrome.windows`);
  - `Storage.getCookies` (done through the tab's `Network.getCookies`);
  - `Browser.close` is ignored, so the user's Chrome is never closed.
- It forwards every page-level command to its tab, with three exceptions:
  - `Page.bringToFront` activates the tab without pulling its window in front of the user's work;
  - `Target.setAutoAttach` on a tab never pauses frames;
  - `DOM.setFileInputFiles` is refused.
- **Uploads.** The engine connects with `is_local=False`. File-chooser uploads therefore travel as data, built with DataTransfer in the page. Chrome never needs file-access rights.
- **Downloads.** Chrome's Browser domain is closed to extensions, so downloads are rebuilt:
  - a download the engine waits for (`STATE.capturing_downloads > 0`) is announced from the tab's `Page.downloadWillBegin`;
  - the extension reports the finished file;
  - the relay moves it from the user's Downloads folder to Playwright's folder, then completes it.
  - Downloads the user starts themselves stay ordinary Chrome downloads.

### app/bridge/engine.py
- `launch_browser()` → `_connect_extension()`. It waits up to 8 s for the extension, connects Playwright to the relay, and makes sure a FlowPilot tab shows Flow.
- `close_browser()` lets go and detaches. The tabs stay open.
- When the extension (re)connects, the engine connects again and the warm-up runs.

### What changed in the engine
- `app/engine/browser.py`: the extension branch in `launch_browser` / `close_browser`.
- `app/engine/batch_download`: 2K / 4K always go through Flow's own tile menu (Download → 4K Upscaled), never the direct upscale call (2026-10-29, see Limits). Flow's page then downloads the picture itself. Each upscale holds the download capture open (`hold_upscale_download`), so the relay takes that file out of the user's Downloads folder, and `take_upscale_download` reads it and drops it.
- Downloads without the grid (2026-10-29, see Limits):
  - `app/services/auto_download.py` (new) saves every finished output by its signed URL;
  - `batch_download.reach_tile` and `js/scroll_to_media.js` go to a tile directly;
  - `media_source` / `media_tracker`: no hidden grid scroll, every last-resort scroll logged;
  - `project_scan.scan_incremental(scroll=False)` and `project_refresh`: the automatic refreshes never scroll;
  - `relay.py` reads an answer Chrome called canceled when it is whole.
- Nothing else in `app/engine`, `app/services` or `app/mcp`.

## One writer for the data folder (app/datalock.py)

The original (port 8001) cannot be changed, so this copy does the checking. It decides **once, at start**:

| The original FlowPilot is... | This copy runs in | Data folder | Ports |
| --- | --- | --- | --- |
| running (port 8001 answers, or a python of `Api\.venv` exists) | **TEST** mode | `testDataDir` (`flow-pilot-extension-test-data`). The first start seeds it with a snapshot of the small files of `registry\` and `kits\`; never `mcp\state.json`, the ledgers or the project manifests, so it can never resume production work or re-download projects. | 8002 |
| not running | **SHARED** mode | the real `flow-pilot-testing-data`, with an OS lock on `flowpilot-writer.lock` (freed when the process dies) | 8002 **and** 8001 |

Why this design:
- **Two writers are impossible by construction.**
  - In TEST mode the copy never opens the shared folder.
  - In SHARED mode it holds 8001. The old app cannot start a full server by mistake, and Claude sessions configured for `http://127.0.0.1:8001/mcp/` keep working unchanged.
  - A watchdog checks every 10 s. If the old app's python appears anyway, the copy stops at once (exit 76; the supervisor does not restart it). The old app is then the only writer.
- **A second copy refuses to start** while the lock is held.
- `config.json` `dataMode` can force `"test"`. `"shared"` refuses to start while the original runs.

Before the first run, the JSON state of the shared folder was backed up to `<BACKUP_DIR>\2026-10-28_before-extension\` (647 files).

## Switching over

1. Let the old FlowPilot finish what it is doing, then close its window (`Api\start_flowpilot.bat`).
2. Start `FlowPilot-Extension\start_flowpilot.bat`. It starts in SHARED mode, on ports 8002 and 8001, and Claude sessions need no change.
3. To go back, close the new one and start the old one.

## Security

The copy drives the user's real, signed-in Chrome.
- `/ext/cdp` accepts only this process's Playwright: no Origin header plus a random per-process token.
- `/ext/ws` accepts only `chrome-extension://` origins.
- CORS allows only `127.0.0.1` / `localhost` pages and extensions.
- Any POST from a foreign web origin is refused (`foreign_origin_guard` in `app/main.py`).

## Live test (2026-10-28, the user's Chrome 156, user@example.com, TEST mode)

- The extension connected, and the server opened its FlowPilot window on Flow. The warm-up read the account (ULTRA, 5 credits) and the project list.
- `flow_project(action='create', name='FlowPilot Extension test')`: Flow project `45fc86c0` was created and renamed through real clicks and typing (20 s).
- `flow_generate`: 3 × Nano Banana Pro images, x1, 16:9 (EXT-TEST-1..3). `flow_wait` reported all of them complete; Flow's answer was matched about 19 s after Generate.
- `flow_download`: the files are on disk in `flow-pilot-extension-test-data\projects\45fc86c0...\media\`.
- Credits stayed 5. The shared data folder was not opened (no lock file, no test project in it).
- Checked earlier in a separate test Chromium:
  - extra tabs and windows placed side by side;
  - clicks and typing;
  - a 2-file upload through the file chooser;
  - screenshots;
  - an engine download (0.5 s, nothing left in Downloads);
  - the hard-reload session;
  - the server restart re-adopting the open tabs.

## Limits
- **Flow's answers are copied as they arrive (fixed 2026-10-28).**
  - **The bug:** through chrome.debugger, Chrome answered "No data found" for most of the Flow page's answers when they were asked for afterwards (`Network.getResponseBody`). That included the answer to Generate. Images whose prompt had @ references were never picked up (b363 on EL WK 41).
  - **How the relay reads them now:** it turns on `Network.streamResourceContent` for every batchexecute request and gathers the bytes from `dataReceived`. It falls back to `getResponseBody` and counts what it misses in `GET /api/ext/status` → `relay.feed`. The answers go into `flow_rpc.ingest_answer()`; with `flow_rpc.EXTERNAL_FEED` set, the Playwright listener leaves batchexecute alone.
  - **Result:** 32/32 answers were read after a reload.
- **Matching prompts with @ references.** Flow keeps a prompt with each @ reference replaced by a caption of the picture ("the woman in Woman talking over coffee in first image"). The tracker and the dispatcher's adoption therefore match such a prompt by the words around the references (`generation_tracker.prompt_matches`). They do this only when no other generation in flight has the same words around different pictures (`prompt_skeleton`).
  - The tracker matches with the prompt as typed (`typedPrompt`, the references marked); its `prompt` has them as bare names, which can never be matched (fixed 2026-10-28).
- **Some answers to Generate never reach the feed (2026-10-28, b368/b369 on EL WK 41).**
  - About 1 in 6: the Flow page got its HTTP 200, the relay handed nothing in, and `relay.feed` counted no miss.
  - **The cause (found 2026-10-29):** Chrome reports such a request as `loadingFailed: net::ERR_ABORTED (canceled)` about 0.4 s after its 200, once Flow's page has read the answer and let go. The relay dropped the bytes it had already streamed. 6 of the 15 requests in `relay.feedLog` on 2026-10-29 01:19–02:50 ended like that (all `eb1hJf`). Upscale answers (`SPrCad`) too: their picture was still downloaded by Flow's page, but the upscale was asked again.
  - **Now** `_feed_salvage` hands in what came when its wrb.fr envelope is whole (`flow_rpc.whole_answer`); a cut-off answer is not used. `relay.feed.salvaged` counts them, and `relay.feedLog` also traces `SPrCad` and says "read … chars that came before the cancel".
  - `GET /api/ext/status` → `relay.feedLog` shows the last 40 generation requests step by step; `relay.feed.failed` / `lastFailed` count the requests Chrome reports as failed.
  - **How the images still finish.** Flow lists an image in its project only once it is made: with its size, and without a status code. The tracker therefore counts such a record as done (`finished_image`). An image session still unanswered 40 s after Generate reads the project's records, at most every 30 s (`_read_records`).
  - **Before this fix,** such images waited for the 40-minute timeout.
- **No scrolling while videos are made (2026-10-28).** After every upload and every finished generation, the server
  refreshes the project on the scan tab: it reloads the tab, reads the new rows at the top and downloads them. The user
  watches that window here, and the refresh scrolled the grid. Its download step clicked Flow's "Download batch" on rows
  that were still generating, which waited 240 s each.
  - The automatic refresh now waits until nothing is being made in the project (`project_refresh.project_busy`: no
    tracked generation, no MCP item queued, being prepared or running; at most 45 min). Then it runs once.
  - It downloads by signed URL only (`browser=False`): no batch button, no hover, no menu. What it cannot fetch stays
    missing for a later restore or `flow_download`.
  - The refreshes users ask for (`/api/project-refresh`, Check Flow for new) are unchanged.
- **Every take is saved the moment it is made (2026-10-29).** The user: "we could have downloaded all the images or the
  videos just when they get generated".
  - **The bug:** nothing saved a take when it finished. The refresh above waited until the whole batch was done (up to
    45 min), then scrolled the grid to read the new rows and fetched them. Until then the kit page said "not on disk
    yet" (its thumbnail route only reads the disk, and the tile never asked again).
  - **Now** `services/auto_download.py` follows the tracker: each output that turns `complete` is fetched at once by
    its signed URL (no page, no grid, no clicks) into `projects/<pid>/media/<mediaId>.<ext>`. A failure is tried again
    after 4, 15, 45 and 120 s; then the take keeps its reason (`mcp/auto_downloads.json`, `GET /api/auto-downloads`),
    the kit page shows it, and `mcp/download_errors.jsonl` keeps a dated line. `config.json` `autoDownloadFinished:
    false` turns it off.
  - The kit page's thumbnail route starts (or joins) that fetch and waits up to 6 s; a missing tile asks again after
    5, 15, 40, 90 and 180 s and shows the server's reason. `ensure_local_media` (flow_view, take checks, collect) joins
    a fetch on its way instead of starting a second one.
  - **The automatic refreshes never scroll** (after an upload, after a batch, the warm-up): they read the first screen
    of the grid only (`scan_incremental(scroll=False)`). When the new rows go past it, nothing is registered and the
    project is not marked up to date: Check Flow for new on the project page reads them (and says it scrolls).
  - **Hidden scroll removed:** `download_clip` fetched the thumbnail with the browser allowed even when the clip was
    not (flow_view, the kit page, take checks): a thumbnail URL that did not answer scrolled the grid from the top.
  - **What may still scroll the grid**, always logged as "last resort" or "Scrolled the scan tab's grid…": the 2K / 4K
    menu, `flow_download(browser_fallback=True)`, `flow_kit` check / collect / refs for a take Flow's signed URLs do
    not hand over, `/api/clip`, and the project page's own scans, archives and restores.
- **Long video names (`ANqvLO…`) are not other videos.** Flow's grid shows some videos under a long name instead of their
  id, so a page scan (the manifest) lists that name. It is the same video. Each one checked from b374–b376 (EL WK 41) was
  either byte-identical to the video under its id, or Flow's 720p menu download of it (the same frames at about 2 Mb/s
  instead of 4–8, a little darker).
  - The ledger keeps the ids from Flow's own answers; `flow_download` fetches the original by signed URL.
  - The name is the video's thumbnail token (`flow.google.com/asb/<token>`), which the page scan reads first; the
    36-character patterns in `engine/js/scan_*.js` and `engine/media.py` are only the fallback for plain ids.
  - The kit page takes these names too (2026-10-28): `MEDIA_ID_RE` in `api/kits.py` and its fast path, `MID_RE` in
    `api/kit_ui.py` (thumbnails, marks, library, frames) and in `services/kit_thumbs.py` (the thumbnail cache).
  - `GET /api/media-image?name=<video id>` returns the clip itself. Since 2026-10-28 it is labelled `video/mp4`; before,
    it said `image/png`, so a caller took the video for a picture.
- **2K / 4K only through Flow's menu (fixed 2026-10-29).**
  - **The bug:** every 2K / 4K failed at once with FLOW_49 "unusual activity". The direct call replayed the request saved in `mcp/upscale_templates.json`, and that request carries a one-time reCAPTCHA token (captured 2026-10-27). Each replay also added an "unusual activity" flag on the Google account.
  - **Now:** `request_upscale_rpc` refuses in extension mode, nothing is saved as a template, and the file is retired (`upscale_templates.retired-2026-10-29.json`). `flow_download` quality 4k, `tag@4k` and the kit page's 4K button all click Download → 4K Upscaled on the tile, so Flow's page makes its own request.
  - **The file Flow's page downloads** (`<Title>_<media8>_4K.jpg`; earlier `<Title>_4K_<time>.jpg`) is caught while the upscale waits. It is matched to its picture by the media id in its name (else the title) and becomes the answer when Flow's own answer never reached the feed.
  - **Checked:** P12-B2's frame b798bbf9 on EL WK 41 came back as 3072 × 5504 in 12 s, and nothing was left in the user's Downloads folder.
- **4K: asked once, and the tile found directly (2026-10-29).**
  - **Slow:** batch `dlb_1793223193271_799` (6 EL WK 41 frames, 2026-10-28 21:33 UTC) waited 167–728 s per picture before its menu click, while the upscales took 4–27 s. Each one searched its tile from the top of the grid, screen by screen (`scroll_to_media`); a picture made after the scan tab loaded was searched through the whole grid before the tab was reloaded.
  - **Asked twice:** 2 of those 6 (d8f34c07, 381dcf91) were upscaled twice. Chrome called Flow's answer canceled, Flow's file `…_d8f34c07_4K.jpg` did not match the old name pattern, and `wait_upscale` gave up at once.
  - **Now:** a picture made after the tab loaded reloads the tab first. Otherwise the grid jumps to the picture's place among the project's records (`grid_hint`) and looks 6 screens around it before the old sweep. Every scroll is logged. A canceled answer waits up to 25 s for the salvaged answer or Flow's file (`CANCEL_GRACE_S`).
  - **Still the menu.** Flow's UpsampleImage call needs a fresh one-time reCAPTCHA token that only Flow's own page may make. Replays were refused with FLOW_49 and flagged the account. Making such tokens ourselves would mean getting around Google's bot check, so the tile menu stays the only safe route. Flow's per-picture view (`/edit/<id>`) was never driven by FlowPilot, and its menu is unverified.
  - Failed 2K / 4K items, re-asked upscales and kit-page 4K failures are written to `mcp/download_errors.jsonl` with their date. Before this, they lived in memory only.
- **The warm-up reads the account from the page header when Flow's answer is missed (2026-10-29).** After a restart the warm-up could end "Signed-in account unknown" while generating worked. The header's email is used when it matches an account FlowPilot already knows; an unknown email still fails.
- **Generating right after a start can be cancelled.** In its first ~40 s after a (re)start, the warm-up may reload the Flow tab once to read the project's records. A generation submitted during that reload is cancelled in the page, but it is still adopted from Flow's records later. The original behaves the same.
- **Leftover windows are closed.** A new server closes the FlowPilot windows an earlier one left open, except the Flow tab it keeps.

- **Keep the FlowPilot window open and not minimized.** The old Chrome had the same limit: Chrome stops drawing minimized windows, and Flow's menus need drawing.
- **Do not press Cancel on the yellow bar.** Chrome shows "FlowPilot started debugging this browser" while the extension works. Cancel detaches it; Reconnect in the popup brings it back.
- **No restart on code 50 at all (2026-10-29).** Code 50 no longer restarts anything (see the queue guards below and "Your rules for Flow's warnings"). The supervisor still restarts a crashed server, and the debug simulator can ask for a restart; it restarts only the server, never the user's Chrome. The extension reconnects by itself.
- **Code 49 does not touch the user's other tabs.** The one refresh reloads FlowPilot's own tabs only, as before.

## Queue guards (2026-10-29)
An audit found the queue looping on Flow's "unusual activity" for hours, restarting the app on every code 50, losing
takes of a tag sent twice, and more. What the server does now (`app/mcp/dispatcher.py` unless named):

- **Code 49 ("unusual activity").** Since the user's rules (next section), what happens is the user's choice. What stays:
  - **Before 2026-10-29:** two hard reloads, then the queue resumed at once; 3 hits in 10 min only added a 20 s gap. The result was hours of reload, submit, 49, repeat. (The morning fix that day - an automatic 10 / 20 / 40-min ladder and an hour of one-at-a-time - was replaced the same afternoon by the user's settings.)
  - ONE refresh of FlowPilot's Flow tabs on every 49 (never the user's other tabs), then the user's action.
  - While the queue waits, the generation tracker polls Flow every 15 s instead of 3 and re-reads a project's records every 120 s instead of 30 (`GenerationTracker.quiet`).
  - **The user's N warnings within M minutes of work stop the queue** (default 3 within 30; pause `flow49_stop`, `needs_human`): "Google Flow said 'unusual activity' 3 times within 30 minutes of work, so FlowPilot stopped sending work…". The minutes count working time only (paused time is not counted). Only Resume ends it (the banner, or `flow_recover(level='resume')`); after it the warnings are counted afresh.
  - A 49 that answers a submission sent before the warning counts once (a burst is one hit), also after a "refresh and go on" (by the submission's time). A refresh that cannot bring the page back waits for a human (pause `human`; Resume ends it).
  - `flow_recover(level='hard_refresh')` never lifts a 49 / 50 pause. The memory (the last warning, the hits, the one-at-a-time minutes, a "wait for me") is kept in `mcp/state.json` and survives a restart: a restart is not the user's Resume.
- **Code 50 ("too much traffic").**
  - **Before:** `app/restart.py` restarted the whole app on ANY code 50, Flow's own page requests included (`flow_rpc` NET log and our read-only calls).
  - **Now:** `restart.on_flow_error` only notes a 50 (at most once a minute). A 50 that answers OUR submission does what the user chose (no refresh unless "refresh and go on"; never a restart).
  - The restart machinery stays for crashes (`supervise.py`) and the debug simulator: `POST /api/debug/flow-error {"code": 49|50}` runs the dispatcher's handling with the user's settings; `{"restart": true}` asks the supervisor for a restart.
- **Generations at once: the user's setting** (dashboard, `max_in_flight`, default = Flow's own limit `flowMaxConcurrent` 25): every project lane together, hand-made generations included (the tracker's in-flight sessions plus lanes still submitting). From the morning of 2026-10-29 until that afternoon it was a fixed 6 (`config.json mcpMaxInFlight`, no longer read), and `flow_generate` capped every batch at 6 too. A reconcile is never held back.
- **The same tag sent twice.**
  - **Before:** the queue and the running list were keyed by (project, tag) and looked at the newest attempt. An older attempt stayed queued for ever, or its finish was dropped. The live ledger had 20 such attempts (14 `queued`, 6 `reconciling` gaining a line at every restart).
  - **Now:** queue entries and running entries are (project, tag, attempt n); a generation id that moved finds its attempt by `ledger.find_by_generation`. An older attempt's finish is recorded.
  - `flow_generate` refuses a tag whose take is still unfinished (`TAG_IN_FLIGHT`, `next: wait_retry`) and a tag given twice in one batch (`DUPLICATE_TAG`). A second take = the same tag after the first ends; a parallel take = a new tag such as `<tag>.r2`.
  - At startup `ledger.fail_orphans()` marks unfinished attempts that sit behind a newer take of their tag `failed` (`ORPHANED`, "orphaned after restart"); `fail_orphans(dry_run=True)` only lists them.
- **One model's quota.** A quota error (FLOW_2, FLOW_32, FLOW_34, …) blocks only that model for 6 h (`queue.blocked_models`, a `model_blocked` notice); its items wait `blocked` with phase `blocked: model quota: <model>`; every other model keeps running. The block ends by itself, or with `flow_recover(level='resume')`. Before, any quota error paused the whole queue. **Nano Banana Pro is the exception** since 2026-10-29: its cap switches its items to Nano Banana 2.1 (see below).
- **Media-picker flakes.** "media picker did not open", "No picker entry matched", "No media trigger", "Media picker is not open" are `PICKER_FAILED` (`retry_once`): the server presses Esc on the lane's tab (`backend.dismiss_overlays`), clears the prompt box and retries once (the retry opens the picker again). A second failure fails with Flow's own message. Mode mismatches stay `REFERENCES_REJECTED` (`fix_input`), and their hint no longer claims a retry.
- **priority='high' is first in, first out.** The queue has three sections: retries and reconciles, then high, then the rest; each is FIFO. Before, each high item went to the very front, so a high batch came out backwards.
- **Veo 3.1 Lite [Lower Priority] is not free.** It was in `FREE_MODELS`; it costs credits (about 10 per clip on 10-22, about 5 per x2 on 10-24) though Flow's panel says 0. It is now in `ROUTINE_MODELS` (`config.json routineModels`): allowed without `allow_paid` and resubmitted like a free model (the user approved it for routine use), but items show `cost: credits`.
  - **Credits per submission:** Flow's panel cost is kept as `panel_cost` (0 for Lite LP), the balance before the click as `credits_before`, Flow's answer's balance as `credits_after` (as before), their difference as `balance_drop`, and the balance when the take ends as `credits_at_end`. The balance moves with every charge on the account, so with several generations in flight these are approximate; the charge for a Lite LP take did not show at submit time on 2026-10-28.
- **A redo never erases an approval.** See `docs/FUNCTIONS.md` (Kit page, marks): every mark write through the live page (`POST /api/kits/{slug}/review/batch`) and `Kit.set_mark` keeps the approval it replaces as `was` and appends a line to `<kit>/review_log.jsonl`; the ledger keeps the approved ids as `approved_before`.

## Your rules for Flow's warnings (2026-10-29)

The user: "for unusual activity, I want the time for pause to be selected by me in my application. Rather than
automatically waiting for 10, 20 or 40 minutes, for too much traffic same thing, I want it on my application."

- **Where.** The dashboard's Settings page, card "Flow safety and speed" (http://127.0.0.1:8001/#/settings, also on
  :8002). Saved in `<dataDir>/mcp/flow_safety.json` (`app/mcp/safety.py`); the HTTP API is `GET` / `PUT /api/flow-safety`
  and `POST /api/flow-safety/action` (docs/FUNCTIONS.md 3.11), so a desktop app can use the same.
- **For each warning** - "unusual activity" (code 49) and "too much traffic" (code 50) on OUR submission - the user picks:
  - **Wait for me** (the default for both): the queue stops until the user presses Resume. No timer.
  - **Pause N minutes**, then go on by itself (N: 1-1440).
  - **Refresh and go on at once**: one refresh of FlowPilot's Flow tabs, then the queue goes on.
  - A 49 always gets ONE refresh first (whatever the action); a 50 gets none unless "refresh and go on"; never a restart.
  Only our own submissions count: Flow's own page requests with a 50 are only noted.
- **Also:** "after resuming, one generation at a time for N minutes" (0 = off, the default; 30 s between submits meanwhile)
  and "stop and wait for me after N warnings within M minutes of work" (default 3 within 30; 0 = off).
- **The banner.** When it happens, every dashboard page shows a banner above the page (`static/js/components/safety.js`,
  polling `GET /api/flow-safety` every 3 s): what happened and when, what the setting did (refreshed once, warning n of
  the window), a countdown while it pauses, and the buttons **Resume now**, **Pause [N] min**, **Wait for me** (and
  Settings). After the queue went on, the banner stays 15 min (with Pause / Wait for me / hide), then goes away.
- **Claude sessions.** `flow_status` / `flow_wait` carry `queue.flow_safety`: `code`, `event`, `at`, `action`, `minutes`,
  `left_s` / `until` (a timed pause), `waits_for_you`, `refresh`, `hits`, `text`; the blocker relays the plain sentence
  with `needs_human` when it waits for the user. `flow_recover(level='resume')` still resumes (only when the user says so).
- Code: `Dispatcher._on_flow_code`, `_safety_refresh`, `_after_safety_resume`, `safety_action`, `safety_view`
  (`app/mcp/dispatcher.py`); tests `tests/unit/test_dispatcher_guards.py`, `tests/unit/test_flow_safety.py`.

## Nano Banana Pro's daily cap -> Nano Banana 2.1 (2026-10-29)

(Since 2026-12-11 the fallback is Nano Banana 3, made at 2k / Thinking level High: see "Nano Banana 3 is the default"
below. The rest of this section is unchanged.)

The user: "whenever there is a daily limit on the image model, it only occurs on nano banana pro if that occurs, we
shift to nano banana 2.1."

- When Nano Banana Pro answers with its quota error (FLOW_32 / FLOW_34, or any quota error on Pro), FlowPilot sends that
  item again as **Nano Banana 2.1 - same prompt, settings and references** (a new attempt of the same tag), switches
  every Pro item still waiting, and sends again the Pro takes the cap failed in the last 30 minutes. No block for Pro.
- New Pro items keep going as 2.1 until **Pro is tried again with one item after 6 hours, or at local midnight if that
  comes sooner** (Flow does not say when a daily cap resets). That item (the "probe") goes as Pro: when it finishes, Pro is
  back and the waiting switched items go as Pro again; when it hits the cap again, the next try is 6 h (or midnight) later.
  `flow_recover(level='resume')` makes the next Pro item try Pro at once.
- Every attempt records `model_requested` and `model_used`; a switched one also `model_switch` (why, and until when).
  `flow_status` / `flow_wait` show `queue.pro_fallback` and the items show `model_requested` / `model_switch`; a
  `model_switched` notice comes once; the dashboard shows a notice under the banner.
- If Nano Banana 2.1 hits its cap too, 2.1 is blocked like any model and the notice says so plainly ("Nano Banana 2.1
  also reached its daily cap … every Nano Banana Pro and 2.1 item now waits").
- The switch is a setting (default on). Off: Pro's cap blocks Pro like any other model. Other models' quota errors keep
  the per-model block.

## Nano Banana 3 (2026-12-10)

Flow added a new image model. Read live in the test project `f162faf7` with `/api/debug-act` (the user's OK; nothing
generated):
- **The menu:** Nano Banana Pro (with the caption "Leaving Dec 22"), Nano Banana 2 Lite, Nano Banana 2.1, Nano Banana 3.
  Each item keeps the name in `.label` ("🍌 Nano Banana 3") and a note in `.caption.danger-caption`. `apply_settings.js`
  matches on `.label` only, so it already picked Nano Banana 3 and Pro. Only its comments changed.
- **Nano Banana 3:**
  - every one of the 14 image ratios: the model stays and the picker stays shown;
  - takes x1-x4;
  - "Generating will use 0 credits" (x4), so it is in `FREE_MODELS`;
  - two more groups in its panel: "Image resolution" (1k / 2k, 2k picked) and "Thinking level" (Low / Medium / High,
    High picked). FlowPilot leaves both as Flow sets them. (Since 2026-12-11 it sets 2k / High: see "Nano Banana 3 is
    the default" below.)
- **The nine newer ratios** (4:5, 2:3, 3:2, 5:4, 21:9, 4:1, 1:4, 8:1, 1:8):
  - they work on Nano Banana 2.1 and 3 (`NEW_RATIO_MODELS`);
  - under one of them, the menu offers only those two;
  - picking one under Pro switches the model to Nano Banana 3. On 2026-12-05 it went to 2.1, and the picker was hidden.
- **Code:**
  - `settings.py`: `NB3` in `IMAGE_MODELS` and `FREE_MODELS`; `NEW_RATIO_MODELS` and its message in `image_ratio_problem`.
    The alias "Nano Banana" -> Pro keeps a bare family name meaning what it did (the shorter "Nano Banana 3" would
    have taken it).
  - `flow_state_scan.js`: Nano Banana 3 in its lists, so a closed panel's summary ("🍌 Nano Banana 3 crop_9_16 x4")
    names the model and the mode.
  - `server.py`: the instructions; `flowpilot://models` gains `image_ratio_rules` and `image_model_notes`.
  - Dashboard: the Generate and Test pages offer it.
- **Unchanged:** Nano Banana Pro's daily cap still sends Pro items as 2.1 (the user's rule). (Since 2026-12-11: Nano
  Banana 3, below.)
- **Tests:**
  - `test_settings_models.py` (class `NanoBanana3`);
  - `test_settings_panel_js.py`: 8 new tests. The fixture's `era: "2026-12-10"` plays today's menu; the default era
    stays the 2026-12-04/05 behaviour.
- **Backups:** the old copies are in `_backup_nb3\`.

## Omni 1.2 Flash (2026-12-11)

Flow retired Omni 1.1 Flash on 2026-12-05. Read live in the test project `f162faf7` with `/api/debug-act` (the user's OK;
nothing generated; the prompt box was put back as found):
- **The video menu:** "Omni 1.2 Flash", "Veo 3.1 - Lite", "Veo 3.1 - Lite [Lower Priority]". No Omni 1.1 Flash, no Veo
  Fast / Quality.
- **The length is a slider**, not the "Video duration" toggles, the same in Frames and Ingredients:
  `flow-duration-slider > .duration-slider-header > .duration-slider-title "Length" + .duration-slider-value "12 Sec"`,
  `mat-slider > input[type=range][aria-label="Length"]` with step 1, min 0, max 12: position 0 = 3 s ... 12 = 15 s. A
  script moves it (the input's value, then its `input` and `change` events); the label, the cost and the closed summary
  ("Video · 720p · 12s <crop_9_16> x1") follow. Flow keeps Omni's own length apart from Veo's.
- **Video resolution** 360p / 720p (Omni only; Veo has no such group). The test project was on 360p, so FlowPilot now asks
  for 720p whenever an Omni item names no resolution (`server._infer_settings`), and `set_settings` checks it.
- **Cost** (Flow's panel, x1, the same in Frames and Ingredients): at 720p 3 credits a second up to 10 s, then 6 a second
  (3 s = 9, 10 s = 30, 11 s = 36, 12 s = 42, 15 s = 60); 360p costs a third (x4 15 s = 80). Paid: `allow_paid=true`.
- **Veo:** still the "Video duration" toggles 4s / 6s / 8s, now also in Ingredients (FlowPilot keeps its 8 s rule there).
  Veo 3.1 - Lite showed 5 credits (8 s x1), Lite [Lower Priority] 0.
- **The user's choice (2026-12-11):** a kit or a call that still says "Omni 1.1 Flash" (or "Omni Flash", "Gemini Omni 1.1
  Flash") runs on Omni 1.2 (`MODEL_ALIASES`). Old 4/6/8/10 s lines stay valid; the price doubled (4 s = 12, was 7).
- **Code:**
  - `settings.py`: `OMNI_12`, `OMNI_SECONDS` (3-15), `RETIRED_MODELS`, the aliases, `allowed_durations`, `lengths_text`,
    `estimated_credits` / `OMNI_CREDITS`, `OMNI_RESOLUTION`; `_settings_diff` compares the resolution when Flow shows one.
  - `apply_settings.js`: `pickSeconds` (toggles, else the slider, worked out from its label; a length it lacks is noted
    and the slider put back); in video mode the model is picked right after the type, because Omni 1.2's slider and
    resolution exist only once it is picked (image mode keeps the model last).
  - `flow_state_scan.js`: reads the slider's label as `seconds`; "Omni 1.2 Flash" in its list of names.
  - `ugc.py`: `LINE_SECONDS` 3-15, `LINE_MODEL_KEYS`, the default line model, the length message ("3-15 s"), and
    `validate` returns `credits_est` (one take of every line at 720p). `kit.py`: realistic clips 3-15 s. `config.py`:
    `kitRealisticModel`. `kit_ui.py` / `kit_model.py` / `static/kit/js/audio.js`: the Audio track says Omni 1.2 and
    cycles 3-15 s. `static/js/views/generate.js`: the Generate page. `server.py`: the instructions and
    `flowpilot://models` (`durations`, `video_model_notes`, `retired_models`, `costs`).
- **Tests:** `tests/unit/test_omni_12.py` (new), 10 new cases in `test_settings_panel_js.py` (the fixture's
  `era: "2026-12-11"` plays today's video panel), the old names in `test_settings_models.py` / `test_ugc_kit.py`, and
  `tests/test_00_settings_rules.py`.
- **Backups:** the old copies are in `_backup_omni12\`.

## Nano Banana 3 is the default, at 2k / Thinking level High (2026-12-11)

The user (2026-12-10): "we will be nano banana 3 from now on and we will be using 2k with thinking level high"; confirmed
again on 2026-12-11 (Nano Banana Pro leaves Flow on Dec 22). The 22 tests written on 2026-12-10 were the spec.
- **Nano Banana 3 is the default image model:** image items without a model (`server.FREE_IMAGE_DEFAULT`), kit sheets and
  frames (`config.py` `kitSheetModel` / `kitFrameModel`), the UGC seeds' `FORMAT["frame_model"]` (`kits_seed/dct1356`,
  `kits_seed/ugc`, `ugc.py`'s default), the test pipeline (`pipeline.DEFAULTS["imageModel"]`) and the dashboard's
  Generate / Test pages. A kit or call that names Pro, 2.1 or 2 Lite keeps that model (kits already made from the old
  seed still say Pro in their `kit.py`).
- **Nano Banana Pro's daily cap now goes to Nano Banana 3** (`dispatcher.PRO_FALLBACK`; 2.1 until 2026-12-10); every
  notice and text names `PRO_FALLBACK` (the dashboard's banner and Settings card too).
- **Nano Banana 3's own groups**, read live in `f162faf7`: `flow-toggles` "Image resolution" (1k / 2k) and "Thinking
  level" (Low / Medium / High; Nano Banana 2.1 has this one too). Fields `imageResolution` / `thinkingLevel`
  (MCP items: `image_resolution` / `thinking_level`; a batch `defaults` value applies only to the items whose model has
  the group, an item's own value for a model without it is refused).
  - `settings.with_model_defaults`: every Nano Banana 3 picture gets 2k and High unless the caller gave a value. The
    model asked for counts, else the one Flow shows. It runs in `server._infer_settings` and again in `set_settings`,
    so the dashboard, the API, the pipeline and a Pro item switched by the cap (only its `modelName` changes) get them too.
  - `validate_settings` / `set_settings` normalize ("2K" -> "2k", "high" -> "High") and refuse, before Flow is touched, a
    value Flow does not offer, either field in video mode, and a model without the group (`IMAGE_OPTION_MODELS`: Image
    resolution = Nano Banana 3 only; Thinking level = 3 and 2.1). `_settings_diff` checks both after applying when Flow
    shows the group; a missing group is noted by `apply_settings.js` and logged.
  - `apply_settings.js`: in image mode the two groups are picked after the model, in the same pass (Pro has neither:
    they appear once Nano Banana 3 is picked; it waits up to 1 s for them). Video mode is as before.
  - `flow_state_scan.js` reads them (`imageResolution`, `thinkingLevel`); `flow_inspect(what='settings')` shows them.
  - `flowpilot://models`: `default_image_model`, `image_options` (defaults, values, models, item keys); the server's
    instructions and `flowpilot://guide` say it.
- **Live proof** (2026-12-11 16:44 UTC, after the restart with the user's OK; test project `f162faf7`):
  `POST /api/set-settings {"mode": "image", "modelName": "Nano Banana 3", "imageResolution": "1k", "thinkingLevel": "Low"}`
  switched the panel from Omni 1.2 video to Nano Banana 3 and read back 1k / Low (the live labels match). Then
  `flow_generate` tag `NB3-DEFAULT-1`, no model given, 9:16 x1: settings sent `{"modelName": "Nano Banana 3",
  "imageResolution": "2k", "thinkingLevel": "High"}`, media `b4f92798`, 1530x2720, 43 s, 0 credits (30,209 before and
  after); the panel then showed Nano Banana 3 / 2k / High.
- **Tests:** the 22 spec tests (`test_settings_models.py` `ImageOptions` / `NanoBanana3IsTheDefault`, 4 in
  `test_settings_panel_js.py`, `test_flow_safety.py` `ProFallbackTests`, `test_kit.py`, `test_ugc_kit.py`) and
  `tests/unit/test_nb3_default.py` (new, 11: the refusals, and `set_settings` end to end on the fixture's
  `era: "2026-12-10"` panel). Unit suite: 481 OK.
- **Backups:** the old copies are in `_backup_nb3_default\` (delete `tests/unit/test_nb3_default.py` too to undo).

## Flow's mobile picker in narrow tabs (2026-12-11)

**What broke** (from ~16:12 UTC): every @ mention failed `MENTION_NOT_FOUND` ("Typing "@" did not open Flow's image
menu"), every start / end frame and ingredient pick `PICKER_FAILED` ("Clicked the 'start' trigger but Flow's media
picker did not open"), every upload ("Clicked Flow's add menu but its media picker did not open"), and after three in a
row the queue paused `ui_changed`. Text-only pictures kept working.

**Why:** not a Flow redesign. `backend.arrange_windows` gives every Flow window (the generation tab and each project
lane) its own column of the screen. With three windows (the test project + B329's + B369's lanes) on the 2560-px-wide
screen each window was 853 px wide and its page 670 px, and below ~840 px Flow draws its **mobile layout**
(`flow-project-page.mobile`, `header-mobile`; the media query `(max-width: 839.98px)`). With two windows each page was
1011 px: the desktop layout (failure screenshots: 1011x1100 at 20:42 local, 670x1100 from 21:12; a 400-px-wide one on
2026-12-10 failed an upload the same way). The mobile layout draws the same picker under another name.

**The mobile picker, read live in the test project `f162faf7`** (nothing generated):
- `.cdk-overlay-pane > div.mobile-overlay[role=dialog][aria-label="Add assets to the project"] > flow-mobile-add-menu`,
  full screen: a "Select project" `mat-select` (a `.project-selector-loading` spinner for a second or two first, then the
  rows move up ~20 px) and a Close button; a type filter ("All"; "Images" from a Start / End slot); the search box
  `input.search-input[aria-label="Search assets"]`; an icon-only `button.upload-button[aria-label="Upload media"]` (its
  text is "upload"); then the same `flow-add-menu-asset-item` entries in `button.asset-item[role=option]`, each image
  `.../asb/<token>` with the same token as Flow's data feed.
- Typing "@" opens it but leaves the focus on the page (`<body>`): the typed name went nowhere, so only the recent
  pictures were listed (B369's references had dropped out of them). Nothing is highlighted. A click on an entry
  (real or from a script) takes it at once and closes the panel - no "Add to prompt". A real Escape closes it (an "@"
  menu takes its "@" back); a scripted Escape does nothing, its Close button does. The "+" and the frame slots open the
  same panel; a script search (value + input event) filters it.

**What changed** (old selectors kept, the desktop layout works as before):
- `js/_add_menu.js` (new partial): the picker is `flow-add-menu-popover-content` or `flow-mobile-add-menu`.
- `media.py`: `PICKER_OPEN_JS` sees both; `UPLOAD_BUTTON` also matches `button[aria-label="Upload media"]`.
- `mention_menu.js`: finds either panel; reports `mobile`, `loading` and which way it matched (`by: "id" | "title"`);
  new action `input` (the search box).
- `mentions.py` `_type_mention`: puts the focus in the search box before typing the name (a script focus: a real click
  measured while the panel still moves can land on an entry and take it; a real click only after the panel settled,
  if that does not take); reads the picture's ids again after each search; before clicking an entry waits for the panel
  to settle; after the click accepts a chip that is already made, else clicks "Add to prompt" (desktop).
- `select_in_picker.js`: finds either panel; waits for the mobile spinner; the mobile project selector is
  `mat-select[aria-label="Select project"]`.
- `close_popovers.js`: also clicks the mobile panel's Close button.
- **Tests:** `tests/unit/test_add_menu_mobile.py` (new, 17) against `tests/unit/fixtures/flow_add_menu_2026-12-11.html`
  (a stand-in of both layouts built from the live markup, spinner and layout shift included): mentions (an older
  picture found by searching, two in one prompt, the right one of two with one title, a missing name taking its "@"
  back), desktop Enter and click + "Add to prompt", start frames and ingredients through `select_media_by_name`, uploads
  through the "+" and the "@" menu, `close_popovers`. On the old code 14 of them fail.
- **Backups:** the old copies are in `_backup_mobile_picker\` (delete `js/_add_menu.js`, the new test and its fixture
  too to undo).
- **Live proof** (after the restart at 17:38 UTC with the user's OK; test project `f162faf7`; 0 credits, the balance
  stayed 30,209):
  - desktop layout, 2 windows, 1011 px:
    - two @ mentions -> `ab9ee6fa`;
    - ingredient by media id -> `f7a90f8b`. The picture was 02cb7b13, the older of three titled "Ceramic mug on
      wooden table".
  - mobile layout, 3 windows, 670 px (a lane opened with `POST /api/tabs/open`):
    - named upload `FPTEST_PickerFix_Mug.jpg` -> `0fd44a65` (10 s);
    - two @ mentions -> `98f5a402`;
    - ingredient by media id -> `9eaad377`;
    - Veo 3.1 - Lite [Lower Priority] 4 s from start frame `0fd44a65` -> `cdbc099a`.
  - Every output was checked by eye.
- **Not changed:** `arrange_windows` still splits the screen into columns, so a third lane still means the mobile layout.
  Keeping the windows wide enough for the desktop layout would mean overlapping them (which Chrome may slow down).
- **Gap that predates this fix:** right after a FlowPilot restart, the project the generation tab already showed has no
  media records (its feed arrived before the restart; `flow_rpc.ensure_records` reloads once, but only downloads and
  scans call it).
  - A reference given only by media id there, with no unique title known, cannot be identified. The first live try
    (17:42 UTC) failed this way and paused the queue for a minute.
  - Lane tabs open fresh, so they are not affected.

## Many generations and many uploads at once (2026-10-29)

The user: "make sure that we can easily do many uploads at the same time and many generations at the same time as well.
When I am doing it manually, it allows me many generations."

- **Generations at once** is the user's setting (1-25, default 25 = Flow's own limit, `config.json flowMaxConcurrent`;
  the tracker counts every unfinished submission, hand-made ones included, and the dispatcher adds the lanes still
  submitting). `flow_generate` no longer caps a batch at 6 (`max_parallel` up to 25).
- **Seconds between submits** is the user's setting (default 8 = `config.json mcpPacingSeconds`; nothing showed that
  Flow's own page allows faster without warnings, so 8 stays the default).
- **References of one item** (start, end, ingredients) are resolved at the same time: a file path is an upload.
- **Uploads at once** is the user's setting (1-10, default 5). Before, every MCP upload held a lock from its hand-over
  until Flow had finished it (one lock for every named upload, one per project for the rest): one picture at a time.
  Now (`app/mcp/refs.py`, "uploads, several at once"):
  - the hand-over to Flow's file chooser still takes turns per project (one chooser per tab, `backend.upload_files` on the
    project's own tab), the waits for Flow's answers overlap - at most "uploads at once" pictures travel together;
  - `flow_upload` sends all its files at once; a UGC kit's pictures (`flow_kit(action='refs')`, the UGC stages of
    `flow_generate`) go up together; `upload_named_many` makes several picks of up to 10 that overlap.
  - **Matched by something unique** (the audit of 2026-10-29 found the name matching outside the lock, so two uploads of
    one name could swap ids, and any picture of that title was taken when the "before" listing failed):
    - one upload per file name at a time, in any project (unnamed uploads are named after their content, `ref_<sha12>`);
      two pictures under one name go up one after the other, each in its own pick;
    - Flow's own answer to the upload (UploadImage, file name + media id) is read first; else the project listing, where
      a picture is taken only when it is NEW: not in the listing read before the hand-over, not an upload the ledger
      knows, never matched before - and when the "before" listing failed (read twice), only a picture Flow made after
      the hand-over;
    - a refusal that names no file is given to an upload only when it is the only one waiting in that project.
  - MCP uploads in flight count as uploads for the relaunch guard (`processes_counts`).
- **What still limits it** (not removed, on purpose):
  - one prompt box per tab, one tab per project: items of ONE project are prepared and submitted one after another (each
    takes 10-30 s of typing, picking references and Flow's answer); different projects go side by side. A second tab on
    the same project would show a stale media picker for uploads made in the other tab ("No picker entry matched").
  - the account-wide gap between Generate clicks (8 s by default), and Flow's 25 slots.
  - the slot count is per submission (an x4 counts once); a submission Flow took but never answered with ids keeps its
    slot up to 15 min (`LOST_AFTER_NO_IDS_S`). Flow's own "too many generations" (code 51) waits for a slot.
  - one file chooser per tab: the hand-overs of one project take turns (a pick holds up to 10 files).
  - the dashboard's own upload routes (`/api/upload-media`, `/api/upload-media-local`) still use the tracked one-file path.

## FlowPilot as an application (2026-10-29)

The user: "I want the FlowPilot to be turned into an application now. That I can launch."

- **Desktop shortcut "FlowPilot"** (`<USER_DESKTOP>\FlowPilot.lnk`, the extension's icon `static/flowpilot.ico`,
  built by `tools/build_app_icon.py`) runs `.venv\Scripts\pythonw.exe launch_flowpilot.pyw` - no console window:
  - not running: starts the same supervisor `start_flowpilot.bat` runs (`supervise.py`) with a hidden console; the server's
    output goes to `logs\flowpilot.log` (over 20 MB it gets a dated name, nothing is deleted); waits for the server (up to
    120 s), then opens the dashboard in its own Chrome app window (`chrome.exe --app=…`, the user's Chrome, 1680 x 1020);
  - the address: http://127.0.0.1:8001/ in SHARED mode, http://127.0.0.1:8002/ in TEST mode (8001 is then the old app);
  - already running (port 8002 answers as FlowPilot-Extension, or its supervisor is starting): only brings up the window
    (found by its title "FlowPilot Extension"), never a second server;
  - port 8002 taken by another program: says so (OnCue used it, now on 8003);
  - a start that fails shows the last lines of the log.
- Closing the window leaves the server running (Claude sessions use it). `stop_flowpilot.bat` (or
  `launch_flowpilot.pyw --stop`) stops the supervisor and the server; Chrome is left alone.
- The dashboard has a favicon now (`static/app-icon.png`), so the app window has the FlowPilot icon in the taskbar.
- The old shortcuts are untouched: "Start FlowPilot.lnk" runs `Desktop\Api\start_flowpilot.bat` (the OLD app), "FlowPilot
  Kits.lnk" opens `chrome --app=http://127.0.0.1:8001/kits/` (the kit pages of whichever app holds 8001).

## OnCue moved to port 8003 (2026-10-29)

OnCue (`<ONCUE_DIR>\OnCue`, the caption app, on SceneScope's Python) served 127.0.0.1:8002 too. It now serves 8003
(`oncue/config.py DEFAULT_PORT`, `start.bat`, `start.sh`, `README.md`, `skill/SKILL.md`, `tests/test_oncue.py`,
`<ONCUE_DIR>\INSTALL.md`, `%USERPROFILE%\.claude\skills\oncue\SKILL.md`). FlowPilot-Extension keeps 8002.
