# FlowPilot API

[![Python 3.10+](https://img.shields.io/badge/Python-3.10%2B-3776AB?logo=python&logoColor=white)](https://www.python.org/)
[![FastAPI](https://img.shields.io/badge/FastAPI-0.115%2B-009688?logo=fastapi&logoColor=white)](https://fastapi.tiangolo.com/)
[![Playwright](https://img.shields.io/badge/Playwright-CDP_Relay-2EAD33?logo=playwright&logoColor=white)](https://playwright.dev/)
[![MCP](https://img.shields.io/badge/MCP-Streamable_HTTP-6366F1)](https://modelcontextprotocol.io/)
[![Chrome Extension](https://img.shields.io/badge/Chrome_Extension-Manifest_V3-4285F4?logo=googlechrome&logoColor=white)](extension/)

**FlowPilot API** is a local automation server, Chrome Manifest V3 extension, MCP server, and browser-based creative review studio for **Google Flow** (`https://flow.google.com`). It exposes a structured local REST + WebSocket API and a 16-tool [Model Context Protocol (MCP)](https://modelcontextprotocol.io/) endpoint so AI coding agents, scripts, and companion tools such as [RollOut](https://github.com/abdulbasit8593-ops/RollOut) can generate images and videos at scale, monitor exact RPC states, download outputs automatically, review full multi-shot ad kits in a dedicated **Kit Review Page**, and export zero-copy manifests to downstream editing tools.

Instead of scraping pixels from the UI, FlowPilot intercepts Google Flow's own `batchexecute` RPC responses for exact media IDs, account/credit balances, generation states, and structured error codes (60+ mapped codes), and drives Google Flow inside **your own signed-in Chrome** through a lightweight CDP-over-WebSocket relay extension (`extension/`) that attaches only to tabs FlowPilot creates itself.

---

## Key Capabilities

- **Chrome Extension CDP Bridge (`engine: "extension"`):** Drives Google Flow inside your existing Chrome profile via `chrome.debugger` (CDP 1.3) over `ws://127.0.0.1:8002/ext/ws` — no separate browser window to keep logged in, and your personal tabs are never attached or touched. Falls back to standalone Playwright (`engine: "playwright"`) when configured.
- **Supervised & Safe Local Execution:** `supervise.py` restarts `run.py` automatically on crashes or exit code `75` with exponential backoff without ever terminating Chrome. `app/datalock.py` enforces an exclusive OS writer lock (`flowpilot-writer.lock`) with automatic `SHARED` / `TEST` mode switching (listening on port `8002`, plus `8001` in `SHARED` mode when `takeOverOriginalPort` is enabled).
- **Exact RPC Tracking & Auto-Download:** `app/services/flow_rpc.py` and `generation_tracker.py` track every queued, generating, complete, failed, or canceled tile directly from Flow's network payloads. `auto_download.py` saves completed outputs immediately via their signed URLs (with retries and concurrency limits) into `<dataDir>/projects/<projectId>/media/`.
- **Inline `@` Mentions & Reference Management:** Prompts support `@[name]` and `@[name](mediaId)` typed directly through Flow's native `@` picker (`app/engine/mentions.py`), attaching start frames, end frames, or ingredients across image and video modes.
- **16-Tool MCP Server (`/mcp/`):** Streamable HTTP MCP endpoint for agents (such as Claude Code) with a persistent attempt ledger, concurrency and pacing caps, free/routine/paid credit gating, automated contact sheets (`flow_view`), 2K/4K/720p/1080p downloads (`flow_download`), recovery (`flow_recover`), kit lifecycle management (`flow_kit`), video shot analysis (`flow_analyze`), and timed captions (`flow_captions`).
- **Configurable Flow Safety Guardrails:** User-controlled rules in `<dataDir>/mcp/flow_safety.json` (editable via dashboard or `/api/flow-safety`) handle Flow's `code 49` (unusual activity) and `code 50` (too much traffic) warnings (`wait`, `pause`, or `refresh`), optional post-warning slow mode, hit-window circuit breakers, `max_in_flight` caps, `pacing_seconds`, parallel upload limits, and automatic `Nano Banana Pro` daily-cap fallback to `Nano Banana 3`.
- **Dashboard & Kit Review Page (No Build Step):** Plain ES modules and CSS served directly from `static/`:
  - Control Center dashboard (`/`) with Overview, Projects, Project, Generate (with `@` autocomplete), Downloads, Kits, Pipeline test, Activity, Developer, Settings, and interactive API reference (`/docs.html`).
  - **Kit Review Page** (`/kits/<slug>`) featuring a virtualized review list, side-by-side comparison overlay, keyboard-first navigation, incremental polling (`?since=<rev>`), and four universal production tabs — **Document**, **Timeline**, **Final edit**, and **Scenes** — alongside category-specific asset review tabs.
- **Zero-Copy RollOut Export (`rollout-kit/1`):** Exports lightweight `rollout_kit.json` manifests (and `rollout_index.json`) referencing verified absolute disk paths with zero media duplication for direct import into [RollOut](https://github.com/abdulbasit8593-ops/RollOut).
- **Local-Origin Security:** Binds strictly to `127.0.0.1`, blocks cross-origin browser `POST`/`PUT`/`PATCH`/`DELETE` requests via `foreign_origin_guard`, restricts `/ext/ws` to `chrome-extension://` origins, and protects `/ext/cdp` with a per-process random `RELAY_TOKEN` and no-Origin check.

---

## System Architecture

```mermaid
flowchart TB
    subgraph clients["Callers and User Interfaces"]
        mcpClient["AI Agents and MCP Clients - Streamable HTTP"]
        rollout["RollOut Importer - rollout_kit.json and REST"]
        httpClient["Scripts and External Callers - HTTP and WS"]
        dashUI["Control Center Dashboard - / and /docs.html"]
        kitUI["Kit Review Page - /kits/slug - 4 Universal Tabs"]
    end

    subgraph proc["Local Process Supervisor - Windows"]
        launcher["launch_flowpilot.pyw - tray and app window"]
        supervisor["supervise.py - crash restart and backoff"]
    end

    subgraph server["FlowPilot FastAPI Server - run.py - Port 8002 and 8001"]
        datalock["datalock.py - OS writer lock - SHARED or TEST"]
        api["REST Routers - 23 modules - 161 HTTP routes"]
        wsRoot["Root WebSocket - / - live status and logs"]
        mcpSrv["MCP Server - /mcp/ - 16 tools and dispatcher"]
        queue["job_queue and submit.py - serialized prompt box"]
        safety["flow_safety.py - pacing, limits, 49 and 50 rules"]
        tracker["flow_rpc, generation_tracker and auto_download"]
        kitSvc["Kit Services - model, document, timeline, video, scenes, export"]
        pw["Playwright Engine and app/engine/js scripts"]
        bridge["CDP Bridge Relay - /ext/cdp token and /ext/ws"]
    end

    subgraph browser["User Chrome Browser - MV3 Extension"]
        extPopup["Extension Popup and Side Panel - popup.html"]
        extSW["Service Worker - background.js - chrome.debugger"]
        flowTab["Owned Google Flow Tab - flow.google.com"]
    end

    subgraph storage["Local Storage and Companion Tools"]
        dataDir["dataDir - projects, media, thumbs, uploads, downloads"]
        kitsDir["dataDir/kits - kit.py, marks, edits, rollout_kit.json"]
        mcpDir["dataDir/mcp - ledger state, flow_safety, download logs"]
        mediaTools["ffmpeg, ffprobe and optional faster-whisper"]
        scenescope["Optional SceneScope - words CLI and scene packages"]
    end

    launcher --> supervisor
    supervisor --> server
    mcpClient -->|"POST /mcp/"| mcpSrv
    rollout -->|"GET /api/kits/slug/export"| api
    httpClient --> api
    dashUI --> api
    dashUI -->|"WS /"| wsRoot
    kitUI -->|"REST and ?since=rev"| api

    datalock --> dataDir
    api --> queue
    api --> kitSvc
    api --> safety
    mcpSrv --> safety
    mcpSrv --> queue
    mcpSrv --> kitSvc
    queue --> pw
    pw -->|"connect_over_cdp"| bridge
    bridge <-->|"WS /ext/ws"| extSW
    extPopup -.->|"status and controls"| extSW
    extSW -->|"CDP 1.3 commands"| flowTab
    flowTab -->|"batchexecute events"| extSW
    bridge --> tracker
    tracker -->|"signed URL fetch"| dataDir
    tracker --> wsRoot

    mcpSrv --> mcpDir
    mcpSrv --> mediaTools
    mcpSrv --> scenescope
    kitSvc --> kitsDir
    kitSvc --> dataDir
    kitSvc --> scenescope

    classDef ui fill:#1d4ed8,stroke:#1e3a8a,color:#ffffff
    classDef core fill:#0f766e,stroke:#115e59,color:#ffffff
    classDef ext fill:#6d28d9,stroke:#4c1d95,color:#ffffff
    classDef store fill:#475569,stroke:#1e293b,color:#ffffff
    classDef sup fill:#b45309,stroke:#78350f,color:#ffffff

    class mcpClient,rollout,httpClient,dashUI,kitUI ui
    class datalock,api,wsRoot,mcpSrv,queue,safety,tracker,kitSvc,pw,bridge core
    class extPopup,extSW,flowTab ext
    class dataDir,kitsDir,mcpDir,mediaTools,scenescope store
    class launcher,supervisor sup
```

### Dual-Mode Data Lock (`app/datalock.py`)

When `run.py` starts, it resolves which data folder to write before binding sockets:
- **SHARED mode:** When no legacy FlowPilot instance occupies `originalPort` (default `8001`) or `originalAppDir`, FlowPilot acquires an exclusive lock on `<sharedDataDir>/flowpilot-writer.lock` and listens on both `port` (`8002`) and `originalPort` (`8001`, if `takeOverOriginalPort` is `true`). A watchdog checks every 10 seconds and exits with code `76` (causing `supervise.py` to exit cleanly) if another instance starts.
- **TEST mode:** When port `8001` is already active (or `"dataMode": "test"` is set), FlowPilot listens only on `8002` and writes to `testDataDir` so shared production kits are untouched.

---

## Generation Automation Flow

```mermaid
sequenceDiagram
    participant Caller as MCP Client or HTTP Caller
    participant Server as FastAPI and MCP Server
    participant Worker as Dispatcher or Job Queue
    participant Engine as Playwright and CDP Bridge
    participant Ext as Chrome Extension SW
    participant Flow as Google Flow Tab
    participant Track as flow_rpc and auto_download
    participant Disk as Local Project Archive

    Caller->>Server: Submit flow_generate or POST /api/generate
    Server->>Worker: Persist attempt in ledger or enqueue Job
    Server-->>Caller: Return batch or jobId immediately

    Note over Worker,Engine: Enforce max_in_flight, pacing_seconds, credit gate, and submit_lock
    Worker->>Engine: Resolve refs and invoke submit_generation
    Engine->>Ext: CDP cmd via /ext/cdp and /ext/ws
    Ext->>Flow: Configure settings, type prompt with @ mentions, click Generate
    Flow-->>Ext: batchexecute submit response
    Ext-->>Track: Relayed CDP network event
    Track->>Track: Parse mediaIds, workflowIds, credits, or flowError

    alt Accepted by Google Flow
        loop Until all tiles reach terminal state
            Flow-->>Track: Poll or stream status - queued, generating, complete
            Track-->>Caller: Broadcast progress over WS /
        end
        Track->>Flow: Fetch signed URL - up to 5 retries, 4 concurrent
        Flow-->>Track: Image or video bytes
        Track->>Disk: Save projects/pid/media/mediaId.ext
        Track-->>Worker: Mark attempt complete in mcp/state.json
    else Flow Error - code 49, 50, quota, or policy
        Track->>Track: Classify via flow_errors table
        Track->>Worker: Apply flow_safety rule - wait, pause, refresh, or fallback
    end

    Caller->>Server: Poll flow_wait or GET /api/generation-status
    Server-->>Caller: Return status, local paths, and structured errors
    opt Inspect or Upscale
        Caller->>Server: flow_view contact sheet or flow_download 2K or 4K
        Server->>Disk: Read or save upscaled file and return result
    end
```

### Submission & Safety Details

- **Single submission path (`app/services/submit.py`):** Every entry point (`POST /api/generate`, `POST /api/submit-generation-tracked`, `POST /api/generate-and-return`, `/api/pipeline/run`, and the MCP dispatcher) runs under `submit_lock` so settings, reference clearing, inline `@` mentions, and the Generate click never collide.
- **Attempt-keyed ledger (`app/mcp/ledger.py`, `app/mcp/dispatcher.py`):** Queued and running work is keyed by `(project, tag, attempt)` rather than tag alone, supporting priority lanes (`RANK_FRONT`, `RANK_HIGH`, `RANK_NORMAL`), active states (`queued`, `preparing`, `submitting`, `submitted`, `generating`, `reconciling`, `blocked`), and terminal states (`complete`, `partial`, `failed`, `canceled`, `lost`, `retried`).
- **Lost-click reconciliation:** Unconfirmed submissions are verified against Flow's own project records before any retry is issued, and automatic retries run only on free models (`Nano Banana Pro`, `Nano Banana 2.1`, `Nano Banana 2 Lite`, `Nano Banana 3`) or approved routine models (`Veo 3.1 - Lite [Lower Priority]`).

---

## Kit Review Page & RollOut Export

A **kit** is a self-contained project folder under `<dataDir>/kits/<slug>/` representing one complete video or ad — from initial reference study (even before any Flow generation exists) through script planning, asset generation, revision review, and final cut assembly. Open the kit index at `http://127.0.0.1:8002/kits/` (or `open_kits_app.bat` for a frameless Chrome/Edge app window) and any kit at `http://127.0.0.1:8002/kits/<slug>`.

```mermaid
flowchart LR
    subgraph sources["Kit Folder and Media - dataDir/kits/slug"]
        kitPy["kit.py and state.json"]
        analysis["analysis.md and analysis.json"]
        docFiles["document.json, brief/script.txt and claude_instructions.md"]
        revFile["revisions.json and review videos"]
        editFiles["broll/broll_page.json and video/edit.json"]
        sceneFiles["reference/videos.json and _scenescope packages"]
        secFile["sections.json and broll_marks.json"]
        archMedia["projects/pid/media - cached images and videos"]
    end

    subgraph backend["Kit Backend Services - app/services/kit_*.py"]
        model["kit_model.py - cached rev and delta model"]
        docSvc["kit_document.py"]
        tlSvc["kit_timeline.py"]
        vidSvc["kit_video.py"]
        scSvc["kit_scenes.py"]
        thumbs["kit_thumbs.py and kit_4k.py - WebP thumbs and 4K"]
        exporter["kit_export.py - zero-copy rollout-kit/1"]
    end

    subgraph ui["Kit Review Page - static/kit/index.html"]
        tabDoc["Document Tab - Script and Instructions"]
        tabTL["Timeline Tab - Before and After Review"]
        tabFE["Final Edit Tab - Clip Dock and Waveform"]
        tabCat["Category Tabs - Characters, Lines, B-rolls, Sheets"]
        tabSc["Scenes Tab - Reference SceneScope Breakdown"]
        writes["Persisted Feedback - marks, requests, notes, edit_user"]
    end

    subgraph downstream["Downstream Export"]
        manifest["rollout_kit.json and rollout_index.json"]
        rolloutApp["RollOut - native kit importer"]
    end

    kitPy --> model
    analysis --> model
    secFile --> model
    archMedia --> thumbs
    thumbs --> model
    docFiles --> docSvc
    revFile --> tlSvc
    editFiles --> vidSvc
    sceneFiles --> scSvc

    model --> tabCat
    docSvc --> tabDoc
    tlSvc --> tabTL
    vidSvc --> tabFE
    scSvc --> tabSc

    tabDoc --> writes
    tabTL --> writes
    tabFE --> writes
    tabCat --> writes

    model --> exporter
    docSvc --> exporter
    tlSvc --> exporter
    vidSvc --> exporter
    scSvc --> exporter
    archMedia -.->|"verified disk paths only"| exporter
    exporter --> manifest
    manifest --> rolloutApp

    classDef src fill:#475569,stroke:#1e293b,color:#ffffff
    classDef svc fill:#0f766e,stroke:#115e59,color:#ffffff
    classDef tab fill:#1d4ed8,stroke:#1e3a8a,color:#ffffff
    classDef out fill:#7c3aed,stroke:#4c1d95,color:#ffffff

    class kitPy,analysis,docFiles,revFile,editFiles,sceneFiles,secFile,archMedia src
    class model,docSvc,tlSvc,vidSvc,scSvc,thumbs,exporter svc
    class tabDoc,tabTL,tabFE,tabCat,tabSc,writes tab
    class manifest,rolloutApp out
```

### The Four Universal Kit Tabs

| Tab | Hash / View | Backend & Frontend | What It Does |
| --- | --- | --- | --- |
| **Document** | `#document` | `kit_document.py`, `static/kit/js/document.js` | First tab on every kit. Contains two sub-tabs (**Script** and **Instructions**, keys `1`/`2`). Renders the script with highlighted planned spans color-coded by status (idea, planned, frame/video, approved), margin thumbnails, hover preview cards, right-column thinking/reference/frame viewer, category filters, and search. Selecting any words lets you click **B-roll here** (`B`) to write a request into `requests/broll_requests.json`. **Instructions** autosaves `claude_instructions.md` and stays synced with the top bar. Live-polls every 3 s via `?since=<rev>`. |
| **Timeline** | `#timeline` | `kit_timeline.py`, `static/kit/js/timeline.js` | Shown whenever `<kit>/revisions.json` exists. Side-by-side **BEFORE** and **AFTER** synchronized video comparison sized directly to the video aspect ratio (no pillarbox bars) next to a revision notes panel separated into whole-video notes (`scope: "whole"`) and timestamped timeline notes. Syncs cuts of different speeds or lengths via `version.sync` word anchors, lets you switch which side's audio plays (`H`), supports version pickers, frame stepping (`,` / `.`), clickable numbered timeline blocks, and user-added notes. |
| **Final edit** | `#video` | `kit_video.py`, `static/kit/js/video.js` | Shown on every kit after Document (and Timeline). Combines a virtualized script-and-clip list, a synchronized cut player (or live playback over the tightened voice-over / planned timing before a render exists), and a resizable full-width timeline dock with **Script**, **Clips**, **Voice-over waveform**, and **Words** tracks (scroll, Ctrl+wheel zoom up to 260 px/s, scrub). Filters by All / Made / Start frame only / Not made yet / Change shots. Supports per-clip revision notes (`video/notes.json`) and local edit overrides — `src_in`, `speed` (`0.94x`–`3.0x`), moved cut points, and removed/covered clips (`video/edit_user.json`). |
| **Scenes** | `#scenescope` | `kit_scenes.py`, `static/kit/js/scenes.js` | Shown as the final tab when `<kit>/reference/videos.json` or `<kit>/reference/*_scenescope` packages exist. Serves SceneScope reference packages directly in place (without copying video files) with one row per scene — clip, timed captions, AI frames, and descriptions — plus a gallery of extracted b-roll reference frames (`reference/broll_refs.json`) and user-captured reference video screenshots (`POST /api/kits/{slug}/scenes/{vid}/shots`). |

### Category-Driven Asset Review Tabs

Between **Final edit** and **Scenes**, `app/services/kit_model.py` mounts whatever review sections the kit declares — no UI code changes are required for new categories:

| Kit Category | Review Sections | Backing Source |
| --- | --- | --- |
| `ugc` (AI Avatar + B-rolls) | Characters / Faces, Avatar talking (lines), B-rolls | `kit.py` (`CATEGORY = "ugc"`) + optional `broll/broll_page.json` |
| `broll-ad` (B-rolls only) | Faces, B-rolls | `broll/broll_page.json` / `kit.py` |
| `song` (AI Song Animation) | Characters, Scenes | `kit.py` |
| `cinematic-story` | Cast, Places, Shots (start, end, video, spoken line) | `kit.py` / `sections.json` |
| `animation` | Sheets, Frames, Videos | `kit.py` |
| Custom | Any declared sections | `<kit>/sections.json` (marks stored in `review_marks.json`) |

All review sections share a collapsible **How I read this video** analysis panel (`analysis.md` / `analysis.json`), Approve / Redo / Save marks (with optional redo notes), in-place prompt editing and optional comments (`prompt_notes.json`), multi-select batch actions, synchronized side-by-side take comparison, 4K upscaling (`kit_4k.py`), WebP thumbnail generation (`kit_thumbs.py`), and the legacy classic view at `/kits/<slug>/classic`.

### Exporting Kits to RollOut

Export a single kit over HTTP (pass `?save=1` to write `<kit>/rollout_kit.json`):

```bash
curl "http://127.0.0.1:8002/api/kits/<slug>/export?save=1"
```

Or batch-export every kit (and write `<dataDir>/kits/rollout_index.json`):

```bat
.venv\Scripts\python.exe tools\export_rollout_kits.py
.venv\Scripts\python.exe tools\export_rollout_kits.py my-kit-a my-kit-b
```

Each `rollout_kit.json` (`schema: "rollout-kit/1"`) bundles metadata, `analysis`, `document`, `sections`, `references`, `finalEdit`, `timeline`, `scenes`, `externalSources`, `promptNotes`, and resolution `stats` with verified POSIX disk paths so [RollOut](https://github.com/abdulbasit8593-ops/RollOut) can import kits instantaneously without copying media files.

---

## Chrome Extension

The Manifest V3 extension lives in [`extension/`](extension/) (`v1.0.3`, requires Chrome `125+`) and connects FlowPilot to your existing signed-in Chrome:

- **Files:** `manifest.json`, `background.js` (service worker), `popup.html`, `popup.js`, `popup.css`, bundled Geist font, and PNG icons (`16`/`32`/`48`/`128`).
- **How it works:** Maintains a single outbound WebSocket to `ws://127.0.0.1:8002/ext/ws` (with 20 s keepalive pings and 5 s reconnect retries). Runs `chrome.debugger` (CDP 1.3) commands and window/tab lifecycle jobs **exclusively** on tab IDs tracked in its `owned` set (`chrome.storage.session`), forwarding DevTools events back to the server's Playwright instance (`connect_over_cdp(..., is_local=False)`).
- **Popup & Side Panel:** Displays connection status, `SHARED` vs `TEST` data mode, signed-in Google account and credits, active FlowPilot tab count, and quick actions (**Show the Flow window**, **Open the dashboard**, **Open the kits**, **Reconnect**, **Pause**, **Open as side panel**).
- **Permissions:** `debugger`, `tabs`, `tabGroups`, `storage`, `alarms`, `sidePanel`, `downloads`, scoped to `flow.google.com`, `labs.google`, `127.0.0.1`, and `localhost`.
- **Important note:** Chrome displays a *"FlowPilot started debugging this browser"* banner whenever `chrome.debugger` is attached — leave it open (do not click **Cancel**; if you do, click **Reconnect** in the popup). Keep the FlowPilot Chrome window unminimized (it may sit behind other windows).

See [INSTALL-EXTENSION.md](INSTALL-EXTENSION.md) for the step-by-step installation guide.

---

## REST API & WebSocket Overview

FlowPilot mounts **161 HTTP routes** across 23 router modules under `app/api/`, **4 HTTP bridge routes** in `app/bridge/routes.py`, and **3 WebSocket endpoints**. Full interactive request/response documentation is served locally at `http://127.0.0.1:8002/docs.html` (generated from `tools/docs/build_docs.py` and `tools/docs/docs_endpoints.py`).

### WebSocket Endpoints

| Endpoint | Purpose | Access Guard |
| --- | --- | --- |
| `ws://127.0.0.1:8002/` | Dashboard live status, logs, queue, and generation tracker updates | Local origin |
| `ws://127.0.0.1:8002/ext/ws` | Chrome extension relay link (`hello`, `cmd`, `res`, `job`, `ping`, CDP events) | `Origin: chrome-extension://...` |
| `ws://127.0.0.1:8002/ext/cdp?token=...` | Internal Playwright `connect_over_cdp` endpoint | No `Origin` header + per-process `RELAY_TOKEN` |

### Main REST Endpoint Groups

| Area | Router Module | Routes | Key Endpoints |
| --- | --- | ---: | --- |
| Account & warm-up | `account.py` | 5 | `GET /api/account`, `POST /api/account/refresh`, `GET /api/accounts`, `GET /api/warmup`, `POST /api/warmup/run` |
| Browser lifecycle | `browser.py` | 3 | `POST /api/launch`, `POST /api/open-project`, `POST /api/close` |
| Extension bridge | `bridge/routes.py` | 4 | `GET /api/ext/status`, `GET /api/ext/whoami`, `POST /api/ext/show-flow`, `POST /api/ext/test-download` |
| Generation | `generation.py`, `generation_tracking.py` | 9 | `POST /api/generate`, `POST /api/submit-generation-tracked`, `GET /api/status`, `GET /api/generations`, `GET /api/generation-status`, `GET /api/generation-slots` |
| Integration & activity | `integration.py` | 11 | `POST /api/validate-settings`, `POST /api/generate-and-return`, `GET /api/generation-job`, `POST /api/gallery-sync`, `GET /api/project-list`, `POST /api/sync-projects`, `GET /api/processes`, `GET /api/activity` |
| Media & references | `media.py`, `media_tracking.py`, `gallery.py` | 22 | `POST /api/upload-media`, `POST /api/upload-media-local`, `GET /api/references`, `POST /api/apply-references`, `GET /api/prompt-state`, `GET /api/media-items`, `GET /api/gallery`, `GET /api/screenshot` |
| Downloads & fetch | `fetch.py`, `downloads.py` | 8 | `GET /api/download-options`, `POST /api/download-media`, `POST /api/download-batch`, `POST /api/download-jobs`, `GET /api/download-jobs`, `GET /api/auto-downloads` |
| Projects & archive | `projects.py`, `project_detail.py`, `archive.py`, `manifest.py` | 22 | `GET /api/projects`, `POST /api/create-project`, `POST /api/rename-project`, `POST /api/delete-project`, `POST /api/project-refresh`, `POST /api/download-project`, `GET /api/archives`, `GET /api/archive-manifest`, `POST /api/restore-missing` |
| Kits & Kit Review UI | `kit_ui.py`, `kits.py` | 50 | `GET /kits/`, `GET /kits/{slug}`, `GET /api/kits/index`, `GET /api/kits/{slug}/model`, `GET /api/kits/{slug}/export`, `GET /api/kits/{slug}/analysis`, `GET /api/kits/{slug}/document`, `GET/POST /api/kits/{slug}/timeline`, `GET /api/kits/{slug}/video`, `POST /api/kits/{slug}/video/notes`, `POST /api/kits/{slug}/video/edits`, `GET /api/kits/{slug}/scenes`, `POST /api/kits/{slug}/review/batch`, `POST /api/kits/{slug}/upscale` |
| Flow safety | `flow_safety.py` | 3 | `GET /api/flow-safety`, `PUT /api/flow-safety`, `POST /api/flow-safety/action` |
| Pipeline & studies | `pipeline.py`, `studies.py` | 10 | `POST /api/pipeline/run`, `GET /api/pipeline/{job_id}`, `GET /api/download-file`, `GET /studies/`, `GET /studies/{name}` |
| Developer & DOM debug | `developer.py`, `debug_dom.py`, `scan.py`, `local_fs.py` | 18 | `GET /api/inspect/generation`, `GET /api/flow-traffic`, `GET /api/flow-errors`, `GET /api/tabs`, `POST /api/debug/flow-error`, `GET /api/scan-ui-structure`, `POST /api/open-path` |

---

## MCP Server Tools

Enabled by default (`"mcpEnabled": true`) and mounted as Streamable HTTP at **`http://127.0.0.1:8002/mcp/`** (note the trailing slash; in `SHARED` mode with `takeOverOriginalPort: true`, `http://127.0.0.1:8001/mcp/` also responds). See [docs/MCP_GUIDE.md](docs/MCP_GUIDE.md) for the full tool manual.

| Tool | Purpose |
| --- | --- |
| `flow_status` | Brief or full snapshot of server health, extension connection, account/credits, active project, queue, and safety state. |
| `flow_project` | Switch to (`use`) or create (`create`) a Google Flow project. |
| `flow_recall` | Query prior `projects`, `history`, `media`, or `shot` records from the local MCP ledger and archive. |
| `flow_generate` | Enqueue one or many image/video generations (or an entire kit stage via `kit=..., stage=...`) with credit gating and pacing. |
| `flow_wait` | Block efficiently until a `batch`, `tags`, `items`, or `all` active attempts finish or reach a pause/error state. |
| `flow_view` | Inspect generated images or video contact sheets/frames directly (`auto`, `sheet`, `frames`, `first`). |
| `flow_download` | Download targets at `original`, `2k`, `4k`, `720p`, or `1080p` (and optionally re-upload as a start frame). |
| `flow_upload` | Upload local image files into a Flow project (in parallel up to `uploads_at_once`) and return their media IDs. |
| `flow_annotate` | Approve, reject, or attach notes/metadata to generated targets in the ledger. |
| `flow_cancel` | Cancel queued work by `batch`, `tags`, or `all` (or forget stuck running entries). |
| `flow_recover` | Recover browser or queue state (`auto`, `refresh`, `hard_refresh`, `relaunch`, `resume`, `forget_stuck`). |
| `flow_inspect` | Inspect raw diagnostic records for an `item`, `generation`, `batch`, `upload`, `media`, `screenshot`, `page`, or `flow_error`. |
| `flow_api` | Escape hatch for calling any local FlowPilot `GET` or `POST` REST route directly. |
| `flow_kit` | Full kit lifecycle across 15 actions: `new`, `use`, `list`, `validate`, `render`, `plan`, `status`, `mark`, `approve_unmarked`, `collect`, `texts`, `page`, `think`, `check`, `refs`. |
| `flow_analyze` | Split a reference video into shots and contact sheets (and optional word-timed transcript) using `ffmpeg` / `faster-whisper`. |
| `flow_captions` | Generate word-timed SRT captions aligned to a script from audio using `faster-whisper` or `ffmpeg`. |

---

## Agent Skills & Documentation

- [`flow-animation-skill/`](flow-animation-skill/) — Agent skill for producing full animated ads on Google Flow through the MCP (`SKILL.md`, `references/`, helper scripts, and a clean fictional example kit at `assets/kit_template/kit.py`).
- [`ugc-studio-skill/`](ugc-studio-skill/) — Agent skill for AI Avatar + B-roll UGC production (`SKILL.md`, `references/`, plus `read_voice.py`, `retake_words.py`, and `voice_match.py`).
- [`docs/`](docs/) — Detailed internal guides and specifications:
  - `EXTENSION.md` — Extension architecture, bridge protocol, data lock, and safety changes.
  - `FUNCTIONS.md` — Complete codebase function and layout reference.
  - `INTEGRATION_GUIDE.md` — Guide for integrating FlowPilot into external apps.
  - `MCP_GUIDE.md`, `MCP_PLAN.md`, `MCP_ACCEPTANCE.md` — MCP handbook, design, and acceptance criteria.
  - `KIT_STANDARD.md`, `UI_ARCHITECTURE.md`, `KEYBOARD.md`, `DOCUMENT_TAB.md`, `TIMELINE_TAB.md`, `VIDEO_TAB.md`, `AUDIO_TRACK.md` — Kit specification, frontend architecture, shortcuts, and tab references.
  - `UNDERSTANDING_THE_WORKFLOW.md`, `FLOW_SKILL_PLAN.md` — End-to-end workflow overview and skill design.

---

## Repository Structure

```text
FlowPilot-API/
├── run.py                      # FastAPI + Uvicorn entrypoint (Proactor loop on Windows)
├── supervise.py                # Process supervisor (restart on crash / exit 75, backoff)
├── launch_flowpilot.pyw        # Windowless Windows launcher & Chrome app-window wrapper
├── start_flowpilot.bat         # Start server under supervise.py in a console window
├── stop_flowpilot.bat          # Stop the supervised server (leaves Chrome untouched)
├── open_kits_app.bat           # Open /kits/ in a dedicated Chrome/Edge app window
├── config.example.json         # Sanitized config template -> copy to config.json
├── .mcp.example.json           # Sanitized MCP config template -> copy to .mcp.json
├── requirements.txt            # Python dependencies
├── INSTALL-EXTENSION.md        # Step-by-step Chrome extension install guide
├── app/
│   ├── main.py                 # FastAPI app, lifespan, origin guard, middleware, mounts
│   ├── config.py               # Pydantic Config model and derived data paths
│   ├── datalock.py             # Exclusive OS lock & SHARED / TEST mode watchdog
│   ├── restart.py              # Clean supervisor restart signaling (exit 75)
│   ├── winfix.py               # Windows QuickEdit disable & socket keep-accepting fix
│   ├── ws.py                   # Root WebSocket connection manager & status broadcaster
│   ├── api/                    # 23 REST router modules (generation, kits, kit_ui, ...)
│   ├── bridge/                 # CDP-over-WebSocket relay (routes.py, relay.py, engine.py)
│   ├── engine/                 # Playwright automation & 49 in-page JS helpers (engine/js/)
│   ├── mcp/                    # 16-tool MCP server, dispatcher, ledger, safety, kit, ugc
│   └── services/               # flow_rpc, tracker, auto_download, job_queue, kit_*.py
├── extension/                  # Chrome Manifest V3 extension (background.js, popup, icons)
├── static/
│   ├── index.html              # Control Center dashboard (plain ES modules + app.css)
│   ├── docs.html               # Generated interactive REST & WebSocket API reference
│   ├── study.html              # Reference animation study viewer
│   ├── ugc_review.html         # Classic UGC kit review page
│   ├── css/ & js/              # Dashboard stylesheet, components, and views
│   └── kit/                    # Kit Review Page (index.html, kit.css, icons, js/*.js)
├── flow-animation-skill/       # Animated-ad MCP skill & fictional example kit
├── ugc-studio-skill/           # UGC avatar + B-roll MCP skill & voice analysis helpers
├── docs/                       # Architecture, MCP, extension, and kit tab docs
├── tools/                      # Doc generators, RollOut batch exporter, icon & perf tools
└── tests/                      # Offline unit tests, smoke suite, live & dashboard tests
```

---

## Prerequisites & Setup

### Prerequisites

- **OS:** Windows 10/11 (primary target; `supervise.py`, `launch_flowpilot.pyw`, and `winfix.py` use Windows APIs/PowerShell).
- **Python:** 3.10 or newer.
- **Google Chrome:** 125 or newer, signed in to Google Flow (`https://flow.google.com`).
- **FFmpeg:** Required on `PATH` (or via `ffmpegPath` in `config.json`) for video contact sheets (`flow_view`), kit thumbnails, shot analysis (`flow_analyze`), and captions (`flow_captions`).
- **Optional:**
  - `faster-whisper` (listed in `requirements.txt`) for offline CPU word-timed transcription when SceneScope is not installed.
  - **SceneScope** (configured via `scenescopeDir` or `SCENESCOPE_DIR`) for forced-alignment word timing (`scenescope words`) and viewing `*_scenescope` reference packages in the **Scenes** tab.

### 1. Install Dependencies

```bat
python -m venv .venv
.venv\Scripts\pip install -r requirements.txt
```

If you plan to use standalone Playwright mode (`"engine": "playwright"`), also install Chromium:

```bat
.venv\Scripts\python -m playwright install chromium
```

### 2. Create Local Configuration

```bat
copy config.example.json config.json
copy .mcp.example.json .mcp.json
```

Edit `config.json` to match your desired `dataDir`, `port`, and optional `scenescopeDir`. Both `config.json` and `.mcp.json` are gitignored.

### 3. Load the Chrome Extension

1. Open `chrome://extensions` in Google Chrome and enable **Developer mode**.
2. Click **Load unpacked** and select the `extension/` folder inside this repository.
3. Pin **FlowPilot** to the Chrome toolbar (see [INSTALL-EXTENSION.md](INSTALL-EXTENSION.md) for details).

### 4. Start the Server

Choose one launch method (never run with `uvicorn --reload`, because `run.py` owns the Windows `ProactorEventLoop` required by Playwright):

```bat
start_flowpilot.bat                                    REM supervised console (recommended)
.venv\Scripts\python.exe supervise.py                  REM supervisor directly
.venv\Scripts\python.exe run.py                        REM unsupervised server
.venv\Scripts\pythonw.exe launch_flowpilot.pyw         REM background + Chrome app window
```

Open the interfaces:
- **Dashboard:** `http://127.0.0.1:8002/` (also `http://127.0.0.1:8001/` in `SHARED` mode)
- **Kit Review Page:** `http://127.0.0.1:8002/kits/` (or run `open_kits_app.bat`)
- **API Docs:** `http://127.0.0.1:8002/docs.html`
- **MCP Endpoint:** `http://127.0.0.1:8002/mcp/`

To connect Claude Code globally to the MCP server:

```bash
claude mcp add --transport http --scope user flowpilot http://127.0.0.1:8002/mcp/
```

To stop the background server (without closing Chrome):

```bat
stop_flowpilot.bat
```

---

## Configuration

All keys live in `config.json` (camelCase, loaded by `app/config.py`). Templates are provided in [`config.example.json`](config.example.json).

| Key | Example Value | Description |
| --- | --- | --- |
| `port` | `8002` | Primary HTTP/WebSocket listen port on `127.0.0.1`. |
| `engine` | `"extension"` | `"extension"` (your Chrome via MV3 relay) or `"playwright"` (managed Chromium). |
| `flowUrl` | `"https://flow.google.com"` | Google Flow entry URL opened in FlowPilot's tab. |
| `chromeProfilePath` | `"./user_data"` | Persistent Chrome profile directory (used when `engine` is `"playwright"`). |
| `useActualChromeChannel` | `false` | Use installed Chrome channel instead of Playwright Chromium (`playwright` mode). |
| `headless` | `false` | Run managed Chromium headless (`playwright` mode only). |
| `chromeExtensionPath` | `null` | Optional unpacked extension path passed to Playwright (`playwright` mode only). |
| `dataMode` | `"auto"` | Data lock mode: `"auto"`, `"shared"`, or `"test"`. |
| `dataDir` | `"./data"` | Base folder for `projects/`, `kits/`, `mcp/`, `uploads/`, `downloads/`, `clips/`. |
| `sharedDataDir` | `"./data"` | Shared data directory used in `SHARED` mode (defaults to `dataDir`). |
| `testDataDir` | `"./data-test"` | Isolated data directory used in `TEST` mode when port `8001` is busy. |
| `originalAppDir` | `null` | Optional path to a legacy FlowPilot folder checked by `datalock.py`. |
| `originalPort` | `8001` | Secondary port checked by `datalock.py` (and claimed in `SHARED` mode). |
| `takeOverOriginalPort` | `true` | Listen on `originalPort` as well when in `SHARED` mode. |
| `debugScreenshotsDir` | `"debug/screenshots"` | Directory where failure screenshots are saved and served at `/debug/screenshots`. |
| `scenescopeDir` | `"../SceneScope"` | Optional path to SceneScope (overridable via `SCENESCOPE_DIR` env var). |
| `flowMaxConcurrent` | `25` | Upper bound on concurrent generations across all Flow project lanes. |
| `mcpMaxParallel` | `25` | Default per-batch concurrency cap for the MCP dispatcher. |
| `mcpPacingSeconds` | `8` | Minimum seconds between consecutive Generate clicks account-wide. |

Additional optional keys defined in `app/config.py` include `autoLaunchBrowser`, `mcpEnabled`, `ffmpegPath`, `kitsDir`, `whisperModel` (`"small"`), `autoDownloadFinished` (`true`), `kitSheetModel` (`"Nano Banana 3"`), `kitFrameModel` (`"Nano Banana 3"`), `kitVideoModel` (`"Veo 3.1 - Lite [Lower Priority]"`), `kitRealisticModel` (`"Omni 1.2 Flash"`), `freeModels`, and `routineModels`.

---

## Testing

```bat
REM Offline unit tests (parsers, routing, dispatcher, safety, kit logic)
.venv\Scripts\python.exe -m unittest discover -s tests/unit -t .

REM Read-only endpoint smoke test against a running server
.venv\Scripts\python.exe tests\smoke_all.py

REM Live scenario tests (00-15) against a running server in "FlowPilot API tests"
.venv\Scripts\python.exe tests\run.py

REM Dashboard verification checks
.venv\Scripts\python.exe tests\dashboard\verify_overview.py
```

> **Note:** Two unit test modules (`tests/unit/test_ugc_kit.py` and `tests/unit/test_omni_12.py`) expect a local `kits_seed/` template folder that is intentionally excluded from this public repository (see below). All other unit tests run standalone offline.

---

## Notes on Excluded Data, Media & Runtime Folders

The following directories and files are excluded from this repository and listed in `.gitignore` — they are created automatically at runtime, supplied locally, or intentionally kept private:

- **`config.json` & `.mcp.json`:** Machine-specific paths and local MCP URLs; create them from `config.example.json` and `.mcp.example.json`.
- **`user_data/`:** Persistent Chrome profile containing live Google sign-in cookies/sessions. Never commit or share.
- **`data/` & `data-test/`:** Runtime project archives, downloaded images/videos, thumbnails, kits, and MCP ledger state (auto-created on startup via `CFG.ensure_dirs()`).
- **`debug/` & `logs/`:** Runtime failure screenshots (`debug/screenshots/`) and supervisor logs (`logs/flowpilot.log`).
- **`kits_seed/`:** Excluded because the local seed folder contained real client product photography and client ad scripts. To use `flow_kit(action="new", seed="<name>")`, place your own template folders under `kits_seed/<name>/` (with `kit.py` and any `refs/` assets). For animated kits, `flow_kit(action="new")` copies the clean fictional example in `flow-animation-skill/assets/kit_template/kit.py` automatically.
- **`animation-skill/`:** Legacy non-FlowPilot Higgsfield skill containing client-specific scripts and a large diagram export; superseded by `flow-animation-skill/` in this repository.
- **`docs/screens/`:** Large walkthrough PNG screenshots of client kits (~18.6 MB) excluded to keep the repository lean and private-data-free.
- **`*.zip` bundles:** Pre-packaged `FlowPilot-Chrome-Extension.zip`, `flow-animation-skill.zip`, and `animation-skill.zip` are omitted because the uncompressed `extension/` and `flow-animation-skill/` sources are tracked directly.
- **`_backup_*/` & `_design_reference/`:** Local backup snapshots and private design reference captures.
