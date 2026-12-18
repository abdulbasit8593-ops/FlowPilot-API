# Phase 4: generating on Google Flow through the FlowPilot MCP

The MCP server (`http://127.0.0.1:8001/mcp/`, started with `.venv\Scripts\python.exe run.py` in the FlowPilot folder)
drives Google Flow in a Chrome window on this PC. You never touch the browser. The server queues beyond Flow's 6 slots,
submits one prompt at a time, waits for slots, retries capacity errors, relaunches Chrome, re-opens the project, pauses
on quota / sign-in / unusual activity, and classifies every failure. The full manual is `flowpilot://guide`
(`docs/MCP_GUIDE.md` in the repo); this file is the ad-production runbook.

## Contents
1. Ground rules
2. Session start
3. The kit loop (stage by stage)
4. Waiting without wasting tokens
5. Review gates and redo rounds
6. End frames, realistic clips, ingredients mode
7. Extra scenes, extra hooks, revisions
8. Downloads and delivery
9. Errors: what they mean and what you do
10. Resuming after a restart or a new session

---

## 1. Ground rules

- **The account.** `flow_status` reports the signed-in Google account (email, confirmed). Say which account and project
  you are about to generate into in your first report. If it is not the one the user expects, stop and say so; never
  sign in for them (sign-in is human-only).
- **Spending.** Every image model and `Veo 3.1 - Lite [Lower Priority]` are free on this plan; 2K/4K image upscales are
  free; 4K video downloads cost 50 credits; Gemini Omni 1.1 Flash costs credits per clip. Paid work needs
  `allow_paid=true`, which you pass only with the user's explicit intent, and you report the count.
- **One kit per ad, one Flow project per kit.** `flow_kit(action='new')` creates both. Binding a kit to an existing
  project (`project=`) is for tests and revisions; the kit then prefixes its tags with `slug.`.
- **Prompts never pass through chat.** They live in `kit.py`; `flow_generate(kit=..., stage=...)` reads them. Use
  `flow_kit(action='render', ids=[...])` when you need to see one.
- **Return small results.** `flow_kit(action='status')` is one row per clip. `flow_wait` returns only what changed.
  `flow_view` returns one contact sheet per video.
- **Never resubmit a refused prompt unchanged.** The server rejects it offline (`kind: policy`); change the picture's facts.

## 2. Session start

```
flow_status                                   -> ready? blockers? account? current project / kit
flow_kit(action='list')                       -> existing kits (continue the ad's kit for revisions)
flow_kit(action='use', kit='<slug>')          -> or flow_kit(action='new', kit='<slug>', title='...')
flow_kit(action='status')                     -> where it stands: counts per stage, redo notes, plan.next
```

`new` copies the example `kit.py` into `<dataDir>/kits/<slug>/`, creates a Flow project named after the title and
opens it. Replace the example data top to bottom (`references/prompts.md` and the file's own comments explain every
block), then `flow_kit(action='validate')` until it is clean.

## 3. The kit loop (stage by stage)

Stages: `sheet` (product and character sheets, 16:9) -> `frame` (start frames, 9:16) -> `end` (end frames of clips that
have `end=`) -> `video` (one Veo clip per shot from its approved frame). `flow_kit(action='plan')` lists, per stage:
`ready` (dependencies approved, not generated or marked redo), `review` (generated, awaiting marks), `in_flight`,
`blocked` (with the reason), `done`, and `next` (the call to make).

```
flow_kit(action='plan')
flow_generate(kit='<slug>', stage='sheet')                  # every ready sheet; prompts, refs, model, ratio from the kit
flow_wait(batch='b12')                                      # repeat until done; ~90 s per call
flow_view(targets=['S0', 'C1'])                             # look before you report
-> report + kit page link + STOP (gate)
flow_kit(action='status')                                   # the user's marks and notes
flow_generate(kit='<slug>', stage='frame')                  # frames whose sheets are approved
...
flow_generate(kit='<slug>', stage='video')                  # videos whose frames (and end frames) are approved
```

