# FlowPilot MCP — acceptance record (2026-10-09)

What was verified, how, and what remains. Scenario letters refer to `docs/MCP_PLAN.md` §1.

| # | Scenario | Evidence | Status |
|---|----------|----------|--------|
| A | Start cold: status, pick a project | `claude -p` (Claude Code 2.1.251) connected through `.mcp.json`, called `flow_status`, quoted the server instructions; `tests/test_14_mcp.py` `flow_status` ready + `flow_project` opens the test project | done |
| B | Many generations in one call, tracked | test 14: one `flow_generate` with 3 items (image, video, policy prompt); the dispatcher submitted videos first, respected the 6 slots, every item ended terminal; `flow_wait(changes_only)` loop | done (3 items; 20-item batches use the same path) |
| C | See how much is done | `flow_wait` rows carry status / Flow's % / `eta_s` (from the ledger's durations once history exists) / `age_s` | done |
| D | Download videos | `flow_download(quality='original')` → archive path; 720p/1080p via Flow's menu; 4K video refused without `allow_paid` | done (original verified live; menu qualities reuse the API's tested path) |
| E | Image → 4K → re-upload → start frame → video | test 14 (final run, media `defe503f`): `flow_download(quality='4k', as_frame=true)` → `Paper_boat_on_pond_4K_….jpg` + frame media `ab8da24e`; `flow_generate(start='img_…@4k')` resolved to that media with no second upload; frames-mode video complete | done |
| F | View images and videos | test 14: `flow_view` returned a 768-px image and a 3×2 contact sheet (≈1.9k tokens together); `flow_wait(view='thumb'|'sheet')` attaches pictures | done |
| G | Policy refusal → regenerate with another prompt | "Barack Obama waving at a crowd" → `FLOW_12`, `kind: policy`, `next: rephrase`, `do`/`dont`; the prompt is in `refused_prompts`; an unchanged resubmission is rejected offline (`FLOW_12`, no browser round trip) | done |
| H | Refresh / relaunch and continue in the same project | `flow_recover(level='refresh')` re-opened the project and cleared the prompt box; `relaunch`/`force` and the automatic preflight follow the same code path (`dispatcher._recover_environment`) | refresh verified live; relaunch verified only in code review |
| I | New session / server restart, same project | restart scenario: a video queued through MCP, the API restarted while Flow rendered it, after restart the item was reconciled from Flow's records and ended `complete` with `server_did: ["server restarted while in flight - reconciling with Flow's records", "reconciled with Flow's records after a restart"]`; `flow_recall(history|shot)` lists tags, outcomes, refused prompts | done |
| J | Be told about errors | every result carries `notices[]`; `flow_status.last_error`; MCP has no push channel — documented, the agent keeps `flow_wait` running | done |
| K | Every capability reachable | `flow_api` (gated) + `flowpilot://api-map` | done (smoke-level) |

Final live run: `tests/run.py 14` — 22 checks passed, 0 failed (237 s, free models only; the 4K re-upload took 65 s and was found by the upload tracker). Other checks: 127 offline unit tests (`tests/unit`, incl. `test_mcp.py`: every Flow code has a rule, `next` ∈ closed set, ledger round-trips, contact-sheet geometry, 13 tools without output schemas, the `/mcp/` mount); `static/docs.html` and `docs/MCP_GUIDE.md` rebuilt.

## Not verified / known limits

* How Claude Code presents a `flow_wait` longer than 120 s (auto-background). Defaults stay at 90 s; `CLAUDE_CODE_MCP_AUTO_BACKGROUND_MS` can raise the threshold.
* Sign-in, profile-lock and "unusual activity" pauses were exercised in code and unit tests only (they need a human-made condition).
* ~~Whether Flow's reference picker lists an upscale copy (`upscaledMediaId`) directly~~ — settled live on 2026-10-10: it does NOT
  (`No picker entry matched <upscaledMediaId>` → `REFERENCES_REJECTED`). `tag@4k` therefore always resolves to the UPLOADED 4K file
  (sha256-deduplicated; a 4K job already running for that media is awaited instead of a second upscale) — `refs.upscale_as_media`,
  pinned by `tests/unit/test_mcp.py::UpscaleReference`.
* Audio is summarised (presence, loudness) but not transcribed.
* Project-scope `.mcp.json` servers ask for a one-time approval in interactive Claude Code; `claude mcp add --scope user …` avoids that.

