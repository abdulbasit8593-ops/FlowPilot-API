"""Text the agent can pull on demand (resources) and that tools/docs renders into docs/MCP_GUIDE.md."""
from __future__ import annotations

GUIDE = """# FlowPilot MCP - operating manual (short)

**Loop.** `flow_status` -> `flow_project(action='use'|'create')` -> `flow_generate(items=[...])` -> `flow_wait(...)` until `done` ->
`flow_view` / `flow_annotate` / `flow_download`. Nothing wakes you between calls: while anything runs, keep calling `flow_wait`
(default 90 s). Every result may carry `notices[]` (failures, pauses, finished items since your last call).

**What the server does by itself.** Queues (at most the user's "max generations at once" in flight on the account, every project tab
together - Flow's own limit, config flowMaxConcurrent = 25, by default; `queue.max_in_flight`), submits one item per project tab at a time
(one prompt box per tab) with the user's "seconds between submits" (8 by default), waits for slots, retries capacity errors with backoff
(60/180/600 s), re-opens the project, relaunches Chrome (max 2 per 15 min), pauses on sign-in, verifies a lost or unconfirmed click against
Flow's records before any resubmit, resubmits once on free / approved-routine models after a timeout/generic failure, retries a
media-picker flake once after Esc, uploads several pictures at once (the user's "uploads at once"), and remembers refused prompts and
rejected images so they are never sent again. A model's quota (e.g. a daily cap) blocks only that model for 6 h (`queue.blocked_models`);
the others keep running. Nano Banana Pro's daily cap is different: its items go as Nano Banana 3 - same prompt and settings - until Pro is
tried again with one item after 6 h or at local midnight (`queue.pro_fallback`; each item shows `model_requested` and `model_switch`).
Flow's "unusual activity" (code 49) and "too much traffic" (code 50) on our submission: the server does what the USER chose in the
FlowPilot app (Settings): wait for them (the default), pause N minutes, or refresh and go on; a 49 always gets one refresh first, a 50 never
restarts anything. `queue.flow_safety` says what happened, the action and `left_s` (none = it waits for the user). Never refresh or resume
to skip such a pause.

**What you decide.** New prompt after a policy refusal (`next: rephrase` / `change_reference`), other model on quota (`switch_model`),
spending credits (`allow_paid=true` only with the user's intent), accepting a partial batch, when to stop. **Human only:** Google sign-in,
closing another Chrome that locks the profile, a code 49 / 50 pause that waits for the user and the stop after the user's N warnings in M
minutes (pause `flow49_stop`) - the user presses Resume in the FlowPilot app, or tells you to: `flow_recover(level='resume')` -, switching
accounts. Relay the `needs_human` sentence.

**Tags.** One unfinished take per tag: a tag still queued or generating (or given twice in one batch) is refused (`TAG_IN_FLIGHT` /
`DUPLICATE_TAG`). For a second take send the same tag again after it ends (it becomes take n+1); for a parallel take use a new tag
such as `<tag>.r2`.

**Errors.** One object everywhere: `{code, kind, msg, meaning, next, do, dont, started, charged, retry_after_s, needs_human, server_did, shot}`.
`next` is one of: rephrase, change_reference, change_image, convert_image, resize_image, switch_model, stop_quota, wait_retry, retry_once,
pause, human_signin, human_close_other_chrome, human_switch_account, recover_browser, check_outputs_then_retry, fix_input, set_allow_paid,
retry_later, give_up. `shot` is a screenshot handle: `flow_view(targets=['error:<tag>'])` shows it. Full table: `flowpilot://errors`.

**Ids.** Items are `b7.3` refs or your own `tag` (give tags for storyboards). Media are 8-char prefixes. References in `flow_generate`:
`tag`, `tag#2`, `tag@4k` (4K upscale used as the start frame), a media id/prefix, or an absolute file path (uploaded once, sha256 dedup).

**Settings.** `mode` comes from the model (Nano Banana/Imagen = image, Veo/Omni = video) or `start`/`end` (video frames). Defaults: image
`Nano Banana 3` (since 2026-12-10; made at Image resolution 2k and Thinking level High unless an item gives `image_resolution` 1k|2k /
`thinking_level` Low|Medium|High), video `Veo 3.1 - Lite [Lower Priority]`, 16:9, 8 s, quantity 1. Veo ingredients need 8 s and use 3 ingredients. Free on
this plan: all image models, 2K/4K image upscales. Veo Lite [Lower Priority] costs a few credits (Flow's panel shows 0) but the user
approved it for routine use: no `allow_paid` needed, and items show `cost: credits`. 4K video = 50 credits. See `flowpilot://models`.

**Status words.** queued (our queue) -> preparing -> submitting -> submitted (Flow accepted) -> generating -> complete | partial | failed |
canceled | lost. `blocked` = waiting for a pause to end. Flow's % is known only while the generation tab shows the project; `eta_s` is
an estimate from this project's history. Images are complete when Flow accepts them (20-120 s); low-priority videos take minutes to
tens of minutes.

**Viewing.** `flow_view` returns images downscaled (768 px) and videos as ONE contact sheet (6 frames per 5 s, tiles >= 300 px) with
timestamps and an audio line; `layout='frames'` for detail, `'first_last'` for start-frame adherence. `flow_wait(view='thumb')` attaches
256-px thumbs of newly finished outputs.

**Recovery.** `flow_recover(level='refresh')` re-opens the project and clears the prompt box; `'relaunch'` closes and relaunches Chrome and
re-opens the project (refused while uploads/4K run unless `force`); `'resume'` reconciles the ledger with Flow after a server restart;
`'forget_stuck'` frees slots held by stalled sessions. Long recoveries return `pending` + `flow_wait(recovery='r2')`.

**Files.** Archive: `<dataDir>/projects/<projectId>/media/<mediaId>.<ext>`; 4K: `<dataDir>/downloads/<Title>_4K_<stamp>.jpg`;
`flow_download(dest=...)` copies files where you want them. `flowpilot://paths` has the rest.

**Every API capability** stays reachable through `flow_api(method, path, body)` (see `flowpilot://api-map`); destructive paths need
`allow_dangerous=true`.

**Whole ads (kits).** One ad = one kit = `<dataDir>/kits/<slug>/kit.py` (script slices, cast, style DNA, one `clip(...)` per shot),
written once by the agent; the flow-animation-skill explains the creative rules. `flow_kit(action='new')` creates the folder, the
example kit.py and a Flow project; `validate` asserts the script is rebuilt word for word and the references and style keys exist;
`flow_generate(kit=..., stage='sheet'|'frame'|'end'|'video')` renders the prompts server-side (numbered references, DNA blocks,
no-text clause, 4/6/8 s from the VO slice) and queues every ready item of a stage; `plan` shows what is ready / awaiting review /
blocked (frames wait for approved sheets, videos for approved frames); the user reviews on `http://127.0.0.1:8001/kits/<slug>`
(Approve / Redo / notes stored server-side), `status` reads the marks; a redo is a new attempt under the same id; `collect` copies the
approved outputs to `<kit>/deliver/<ID>.jpg|.mp4` (the archive's own format) with `prompts.txt` and `edit_spec.md`. `flow_analyze` tears a reference ad down
(cuts, labelled shot sheets, word-timed transcript, beat table); `flow_captions` writes the SRT from the final voice track;
`flow_view(crop='4:5')` is the safe-area check.
"""

