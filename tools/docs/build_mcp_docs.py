"""Writes docs/MCP_GUIDE.md - the FlowPilot MCP handbook for Claude Code - from
the server itself (tool list and descriptions), app/mcp/docs.py (the manual and
the endpoint map) and app/mcp/errors.py (the error catalogue), so the inline
error objects, the flowpilot:// resources and this document never disagree.

    .venv\\Scripts\\python.exe tools\\docs\\build_mcp_docs.py

Run it after every change to app/mcp."""
from __future__ import annotations

import asyncio
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
import app.main  # noqa: E402,F401
from app.mcp import docs as D  # noqa: E402
from app.mcp import errors as E  # noqa: E402
from app.mcp.server import INSTRUCTIONS, mcp  # noqa: E402

OUT = ROOT / "docs" / "MCP_GUIDE.md"

QUICK_START = """## 1. Quick start

1. Start the API as always: `.venv\\Scripts\\python.exe run.py` (never `uvicorn --reload`). The MCP endpoint is
   **`http://127.0.0.1:8001/mcp/`** - with the trailing slash.
2. Connect Claude Code once (user scope = every project on this PC):

   ```
   claude mcp add --transport http --scope user flowpilot http://127.0.0.1:8001/mcp/
   ```

   or put this `.mcp.json` next to the work (project scope):

   ```json
   {"mcpServers": {"flowpilot": {"type": "http", "url": "http://127.0.0.1:8001/mcp/"}}}
   ```
3. Let the agent work without approval prompts - in `~/.claude/settings.json` (or the project's `.claude/settings.json`):

   ```json
   {"permissions": {"allow": [
     "mcp__flowpilot__flow_status", "mcp__flowpilot__flow_recall", "mcp__flowpilot__flow_wait", "mcp__flowpilot__flow_view",
     "mcp__flowpilot__flow_inspect", "mcp__flowpilot__flow_project", "mcp__flowpilot__flow_generate", "mcp__flowpilot__flow_upload",
     "mcp__flowpilot__flow_download", "mcp__flowpilot__flow_annotate", "mcp__flowpilot__flow_cancel", "mcp__flowpilot__flow_recover",
     "mcp__flowpilot__flow_kit", "mcp__flowpilot__flow_analyze", "mcp__flowpilot__flow_captions"
   ]}}
   ```

   `flow_api` stays prompted (it can reach destructive endpoints). Spending is gated inside the tools (`allow_paid`), not by approvals.
4. First three calls in a session: `flow_status` -> `flow_project(action='use', project='<name or id>')` -> `flow_generate(items=[{prompt, mode}])`.
5. The server tells Claude Code how to work through its MCP `instructions` (below); `@flowpilot:flowpilot://guide` is the longer manual,
   `/mcp__flowpilot__start` and the other prompts are shortcuts a human can type.

Environment: Claude Code backgrounds a tool call after 2 minutes; every waiting tool here defaults to <= 110 s. If you want longer
foreground waits set `CLAUDE_CODE_MCP_AUTO_BACKGROUND_MS`; `MCP_TOOL_TIMEOUT` (ms) caps a single call; results stay far below the
25,000-token MCP result limit.

### Server instructions (what every session sees)

```
""" + INSTRUCTIONS + """
```
"""

MENTAL_MODEL = """## 2. Mental model

* One Chrome, two tabs, **one prompt box**: submissions are serialized (a video submission holds the box ~8-30 s, an image one up to
  120 s because Flow answers only when the images are rendered). The server keeps **at most 6 generations** in flight on the account
  (config `mcpMaxInFlight`, every project tab together; 1 for an hour after Flow's code 49 / 50) and queues the rest.
* A **batch** (`b7`) holds **items** (`b7.3`, or your `tag`); an item has **attempts** (a resubmit is attempt 2 under the same tag) and
  **outputs** (media, 8-char prefixes). One unfinished attempt per tag: a tag still in flight is refused (`TAG_IN_FLIGHT`); send it
  again after it ends, or use a new tag (`<tag>.r2`). Everything is written to a ledger on disk, so a new session can recall it.
* **The server does the mechanics** (slots, pacing, retries, relaunch, re-open, verification of lost clicks, downloads, dedup, the
  pauses after Flow's "unusual activity"). **You decide** prompts, references, models, spending and when to stop. **Humans** sign in,
  unlock the profile, and decide when to go on after the stop that follows 3 "unusual activity" answers in 30 minutes of work.
* **Free on this plan**: every image model (Nano Banana Pro / 2.1 / 2 Lite), 2K/4K image upscales. **Approved routine**:
  `Veo 3.1 - Lite [Lower Priority]` costs a few credits (Flow's panel shows 0) but runs without `allow_paid`. Paid: other Veo
  models, Omni 1.1 Flash, 4K video (50 credits). Paid things need `allow_paid=true`; the server also reads Flow's own `creditCost`
  after applying the settings and refuses when it is > 0 without `allow_paid` (except an approved routine model).
"""

