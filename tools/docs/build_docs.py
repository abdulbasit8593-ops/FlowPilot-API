"""Writes static/docs.html - the API reference served at /docs.html - from
docs_endpoints.py (one entry per endpoint) and the guide sections below.

    .venv\\Scripts\\python.exe tools\\docs\\build_docs.py

Update docs_endpoints.py (and the sections here) with every API change, then run it."""
import html
import re
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(HERE))
from app.services.flow_errors import table  # noqa: E402

from docs_endpoints import E  # noqa: E402

OUT = ROOT / "static" / "docs.html"


def esc(s):
    return html.escape(s or "", quote=False)


def slug(s):
    return re.sub(r"[^a-z0-9]+", "-", s.lower()).strip("-")


def code_block(s):
    return f"<pre><code>{esc(s)}</code></pre>"


CSS = r"""
:root{--bg:#0b0b0e;--panel:#111114;--raised:#18181d;--border:#23232a;--border-strong:#34343d;--text:#e2e2e8;--strong:#f7f7f9;
--muted:#aeaeba;--dim:#80808c;--accent:#b39cff;--accent-bg:#1b1633;--ok:#3ddc97;--ok-bg:#0a2a1d;--flow:#c9b8ff;--bad:#ff7b7b;--bad-bg:#3a1212;
--warn:#ffc857;--warn-bg:#2d2208;--new:#6db3ff;--mono:'JetBrains Mono',ui-monospace,monospace;--sans:Inter,system-ui,-apple-system,'Segoe UI',sans-serif}
*{box-sizing:border-box;margin:0;padding:0}
html{scroll-behavior:smooth}
body{background:var(--bg);color:var(--text);font:15px/1.65 var(--sans);-webkit-font-smoothing:antialiased}
a{color:var(--new);text-decoration:none}a:hover{text-decoration:underline}
code{font-family:var(--mono);font-size:.86em}
.layout{display:grid;grid-template-columns:260px minmax(0,1fr);max-width:1400px;margin:0 auto}
.side{position:sticky;top:0;height:100vh;overflow-y:auto;padding:24px 14px 60px 22px;border-right:1px solid var(--border)}
.side h1{font-size:18px;color:var(--strong)}.side .tag{color:var(--dim);font:12px var(--mono);display:block;margin:2px 0 14px}
.side input{width:100%;background:var(--panel);border:1px solid var(--border);color:var(--text);border-radius:8px;padding:8px 10px;font:12.5px var(--mono);margin-bottom:12px}
.side a{display:block;color:var(--muted);font-size:13px;padding:4px 8px;border-radius:6px}.side a:hover{background:var(--raised);color:var(--text);text-decoration:none}
.side .grp{color:var(--dim);font-size:10.5px;font-weight:600;text-transform:uppercase;letter-spacing:.08em;margin:14px 0 4px 8px}
.side .sub{padding-left:20px;font-size:12.5px}
main{padding:32px 40px 120px;min-width:0}
section{margin-bottom:44px;scroll-margin-top:16px}
h2{font-size:24px;color:var(--strong);margin-bottom:10px;padding-bottom:8px;border-bottom:1px solid var(--border)}
h3{font-size:17px;color:var(--strong);margin:22px 0 8px}
h4{font-size:12px;color:var(--muted);text-transform:uppercase;letter-spacing:.06em;margin:14px 0 6px}
p{color:var(--muted);margin-bottom:10px;max-width:92ch}p strong,li strong{color:var(--text)}
ul,ol{margin:0 0 12px 22px}li{color:var(--muted);margin-bottom:5px;max-width:90ch}
p code,li code,td code{background:var(--raised);border:1px solid var(--border);border-radius:5px;padding:1px 6px;color:var(--flow)}
pre{background:#08080a;border:1px solid var(--border);border-radius:10px;padding:12px 14px;white-space:pre-wrap;overflow-wrap:anywhere;margin:8px 0 12px;font-size:12.6px;line-height:1.55}
pre code{color:#d9d4ff}
.card{background:var(--panel);border:1px solid var(--border);border-radius:12px;padding:16px 18px;margin-bottom:14px}
.note{border-left:3px solid var(--accent);background:var(--accent-bg);padding:10px 14px;border-radius:0 8px 8px 0;color:var(--text);margin:10px 0 14px;font-size:14px}
.warn{border-left-color:var(--warn);background:var(--warn-bg)}
.ep{background:var(--panel);border:1px solid var(--border);border-radius:12px;margin-bottom:12px;overflow:hidden}
.ep-head{display:flex;gap:10px;align-items:center;flex-wrap:wrap;padding:11px 16px;background:var(--raised);border-bottom:1px solid var(--border)}
.ep-path{font:600 14px var(--mono);color:var(--strong);word-break:break-all}.ep-sum{color:var(--muted);font-size:13.5px}
.ep-body{padding:12px 16px}
.chip{font:600 11px var(--mono);border-radius:6px;padding:2px 8px}.get{background:#10233d;color:var(--new);border:1px solid #1f4b85}
.post{background:var(--ok-bg);color:var(--ok);border:1px solid #145c3f}.ws{background:var(--accent-bg);color:var(--accent);border:1px solid #4b3aa0}
table{width:100%;border-collapse:collapse;font-size:13.5px;margin:8px 0 14px}
th,td{text-align:left;padding:7px 10px;border-bottom:1px solid var(--border);vertical-align:top}
th{color:var(--muted);font-weight:600;font-size:12px;text-transform:uppercase;letter-spacing:.04em}
td{color:var(--text)}td.m{font-family:var(--mono);font-size:12px;color:var(--flow);white-space:nowrap}
.flow{display:flex;flex-wrap:wrap;gap:6px;align-items:center;margin:8px 0 14px}
.flow span{background:var(--raised);border:1px solid var(--border-strong);border-radius:8px;padding:6px 10px;font-size:13px;color:var(--text)}
.flow i{color:var(--dim);font-style:normal}
.cat-policy{color:var(--warn)}.cat-quota{color:var(--bad)}.cat-capacity{color:var(--new)}
@media(max-width:900px){.layout{grid-template-columns:1fr}.side{position:static;height:auto;border-right:none;border-bottom:1px solid var(--border)}main{padding:20px 16px 80px}}
"""