## Ad-production kits (2026-10-10)

The kit layer (`flow_kit`, `flow_generate(kit=...)`, `flow_analyze`, `flow_captions`, the review page) was verified with `tests/run.py 15`
on the test project, free models only: **30 checks passed, 0 failed (346 s)** on the final code (two earlier runs found and fixed a numpy
scalar that broke error serialisation and a caption split that ended on "my").

| Scenario | Evidence | Status |
|---|---|---|
| New kit from the example, bound to an existing project | folder + `kit.py` + `state.json` with `tag_prefix` `t15-….` | done |
| Validate / plan / render | example kit valid (12 clips, 3 sheets); plan: S0 and C1 ready, C2 blocked on C1; render numbers references in refs order | done |
| Sheets through the kit (no prompts in the call) | `flow_generate(kit, stage='sheet')` queued 2; both complete (Nano Banana Pro, 16:9) | done |
| Review page and marks API | `GET /kits/<slug>` 200; state JSON; thumbnail route; `approve_unmarked` sheet -> plan unblocks C2 and 9 frames | done |
| Frames, 4:5 check, marks from chat, status | two frames complete; `flow_view(crop='4:5')`; `flow_kit(mark)`; status row `frame: approved@1, video: missing` | done |
| Video from the approved frame | Veo 3.1 Lite [Lower Priority], 4 s, `start` = the approved frame's media id; complete; approved | done |
| Collect | `deliver/S0.jpg, C1.jpg, K01.jpg, B02.jpg, K01.mp4`, `prompts.txt`, `edit_spec.md` | done |
| flow_analyze on the produced clip | 1 shot, labelled sheet, `reference/analysis.json` | done (a 1-shot clip; multi-cut ads exercised offline on synthetic cut data) |
| flow_captions on a Windows TTS track | 6 captions aligned to the script, 4 units max, phrase-shaped splits | done |
| Gate enforcement | a video whose frame is not approved is refused with the blocked reason | done |

Not verified live: a full-length ad (30+ clips) end to end; end frames (`end=`) and realistic Omni clips (paid) on Flow; a reference ad with
many cuts through `flow_analyze` (cut picking is unit-tested on synthetic scores).

## Re-verification of the MCP + skill integration (2026-10-10, afternoon)

| Check | Result |
|---|---|
| Offline unit tests | 158 OK (`tests/unit`, incl. the new `UpscaleReference` cases) |
| `tests/run.py 15` (kit layer, free models) | 30 passed, 0 failed (403 s) |
| `tests/run.py 14` (MCP agent loop) | first run 19/22: `tag@4k` resolved to Flow's upscale copy, which the picker cannot select (fixed, see below); after the fix 22/22 (202 s) |
| Claude Code integration | the skill was NOT discoverable (no copy in `~/.claude/skills`) and the MCP was "pending approval" at project scope — fixed: a junction `~/.claude/skills/flow-animation-skill` → the repo folder, `claude mcp add --scope user`, `.claude/settings.local.json` approval; `claude mcp list` → Connected |
| Headless `claude -p` | loaded the skill (Skill tool), called `flow_status` + `flow_kit(list)` through the MCP, no permission denials, read-only |
| Live MCP surface | 16 tools with the documented parameters, 9 prompts incl. `produce_ad`, `flowpilot://kits` + `flowpilot://kits/{slug}` |
| Review page | headless Chromium: renders, 30 Approve / 29 Redo buttons, a Redo click lands in `state.json`, survives a reload, no console errors |
| Generated docs | `build_mcp_docs.py` and `build_docs.py` reproduce `docs/MCP_GUIDE.md` / `static/docs.html` byte for byte |
| Live test files run directly | `tests/test_14_mcp.py` / `test_15_kit.py` passed the literal project `"auto"` (failed outside `tests/run.py`); they now resolve the test project like the runner |

Still manual: the `permissions.allow` block for `mcp__flowpilot__*` in `~/.claude/settings.json` (docs/MCP_GUIDE.md §1) — Claude Code's
own guard refuses to let the agent edit that file.

### Second adversarial review (2026-10-10, afternoon): seven reviewers, three verifiers per finding