- `stage` can be omitted: the server picks the first stage with ready items.
- `ids=[...]` restricts the call (redos, a single test clip, the first six of a long body).
- Each item becomes an attempt under the kit's tag (`S0`, `B07`, `B07_end`, `B07_v`); `flow_wait` rows carry the tag,
  the model, the ratio, the seconds and the state.
- Images finish in 20-120 s; low-priority videos in minutes to tens of minutes. Start the videos of every approved frame
  at once and let the server pace them.
- The reference images of a frame are the **approved** sheets (and approved continuity frames). Until a sheet is
  approved, the frames that need it stay `blocked`; approve on the page or with `flow_kit(action='mark', stage='sheet',
  ids=[...], mark='approve')` when the user said so in chat.

## 4. Waiting without wasting tokens

- `flow_wait(batch=...)` defaults are right: 90 s, changes only, no pictures. Call it in a loop until `done`.
- `flow_wait(all=true)` covers everything in flight across stages.
- Between calls do real work: write the next stage's prompts, inspect finished frames, draft the report.
- For long video batches, say so to the user and keep waiting; Claude Code backgrounds a tool call after two minutes,
  which is fine.
- `flow_wait(..., view='thumb')` attaches 256-px thumbnails of what just finished when you want a quick look without a
  separate `flow_view`.

## 5. Review gates and redo rounds

1. **After a stage finishes:** `flow_view` the results (sheets as images; frames in a grid of up to 6 per call; videos as
   contact sheets). Check labels, hands, faces, identity against the sheets, staging, stray people or text, and the
   4:5 crop when it matters (`crop='4:5'`).
2. **Report:** what finished, what you already know is weak and why, what it cost, and the kit page link
   `http://127.0.0.1:8001/kits/<slug>`. Then stop.
3. **The user reviews on the page:** Approve, Redo, a note per item, "Approve all unmarked". Marks land in the kit's
   `state.json`. "All of these look great" in chat = approve everything (`flow_kit(action='approve_unmarked', stage=...)`).
4. **`flow_kit(action='status')`** shows `redo: {frame: [{id, note}]}`. For each redo: rewrite the prompt in `kit.py`
   (new wording, the user's note applied; keep the id), `validate`, then `flow_generate(kit, stage, ids=[...])`. The
   new take becomes attempt 2 under the same id; the page shows both and the newest awaits review. An id whose take is
   still generating is refused with `KIT_IN_FLIGHT` (never a duplicate); a stage with more than 50 ready items goes
   out 50 at a time (`deferred` + `next` in the result).
5. **Continuity dependants:** when a frame that others reference (`CONT`) is redone and approved, redo those too.
6. **Approve from chat** only when the user said it in words: `flow_kit(action='mark', stage='frame', ids=['B07'],
   mark='approve')`. `mark='redo'` with `note=` records a redo you agreed on. `mark='clear'` removes a mark.

## 6. End frames, realistic clips, ingredients mode

- **End frames.** Give the clip `end="..."` (the end state only). Stage `end` generates it from the approved start frame
  (Image 1 = the start frame, same set and camera) plus the clip's cast sheets and then its continuity frames (`F_` refs,
  which must be approved too - the plan says `blocked` until they are); the video then uses start + end frames.
  Use it for transformations the editor cannot cut around (a tall candle melts, a to-do list fills in).