INTRO = r"""
<section id="overview"><h2>FlowPilot API</h2>
<p><strong>FlowPilot</strong> drives <strong>Google Flow</strong> (flow.google.com) for you through a real, signed-in Chrome that it controls with Playwright, and gives other programs a plain HTTP + WebSocket API to it: generate images and videos, follow every output to the end, get Google Flow's own error text when something fails, upload references, keep a local archive of projects, and know which Google account and which projects you are working with.</p>
<p>It reads Google Flow's <strong>own data</strong> wherever it can - the same requests Flow's web page makes - instead of reading pixels off the screen. That is what makes the answers exact: the media ids of a generation come from Flow's answer to Generate, the status comes from Flow's status endpoint, the error message is the one Flow shows, the project list comes from Flow's project-list endpoint.</p>
<div class="flow"><span>your app</span><i>→ HTTP / WebSocket →</i><span>FlowPilot (127.0.0.1:8001)</span><i>→ Playwright →</i><span>Chrome: generation tab + scan tab</span><i>→</i><span>Google Flow</span></div>
<p>The dashboard runs at <a href="/">http://127.0.0.1:8001/</a>. This page is at <code>/docs.html</code>.</p>
</section>

<section id="quick-start"><h2>Quick start</h2>
<ol>
<li>Install once: <code>python -m venv .venv</code>, <code>.venv\Scripts\pip install -r requirements.txt</code>, <code>.venv\Scripts\python -m playwright install chromium</code>.</li>
<li>Check <code>config.json</code> (below), then start the server: <code>.venv\Scripts\python.exe run.py</code>. Never start it with <code>uvicorn --reload</code>: Playwright needs the event loop <code>run.py</code> sets up.</li>
<li>Chrome opens by itself on Google Flow. The first time, sign in to your Google account in that window; the profile folder remembers it.</li>
<li>Open the dashboard. The <strong>warm-up</strong> panel shows the API checking the account, its projects and your archive; when it says <em>Up to date</em> everything is current.</li>
</ol>
<h3>config.json</h3>
<table><tr><th>key</th><th>meaning</th><th>default</th></tr>
<tr><td class="m">port</td><td>HTTP port (the API listens on 127.0.0.1 only)</td><td class="m">8001</td></tr>
<tr><td class="m">dataDir</td><td>where archives, the registry, thumbnails, uploads and downloads are written</td><td class="m">…\flow-pilot-testing-data</td></tr>
<tr><td class="m">chromeProfilePath</td><td>the Chrome profile (keeps you signed in)</td><td class="m">user_data</td></tr>
<tr><td class="m">autoLaunchBrowser</td><td>open Chrome when the server starts</td><td class="m">true</td></tr>
<tr><td class="m">headless</td><td>hide the Chrome window (Flow works best visible)</td><td class="m">false</td></tr>
<tr><td class="m">useActualChromeChannel</td><td>use installed Google Chrome instead of Playwright's Chromium</td><td class="m">false</td></tr>
<tr><td class="m">debugScreenshotsDir</td><td>failure screenshots</td><td class="m">debug/screenshots</td></tr></table>
</section>

<section id="how-it-works"><h2>How it works</h2>
<h3 id="tabs">Two tabs, three locks</h3>
<p>Chrome has a <strong>generation tab</strong> (settings, prompt, Generate, uploads, references) and a <strong>scan tab</strong> (project scans, refreshes, archive downloads, the project list fallback, liked-video sweeps). A long scan never blocks a generation and never navigates the tab you generate in. Each tab is used by one operation at a time (<code>engine_lock</code>, <code>scan_lock</code>); a whole submission - settings, references, prompt, Generate - runs under <code>submit_lock</code>, so two submissions can never mix their settings.</p>
<h3 id="feed">Flow's own data</h3>
<p>A listener on the browser sees every answer Flow's page receives. From it the API learns the signed-in account and credits, every media record (ids, prompt, model, status, errors, signed download URLs) and Flow's answer to every submission and upload. For a few things the API asks Flow itself, from a Flow tab, with the same read-only requests Flow's page uses - never anything that changes data:</p>
<table><tr><th>Flow endpoint</th><th>used for</th></tr>
<tr><td class="m">GetProjects</td><td>the account's project list, page by page, newest-modified first, with covers</td></tr>
<tr><td class="m">GetProjectContents</td><td>every media item of one project (change detection, <code>/api/media-gallery</code>)</td></tr>
<tr><td class="m">BatchCheckAsyncVideoGenerationStatus</td><td>the status of in-flight outputs (generation tracking)</td></tr>
<tr><td class="m">GetMedia</td><td>a fresh signed download URL for one media item</td></tr>
<tr><td class="m">GetCredits</td><td>the credit balance</td></tr></table>
<h3 id="accounts">Accounts and projects</h3>
<p>Every Flow page load tells the API which Google account is signed in (gaia id, email, name, avatar). Each project belongs to the account whose project list contained it. <code>GET /api/project-list</code> shows only the current account's projects; <code>?account=all</code> shows everything with its owner. Signing in to Flow with another Google account is noticed at once: the API logs it, pushes an <code>account</code> frame with <code>switched:true</code>, and runs the warm-up for the new account. Deleted projects are detected only within the account whose complete list was read, never across accounts.</p>
<h3 id="warmup">Warm-up</h3>
<p>At start-up, and whenever the account changes, the API brings its cached data up to date before the dashboard treats it as current:</p>
<div class="flow"><span>1 · Chrome and Flow</span><i>→</i><span>2 · signed-in account</span><i>→</i><span>3 · credits</span><i>→</i><span>4 · project list (new / renamed / deleted)</span><i>→</i><span>5 · archived projects vs Flow</span></div>
<p>Step 5 asks Flow for each archived project's media (one request per project) and compares the newest item with the last time the API read that project. Projects with a few new items get their new rows read right away; projects with more than 60 new items are flagged so their page offers a full rescan. Follow it with <code>GET /api/warmup</code> or the <code>warmup</code> WebSocket frames; the dashboard shows it as a loading panel. Opening a project page in the dashboard runs the same check for that project (<code>POST /api/project-check</code>), and opening the Projects page checks the project list.</p>
<h3 id="tracking">Generation tracking</h3>
<p>When Generate is pressed, Google Flow answers with one media id per requested output (a video submission answers with in-flight records, an image submission with the finished images). The session follows exactly those ids:</p>
<div class="flow"><span>submitted</span><i>→</i><span>queued</span><i>→</i><span>generating</span><i>→</i><span>complete · partial · failed · lost · timeout</span></div>
<ul>
<li><strong>Status</strong> comes from Flow's status endpoint, asked every 3 s for every unfinished output, whichever project the browser shows. Flow's own mapping: 6 scheduled (queued), 1 or 2 pending (generating), 3 success, 4 or 7 failed, 5 canceled.</li>
<li><strong>Progress</strong> is Flow's own percentage, read from the generation tab when it shows the project (a read of the visible grid, no scrolling).</li>
<li><strong>complete</strong>: every output finished · <strong>partial</strong>: some failed · <strong>failed</strong>: none finished · <strong>lost</strong>: Flow never reported the outputs (3 minutes) · <strong>timeout</strong>: not finished after 40 minutes.</li>
<li>An image submission is answered only when the images are done. If Flow took the request but has not answered within 2 minutes, the submit call still succeeds with <code>submitStatus: "sent"</code> and no media ids yet; the session picks up its outputs by prompt as soon as Flow reports them.</li>
<li>Generations started by hand in the Chrome window are noticed in Flow's data and tracked as <code>external</code> sessions.</li>
<li>When a batch finishes, the new rows are read into the project's archive (top of the grid only) and the dashboard's gallery shows them.</li>
<li>Flow runs at most <strong>6</strong> generations at once; submissions wait for a slot (<code>waitForSlot</code>).</li>
</ul>
<h3 id="errors">Errors: Google Flow's own words</h3>
<p>Every failure carries what Flow said. A refusal at submission (quota, throttling, a prompt rejected before it starts) comes back from the submit call as <code>success:false</code> with Flow's message in <code>error</code> and the details in <code>flowError</code>. A failure while rendering appears in the session's <code>errors</code>, one per failed output:</p>
<pre><code>{"mediaId": "bfd39489-…", "code": 12, "name": "PUBLIC_ERROR_PROMINENT_PEOPLE_FILTER_FAILED",
 "message": "This prompt might violate our policies about generating prominent people. Please try a different prompt or send feedback.",
 "category": "policy", "kind": "video", "reasons": ["PROMINENT_PERSON"], "statusCode": 4,
 "title": "Failed", "disclaimer": "You have not been charged for this generation.", "notCharged": true}</code></pre>
<ul>
<li><code>message</code> is the text Flow shows (Flow's own message table, <a href="#error-codes">below</a>); <code>code</code>/<code>name</code> are Flow's error code; <code>category</code> is policy, quota, capacity, timeout or failed; <code>reasons</code> are the filter reasons Flow named.</li>
<li><code>title</code>, <code>disclaimer</code>, <code>note</code> and <code>flowTileText</code> are read from Flow's error tile when the project is on screen.</li>
<li><code>GET /api/flow-errors</code> lists recent errors with their request context; <code>GET /api/flow-traffic</code> shows the raw requests and answers.</li>
</ul>
<h3 id="uploads">Uploads and references</h3>
<p>An upload works in every mode of Flow's prompt box and never changes its settings or what is attached: image and ingredients modes use Flow's "+" menu, frames mode an empty Start / End slot's picker (nothing gets picked), frames mode with both slots filled the prompt's "@" menu (the prompt text is put back exactly), and a brand-new empty project works too. It completes when Flow's upload answer names the file and its new media id.</p>
<p>Frames mode takes images as start / end frames; ingredients mode takes images (Veo uses 3; videos need Omni 1.1 Flash); image mode takes reference images. Flow keeps the previous generation's references, so a submission that carries references or @ references starts from a clean prompt box (Flow's own "Clear prompt"); one with neither uses what is attached now (e.g. by <code>/api/select-media</code>); <code>keepReferences</code> true / false forces either way, and generate-and-return always starts clean. Then it attaches what the request asks for: <code>references</code> as <code>[{mediaId, role: start|end|ingredient}]</code> or <code>{start, end, ingredients}</code>. Step by step: <code>/api/clear-prompt</code>, <code>/api/apply-references</code>, <code>/api/prompt-state</code>.</p>
<h3 id="mentions">@ references in the prompt</h3>
<p>A prompt can reference this project's images the way you do in Flow: type <code>@</code> and the image's name. In the API the reference is written inline:</p>
<pre><code>"From @[Pond.png](e2daee0d-4df3-49fa-b5b3-c5cfdedaf84f) to @[Shore.png], soft light"
@[Name]            by Flow's name for the image (its upload file name or its caption)
@[Name](mediaId)   exact - two images can share a name</code></pre>
<p>Each one is typed through Flow's <strong>own</strong> "@" menu, so Flow makes the chip and attaches the image exactly as for a person. Flow's rules, verified on Flow:</p>
<ul>
<li>"@" opens the menu only at the start of the prompt or after a space or line break; "@" inside a word (an e-mail address) is plain text. A lone "@" after a space cannot be plain text in Flow (closing the menu deletes it) and is left out with a warning.</li>
<li><strong>Video · frames</strong>: the first reference becomes the <em>start</em> frame, the second the <em>end</em> frame, every later one <em>replaces the start</em> frame. A replaced image's chip stays in the text, marked invalid (<code>mention-chip-invalid</code>, <code>valid: false</code> in <code>/api/prompt-state</code>). Flow uses an end frame only together with a start frame (alone it is shown disabled: <code>endDisabled: true</code>).</li>
<li><strong>Video · ingredients</strong>: each reference is one more ingredient; Veo uses the first 3 and needs 8 s (more are shown disabled).</li>
<li><strong>Image</strong>: each reference is one more reference image.</li>
</ul>
<p>The typed result is checked against Flow's box (the words between the chips and the chips themselves); a mismatch, or a name Flow's menu does not list, fails the call before anything is generated - with a screenshot. The dashboard's Generate page does the same: "@" after a space opens the project's images, typing filters by name, Enter picks.</p>
<h3 id="downloads">Several downloads at once</h3>
<p><code>POST /api/download-jobs</code> takes a list of media and a quality and follows every item: <code>queued → requesting → upscaling → saving → done | failed</code>. An image at 2K / 4K is upscaled by Flow: the scan tab is held only for the menu click, then Flow works on its side and its answer carries the picture, matched to the image by id - so several upscales run at the same time (default 6). Flow also hands each upscale to the browser as a download; that copy is dropped, so every image is saved once, as <code>&lt;Title&gt;_4K_&lt;time&gt;.jpg</code> in dataDir/downloads. A tab is never reloaded while an upscale runs in it; a request the browser dropped anyway is asked again.</p>
<h3 id="screenshots">Screenshots of failures</h3>
<p>Every failed answer that involves the browser carries a screenshot of Google Flow at that moment:</p>
<pre><code>{"success": false, "error": "No image called \"x.png\" in this project's @ menu (no match).",
 "screenshot": {"url": "/debug/screenshots/fail_set_prompt_1791173099599.png", "path": "C:\\…\\fail_set_prompt_1791173099599.png",
                "file": "fail_set_prompt_1791173099599.png", "tab": "gen", "label": "set_prompt", "takenAt": "2026-10-05T04:07:12.300Z"}}</code></pre>
<p>Failed generations (<code>screenshot</code> on the session), uploads, download items and jobs carry one too. Open <code>url</code> on this server; the dashboard shows it next to the error.</p>
<h3 id="files">Getting the files</h3>
<p>Media bytes come from Flow's signed URLs (<code>flow-content.google/…?Expires=…&amp;Signature=…</code>), plain downloads without cookies. When no fresh URL is known, Flow's GetMedia endpoint is asked for one. Only when that fails does the scan tab hover the tile or use Flow's Download menu. Quality downloads (1080p, 4K) always go through Flow's Download menu and never pick a paid option unless asked.</p>
<h3 id="disk">Data on this PC (dataDir)</h3>
<table><tr><th>path</th><th>content</th></tr>
<tr><td class="m">registry/projects.json</td><td>every project: uid (PRJ-0001), name, owner, Flow's last-modified time, when the API last read it</td></tr>
<tr><td class="m">registry/accounts.json</td><td>every Google account seen, the current one, credits, project-list sync times</td></tr>
<tr><td class="m">registry/generations/&lt;projectId&gt;.json</td><td>generations with stable ids (GEN-00001), clip index, downloads, image hashes</td></tr>
<tr><td class="m">projects/&lt;projectId&gt;/manifest.json</td><td>the archived project: rows in Flow's order, tiles, local file paths</td></tr>
<tr><td class="m">projects/&lt;projectId&gt;/media, thumbs</td><td>archived files and thumbnails</td></tr>
<tr><td class="m">project_thumbnails/</td><td>project covers</td></tr>
<tr><td class="m">uploads/, downloads/</td><td>files you uploaded; quality downloads and pipeline files</td></tr></table>
</section>

<section id="conventions"><h2>Requests and answers</h2>
<p>Every endpoint answers JSON <code>{"success": true, …}</code> or <code>{"success": false, "error": "…", "screenshot": {…}}</code> with an HTTP status: 400 for a bad request, 404 for something unknown, 409 for a conflict (busy, no free slot, not inside a project), 422 for settings, prompts or references Flow did not take, 502 when Google Flow refused or did not answer, 500 otherwise. Failures other than 400 / 404 carry a screenshot of Flow. Bodies are JSON (<code>Content-Type: application/json</code>). Ids: Flow project ids and media ids are UUIDs; the API also gives projects <code>PRJ-0001</code> and generations <code>GEN-00001</code> ids that survive rescans.</p>
</section>
"""

