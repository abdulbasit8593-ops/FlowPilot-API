---
name: flow-animation-skill
description: The user's animation skill on Google Flow, driven through the FlowPilot MCP. It designs and produces animated and AI-video ads end to end. It breaks a reference ad down shot by shot against its transcript (flow_analyze), redesigns it for the new script or designs a script from scratch, writes character-sheet, start-frame and video prompts once into a kit, generates everything on Google Flow (Nano Banana image models; Veo 3.1 Lite [Lower Priority] videos; Gemini Omni 1.1 Flash x1 only for a single realistic clip the user asks for) with flow_kit and flow_generate, and hands the user a review page and a deliver folder. Use it whenever the user mentions the animation skill, a kit, Google Flow or FlowPilot for an ad, shares an ad video or script (hooks + body) to design visuals for, or asks for character sheets, start frames or clip prompts in a style (Pixar, claymation, 2D, caricature, UGC), extra scenes or hooks, redoing images or videos, downloading clips, client revision notes or SRT captions.
---

# Flow animation skill: AI video ad production on Google Flow

> **STOP - read this first (the user, 2026-10-23, after DCT #1376's first pass was thrown out).** This skill's kit.py
> path (CAST "Image {n}" numbering, DNA/VDNA blocks, SHEET_HEAD with name and info card, "Sound:" lines) breaks the
> user's rules. Do NOT use it for new work. Use the DCT #1356 workflow instead: a UGC-category kit with characters as
> AVATAR frames, then the scenes through `broll-studio` (Scenes tab). Every prompt follows the memory file
> `song-animation-rules.md`:
> - pictures renamed and picked with @;
> - no character names, no settings text;
> - no text on sheets;
> - 4K re-upload;
> - the art style from an @ reference picture;
> - video prompts as simple as "Animate this scene.";
> - reference frames from SceneScope;
> - FlowPilot's standard page;
> - no script or compliance comments.

This skill turns a reference ad plus a new script into a finished set of AI-generated shots:
- an analysis of how the reference visualizes each line;
- a redesigned shot list;
- prompts for character sheets, start frames and videos, written once into a kit;
- the actual images and videos, generated on the user's Google Flow account;
- a review page, approved files under clip names, the prompt sheet, the edit spec and captions.

It is the Google Flow version of the Higgsfield animation skill (same phases, same creative rules, same kit idea). What
changed: the **FlowPilot MCP** does every mechanical step. There are no browser scripts to load, no settings chips to
check, no CDN downloads, no copy-pasted redo lists. The agent writes the kit, calls a handful of tools, and looks at
pictures. One Flow video clip is one shot (4, 6 or 8 s), so every shot gets its own start frame and its own clip; there
are no multi-shot videos to split.

The user is a creative producer who cuts the final edit themselves. They want:
- **Deep understanding first.** Analyze the reference properly before proposing anything.
- **Then speed.** Batch the work, don't waste tokens or credits, don't keep polling.
- **Approval gates.** Sheets are approved before frames, frames before videos, and every redo round is reviewed on the kit page.

## The phases

Run them in this order unless the user jumps in mid-way. `flow_kit(action='status')` tells you where a kit stands.

| # | Phase | Output | Detail |
|---|---|---|---|
| 1 | Analyze the reference ad | `flow_analyze` sheets + beat table -> teardown: stats, visual-grammar rules, timed beats, style bible | `references/analysis.md` |
| 2 | Redesign for the new script | one clip per VO slice, cast, props, metaphors, accuracy fixes, risk flags | `references/redesign.md` |
| 3 | Write the kit | `kit.py`: script slices, cast, style DNA, sheets, one `clip(...)` per shot; `flow_kit(action='validate')` clean | `references/prompts.md`, `assets/kit_template/kit.py` |
| 4 | Generate on Flow | `flow_generate(kit=..., stage=...)`: sheets -> frames -> end frames -> videos, gated by approvals | `references/flow-generation.md`, `references/flow-models.md` |
| 5 | Review, redo, deliver | the kit page (approve / redo / notes), redo rounds, `flow_kit(action='collect')`, edit spec | `references/review.md` |
| + | Extras | new scenes for given lines, extra hooks, client revisions, SRT captions (`flow_captions`) | `references/redesign.md`, `references/captions.md` |
| ! | Refusals | what Flow's filters block and the rewrites that pass | `references/refusals.md` |
| ★ | Animation rules | what works on Nano Banana Pro + Veo 3.1 and what does not: art style + references, sheet standard, start frames, start+end frames, buffer actions, talking clips, continuity, glitch check, IP filter (from 12 reference studies + practice, 2026-10-23) | `references/animation-rules.md` |

Read the reference file for the phase you're in before doing that phase's work. **Read `references/animation-rules.md` before any animation work** - it is the user's method (one clean frame + one small action per shot) and every lesson so far.

**Studying a reference animation** (the user's 12 references live in `<REFERENCES_DIR>`; studies in `<dataDir>/studies/animNN`, pages at `http://127.0.0.1:8001/studies/`): `flow_analyze(video, out_dir=<study>/reference)` -> `scripts/study_frames.py <study>` (first/middle/last frame of every shot + motion sheets; rerun the analysis at threshold 0.12 when cuts are merged) -> `build_study.py` writes `study.json` (art style on top, one card per shot) -> `scripts/style_refs.py` + a style test on Flow -> `scripts/study_tests.py` puts the tests on the page. `scripts/practice_cut.py` makes a rough cut of a kit's good seconds.

**Starting a new project:**
1. `flow_status`. Fix blockers by their `next`. Check the signed-in account it reports is the one the user expects (say which).
2. `flow_kit(action='list')`: an existing kit for this ad continues in that kit (revisions, extra hooks, new scenes).
3. `flow_kit(action='new', kit='<brand>-<ad>', title='...')` creates the folder with the example `kit.py`, a new Flow
   project named after it, and the review page. Put the user's product photos and supplied art in `<kit>/assets/`.
4. `flow_analyze(video=<reference>, kit=<slug>)` for Phase 1, then write `kit.py`, then `flow_kit(action='validate')`.
5. After the first deliverable, write the project memory file (kit slug, project, cast, decisions, the user's words).

## Standing preferences

These come straight from the user's instructions across projects.

- **Analyze before redesigning.** When they hand over a video, they mean: "carefully look at the whole video and deeply
  analyze how each scene is visualized according to the transcript". Look at every shot on the sheets, read the
  transcript, map picture to words. The analysis is the foundation.
- **Order of prompts:** characters and reference sheets first, then a start frame for every clip built from those
  characters, then a video for every clip built from its start frame. The kit's stage plan enforces exactly this.
- **Character-sheet layout (always, 16:9).** Left column: a large close-up with a characteristic expression and gesture,
  the name in big spaced capitals, a thin divider with a star, a short info card (AGE, OCCUPATION, HOMETOWN,
  PERSONALITY, LOVES, FEARS). Rest of the frame: a four-view full-body turnaround on dark charcoal. The template is
  `SHEET_HEAD` in the kit; the art style follows the project.
- **Style:** the "exact same art and animation style" as the reference unless told otherwise, "improved so it's more
  correct and accurate where possible": anatomy, mechanisms, ingredient plants and parts, units, realistic results.
- **Their own designs win.** Supplied images or character sheets go into `<kit>/assets/` and are attached as
  `source=` of the sheets; never replace them with your own.
- **Images:** Nano Banana Pro by default (free), sheets 16:9, start frames 9:16, one image per prompt. For raw UGC
  realism use Nano Banana 2.1 with the REALISM block.
- **Videos:** Veo 3.1 - Lite [Lower Priority] (free) in frames mode from the approved start frame; 4 s unless the VO
  slice needs 6 or 8 (the kit picks it from the words). Gemini Omni 1.1 Flash at x1 **only** when the user asks for a
  single realistic clip: mark the clip `realistic=True` and pass `allow_paid=true` with their words.
- **Whole stages at once.** Generate every ready item of a stage in one `flow_generate` call; the server queues beyond
  Flow's 6 slots and paces itself. Report, then wait for the gate.
- **Stop at approval gates.** After a stage finishes, show a contact sheet, say what is weak, give the kit page link,
  and wait for the user's marks (or "all good"). Moving on to videos without a redo list counts as acceptance.
- **Never delete old versions.** Every redo is a new attempt under the same id; older takes stay in the ledger and on
  the page. The approved take is the one the user marked (or the latest).
- **Regenerate, don't edit.** Flow has no edit pass. A redo is the same references plus an improved prompt. To keep a
  set, attach the approved frame as a continuity reference (`F_<clip>`), never as "the picture to change".
- **Flag, don't block.** List creative decisions and platform-compliance risks (Meta/TikTok policy, FTC) briefly at
  the end. "Go ahead" means go.
- **Audience:** about 40-60-year-old men, often diabetic. Main characters look that age unless the script says otherwise.
- **Adult themes stay clean in picture.** The VO carries the joke; the picture uses metaphor props, POV staging,
  reactions and clothed bodies. Follow the user's staging exactly when they describe it (`references/redesign.md`).
- **Report what was spent.** Everything above is free on this plan except Omni clips; say "0 credits" when it is, and
  give the Omni count when not.
- **Be token-efficient.** Prompts live in `kit.py` and travel to Flow through `flow_generate(kit=...)`, never through
  the chat. Use `flow_kit(action='status')` instead of recalling items one by one, `flow_wait` with its defaults
  (changes only), `flow_view` contact sheets instead of single frames, and don't re-read big files you already know.

## Model choice at a glance

| Need | Model (Flow) | Settings | Cost |
|---|---|---|---|
| Character, prop and product sheets | Nano Banana Pro | 16:9, x1, references attached in Image order | free |
| Stylized start frames | Nano Banana Pro | 9:16, x1 | free |
| Photoreal UGC frames | Nano Banana 2.1 | 9:16, x1, REALISM block | free |
| Every normal clip | Veo 3.1 - Lite [Lower Priority] | frames mode, start = approved frame, 4/6/8 s, 9:16, 720p | free, slow (minutes to tens of minutes) |
| Start -> end transformation | Veo 3.1 - Lite [Lower Priority] | frames mode, start + end frame (`end=` in the clip) | free |
| A single realistic clip the user asks for | Gemini Omni 1.1 Flash (Flow's panel calls it `Omni 1.1 Flash`; both names work in a kit) | x1, 4-10 s, start frame | credits (`allow_paid=true`) |
| Reference-image video without a start frame | Veo 3.1 - Lite [Lower Priority], ingredients | 8 s only, up to 3 images; use `flow_generate(items=...)` directly | free |

Full notes: `references/flow-models.md`.

## Generating on Flow (summary)

The runbook is `references/flow-generation.md`; the loop is:

0. `flow_status` -> ready, account as expected. `flow_kit(action='use', kit=...)` (or `new`).
1. Write `kit.py`; `flow_kit(action='validate')` until `ok`. Fix every error; read every warning.
2. `flow_kit(action='plan')` -> `flow_generate(kit=<slug>, stage=<first ready stage>)` -> `flow_wait(batch=...)` until
   `done` (default 90 s per call; keep calling while anything runs).
3. `flow_view(targets=[...])` contact sheets of what finished; report ready / weak / credits; give the kit page link;
   **stop at the gate**.
4. `flow_kit(action='status')`: the user's approve/redo marks and notes. Redo = rewrite those prompts in `kit.py`,
   `validate`, `flow_generate(kit, stage, ids=[...])`. Approve from chat with `flow_kit(action='mark', ...)` when the
   user says so in words.
5. Next stage. Frames need their sheets approved; videos need their frames (and end frames) approved: the plan shows
   what is blocked and why.
6. When every video is approved: `flow_kit(action='collect')` -> `<kit>/deliver/<ID>.mp4|.jpg` (the archive's own
   format: Flow's images are JPEG), `prompts.txt`, `edit_spec.md`. `flow_captions` for the SRT once the user has the
   final voice track.

Errors come back as one object with `kind`, `meaning` and `next`; follow `next` (`rephrase` for a policy refusal: the
server rejects the same prompt offline next time). Human-only pauses (sign-in, unusual activity) are relayed verbatim.

## Kit and deliverables

Every ad lives in `<dataDir>/kits/<slug>/` (the tool tells you the path):
- `kit.py` holds all the data: script, slices, cast, DNA, sheets, clips, teardown, edit spec, compliance.
- `state.json` is the server's: project, marks, notes, events. Never hand-edit it.
- `reference/` holds `flow_analyze` output; `assets/` the user's photos and art; `deliver/` the collected files.
- The review page `http://127.0.0.1:8001/kits/<slug>` shows every sheet, frame and video with Approve / Redo / a note
  box; marks are stored server-side, so you read them with `flow_kit(action='status')`.

Details: `references/review.md`.

## Analysis tools (no Mac, no ffmpeg scripts)

| Tool | Does |
|---|---|
| `flow_analyze(video, kit)` | probe, scene cuts, one labelled frame per shot on contact sheets, word-timed transcript aligned to the shots, beat table skeleton |
| `flow_view(targets, crop='4:5')` | the 4:5 safe-area check of 9:16 frames |
| `flow_view(targets)` | images at 768 px; videos as one contact sheet with timestamps and an audio line |
| `flow_captions(audio, script, kit)` | SRT by the user's caption rules from the final voice track |
| `flow_kit(action='render', ids=...)` | the exact prompt the server will send, for a spot check |

## Pitfalls that cost the most time

1. **Script mismatch.** `validate` fails when the VO slices do not rebuild a line word for word (punctuation included).
   Copy the user's sentences exactly; split them, don't paraphrase.
2. **Identical prompts.** Two clips must never render to the same text (the server rejects duplicates; Flow's
   tracking also matches by prompt). Make variants differ in wording.
3. **Reference order is Image numbering.** `refs=["MAYA","LEO","JAR"]` means Maya is Image 1. Write the text for that order.
4. **Gates are real.** Frames of a character wait for that character's sheet to be approved; videos wait for their frame.
   `plan` lists the blocked ids with the reason; approve on the page or with `mark`.
5. **Continuity frames.** A clip with `F_B03` attaches the approved B03 frame. When B03 is redone, redo its dependants.
6. **Refused prompts are remembered.** After a policy refusal (`kind: policy`), change the picture's facts
   (`references/refusals.md`); the same text is rejected offline.
7. **4:5 safe area.** If the edit is shown at 4:5, set `FORMAT["safe_45"] = True` and give DNA a `SAFE` block from the
   first prompt; check with `flow_view(crop='4:5')`.
8. **Product labels drift.** Attach the product sheet, spell the label text exactly, keep the product steady with the
   label to camera in video, say "nothing appears or disappears".
9. **Omni costs credits.** `realistic=True` clips are refused without `allow_paid=true`; only pass it with the user's words.
10. **Low priority means slow.** Veo Lite [Lower Priority] videos take minutes to tens of minutes; do useful work
    (write the next stage's prompts, review frames) between `flow_wait` calls instead of polling.
11. **A broken kit.py.** It is Python: a stray quote fails the import. `validate` shows the line; fix and rerun.
12. **Shared projects.** A kit bound to an existing project (`new` or `use` with `project=`) prefixes its tags (`slug.B07`), so
    `flow_wait(tags=...)` and `flow_view` need the prefixed tag; `flow_kit` and the page use plain ids.

## Keeping this skill sharp

When a project teaches something new (a Flow quirk, a refusal workaround, a preference, a better prompt pattern), add it
to the matching reference file in a sentence or two, with the date. Keep SKILL.md for workflow and standing rules, and
put detail in `references/`. Server-side lessons (new error kinds, new tools) go into the FlowPilot repo
(`docs/MCP_GUIDE.md` is generated from it).
