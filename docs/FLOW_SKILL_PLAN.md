# The Flow animation skill on top of the FlowPilot MCP - design and token optimizations

Status: implemented 2026-10-10 (this document records the decisions; the user-facing skill is `flow-animation-skill/`,
the MCP changes live in `app/mcp/kit.py`, `app/mcp/analyze.py`, `app/api/kits.py` and `app/mcp/server.py`).

## 1. Goal

Replace Higgsfield in the user's animation skill with Google Flow, driven entirely through the FlowPilot MCP, so that
Claude Code can take a reference ad and a new script to a finished set of approved clips (and the SRT) without any
browser work of its own, using only free models by default (every Nano Banana image model, Veo 3.1 Lite [Lower
Priority]), with Gemini Omni 1.1 Flash at x1 reserved for a single realistic clip the user asks for.

## 2. What the Higgsfield skill did, and what moved where

| Concern | Higgsfield skill | Flow skill |
|---|---|---|
| Driving the generator | Claude in Chrome + four injected page scripts (hash matching, settings guard, queues, draft isolation, account guard) | `flow_generate`, the dispatcher, the ledger (already in the MCP) |
| Multi-shot videos | one 15 s MiniMax video per 3-4 shots, split with scan/cuts/trim | one Veo clip per shot (4/6/8 s); the editor cuts |
| Kit data model | `kit_data.py` + `build_kit.py` (page, text, JSON for the scripts) | `kit.py` read by the server (`app/mcp/kit.py`): render, validate, plan, status, marks, collect |
| Review | Artifact page, marks in localStorage, "Copy redo list" pasted into chat | `/kits/<slug>` served by the API, marks in `state.json`, read with `flow_kit(action='status')` |
| Reference analysis | 12 Swift CLIs on a Mac | `flow_analyze` (ffmpeg scene detection, labelled shot sheets, faster-whisper transcript aligned to shots) |
| Captions | a manual ASR + difflib + chunking method | `flow_captions` (the same method, implemented) |
| Files | uploads with prefixes, CDN curl, mover with versions | outputs addressed by media id; `collect` files approved outputs as `<ID>.mp4|.jpg` (the archive's own format); versions = attempts |
| Edits | one edit from the original | no edits on Flow: redo = regenerate; continuity references keep sets |
| Filter | content-filter rewrite bank, Kling fallback | the same bank as priors; `kind: policy` with offline rejection of repeats; no paid fallback |

## 3. The kit

One ad = one kit = `<dataDir>/kits/<slug>/`:
- `kit.py` (the agent's single piece of writing): `SLUG`, `TITLE`, `BRAND`, `FORMAT`, `HOOK_LINES`, `HOOKS`, `BODY`,
  `BODY_MAP`, `SECTIONS`, `DNA`, `VDNA`, `CAST`, `SHEET_HEAD`, `SHEETS`, `CONT`, `clip(...)` records, `TEARDOWN`,
  `IMPROVEMENTS`, `EDIT_SPEC`, `COMPLIANCE`. The example in `flow-animation-skill/assets/kit_template/kit.py` is a
  complete, valid, free-to-run kit (2 hooks, 12 clips, 3 sheets, one end frame, one continuity reference).
- `state.json` (the server's): the Flow project, the tag prefix (only when the kit shares a project), marks
  `{"frame:B07": {mark, note, at, attempt, mediaId}}`, events.
- Stages and tags: `sheet` (`S0`, `C1`), `frame` (`B07`), `end` (`B07_end`), `video` (`B07_v`). Attempts under one tag
  are the versions; approval binds to an attempt's output and sets the ledger's `best`, so every tag-based reference in
  the MCP (`flow_view`, refs) resolves to the approved take.
- Rendering (server): `{MB}` -> long identity tag with `Image n` on first mention, name afterwards; `{#MB}` -> `Image n`;
  `{F_B05}` -> continuity sentence + `Image n`; DNA blocks and the no-text clause appended; `SAFE` appended when
  `FORMAT.safe_45`; video prompts use names only (frames mode carries identity) plus "Sound: ... No speech, no music,
  nobody lip-syncs." and the VDNA tail; seconds from the VO slice (`max(1.2, words/2.8 + 0.2) + 0.3` -> 4/6/8) unless set.
- Validation: HOOKS slices rebuild HOOK_LINES and BODY_MAP slices rebuild BODY word for word (whitespace normalised,
  punctuation literal); every clip is in a hook or BODY_MAP unless its `vo` is parenthesised; refs are CAST or CONT
  keys; DNA/VDNA keys exist; CONT targets exist; seconds allowed per model; rendered prompts unique and <= 3900 chars;
  warnings for filter-risk words, missing no-text clause, hooks outside 4-9 s, explicit seconds shorter than the VO.
- Plan: per stage `ready` (dependencies approved; not generated or marked redo), `review`, `in_flight`, `blocked`
  with reasons, `done`, and `next`. Frames wait for their sheets, end frames for their frames, videos for frames (and
  end frames).
- Items: `flow_generate(kit, stage, ids?)` builds the normal items (prompt, tag, mode, model, aspect, seconds, start/end/
  ingredients) from the kit; everything downstream (queue, slots, retries, errors, ledger) is the existing pipeline.
- Review page: `GET /kits/<slug>` (+ `/kits/`), `GET /api/kits/<slug>/state`, `POST /api/kits/<slug>/marks`,
  `GET /api/kits/<slug>/media/<id>?thumb=1`. Buttons: Approve / Redo per stage, a note box, older takes clickable to
  approve them instead, "Approve all unmarked", "Copy redo list" as a fallback. A "Kits" link in the dashboard rail.
- Collect: approved outputs copied to `<kit>/deliver/<ID>.jpg|_end.jpg|.mp4` (the archive's own format; original quality, `quality='1080p'` for videos),
  `manifest.json`, `prompts.txt`, `edit_spec.md` (edit spec + compliance + improvements + shot list with states).

## 4. New tools (16 in total now)

| Tool | What | Why it saves tokens |
|---|---|---|
| `flow_kit` (new, use, list, validate, render, plan, status, mark, approve_unmarked, collect, texts, page) | the kit lifecycle | prompts are written once; status is one row per clip; marks are read, not pasted |
| `flow_generate(kit, stage, ids)` | kit mode | a stage of 40 frames is one call with no prompt text in it |
| `flow_analyze` | reference teardown | one call replaces a dozen CLI steps; returns sheets + a beat skeleton |
| `flow_captions` | SRT | the alignment and chunking rules run server-side |
| `flow_view(crop='4:5')` | safe-area check | no separate crop step |
| resources `flowpilot://kits`, `flowpilot://kits/{slug}`; prompt `produce_ad` | orientation | the loop is spelled out once |

## 5. Decisions

- **Python data module, not JSON.** Long prompts are far easier to write and read as Python strings; the server imports
  the file (local tool, user's own data). A syntax error is reported with its line by `validate`.
- **Plain tags, one project per kit.** `B07` is readable in every tool output. A kit bound to an existing project gets
  a `slug.` prefix so two kits cannot collide; the page and `flow_kit` keep using plain ids.
- **Approval binds to an attempt.** New takes after an approval are "generated (new take)" and wait for review; the
  approved output stays the one references and `collect` use until the user picks another.
- **No edits.** Flow has no edit pass; the skill's "one edit from the original" rule becomes "regenerate with the same
  references"; continuity references replace "reproduce Image 1 exactly".
- **Seconds from the VO.** The clip is as long as the slice needs (4/6/8); the editor trims. `validate` warns about
  explicit seconds that are too short.
- **Realistic clips are opt-in and paid.** `realistic=True` + `allow_paid=true` only; the server refuses otherwise.
- **The review page lives in the API, not in an Artifact.** Marks are server-side; nothing is pasted; the page
  refreshes itself while things generate.
- **faster-whisper is optional.** `flow_analyze` and `flow_captions` say what to install when it is missing; audio is
  decoded by ffmpeg to a numpy array so PyAV versions do not matter.

## 6. Verification

- Unit: `tests/unit/test_kit.py` (example kit validates; placeholder numbering; continuity line; video prompt names
  only; end and sheet prompts; auto seconds; items per stage; plan and marks; script mismatch and bad refs; duplicate
  prompts; approve/redo cycle against a fake ledger; video item from an approved frame; adaptive cut picking; word
  alignment; sheet geometry; caption chunking rules; SRT times; number+unit units); `tests/unit/test_mcp.py` (16 tools,
  `items` optional, kits resource, `produce_ad` prompt).
- Live: `tests/test_15_kit.py` (new kit bound to the test project, validate, plan, render, sheets through the kit,
  review page + marks API + thumbnail route, frames, `crop='4:5'`, marks from chat, status, plan gating, one Veo Lite
  video from the approved frame, collect, `flow_analyze` on the produced clip, `flow_captions` on a Windows TTS track,
  refusal of a video whose frame is not approved).

## 7. Token optimizations (summary)

1. Prompts are written once into `kit.py` and never repeated in tool calls: `flow_generate(kit, stage)`.
2. The server renders boilerplate (reference numbering, continuity sentences, DNA blocks, no-text clause, sound and
   video tails, SAFE wording), so each prompt is only its scene text.
3. `validate` catches script mismatches, bad references, duplicates and filter risks before any generation.
4. `plan` answers "what next" with dependency logic, so the agent never reasons about readiness.
5. `status` is one compact row per clip across stages, replacing recall + wait juggling.
6. Review marks and notes are read from the server, not pasted; no Artifact rebuilds, no HTML in context.
7. `flow_analyze` turns Phase 1 into one call with a beat skeleton and a few sheets (about 2k tokens each).
8. `flow_captions` does alignment and chunking server-side; the agent spot-checks three lines.
9. `collect` delivers every approved file in one call with clip names.
10. Video seconds, models, ratios and quantities come from the kit and config; calls carry none of it.
11. `flow_view(crop='4:5')` folds the safe-area check into the normal look.
12. The MCP's existing savings stay: `flow_wait` changes-only, contact sheets, classified errors with `next`,
    offline rejection of refused prompts, 8-char media ids.
13. The server instructions and `produce_ad` prompt carry the loop, so the skill's SKILL.md stays short.