WS = r"""
<section id="websocket"><h2>WebSocket</h2>
<p>Connect to <code>ws://127.0.0.1:8001/</code>. The server pushes frames <code>{"type": …, "data": …}</code>; clients never send. On connect you get the log history, the activity history and a status frame.</p>
<table><tr><th>type</th><th>data</th></tr>
<tr><td class="m">status</td><td>every 4 s and on changes: browserRunning, activeUrl, flowState, location, account, queueSize, activeJob</td></tr>
<tr><td class="m">log</td><td>one engine log line {timestamp, level, message}</td></tr>
<tr><td class="m">generation</td><td>a generation session (the same object as /api/generation-status) on every change</td></tr>
<tr><td class="m">upload</td><td>an upload session on every change</td></tr>
<tr><td class="m">download</td><td>a download batch (same as /api/download-jobs?batchId=) on every item change</td></tr>
<tr><td class="m">warmup</td><td>the warm-up state (same as /api/warmup) on every step</td></tr>
<tr><td class="m">account</td><td>the account, with <code>switched: true</code> and <code>previous</code> when the Google account changed</td></tr>
<tr><td class="m">projects</td><td>project covers were saved in the background</td></tr>
<tr><td class="m">job</td><td>a generate-and-return job</td></tr>
<tr><td class="m">pipeline</td><td>a pipeline job</td></tr>
<tr><td class="m">archive</td><td>archive / gallery-sync progress</td></tr>
<tr><td class="m">progress</td><td>steps of scans, refreshes, restores and archives {jobId, kind, projectId, phase, message, counts, done, ok}</td></tr>
<tr><td class="m">thumbnails</td><td>the cover job</td></tr>
<tr><td class="m">activity-start, activity</td><td>an API request started / finished</td></tr></table>
</section>
"""