- **Realistic single clip (user's request only).** `realistic=True` on the clip: the video uses Gemini Omni 1.1 Flash,
  quantity x1, 4-10 s. `flow_generate(kit, stage='video', ids=[...], allow_paid=true)`; report the credits. The start
  frame should carry the REALISM block and the clip the VID_REAL tail (`references/prompts.md` §8) so it looks like phone footage.
- **Ingredients mode** (reference images, no start frame, Veo, 8 s only, up to 3 images) is not a kit stage. Use
  `flow_generate(items=[{prompt, mode:'video', ingredients:['C1','S0'], seconds:8, tag:'X01_v'}])` directly when a shot
  needs it, and record the outcome in the kit's notes.

## 7. Extra scenes, extra hooks, revisions

- **Extra scenes for given lines:** append `clip(...)` records (ids `E1a`, `E2`, ...) with `section="extra"`; they need no
  BODY_MAP entry (keep the VO slice in `vo` for the caption; parenthesise it if it repeats a line that is already
  mapped). `validate`, then `flow_generate(kit, stage='frame', ids=[...])` and later the videos. The review page lists
  them under "Other body clips".
- **Extra hooks:** add the hook line to `HOOK_LINES`/`HOOKS` with new opener clips (`N1A`, ...); they join the body at B01.
- **Client revision notes:** read them (Frame.io share pages can be read with `WebFetch` or the user pastes them),
  find the clip ids, rewrite those prompts (or add `end=`), generate only those ids, and mark the rest unchanged.
- The kit folder is the record: `flow_kit(action='texts')` refreshes `prompts.txt` and `edit_spec.md` at any time.

## 8. Downloads and delivery

- `flow_kit(action='collect')` copies every approved output into `<kit>/deliver/` as `<ID>.jpg`, `<ID>_end.jpg`
  (the archive's own format: Flow's images are JPEG), `<ID>.mp4` (original quality; `quality='1080p'` fetches Flow's
  1080p downloads for videos, slower) and writes `prompts.txt` and `edit_spec.md`. It is idempotent: a file already
  there at the same quality is skipped (a later `quality='1080p'` does fetch the videos again); `pending` means call it
  again.
- `flow_download(targets=['B07_v'], quality='1080p')` for one file; `quality='4k'` on images is free and returns a path;
  `as_frame=true` re-uploads a 4K image into the project (rarely needed: Flow uses the generated frame directly).
- `flow_captions(audio=<final VO or video>, script=<hook + body text>, kit=<slug>)` writes `deliver/<name>.srt`.

## 9. Errors: what they mean and what you do

Every failed item carries `error: {code, kind, meaning, next, do, dont, started, charged, shot}`. The closed `next` set:

| kind / code | meaning | you |
|---|---|---|
| `policy` (`FLOW_12`, prominent people, unsafe) | Flow's filter refused the prompt or a reference | `rephrase` / `change_reference`: change the picture's facts (`refusals.md`), keep the id, generate again |
| `quota` | the account's generation quota is exhausted | `stop_quota`: tell the user; the server pauses; `switch_model` if another free model fits |
| `capacity` / `busy` | Flow is full or slow | nothing: the server retries with backoff (60/180/600 s) |
| `timeout` / `lost` / `click_unconfirmed` | Flow did not confirm the submission | nothing: the server checks Flow's records before any resubmit; free models are resubmitted once |
| `paid_guard` (`PAID_REFUSED`) | a paid model or a 4K video without `allow_paid` | `set_allow_paid` only with the user's words, else a free model |
| `input` (`KIT_*`, `INVALID_SETTINGS`, `BAD_REFERENCE`) | the kit or the call is wrong | `fix_input`: the message names the field |
| `signed_out`, `profile_locked`, `unusual_activity` | human-only conditions | relay `needs_human` verbatim; poll `flow_status` |
| `browser` / `page` | Chrome or Flow's page misbehaved | `recover_browser`: `flow_recover(level='auto')`; the server usually did it already (`server_did`) |
| `ui_changed` | the prompt box or the settings panel no longer match what the server knows (a Flow update, or a page glitch); the queue pauses | `flow_inspect(what='selftest')`, then `flow_recover(level='refresh')` resumes the queue; if it pauses again at once, relay it to the user - the server's page selectors need a code update (`flow_view(targets=['error:<tag>'])` shows the page) |
| `busy` (`KIT_IN_FLIGHT`) | the kit item asked for is still generating | `wait_retry`: `flow_wait(all=true)`, then review it - never a second take of a working item |

`flow_view(targets=['error:<tag>'])` shows the failure screenshot. `flow_inspect(what='error', id='<code>')` explains a
code. `flowpilot://errors` is the whole catalogue.

## 10. Resuming after a restart or a new session

- The ledger survives restarts. `flow_status` -> `flow_kit(action='use', kit=...)` -> `flow_kit(action='status')` shows
  every stage's state, including items still generating (the server reconciles them with Flow's records on start).
- `flow_recover(level='resume')` forces that reconciliation; `flow_wait(all=true)` then reports what survived.
- The page keeps the user's marks; nothing is lost between sessions.
