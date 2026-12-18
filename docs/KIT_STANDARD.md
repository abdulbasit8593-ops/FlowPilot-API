# FlowPilot kit standard (the user's rules, 2026-10-26)

## 1. Every analysis lives in a kit
Any video we study (a new reference ad, an old ad, a new or old category) gets a kit folder
`<dataDir>/kits/<slug>/`, even before it has a Flow project or any generation. All its data sits there:
`analysis.md`, `reference/` (the SceneScope package of the reference video), the brief or script, plans, picks.
A package SceneScope wrote next to the video stays there: `reference/videos.json` links it (`[{id, title, role, package}]`,
role reference or example), and the page's **Scenes** tab shows every scene of each linked video as SceneScope does.
Claude's b-roll reference frames live in `reference/broll_refs.json` (+ the sheet `broll_refs_sheet.jpg`, the pictures in
`refs/shots/RefShot_<id>.jpg`, clean copies on Flow as shot tags `CLEAN-<id>`); the Scenes tab shows them as a gallery.
The user's screenshots of a reference video go to `reference/screenshots/<video id>/` (+ `shots.json`).

## 2. The top of every kit page: "How I read this video"
Rendered from `<kit>/analysis.md` (Markdown; optional `<kit>/analysis.json` with figures for the stat tiles).
It holds, in this order:
1. **Takeaway**: 2-3 sentences, in plain words.
2. **Figures** (stat tiles): length, shots, median shot length, words, words a second, speakers, clips to make, etc.
3. **How I looked at it**: the tools and passes (SceneScope cuts and transcript, contact sheets, which frames).
4. **Category** and why (one of the user's categories, or a new one + its skill).
5. **How we should make it**: the steps and the models.
6. **Everything else understood**: cast, look, rhythm, reusable scenes, risks.
7. **Decisions for the user**: numbered.
It follows the look of `_design_reference/` (the "Sacred Oil fit check" page the user liked): a headline, a muted
takeaway, a row of stat tiles, then plain tables, in the page's one sans family (no serif: the user, 2026-10-26). It is
collapsible, and its open/closed state is remembered.

Above it sits a small box, **Instructions for Claude**: the user's standing instructions for this kit's next
generations. It expands, autosaves to `<kit>/claude_instructions.md`, and Claude reads it before every new generation.

### The Document tab (2026-10-27): the project's thinking canvas
Every kit page opens its tabs with **Document** (docs/DOCUMENT_TAB.md): our script with Claude's b-roll plan highlighted
on it (hover: a quick card; click: Claude's thinking, the reference frames and the frames made, in the viewer column),
the user's own b-roll requests (select words, "B-roll here", a note), and the Instructions sub-tab
(`claude_instructions.md`, the same file as the box above). Claude writes `<kit>/document.json` and keeps it current
(spans, refs, frames made, status) as the work moves; the page reads it live. The user's requests go to
`<kit>/requests/broll_requests.json`; Claude reads the `new` ones, turns each into a span and sets `status` to `done`.

## 3. Sections depend on the category
A kit declares its sections (tabs); the page draws whatever it declares. Each section is a list of items with takes:

| Category | Sections |
| --- | --- |
| AI Avatar + B-rolls (ugc) | Characters, Avatar talking (lines), B-rolls |
| B-rolls only (broll-ad) | Faces, B-rolls |
| AI Song Animation | Characters, Scenes |
| Cinematic Story | Cast, Places, Shots (start frame, end frame, video, line spoken) |
| Animation (flow-animation-skill) | Sheets, Frames, Videos |

Future categories add their own sections without new page code.

## 4. Review rules
- **Marks:** approve, redo (with or without a note), save.
- **Redo:** anything marked redo is in the Redo filter, with or without a note. Redo with no note = make it again with the
  same prompt. Redo with a note = Claude changes the prompt from the note.
- **Both frames -> both videos:** select both frame takes of an item (or of many items) and ask for videos from all of them.
- **The prompt in use:** with a frame or video open, its card shows the prompt that made it, highlighted (the frame
  prompt for a frame, the video prompt for a video).
- **Change a prompt or give Claude an optional prompt**, including for a part not made yet (the planned video prompt
  of a frame with no video): double-clicking the prompt changes it in place (`edited_prompt`); the pencil gives Claude
  an optional prompt or note (`comment`). Both go to `<kit>/prompt_notes.json` as `{"<section>:<item>:<part>":
  {"edited_prompt": "...", "comment": "...", "at": iso, "status": "new"}}` and the card shows an "edited" / "note" marker. The plan files are never overwritten
  from the page: Claude reads the notes, acts on them, and sets `status` to `done`.
- **4K (Q):** any image take can be brought back in 4K before asking for another generation: FlowPilot opens the image
  in Flow, Download -> 4K Upscaled, waits for Flow and keeps the file in `<kit>/4k/` (`index.json`); the viewer shows the
  original and the 4K side by side, zoomed together. If Flow answers with an error, the take shows Flow's own words;
  nothing is blocked, the button asks again.
- **Save for later:** select any number of takes (videos or images) and save them to the b-roll library
  (`<dataDir>/library/<category or tag>/`, with a JSON note of where each came from and its prompt).
- The filter bar (All / To review / Redo / Approved / In progress / Saved ...) is always on screen while scrolling.
- Never approve for the user.

## 5. Speed (non-negotiable)
- A kit with 300+ items opens in under a second and scrolls with no stutter.
- The grid never holds `<video>` elements: posters only (cached JPEG/WebP thumbnails made once, on disk).
- Only the inspector plays a video, one at a time; the next and previous are preloaded. In the Scenes tab the inspector
  plays the whole reference video (the rows show posters; a silent hover preview is the one exception, one at a time).
- The one place several videos play is compare (C, the user approved it 2026-10-26): every take of one part (at most 4)
  side by side, started together and kept in step, one play / pause, seek, speed and loop for all, sound only on the
  focused take. Closing compare (or moving to another item) releases every one of those videos.
- Updates patch the items that changed; the page is never rebuilt from scratch.
- No request may hold up the server: thumbnails are cached, file lookups are indexed.