TESTS = r"""
<section id="testing"><h2>Testing</h2>
<table><tr><th>command</th><th>what it proves</th></tr>
<tr><td class="m">.venv\Scripts\python.exe -m unittest discover -s tests/unit -t .</td><td>parsers of Flow's data (accounts, credits, project pages, submissions, images, errors), the registry, tracking logic - offline</td></tr>
<tr><td class="m">.venv\Scripts\python.exe tests\smoke_all.py</td><td>every endpoint against the running server, read-only on Flow</td></tr>
<tr><td class="m">… smoke_all.py --generate</td><td>+ free video generations (Veo 3.1 - Lite [Lower Priority]), a refused prompt with Flow's error, an upload, references, generate-and-return</td></tr>
<tr><td class="m">… smoke_all.py --archive · --projects · --all</td><td>+ scan/archive/restore of the test project · create/rename/delete a scratch project</td></tr>
<tr><td class="m">.venv\Scripts\python.exe tests\run.py</td><td>the live scenario tests 00-13 (see tests/README.md): uploads and references in every mode, @ references in every mode with generations, parallel 4K downloads, …</td></tr>
<tr><td class="m">tests\dashboard\verify_*.py</td><td>the dashboard pages in a headless browser</td></tr>
<tr><td class="m">… -m unittest tests.unit.test_mcp · tests\test_14_mcp.py</td><td>the MCP server: error catalogue, ledger, media geometry, tool list, mount; live: a batch through the MCP tools</td></tr></table>
<p>The tests work in a project named <strong>FlowPilot API tests</strong> (created when missing). On this plan every image model and Veo 3.1 - Lite [Lower Priority] cost nothing; other video models use credits.</p>
</section>

<section id="troubleshooting"><h2>Troubleshooting</h2>
<ul>
<li><strong>Warm-up says "sign in to Flow"</strong>: sign in in the Chrome window; it continues by itself.</li>
<li><strong>Projects of another account are missing</strong>: they belong to that account. Tick "show other accounts' projects" or call <code>/api/project-list?account=all</code>; sign in with that account to work with them.</li>
<li><strong>A generation failed</strong>: read <code>errors[0].message</code> and <code>name</code> - it is Flow's own reason. <code>/api/flow-errors</code> has the context, <code>/api/flow-traffic</code> the raw answer.</li>
<li><strong>"Flow sent no generation request within 35 s"</strong>: the Generate click did not register (page busy or disabled button). It is never retried automatically, to avoid a duplicate paid generation.</li>
<li><strong>"Google Flow did not take these settings"</strong>: Flow refused a combination; the message names each field and what Flow shows instead.</li>
<li><strong>An upload or a prompt failed</strong>: open the <code>screenshot.url</code> of the answer - it shows Flow at the moment of the failure.</li>
<li><strong>Something on the page looks wrong</strong>: <code>GET /api/screenshot</code>, <code>GET /api/debug</code> (failure screenshots) and the dashboard's Developer page.</li>
</ul>
</section>
"""