Seven reviewers with different lenses (kit state machine, rendering/validation, tool contracts, analyzer/captions, review page,
doc-code drift, adversarial tests) reported 56 findings; each was attacked by three verifiers (refute by reading, reproduce by
running, judge reachability) — 175 agents in all. The usage limit of the account cut the panel short: 75 agents finished, 100 did not
run. Of the 23 findings that got a full panel, 23 were confirmed (reproduced by running) and none refuted; the other 33 were confirmed
by the maintainer's own reading of the code (most of them duplicates of confirmed ones seen through another lens). The verifiers' notes
also corrected four of the fixes as they landed: the in-flight guard must read the attempt's RAW status (an approved item with a newer
take running still reads `approved`), the re-bind guard must refuse a kit whose `kit.py` does not load instead of treating it as idle,
collect must not downgrade a 1080p file on a later plain collect, and `plan.next` must be scoped when a stage is given. A second,
smaller panel then verified the fixed code (one verifier per lens plus a fresh-eyes regression hunter; results below). Everything in the
list was confirmed against the code and fixed, with regression tests in `tests/unit/test_kit_review.py` (`SecondReview`,
`CaptionEdgeCases2`, `ThirdPass`) and `tests/unit/test_mcp.py` (`UpscaleReference`):

* **Marks.** A Redo clicked while a take was still generating overrode the in-flight state, re-queued the item and hid the finished
  take: a redo now binds to the newest FINISHED attempt, the item stays `generating`, the new take lands as `generated` with the note.
  A note typed on an unmarked item silently became a redo: a note alone is now a comment (`mark: ""` + note is stored). An unknown mark
  string was accepted as a no-op (refused now). Un-approving / redoing left the ledger's `best` / `approved` on the rejected take
  (cleared now). With two outputs per take the page showed the LAST output but Approve bound the FIRST: `chosen_media`, `media8`
  and the default approval now take the last output, what the page shows.
* **Gates and planning.** `flow_generate(kit, ids=[...])` queued a second take of an item still generating (`KIT_IN_FLIGHT` now,
  `next: wait_retry`); a stage with more than 50 ready items failed on the batch guard (50 go out, the rest is `deferred` + `next`);
  `ids` without `stage` assumed the first ready stage (the stage is inferred from the ids); a sheet id written straight into a clip's
  `refs` bypassed the sheet gate (checked); `plan.next` said "every stage is approved: collect" while items were blocked (it names
  the blocked items); `flow_kit(action='new', project=...)` on an existing kit re-bound it silently without the `KIT_REBIND` guard or
  the tag prefix (the same guard as `use`); `collect(quality='1080p')` after a plain collect copied nothing (the manifest skip compares
  the quality); a `flow_kit(action='status'|'plan'|'render'|'page', kit=X)` read switched the current kit (only `new` / `use` /
  `validate` do now).
* **kit.py shapes.** A tuple where a string belongs (the stray-comma mistake the template's parenthesised strings invite), a CAST
  value that is a string, a malformed HOOKS / BODY_MAP / SECTIONS entry surfaced as a raw `TypeError` ("Error executing tool"): `load()`
  checks every field's type and says which block and why (`KIT_PY` / `KIT_ERROR`); `flow_kit` and the kit branch of `flow_generate`
  catch every exception into the error object.
* **Validation.** New checks: a hook clip's own `vo` must equal its HOOKS slice; aspects (`FORMAT` and per clip) must be video ratios,
  sheet aspects image ratios; `model` / `image_model` / `FORMAT` models must be Flow models (the skill's "Gemini Omni 1.1 Flash" is an
  alias of `Omni 1.1 Flash` now); a CAST member attached by `refs` must have a sheet; duplicate clip / sheet ids are reported (the later
  definition is used, the plan no longer lists an id twice); continuity-reference cycles and sheet-attach cycles; SECTIONS ids. The
  explicit-seconds warning uses the automatic rule's own margin (`cut + 0.3 > seconds`). `words()` counts Unicode letters and keeps
  curly apostrophes inside a word, so a pasted quote mark no longer flips a clip from 4 to 6 s.
* **End frames.** `{F_...}` placeholders are allowed in `end=` text as the template promised (the continuity frames are attached after
  the cast sheets, and an end frame waits for them); the preamble names the clip's own aspect instead of a hard-coded 9:16.
* **Captions / analyzer.** `us` and `no` were abbreviations (so "Join us." never ended a sentence); curly closing quotes and an ellipsis
  were not sentence ends; "p.m." / "U.S." are dotted abbreviations now. The number+unit rule swallowed the first word of a compound term
  ("3 Primal Storm" → "3 Primal | Storm"). Script words after the last heard word were squeezed into a fraction of a second (0.3 s each
  now, leading runs likewise). The minimum-length fix-up produced overlapping cues (the next cue starts where the extended one ends).
  `script_tokens` dropped symbol-only tokens ("&", "-", "..."), so "Ben & Jerry's" lost its ampersand (they ride with the word before).
  `pick_cuts(want_shots=1)` returned two shots. `flow_captions` reports `matched` / `match_ratio` and warns under 60 %; an explicit
  `kit=` that does not exist is an error instead of a silent fall-back; the implicit current kit adds a `kit_note` when skipped.
* **Review page.** The media route accepted any path segment (`..%5C..%5C...` reached files outside the archive: 400 now unless it looks
  like a media id); the state line showed the latest attempt number for an approved older take and never said a newer take waited
  (it shows the approved take and "take N unreviewed").
* **Docs.** `collect` writes `<ID>.jpg` (the archive's format), not `.png` (skill, plan, tool docstring, the guide's source in
  `app/mcp/docs.py`, the user guide); the status wording for a newer take after approval is `approved@2 (take 3 unreviewed)`; the CAST
  `short` tag was dead data (removed from the template and redesign.md); the `cost` field is the word `credits` and the new
  `cost_credits` carries the number per clip once the server has read Flow's `creditCost` (`flowpilot://models` says only which models
  cost credits); `ui_changed` pauses the queue and `flow_inspect(what='selftest')` + `flow_recover(level='refresh')` resume it (a repeat
  means the page selectors need a code update); the generated guide's resources list is read from the server (it lacked `flowpilot://kits`
  and `flowpilot://kits/{slug}`).

