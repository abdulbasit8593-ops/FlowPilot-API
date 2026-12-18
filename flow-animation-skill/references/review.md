# Kit folder, review loop and delivery

## Kit folder

```
<dataDir>/kits/<slug>/            flow_kit(action='new') creates it; the tool result gives the absolute path
  kit.py                          all data: script, slices, cast, DNA, sheets, clips, teardown, edit spec, compliance (edit this)
  state.json                      the server's: Flow project, tag prefix, marks, notes, events (never hand-edit)
  assets/                         the user's product photos, supplied character art, style refs (absolute paths go into kit.py)
  reference/                      flow_analyze output: analysis.json, transcript.txt, shots_N.jpg
  deliver/                        flow_kit(action='collect'): <ID>.jpg, <ID>_end.jpg, <ID>.mp4 (the archive's own format - Flow's images are JPEG),
                                  manifest.json, prompts.txt, edit_spec.md, *.srt
```

Outputs themselves live in the FlowPilot archive (`<dataDir>/projects/<projectId>/media/`) under their media ids; the
kit joins them to clip ids through the ledger. Every attempt stays: nothing is ever deleted.

## The review page

`http://127.0.0.1:8001/kits/<slug>` (all kits: `http://127.0.0.1:8001/kits/`). It shows:
- the counts per stage in a sticky bar, with "Approve all unmarked frames/videos", "Copy redo list" and Refresh;
- the sheets, then each hook's clips, then the body by `SECTIONS`;
- at the end: the edit spec, the compliance flags, the "more accurate than the reference" list and the reference
  teardown (stats, rules, the beat table) from the kit's `TEARDOWN`;
- per clip: the VO slice, the script line, the start frame (latest take; older takes as small thumbnails you can click
  to approve instead), the end frame if any, the video with a player, the rendered prompts (collapsed), Approve / Redo
  buttons and a note box per stage, and the kit's compliance flags and edit spec at the end.

Marks are saved immediately to the kit's `state.json`; the page refreshes itself every 20 s while anything generates.
You read the marks with `flow_kit(action='status')` (rows with `frame: approved@2`, `video: redo: make him older`) or
`flow_kit(action='plan')`. Nothing needs to be pasted.

**Publish the state at every gate, even the first.** When only sheets exist, the page already shows them; give the
link in every report. Folder paths are for you, links are for the user.

## Review loop

1. **After a batch of images is in:** `flow_view` them yourself first (labels, hands, faces, identity versus the
   sheets, staging, stray people or text, `crop='4:5'` when the edit is shown at 4:5). Tell the user what's ready,
   which ones you already know are weak and why, and the credits spent (usually 0). Give the page link.
2. **Stop and wait** for the marks or a sentence. "All of these look great" means approve everything; moving on to
   videos without a redo list also counts as acceptance.
3. **Redo:** `flow_kit(action='status')` lists `redo` with notes. New wording in `kit.py` (apply the note, keep the id),
   `validate`, `flow_generate(kit, stage, ids=[...])`. Redo the continuity dependants of a changed frame. Follow any
   staging the user spelled out exactly.
4. **Videos:** every approved frame's video can start at once; report what is running and come back when `flow_wait`
   says done. The user reviews videos on the page with the player.
5. **Collect:** `flow_kit(action='collect')` when the stage is approved; the user usually wants the files at the end,
   not per batch.

## Versions

- Each redo is a new **attempt** under the same id (`B07` attempt 2). The page shows the latest take large and the
  older ones small; clicking an older take approves it instead.
- `approved@2` in the status means attempt 2 is the approved one. A newer take after an approval shows as
  `approved@2 (take 3 unreviewed)` until it is marked; the page says "take 3 unreviewed" too. The approval sticks to
  attempt 2 (the plan keeps the item under `done`, `approve_unmarked` skips it, and `flow_kit(mark='approve')` from chat
  re-approves attempt 2). To move it to take 3: click that take's thumbnail on the page, or from chat
  `flow_kit(action='mark', mark='clear', ...)` then `mark='approve'` (an approval without a pick takes the latest take).
- A Redo clicked while a take is still generating is bound to the take the user has SEEN: the item stays
  `generating`, the note is kept, and the new take lands as `generated` (awaiting review) - nothing is re-queued behind
  the user's back. A note typed without a mark is a comment: it never turns into a redo by itself.
- With two outputs per frame (`FORMAT["frame_quantity"]=2`), Approve without a pick takes the picture the page shows
  large (the last one); the small thumbnails pick another.
- `flow_recall(what='shot', tag='B07')` lists every attempt with prompts, errors and outputs when you need the history.

## Reporting style

The user reads on the go, so keep it short:
- What finished, what's running and what's next.
- Credits spent this batch and in total (say "0" when it is 0).
- Defects you noticed, by id.
- Decisions made without asking, and compliance flags, in one compact list each.
- The kit page link and the deliver folder path.
- Never claim something is done, downloaded or approved unless the tool said so.

## Edit handoff (the user cuts it)

`edit_spec.md` (from the kit's `EDIT_SPEC`, `COMPLIANCE`, `IMPROVEMENTS` and a shot list with states) covers:
- the order of work (VO first, picture cut to it);
- the voice persona and pace (about 2.6-2.8 words per second);
- music;
- the shot pace versus the reference;
- how hooks join the body;
- transitions (hard cuts on words, white flash into the product, dips at section changes);
- the caption style (`captions.md`; `flow_captions` writes the SRT);
- the end card;
- the export (1080x1920, 30 fps, H.264; plus a 4:5 1080x1350 centre crop when relevant).

## Memory

After each milestone, update the project memory file in Claude Code's memory directory for this workspace and its
MEMORY.md line. Record: the kit slug and path, the Flow project id, the cast, which stage is approved, upload names in
`assets/`, the user's new instructions, and any refusal rewrites. New lessons about Flow or the tools go into this
skill's reference files with the date.