MCP = r"""
<section id="mcp"><h2>MCP server for AI agents</h2>
<p>The same process serves an <strong>MCP server</strong> at <code>http://127.0.0.1:8001/mcp/</code> (Streamable HTTP, trailing slash
required) so Claude Code or any MCP client can run Google Flow autonomously: 13 tools - <code>flow_status</code>, <code>flow_project</code>,
<code>flow_recall</code>, <code>flow_generate</code> (up to 50 items in one call, queued beyond Flow's 6 slots), <code>flow_wait</code>,
<code>flow_view</code> (images downscaled, videos as one contact sheet), <code>flow_download</code> (originals, 2K/4K upscales, re-upload as a
start frame), <code>flow_upload</code>, <code>flow_annotate</code>, <code>flow_cancel</code>, <code>flow_recover</code>, <code>flow_inspect</code>
and the gated escape hatch <code>flow_api</code>. Every failure comes back as one object with <code>code</code>, <code>kind</code>,
<code>meaning</code>, <code>next</code> (the agent's action), <code>do</code>/<code>dont</code>, <code>server_did</code> and a screenshot handle.
Memory lives under <code>&lt;dataDir&gt;/mcp</code>.</p>
<p>Connect: <code>claude mcp add --transport http --scope user flowpilot http://127.0.0.1:8001/mcp/</code>. The handbook for the agent
(tools, workflows, the full error catalogue, recovery, token notes) is <code>docs/MCP_GUIDE.md</code>; the design is <code>docs/MCP_PLAN.md</code>.
Config keys: <code>mcpEnabled</code>, <code>ffmpegPath</code>, <code>freeModels</code>, <code>mcpPacingSeconds</code>, <code>mcpMaxParallel</code>, <code>mcpAutoRetry</code>.</p>
</section>
"""