**Post-fix panel (eight verifiers, 1.6 M tokens, 20 min):** one verifier per lens re-ran every finding against the fixed code and a
fresh-eyes hunter looked for regressions. They found 11 items still partly open and 15 regressions, all fixed and pinned by
`tests/unit/test_kit_review.py::PostFixPanel` / `CaptionEdgeCases3` (184 unit tests): the `flowpilot://guide` source and the plan's
table still said `.png`; the credit-math paragraph pointed at a resource that carries no number; a non-list `CLIPS` / `SHEETS` / `CAST`
still escaped as a raw `TypeError` from `_kit_loaded`, `flow_captions` and the kits resource (`Kit.load()` now wraps every shape error
into `KitError`, and all three doors catch everything); the page's note box re-sent the STORED mark, so editing a comment on a take that
had replaced a redo re-armed the redo (it now sends the mark the page shows); `approve_unmarked` and a chat approve without `note=`
dropped a comment (a `None` note keeps it, `""` clears it); the error text offered `clear` but refused the word (accepted now); a redo
or clear removed only the last approved media and left `best` on the oldest output (every approval of the item is withdrawn and `best`
points at the newest take); `flow_generate(kit, ids=[...])` without `stage` guessed `frame` when nothing was ready and re-generated an
APPROVED frame (`KIT_STAGE` now asks for the stage); a caption could end on a function word followed by a riding symbol ("the -");
captions.md still said every dot ends a sentence, redesign.md said a shared hook clip's placeholder vo "may" be parenthesised (it must,
when the slices differ), flow-generation.md's end-frame paragraph lacked the continuity frames.

Not changed on purpose: "etc." stays an abbreviation; the `permissions.allow` step stays manual (see above).

**Adversarial review (2026-10-10):** three reviewers (kit logic, analyzer/captions/page, docs vs code) plus one verifier per finding
confirmed 23 findings, all fixed and covered by `tests/unit/test_kit_review.py` where they are unit-testable: a redo mark before any
attempt crashed every kit call; approving an older take silently approved the latest one; a failed retry demoted an approved frame;
collect's manifest mixed a clip's frame and video; `flow_kit(new, path=)` created unreachable kits (parameter removed); unprefixed sheet
fallbacks in shared projects; `{F_...}` silently rendered in video text; negative caption times from a leading unmatched word; a compound
term spanning a full stop; abbreviations ("Dr.") as sentence ends; unclassified faster-whisper failures; the poster frame's burned-in
timestamp; auto-refresh wiping a note being typed; a note re-approving the wrong output; explicit `ids=` bypassing the approval gates
(now `KIT_BLOCKED`); the page not showing the teardown; `flow_wait` attaching thumbnails by default (now `view='none'`); `use` with
`project=` not prefixing tags; lowercase continuity ids; and four documentation mismatches.