API_MAP = """# Endpoints for flow_api (the agent-relevant subset)

| method path | what | side effects / duration |
|---|---|---|
| POST /api/set-settings {mode, subMode, modelName, aspectRatio, seconds, quantity} | apply + verify Flow's settings | generation tab, 3-10 s |
| POST /api/scan-flow-settings | read the settings panel (creditCost) | 1-3 s |
| POST /api/inject-prompt {prompt, projectId, clear} | type a prompt with @[Name](id) mentions, no Generate | 5-60 s |
| GET /api/prompt-state | what the prompt box holds | < 1 s |
| POST /api/apply-references {references:{start,end,ingredients}} | attach exactly these | 5-30 s |
| POST /api/clear-prompt | Flow's Clear prompt | < 3 s |
| POST /api/submit-generation | press Generate as the box is now | 10-120 s, tracked |
| POST /api/submit-generation-tracked {prompt, settings, projectId, references, keepReferences, slotTimeoutSeconds} | one generation, synchronous | up to slot wait + 120 s |
| GET /api/generations, GET /api/generation-status?generationId= | tracker sessions | instant |
| GET /api/media-gallery?projectId= | Flow's own media list (state, errors, references) | 1-5 s |
| POST /api/project-refresh {projectId} / POST /api/project-scan | read new rows / full sweep on the scan tab | 10 s - minutes |
| POST /api/download-project {projectId} ; GET /api/archive-status | archive everything | minutes (background) |
| POST /api/download-media {projectId, mediaName, quality, allowPaid} ; GET /api/download-options | Flow's Download menu | 15-120 s |
| POST /api/rename-project {projectId, name} ; POST /api/delete-project {projectId, confirm} (dangerous) | project admin on the home | 5-15 s |
| POST /api/sync-projects {mode} ; GET /api/project-list | project list | seconds / instant |
| POST /api/pipeline/run {...} ; GET /api/pipeline/{jobId} | the demo pipeline | minutes |
| GET /api/flow-errors ; GET /api/flow-traffic | Flow's recent errors / raw traffic | instant |
| POST /api/launch ; POST /api/close (dangerous) ; GET /api/warmup ; POST /api/warmup/run | browser lifecycle | seconds |

Every answer is `{success, ...}` or `{success:false, error, flowError?, screenshot?}`; `flow_api` maps failures through the error catalogue.
"""


def guide_markdown() -> str:
    return GUIDE


def api_map_markdown() -> str:
    return API_MAP