def ep_html(e):
    m = e["method"].lower()
    out = [f'<div class="ep" id="ep-{slug(e["method"] + e["path"])}" data-k="{esc(e["method"] + " " + e["path"] + " " + e["summary"]).lower()}">',
           f'<div class="ep-head"><span class="chip {m}">{e["method"]}</span><span class="ep-path">{esc(e["path"])}</span>'
           f'<span class="ep-sum">{esc(e["summary"])}</span></div><div class="ep-body">']
    if e["details"]:
        out.append(f"<p>{e['details']}</p>")
    if e["query"]:
        out.append("<h4>Query</h4><table>" + "".join(f'<tr><td class="m">{esc(k)}</td><td>{esc(v)}</td></tr>' for k, v in e["query"]) + "</table>")
    if e["request"]:
        out.append("<h4>Body</h4>" + code_block(e["request"]))
    if e["response"]:
        out.append("<h4>Answer</h4>" + code_block(e["response"]))
    if e["errors"]:
        out.append("<h4>Errors</h4><table>" + "".join(f'<tr><td class="m">{esc(c)}</td><td>{esc(t)}</td></tr>' for c, t in e["errors"]) + "</table>")
    out.append("</div></div>")
    return "".join(out)


def error_table():
    rows = []
    for r in table():
        cat = r.get("category") or ""
        rows.append(f'<tr><td class="m">{r["code"]}</td><td class="m">{esc(r["name"])}</td><td class="cat-{cat}">{esc(cat)}</td>'
                    f'<td>{esc(r["message"])}</td></tr>')
    return ('<section id="error-codes"><h2>Google Flow error codes</h2>'
            '<p>Flow\'s own table (from its web app). <code>message</code> is what Flow shows; codes without a message of their '
            'own show Flow\'s generic text ("Sorry, this video failed to generate." / "Sorry, this image failed to generate."). '
            '<code>GET /api/flow-errors?table=true</code> returns the same table.</p>'
            '<table><tr><th>code</th><th>name</th><th>category</th><th>message</th></tr>' + "".join(rows) + "</table></section>")


