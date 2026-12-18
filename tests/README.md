# FlowPilot tests

Four kinds of tests. Everything except the unit tests talks to the running server
(`.venv\Scripts\python.exe run.py` in another terminal) and, through it, to the real Google Flow:
nothing is mocked there, so a pass means it genuinely worked.

| Kind | Command | What it proves |
| --- | --- | --- |
| Unit (offline) | `.venv\Scripts\python.exe -m unittest discover -s tests/unit -t .` | Parsers of Flow's own answers (account, credits, project pages, submissions, images, uploads, upscales, errors), @ references in prompts, model names (old and loose names → the one Flow shows), finding the generation request of a prompt with references, generation tracking, accounts and project ownership, the registry and archive helpers. Fixtures in `tests/unit/fixtures` are real Flow answers, anonymised. |
| Endpoint smoke | `.venv\Scripts\python.exe tests\smoke_all.py [--generate] [--archive] [--projects] [--all]` | Every endpoint answers as documented, failures carry a screenshot. Read-only on Flow by default; `--generate` adds free generations, a refused prompt (Flow's error), an upload in frames mode, an @ reference, references and generate-and-return. Results in `tests/last_smoke.json`. |
| MCP (offline) | `.venv\Scripts\python.exe -m unittest tests.unit.test_mcp` | The MCP server pieces: error catalogue (every Flow code has a rule, `next` in the closed set), classifier on real texts, ledger round-trips, contact-sheet geometry (tiles stay legible), reference parsing, 16 tools with no output schemas, the `/mcp/` mount. `tests.unit.test_kit`: the ad-production kit (example kit validates, placeholder numbering, continuity lines, auto seconds, plan and marks against a fake ledger) plus the analyzer's cut picking and the caption chunker. `tests.unit.test_kit_review`: the regressions of the two adversarial reviews (marks on in-flight takes, note-only marks, kit.py shape errors, the new validate rules, cycles, caption sentence ends and timing). |
| MCP (live) | `.venv\Scripts\python.exe tests\test_14_mcp.py` | A batch through the MCP tools over HTTP: image + video + a refused prompt, wait, view, 4K download as start frame, frames-mode video, recall, annotate, cancel, recover. |
| Kit (live) | `.venv\Scripts\python.exe tests\run.py 15` | The ad-production kit through the MCP: new kit on the test project, validate, plan, sheets -> review page and marks -> frames -> one Veo Lite [Lower Priority] video, status, collect, `flow_analyze` on the clip, `flow_captions` on a TTS track (free models only). |
| Live scenarios | `.venv\Scripts\python.exe tests\run.py [id] [--opt k=v]` | Longer end-to-end scenarios (below). Results in `tests/last_run.json`. |
| Dashboard | `.venv\Scripts\python.exe tests\dashboard\verify_<page>.py` | Each dashboard page renders and behaves (headless Chromium): `verify_overview`, `verify_projects`, `verify_project` (inspector, viewer, selection), `verify_generate` (settings, the @ editor and Flow's frames rules, an upload from the page while Flow is in video frames mode), `verify_pages` (downloads, activity, developer, settings, pipeline test). Spacing, no sideways scrolling, nothing printing "null". |

## Where the tests work

Live tests and the smoke test work in the signed-in account's project named
**FlowPilot API tests**, created when it does not exist. They never write into another project
unless you pass one: `tests\run.py 03 --project https://flow.google.com/project/<id>`.
Media made by earlier runs stays in that project; the tests expect it.

## Credits

- **Every image model and Veo 3.1 - Lite [Lower Priority] cost nothing** on this plan: run all tests.
- Omni 1.1 Flash costs credits: test 03 runs it once at 4 s (`--opt omni=false` skips it).
- 4K *video* upscales cost credits and are never chosen by the tests; 4K image upscales are free.

## Live scenarios

| id | name | live? | what it proves |
| --- | --- | --- | --- |
| 00 | Parameter rules | offline | The duration / model / sub-mode rule table matches Flow's rules. |
| 01 | Upload tracking | yes, free | Every avatar uploads and completes with its own media id, named by Flow's upload answer. |
| 02 | Image generation | yes, credits | Several image generations at once with per-subject references; quantity, model and the 6-at-once cap. |
| 03 | Video generation | yes, mostly free | Frames and ingredients across every duration rule; illegal combinations are refused. |
| 04 | Project management | yes, free | Create, rename, prove delete needs confirmation, delete, confirm it is gone. |
| 05 | Generate and return | yes, free | One-call generate-and-return: validation, frames and ingredients, the downloaded result. |
| 06 | Project sync and activity | yes, free | The project list read from Flow's endpoint, the cached list, activity source badges. |
| 07 | Failed-output scanner | offline | The grid scanners read Flow's error tile (message, title, "not charged" note) verbatim. |
| 08 | Same-prompt burst | yes, free | Identical generate-and-return jobs fired at once each complete with their own clip. |
| 09 | Archive integrity | yes, free | A deleted archive file is flagged missing and restored. |
| 10 | Batch view | yes, free | Scans switch Flow to batch view first, or refuse to run. |
| 11 | Uploads and selection in every mode | yes, free | Uploads in image, ingredients and frames mode (empty and full slots) and into an empty project, without changing settings or references; the uploads attached as start / end frames, ingredients and image references. |
| 12 | @ references in every mode | yes, free | Frames: start, end, then the start is replaced (Flow greys out the replaced chip); ingredients: Veo's cap of 3; image references; plain "@" in words; unknown names refused with a screenshot; one generation per mode whose Flow record names the referenced images. |
| 13 | Parallel 4K downloads | yes, free | 6 fresh images downloaded at 4K in one batch: upscales overlap on Flow, every item followed to its own 4K file, no duplicate copies, WebSocket frames. |

Handy options:

```bat
tests\run.py --list
tests\run.py 03 --opt omni=false        REM video run with zero credits
tests\run.py 02 --opt count=2           REM cheaper image run
tests\run.py 08 --opt count=3
```

## Adding a scenario

Drop a `test_<id>_<name>.py` here exposing:

```python
NAME = "Test 14 - ..."
DESCRIPTION = "one line shown by --list"
OFFLINE = True          # optional; skips the "is the server up?" check

async def run(project_url: str, options: dict) -> dict:
    rep = Reporter(NAME)
    ...
    rep.check(condition, "what this proves", "detail")
    return rep.summary()
```

The runner discovers it. `harness.py` has the API client (`api` / `aapi`),
`ensure_browser_and_project`, `avatar_files`, `wait_for_uploads`, `wait_for_generations`,
`upload_png`, `project_images`, `fetch_status`, `MODES` and `Reporter`.