WORKFLOWS = """## 4. Workflows

**20 videos at once, tracked to the end**
```
flow_generate(items=[{prompt: "...", tag: "v01"}, ... 20 items], defaults={mode: "video", seconds: 8, aspect_ratio: "9:16"})
loop: flow_wait(batch="b7")            # ~90 s each; items[] shows status/progress/eta, notices[] what happened
flow_view(targets=["v01", "v02", ...]) # one contact sheet per video
flow_download(targets=["v01", ...], quality="original", dest="C:/out")
```
Videos are submitted first (they fill the 6 slots within seconds); images after. Low-priority videos take minutes to tens of minutes.

**Images -> review -> 4K -> start frame -> videos**
```
flow_generate(items=[{prompt: "...", tag: "s01", mode: "image", aspect_ratio: "9:16"}, ...])
flow_wait(batch=...) ; flow_view(targets=["s01", ...]) ; flow_annotate(target="s01", best="s01#1")
flow_generate(items=[{prompt: "camera pushes in ...", tag: "s01_v", start: "s01@4k", seconds: 8}])   # 4K upscale -> start frame, inside the server
```
`flow_download(targets=["s01"], quality="4k", as_frame=true)` does the same step explicitly and returns `frame_media`.

**After a policy refusal** - the item ends `failed` with `kind: policy`, `next: rephrase` (or `change_reference`). Change the prompt and
call `flow_generate` again under the same tag; an unchanged prompt is rejected offline (`force: true` overrides).

**Ingredients** - `ingredients: ["a.png path or media", ...]` with a video model = ingredients mode (Veo: 3 ingredients, 8 s); with an
image model = reference images.

**Resume after a restart or a closed Chrome** - `flow_status` shows `blockers`/`queue.paused`; `flow_recover(level='resume')` reconciles
the ledger with Flow's records and re-queues what never started; `flow_recover(level='relaunch')` closes and relaunches Chrome and
re-opens the project. Running generations continue on Flow in the meantime.

**Working while a human uses Flow** - their generations count toward the 6 slots (`slots.external`); do not type in the automated
Chrome window during a batch.
"""

STATUS = """## 5. Status and progress

| item status | meaning |
|---|---|
| queued | in the server's queue (position shown) |
| preparing | references being resolved / uploaded, browser being checked |
| submitting | the prompt box is being filled and Generate pressed |
| submitted | Flow accepted it; outputs queued on Flow |
| generating | Flow is rendering (`progress` = Flow's % when the tab shows the project, else `eta_s` from history) |
| complete / partial / failed / canceled / lost | terminal; `partial` carries `missing` and the first output error |
| blocked | waiting for a pause to end (sign-in, unusual activity, UI change) or for its model's quota block (`phase` says which) |

Images are `complete` as soon as Flow accepts them (20-120 s). `tracking_stale_s` appears when Flow has not answered a status poll
for a while (Chrome closed or no Flow tab) - `flow_recover` fixes that. `flow_wait(..., changes_only=true)` returns only items that
changed since your last call; `unchanged` counts the rest.
"""