def main():
    groups = []
    for e in E:
        if e["group"] not in groups:
            groups.append(e["group"])
    nav = ['<div class="grp">Guide</div>']
    for sid, label in (("overview", "Overview"), ("quick-start", "Quick start"), ("how-it-works", "How it works")):
        nav.append(f'<a href="#{sid}">{label}</a>')
    for sid, label in (("tabs", "Two tabs, three locks"), ("feed", "Flow's own data"), ("accounts", "Accounts and projects"),
                       ("warmup", "Warm-up"), ("tracking", "Generation tracking"), ("errors", "Errors"),
                       ("uploads", "Uploads and references"), ("mentions", "@ references"), ("downloads", "Several downloads at once"),
                       ("screenshots", "Screenshots of failures"), ("files", "Getting the files"), ("disk", "Data on this PC")):
        nav.append(f'<a class="sub" href="#{sid}">{label}</a>')
    nav.append('<a href="#conventions">Requests and answers</a>')
    nav.append('<a href="#mcp">MCP server (agents)</a>')
    nav.append('<div class="grp">Endpoints</div>')
    for g in groups:
        nav.append(f'<a href="#g-{slug(g)}">{esc(g)}</a>')
    nav.append('<div class="grp">Reference</div><a href="#websocket">WebSocket frames</a><a href="#error-codes">Flow error codes</a>'
               '<a href="#testing">Testing</a><a href="#troubleshooting">Troubleshooting</a>')
    body = [INTRO]
    body.append('<section id="endpoints"><h2>Endpoints</h2><p>Grouped by what they do. Every path is relative to '
                '<code>http://127.0.0.1:8001</code>.</p></section>')
    for g in groups:
        body.append(f'<section id="g-{slug(g)}"><h2>{esc(g)}</h2>' + "".join(ep_html(e) for e in E if e["group"] == g) + "</section>")
    body.append(MCP)
    body.append(WS)
    body.append(error_table())
    body.append(TESTS)
    page = f"""<!DOCTYPE html>
<html lang="en"><head><meta charset="UTF-8"><meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>FlowPilot API docs</title>
<link rel="preconnect" href="https://fonts.googleapis.com"><link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>
<link href="https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600;700&family=JetBrains+Mono:wght@400;500;600&display=swap" rel="stylesheet">
<style>{CSS}</style></head>
<body><div class="layout"><nav class="side"><h1>FlowPilot API</h1><span class="tag">{len(E)} endpoints · v2026.10</span>
<input id="filter" placeholder="Filter endpoints…" autocomplete="off">
{''.join(nav)}</nav><main>{''.join(body)}</main></div>
<script>
const f = document.getElementById("filter");
f.addEventListener("input", () => {{
  const q = f.value.trim().toLowerCase();
  document.querySelectorAll(".ep").forEach((el) => {{ el.style.display = !q || el.dataset.k.includes(q) ? "" : "none"; }});
}});
</script></body></html>
"""
    open(OUT, "w", encoding="utf-8").write(page)
    print("wrote", OUT, len(page), "bytes,", len(E), "endpoints")


if __name__ == "__main__":
    main()