RECOVERY = """## 7. Recovery

| situation | the server does | you do |
|---|---|---|
| Chrome closed / page crashed / stuck loading | re-opens the project (3 reloads + via-home), relaunches Chrome (max 2 per 15 min), re-opens the project, resumes | nothing; `flow_recover(level='relaunch', force=true)` if it gave up |
| Google asks for sign-in | pauses (`signed_out`), resumes alone once the account is confirmed | ask the human to sign in in the Chrome window |
| Chrome profile locked | pauses | ask the human to close the other Chrome |
| a model's quota (e.g. Nano Banana Pro's daily cap) | blocks only that model for 6 h (`queue.blocked_models`); other models keep running | switch model, or `flow_recover(level='resume')` to try it sooner |
| unusual activity 49 | one refresh, then pauses 10 / 20 / 40 min; then one generation at a time, 30 s apart, for an hour; 3 within 30 min of work = `flow49_stop` | wait (do not refresh or resume to skip it); after the stop relay the sentence, `flow_recover(level='resume')` when the user says so |
| unusual activity 50 (on our submission) | pauses 15 / 20 min, then one at a time for an hour; never restarts | wait |
| Generate click unconfirmed | checks Flow's sessions and the project's media; adopts if found; resubmits once on free / routine models | for paid items decide with the candidates listed |
| lost / timeout | checks Flow's records (by media ids, or by prompt + time when Flow's answer had none), adopts if found, resubmits once on free / routine models | `flow_recall(what='media')` if still unsure |
| media picker did not open / listed a stale set (`PICKER_FAILED`) | Esc, clears the prompt box, retries once | after a second failure: `flow_recover(level='refresh')` |
| 3 consecutive prompt-box failures | pauses as `ui_changed` | `flow_inspect(what='selftest')`; tell the user Flow's UI changed |
| server restarted mid-batch | marks takes left behind a newer take of their tag `failed` (`ORPHANED`), reconciles in-flight items from Flow's records, re-queues never-submitted ones | `flow_recover(level='resume')` |

`flow_recover` levels: `refresh` (re-open + clear the prompt box), `relaunch`, `resume`, `forget_stuck` (free slots held by stalled
sessions), `auto`. Long recoveries return `pending` and a `flow_wait(recovery='r2')` hint.
"""

VIEWING = """## 8. Viewing media

| layout | what you get | ~tokens |
|---|---|---|
| image (default for images) | one JPEG, long side 768 px | 800-1400 |
| sheet (default for videos) | one contact sheet, 6 frames per 5 s, tiles >= 300 px wide, timestamps drawn on, audio line in the caption | 1000-1500 per sheet (two sheets for long clips) |
| frames | every frame separately, 768 px | ~1000 each |
| first_last | the first and last frame (start-frame adherence, ending) | ~2000 |
| thumb | Flow's 256-px poster | ~90 |

`flow_wait(view='thumb')` attaches thumbs of newly finished outputs (<= 8); `flow_view` caps a call at 12 items / ~12k tokens and lists
what it skipped. Clips not archived yet are fetched through Flow's signed URLs only; if that fails the item is skipped with a hint.
"""

FILES = """## 9. Files and paths

* Archive: `<dataDir>/projects/<projectId>/media/<mediaId>.<mp4|jpg|png|webp>` and `thumbs/<mediaId>.jpg`; `manifest.json` lists every generation.
* 4K / 2K images: `<dataDir>/downloads/<Title>_4K_<yyyymmddhhmmss>.jpg` (also kept by Flow as a new media in the project, `source: upscale`).
* Menu downloads (720p/1080p): `<dataDir>/downloads/<base>_<quality>.<ext>`.
* Uploads: `<dataDir>/uploads/ref_<sha256[:12]>.<ext>` (content-hash names, one upload per project per file).
* MCP memory: `<dataDir>/mcp/state.json`, `projects/<pid>.json`, `events.jsonl`, `previews/` (sheet cache), `dumps/`.
* Failure screenshots: `<repo>/debug/screenshots/fail_<action>_<ms>.png` (`shot` handles; pruned after 30 days / 1000 files).
`flow_download(dest=...)` copies files where you want them; `flowpilot://paths` has the live values.
"""

LIMITS = """## 10. Limits and timings

| what | value |
|---|---|
| Flow slots | 6 (hand-started generations count) |
| pacing between Generate clicks | 5 s (config `mcpPacingSeconds`) |
| submit confirm / image answer | 35 s / 120 s |
| tracker poll | 3 s; a session is `lost` after 180 s (ids known) / 900 s (no ids), `timeout` after 40 min |
| capacity retries | 3x with 60/180/600 s backoff |
| relaunches | 2 per 15 min |
| upload | 5 min; upscale 600 s; page health 35-40 s with 3 reloads |
| flow_wait default / max | 90 s / 600 s (Claude Code backgrounds calls after 120 s) |
| results | compact JSON, well under the 25k-token MCP limit; images sized per the table above |
"""

TROUBLE = """## 11. Troubleshooting the MCP itself

| symptom | cause / fix |
|---|---|
| Claude Code: server disconnected / connection refused | the API is not running - `python run.py`; after a restart run `/mcp` in Claude Code to reconnect |
| 405 or 404 on connect | the URL must end with `/mcp/` (trailing slash) |
| 421 Invalid Host header | connect through `127.0.0.1` (or `localhost`), not another hostname |
| "Task group is not initialized" | the MCP app was mounted without its lifespan - a code error in `app/main.py` |
| a long `flow_wait` disappeared into `/tasks` | Claude Code backgrounded it after 2 min; the result arrives as a task, or call `flow_wait` again |
| `MEDIA_TOOL` errors | ffmpeg/ffprobe missing: `winget install Gyan.FFmpeg` or set `ffmpegPath` in `config.json` |
| `ui_changed` pause | Flow changed its page; `flow_inspect(what='selftest')` names the missing controls; a code change is needed |
| items stuck in `blocked` | `flow_status` shows `queue.paused` and its reason; `flow_recover(level='resume')` after the cause is fixed |
"""


def tool_reference() -> str:
    tools = asyncio.run(mcp.list_tools())
    out = ["## 3. Tool reference", "", "All tools return one compact JSON text (plus images for `flow_view` / `flow_wait(view=...)`). "
           "Nulls and empty values are omitted; prompts are cut to 40-60 characters; media are 8-char prefixes. Every result may carry `notices[]`.", ""]
    for t in tools:
        props = (t.input_schema or {}).get("properties", {})
        req = set((t.input_schema or {}).get("required", []))
        params = []
        for name, p in props.items():
            typ = p.get("type") or ("|".join(str(x.get("type")) for x in p.get("anyOf", [])) if p.get("anyOf") else "any")
            enum = p.get("enum") or next((x.get("enum") for x in p.get("anyOf", []) if x.get("enum")), None)
            if enum:
                typ = "|".join(f"'{e}'" for e in enum)
            dflt = f" = {json.dumps(p['default'])}" if "default" in p else ("" if name in req else " = null")
            params.append(f"`{name}: {typ}{dflt}`")
        ann = t.annotations
        flags = []
        if ann and ann.read_only_hint:
            flags.append("read-only")
        if ann and ann.destructive_hint:
            flags.append("destructive")
        out.append(f"### `{t.name}`" + (f" ({', '.join(flags)})" if flags else ""))
        out.append("")
        out.append(t.description or "")
        out.append("")
        out.append("Parameters: " + (", ".join(params) if params else "none"))
        out.append("")
    return "\n".join(out)


def error_chapter() -> str:
    body = E.catalogue_markdown().split("\n", 2)[2]   # drop the resource's own title line
    return "## 6. Error catalogue (error -> meaning -> what to do)\n\n" + body + "\n"


def _resource_uris() -> list[str]:
    """Every resource and resource template the server registers (read from the server, never a hand-kept list)."""
    fixed = [str(r.uri) for r in asyncio.run(mcp.list_resources())]
    templates = asyncio.run(mcp.list_resource_templates())
    return fixed + [str(getattr(t, "uriTemplate", None) or getattr(t, "uri_template", t)) for t in templates]


def main() -> None:
    doc = ["# FlowPilot MCP - guide for Claude Code", "",
           "Generated by `tools/docs/build_mcp_docs.py` from the server, `app/mcp/docs.py` and `app/mcp/errors.py`. "
           "Design and rationale: `docs/MCP_PLAN.md`.", "",
           QUICK_START, MENTAL_MODEL, tool_reference(), WORKFLOWS, STATUS, error_chapter(), RECOVERY, VIEWING, FILES, LIMITS, TROUBLE,
           "## 12. Resources and prompts", "",
           "Resources (`@flowpilot:<uri>` in Claude Code): " + ", ".join(f"`{u}`" for u in _resource_uris()) + ".", "",
           "Prompts (`/mcp__flowpilot__<name>`, typed by a human): " + ", ".join(f"`{p.name}`" for p in asyncio.run(mcp.list_prompts())) + ".", "",
           "## 13. Appendix: the short manual (flowpilot://guide)", "", D.guide_markdown(), "", D.api_map_markdown()]
    OUT.write_text("\n".join(doc), encoding="utf-8")
    print(f"wrote {OUT} ({OUT.stat().st_size} bytes)")


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    main()
