# FlowPilot kit pages: UI architecture (2026-10-26)

One design, written down once. Rules it serves: `KIT_STANDARD.md` (what the page shows, speed budget) and
`KEYBOARD.md` (every key). Anything new on a kit page fits into this document or changes it first.

## 1. Why the old page lagged (measured on sacred-oil, 213 b-rolls, 869 takes)

| Cause | Measured |
|---|---|
| Every thumbnail request ran `kit.py` (exec), globbed the project folder and spawned `ffprobe` (plus `ffmpeg` on a miss) | 55 ms each alone; all 869 took 23-29 s at the browser's 6 connections; other API calls slowed from 8 ms to 150-190 ms meanwhile |
| The whole kit was in the DOM | 13,161 nodes, 1,003 `<img>`, 423 open `<details>`, a 530,000 px page |
| A 3 s poll re-downloaded 300 KB and re-signed all 213 cards | 3 long tasks (490 ms) in 12 s of scrolling; "All" filter 488 ms to the next frame |
| Videos (and range requests) went through the same slow route | every seek re-ran `kit.py` |

The browser was not the problem; the server work per request and the DOM size were.

## 2. Browser or desktop app: the browser

- A desktop app (Electron, Tauri, WebView2) draws with the same Chromium engine, so it fixes none of the causes above, and
  a native rewrite (Qt, WPF) would be a second UI to keep in step with the agent's scripts.
- The browser keeps what works today: the agent opens and checks pages with browser tools, links like
  `/kits/sacred-oil#brolls/LIV-30/video/2` can be shared, and a server update needs no reinstall.
- The middle way is in place: the Desktop shortcut "FlowPilot Kits" (and `open_kits_app.bat [slug]`) opens
  `http://127.0.0.1:8001/kits/` with Chrome `--app=` (Edge if Chrome is missing): its own window and taskbar icon, no tabs
  or address bar. Revisit a real desktop app only if a need appears that a browser cannot meet (none today).

## 3. Data model (server -> page)

```
kit       {slug, title, category, categoryLabel, project, aspect, hasAnalysis, hasFlow, classicUrl}
sections  [{id, label, sub, intro?, groups:[{id, label, note}], items:[itemKey...]}]    order = page order
items     {itemKey: {key, id, section, group, title, words, sub, idea, notes[], status, statusLabel, tone,
                     redo:'note'|'plain'|null, saved, parts[], sig}}
part      {kind: frame|end|video|line|image, label, media: image|video, mark: <markRef>, takes[], shown,
           state: approved|redo|review|progress|missing, note, answer, prompt, statusText, flags?}
take      {mid, n, picked, approved, isNew, saved, flags?}     thumbnails: /api/kits/<slug>/thumb/<mid>.webp
markRef   {api:'broll', kind, id} -> broll/broll_marks.json      (unchanged shape)
          {api:'kit', stage, id}  -> state.json marks (UGC avatar/line, animation sheet/frame/end/video; unchanged)
          {api:'generic', section, id, part} -> <kit>/review_marks.json (future categories)
```

Item status (the filter buckets): `redo` (any part marked redo, with or without a note, or a redone take waiting for
review), `approved` (the last part approved), `review` (a take waits for a mark), `progress` (something still to be
made), `none` (your clip, reuse, avatar words). `saved` is a separate flag (a take is in the library).

### Sections are data
`app/services/kit_model.py` turns each kit into that model. Adapters exist for the sources we have:
- UGC kit (`kit.py` CATEGORY ugc): Characters/Faces (avatar frames), Avatar track (lines, grouped by script section);
- `broll/broll_page.json` + `broll_marks.json` (any kit): B-rolls / Scenes, grouped by script section;
- animation kits (`kit.py` without CATEGORY): Sheets, Clips;
- a future category writes `<kit>/sections.json` in the model shape itself: **no page code, no adapter**;
- a folder with only `analysis.md` (no Flow project yet) still lists and opens;
- the kit's reference videos (`<kit>/reference/videos.json`, or every `<kit>/reference/*_scenescope` folder) -> the
  **Scenes** section, the last tab (`app/services/kit_scenes.py`, `static/kit/js/scenes.js`; see section 8);
- every kit -> the **Document** section, the first tab (`view: "document"`; `app/services/kit_document.py`,
  `static/kit/js/document.js`; section 9). The page still lands on the first review section.

## 4. Server

| Piece | Where | Rule |
|---|---|---|
| Media index | `app/services/kit_thumbs.py` | `{mediaId: file}` per Flow project folder, rebuilt only when the folder changes. No glob, no `kit.py` per request. |
| Thumbnails | `<dataDir>/thumbs/<mediaId>.webp`, at most 360 px wide | Made once with ffmpeg (12 per process, below-normal priority, 2 worker threads) from Flow's archived poster, else the file. Made in the background when a kit's model is built (new takes from the agent's scripts land in `broll_page.json`), when FlowPilot stores a take, and for every kit after a server start. A miss is made on demand, first in the queue. Served with `Cache-Control: immutable` (a media id never changes its picture; `?v=` changes if the recipe does). |
| Full media | `/api/kits/<slug>/media/<id>` | Index lookup, range requests, cached a day. |
| Model | `GET /api/kits/<slug>/model?since=<rev>` | Rebuilt only when a source file changes (stat of ~10 files); answers `{same:true}` or only the items whose signature changed since `rev`. |
| Marks | `POST /api/kits/<slug>/review/batch` | A list of mark operations, one model rebuild; the old single-mark routes stay for the agent. |
| Requests | `POST /api/kits/<slug>/requests` -> `<kit>/requests/<time>-videos-from-frames.json` | The agent picks them up. The page never calls Flow. |
| Library | `POST /api/kits/<slug>/library` -> `<dataDir>/library/<kit>/` | Copies each take + a JSON note (kit, item, part, prompt, words); unsave moves it to `_removed/`. |
| Analysis | `GET /api/kits/<slug>/analysis` | `analysis.md` rendered once per change (markdown-it, no raw HTML) + `analysis.json` tiles. |
| Pages | `/kits/`, `/kits/<slug>` -> `static/kit/index.html` | One app. The previous pages stay at `/kits/<slug>/classic` for a while. |
| Prompt notes | `GET/POST /api/kits/<slug>/prompt_notes` -> `<kit>/prompt_notes.json` | `{"<section>:<item>:<part>": {edited_prompt, comment, at, status: "new", by, prompt_was}}`; both empty removes the entry. Also for a prompt not used yet (the planned video prompt). Never touches the plan files. |
| Instructions | `GET/POST /api/kits/<slug>/instructions` -> `<kit>/claude_instructions.md` | The user's standing instructions to Claude for this kit's next generations; the page autosaves 0.7 s after typing stops. |
| Scenes | `GET /scenes/<vid>?since=`, `/f/<path>`, `/source`; `POST /scenes/<vid>/shots`; `GET /scenes/<vid>/shot/<name>`; `GET /brollrefs?since=` | Section 8. A screenshot is cut by ffmpeg in a thread (~0.15 s). |
| Document | `GET /document?since=`, `POST /document/requests`, `GET /kfile/<path>?thumb=1` | Section 9 and DOCUMENT_TAB.md. |
| 4K | `GET /upscales`, `POST /upscale`, `GET /4k/<mid>` | Section 10. |

## 5. Page (`static/kit/`: index.html, kit.css, js/*.js; one app for `/kits/` and `/kits/<slug>`)

- **One store** (`store.js`): kit, sections, items, filter, section, cursor `{item, part, take}`, selection (a set of
  takes), settings. Every change goes through it; the views (list, bars, inspector) register in its `UI` table and
  read from it.
- **Virtual list** (`list.js`): one card per row, fixed row height per section, only the rows in view (+ 700 px) are
  in the DOM. Rows are absolutely placed in a spacer; scrolling only mounts/unmounts. A changed item re-renders its own
  row if mounted; nothing else is touched. The grid never holds a `<video>`: posters only.
- **Bars** (in the list column only, outside the scroller, always on screen): one 48 px row (back to kits, kit title,
  category, section tabs, search, live dot, keys) and one 40 px row (the filters with counts, the status strip). The
  selection bar floats at the foot of the list and never moves it.
- **"How I read this video"** on top of the scroller: serif headline, muted takeaway, stat tiles, then one card per
  `##` section with clean tables (the fit-check look). Collapsible; open/closed remembered per kit.
- **Viewer** (right column, full window height; Enter enlarges it to the whole window): the picture or video of the
  cursor take and one 36 px caption line (part icon, item, part and take, status). Nothing else: actions, words and
  prompts live on the cards. A pool of three video elements holds the current take and preloads the previous and next
  item's shown take. While an arrow key is held it shows the poster and loads the video 120 ms after the last press.
- **Compare (C)** is the one place several videos play (the user approved it): every take of the part, at most 4, side
  by side at full quality, started together once all can play. The focused pane is the clock; the others follow it
  (pulled back when they drift over 60 ms) and share one play / pause, seek, frame step, speed and loop; only the
  focused pane has sound. Moving to another item or closing compare pauses each video, drops its source and removes it,
  so the browser frees the decoders; the list itself never holds a `<video>`.
- **Keyboard** (`keymap.js` + `keys.js`): one `KEYMAP` table drives the key handler, the `?` overlay, the Ctrl+K palette
  and the button tooltips (KEYBOARD.md, built as written; J/L seek and K plays, items move on the arrows, filters are
  G + key). Typing never fires a shortcut. Every action is one function in `actions.js` named by its KEYMAP id.
- **Review actions**: marks go through `review/batch` (one undo entry per batch, stack of 50, Z / Shift+Z); a redo with
  no note shows "Redo · same prompt"; R marks the redo at once and its note joins the same undo step; Save copies takes
  to the library; Shift+V writes a request after a 5 s countdown (Z or Esc cancels).
- **Sync**: one light poll every 3 s (paused while the tab is hidden, immediate after a change) asking for changes
  since the last revision. A card that has focus or unsaved text is never re-rendered.

## 6. Speed budget and what was measured (`tools/kit_perf/`)

Budget: a 300-item kit opens warm in under a second; no frame over 50 ms while scrolling; under 2,000 DOM nodes; a cached
thumbnail in under 10 ms; no request waits behind thumbnail work.

Measured 2026-10-26 on sacred-oil (213 b-rolls, 869 takes), headless Chromium 1600x1000 on this PC:

| | Before | After |
|---|---|---|
| Open, cold: first card / visible thumbnails | 1.15-3.5 s / 1.4-3.6 s | 0.22 s / 0.28 s |
| Open, warm (reload) | 0.41 s / 0.55 s | 0.12 s / 0.12 s |
| DOM nodes / `<img>` / `<video>` in the list | 13,161 / 1,003 / 0 | 489 / 24 / 0 (3 `<video>` in the inspector only) |
| 12 s steady scroll | 57 fps, 3 long tasks (490 ms), worst frame 183 ms | 60 fps, 0 long tasks, worst frame 33 ms |
| "All" filter, to the next frame | 488 ms | 54 ms |
| One thumbnail (server) | 55 ms (kit.py + glob + ffprobe), ~230 ms on a miss | 4 ms from the cache; a miss is made first in the queue (~250 ms) and never again |
| All 869 thumbnails at 6 connections | 23-29 s, other API calls 150-190 ms meanwhile | 3.6 s (the browser keeps them: `immutable`) |
| Down arrow to the next take on screen | not measured (a new `<video>` per click through the slow route) | video 11-27 ms, picture 3-6 ms (preloaded) |
| Down held 2 s (60 items) | - | worst frame 33 ms, 0 long tasks |
| Compare (C), all takes playing | (one take at a time) | 2-3 takes playing together in 87-172 ms; worst drift 16-29 ms; no long tasks; closing removes every compare video and the browser goes back to its memory before (sacred-oil 500 -> 508 -> 455 MB, dct1536 261 -> 320 -> 263 MB after 6 open/close rounds) |
| Model poll when nothing changed | 300 KB `/brolls` + `/state` every 3 s, all cards re-signed | `{same: true}`, ~2 ms server |

Making every take's thumbnail once: ~12 ms each (12 per ffmpeg process, 2 workers); all 24 kits are swept in the
background after a server start, so even a kit never opened before shows its posters at once.

## 7. Design (revision 3, 2026-10-26)

History: revision 2 answered the user's notes on the first build (the viewer gets all the space, no top bars, actions on
the cards, the prompt in use, prompt notes, standing instructions, more colour, no serif, bigger cards, no AI-generated
look, icons). Revision 3 answered "Everything else looks good" plus four changes: revision 1's lighter greys back, a
prompt is changed by double-clicking it (the pencil gives Claude an optional prompt), the prompt sits under the
description on the left with the media on the right, and one labelled box per kind of media.
Screens: `docs/screens/2026-10-26-rev3/` (and `-rev2/` for the step before).

**Layout**
```
+-- list column (1fr) -------------------------------------------------+-- viewer: clamp(420px, 40vw, 900px) --+
| <- Kit title [category]  Faces 3  B-rolls 213 (52)  [search] o       |                                        |
| All 213  To review 41  Redo 11  Approved 159  ...   ||||strip||||    |                                        |
|  Instructions for Claude ...........................................>|      the picture or video,            |
|  How I read this video (analysis.md, folds)                          |      full height                      |
|  [H2] Hook 2 ...                                          [green][green]                                       |
|  +- card ----------------------------------------------------------+ |                                        |
|  | H2-1 (Approved) edited note      approve redo same clear | save compare videos                          |
|  | "CLEOPATRA KNEW ..."            | +- Frames ------------+ +- Videos -----+ |                             |
|  | the description (2 lines)       | | Start frame          | | Video         | |                             |
|  | +- prompt in use -------------+ | | [take 1] [take 2]    | | [take 1]      | |                             |
|  | | [Start frame][Video]  pencil | | |                      | |               | |                             |
|  | | double-click to change it    | | +----------------------+ +---------------+ |                            |
|  | +------------------------------+ |                                         | Video  H2-1  Video, take 1 of 1 |
+----------------------------------------------------------------------+----------------------------------------+
```
- One card per row (the user's rule). Card: the header (id, status chip, "edited" / "note" markers, saved, the action
  icon buttons on the right), then two columns. Left (36 %, at least 250 px): the words, the description, and the prompt
  in use filling the rest. Right: one panel per kind of media, its label and icon on top (Frames or Pictures with the
  image icon: start frames; End frame with the frame-corners icon; Videos with the video icon: videos and spoken lines),
  each part captioned with a status dot (green approved, orange to review, red-orange redo). Since 2026-10-27 the panels
  have no box around them (the user: "remove this bounding box ... create a simple separation line"): one thin vertical
  line (`line2`) between two panels.
- Takes are large: height = 23.5 % of the window height (176-280 px), width from the kit's aspect ratio. Row height =
  take height + 138 px (147 px while the panels had boxes).
- The prompt panel shows the prompt of the part in use: on the cursor's card it is the cursor's part (the frame prompt
  for a frame, the video prompt for a video) and the panel is highlighted; elsewhere the newest part made. Tabs switch
  parts, including a part not made yet ("Planned prompt, not used yet").
- **Changing a prompt:** double-click it (or E) and it becomes editable in place; Ctrl+Enter or clicking away saves it
  as `edited_prompt` in `prompt_notes.json`, Esc cancels. The card then shows "Your edit" with the plan's prompt under
  it as "Was: ...". A row being edited stays mounted and is never redrawn by the poll.
- **An optional prompt for Claude:** the pencil (or Shift+E) opens "Give Claude an optional prompt": saved as `comment`.
- The status strip (one block per item in view, coloured by status, the cursor's block in paper, click to jump) and
  each group's small strip carry the fit-check timeline's language.
- Narrow list column (container queries on the list, not the window): under 1040 px the category and "Old page" go,
  under 900 px the tab labels (icons and counts stay), under 760 px the filter labels.

**Tokens.** Revision 5 (2026-12-13, the user: "the contrast ratio is a bit low ... keep things minimal"): a darker page, cards a clear step lighter, visible borders, grey text at 4.5:1 or more. The user approved it the same day ("Colours look good"): keep this contrast. Before that, greys were revision 1's (the user: "I just want the dark background color to be lighter, just like we had
before"); the accents are the fit-check page's (`_design_reference/fit_check_screenshot.png`).

| Token | Hex | Use |
|---|---|---|
| night | `#121211` | page, prompt panel, inputs; also dark text on green / orange fills |
| stage | `#0A0A09` | behind pictures and videos: the viewer, compare, empty tiles |
| panel | `#262624` | cards, tiles |
| graphite | `#31312E` | active tab and filter, the prompt in use, chips, group id |
| line | `#4A4843` | borders |
| line2 | `#5E5C56` | the media boxes, the prompt in use |
| ash | `#6E6C66` | in progress, idle blocks (the fit-check strip's grey) |
| faint | `#9A968E` | tertiary text, part captions (5.3:1 on a card) |
| muted | `#C2BFB6` | secondary text, the focused card's outline (8.5:1 on a card) |
| paper | `#F4F3EE` | text, the cursor take's ring, selection |
| green | `#199E70` | approved (the strip's "action" green) |
| orange | `#CF6116` | to review (the tile's warn orange), Claude's marks |
| ember | `#D95926` | redo (the strip's "build-up" orange): a solid chip with night text |

Tints of the same accents (16 % alpha) back the status chips. No other colours. Colour carries state and nothing else.

**Typography**: one family, Geist (variable, `static/kit/fonts/`, OFL), with tabular figures. 12-13 px labels,
14 px body, 15 px words and ids, 15-20 px headings at weight 600, 27 px for the analysis title. No serif, no all-caps
labels, no monospace.

**Icons**: Phosphor (MIT), a sprite built into `index.html` by `tools/build_kit_icons.py` from `static/kit/icons/*.svg`.
Media boxes: image (Frames / Pictures), video-camera (Videos). Prompt tabs: image, frame-corners, video-camera,
microphone. Actions: check (approve), arrow-counter-clockwise (redo with a note), arrow-clockwise (same prompt), eraser
(clear), bookmark-simple (save), columns (compare), film-slate (videos from frames), pencil-simple (an optional prompt
for Claude). Filters: squares-four, eye, arrow-counter-clockwise, check-circle, hourglass-medium, bookmark-simple. Each
section declares its own icon in the model (user-circle, microphone, film-strip, film-slate, images).

**Focus and selection** (no coloured side bars): the cursor take has a 2 px paper ring; its card a muted outline and the
highlighted prompt panel; approved takes a green ring and a green check badge; selected takes a paper check in the
middle and a light veil. Focus, selection and state never share a cue.

Measured after revision 3 (headless Chromium, sacred-oil): open cold 0.14 s to the first card and 0.20 s to the
thumbnails at both 1920x1080 and 1366x768, warm 0.09-0.10 s; about 850 DOM nodes; a 12 s scroll at 60 fps with a worst
frame of 17 ms and no long tasks at both sizes; filters 31-57 ms; Down held 2 s: worst frame 33 ms. (Revision 2 in a real
Chrome window: 0.22 s first card, 160 Hz scrolling with a worst frame of 24 ms.)

## 8. The Scenes section (2026-10-27): the reference videos as SceneScope shows them
The user: "another section inside the kit that will be doing what we had in the scene scope". A kit links its videos in
`<kit>/reference/videos.json`, in page order:
```
[{"id": "reference", "title": "Reference ad", "role": "reference", "package": "C:\\...\\Reference ad_scenescope"},
 {"id": "example-1", "title": "Example ad", "role": "example", "package": "C:\\...\\Example ad_scenescope"}]
```
`package` is absolute (or relative to `reference/`); an optional `video` overrides the source path in its scenes.json.
Nothing is copied: the server serves each package under the kit's URL (`/api/kits/<slug>/scenes/<id>` the slim
scenes.json with `?since=<rev>`, `/scenes/<id>/f/<clips|frames|thumbs|sheets/...>` with range requests, `/scenes/<id>/source`
for the whole video). A package is ready once its `AGENT_BRIEF.md` exists; descriptions written with
`scenescope describe --batch` show live (the page asks for the package's revision with the 3 s poll).

**Revision 2 (2026-10-27, the user's notes):** "add the inspector in the Scenes tab and add a shortcut and a button for
taking the screenshot ... remove all the frames for AI", "Play the entire video on the inspector and bring the timeline to
the bottom ... horizontally scrollable and vertically resizable", "add the filter to see B rolls only or see the avatar
only", and the b-roll reference frames ("i want to see them over there as they are the most important ones").

```
+-- list column ---------------------------------------------+-- the viewer ----------------------------+
| [Scenes | B-roll refs 90]  Reference  Example 1  Example 2  |                                          |
| All 174  Avatar 83  B-roll 91  Hooks  Product  With refs  Screenshots       the whole video          |
|  +- scene card ------------------------------------------+ |                                          |
|  | [poster] Scene 12  0:16.00 -> 0:17.90  Cut  B-roll R19 | | > 0:16.53 / 4:13.73  Scene 12  < > [Screenshot S]
|  |          captions (the spoken word lights up)          | |==== drag line: the timeline's height =====|
|  |          Screenshots [shot][shot]   Description         | | 0:10    0:15    0:20     ruler            |
|  +--------------------------------------------------------+ | [scene strip with posters, cut colours]  |
|                                                             | words / marks: screenshots, R15 refs     |
+-------------------------------------------------------------+-- - Fit + -------------------------------+
```
- **The viewer** (`#ssinsp` in the right column) plays the whole source video (a package without a source plays its
  scene clips one after another). Under it one control row (play, time, the scene and its type, frame back / forward,
  speed, **Screenshot S**). The editor's **timeline** runs across the whole window under both columns (`#ssdock`, the
  second row of the page grid in the Scenes tab; the user: "full wide"): a ruler, the scenes as a strip of their posters (cut kind on
  the left edge: orange jump cut, green transition), the timed words, and marks (the user's screenshots, Claude's refs
  by id, hook ideas filled orange), with a playhead. The wheel scrolls it sideways, Ctrl+wheel (or + - 0, Fit) zooms
  around the pointer up to 400 px a second, dragging anywhere scrubs, the line above it changes its height (remembered).
  Only what is in view is drawn (ruler ticks, words, poster images).
- **The list follows the viewer** (Follow, on by default; a wheel scroll pauses it for 2.5 s): the scene playing is the
  cursor, outlined, its words light up. Clicking a scene's poster plays from its start, clicking elsewhere on the card
  puts the viewer there; clicking a word plays from it. The rows keep the silent hover preview (one shared `<video>`).
- **Screenshots** (S or the button): the server cuts the frame on screen from the source video with ffmpeg at full
  resolution (`-ss` on the frame's start, so the file is the frame the viewer shows) into
  `<kit>/reference/screenshots/<video id>/<video>_<m>m<ss.sss>s_f<frame>.jpg` with `shots.json`
  `[{id, t, frame, scene, file, size, at}]`; the same frame twice is one file. They show on their scene's row where the
  frames for the AI were (those are gone), on the timeline, and enlarge on click (arrows move through all of them).
  The x on a screenshot takes it off the page (the file moves to `_removed/`).
- **Filters** (the chip row): All, Avatar ("Talking head:" descriptions), B-roll ("B-roll:"), Hooks (the opening line,
  and scenes with a hook-idea ref), Product (the bottle or dropper on screen, or a product-family ref), With refs,
  Screenshots. Scenes that do not match also fade on the timeline, and while a filter is on the viewer plays only the
  scenes it keeps (B-roll only plays as a b-roll reel, like an editor playing a selection).
- **B-roll refs** (the second view, B): `reference/broll_refs.json` as one card per ref (the user's rule), grouped by
  family in Claude's order, or in our script's order (by the quoted line in `for_our_line`), with filters (hook ideas,
  with a clean copy, each family) and "The sheet" (`broll_refs_sheet.jpg`). A card: the reference frame and its clean
  copies (Flow shot tags `CLEAN-<id>`, read live from the MCP ledger; or a `clean` path / media in the json), the id,
  family, HOOK IDEA, where it came from and a "Scene n" button, the words, what it shows, our line, why, the dog, the
  people, the caption box. Clicking a card puts the viewer on that moment of its video. Scene rows and the timeline carry
  the ids of the refs taken from them; clicking one opens the ref.
- Keys: Space / K play, S screenshot, Left / Right one frame (also , .), Shift+Left / Right and J / L 1 s, Up / Down
  scenes (refs), Home / End, + - 0 zoom, B scenes or refs, Enter the scene's screenshots (a ref's pictures), M mute,
  F full screen, Esc pause, / search (words, a scene number or a ref id). G 1-9, PgUp / PgDn and ? still work.
- Hash: `#scenescope/<video>/<scene>`, `#scenescope/refs/<ref id>`.

## 9. The Document tab (2026-10-27): the script, Claude's plan on it, the user's requests

The first tab of every kit (docs/DOCUMENT_TAB.md has the file formats). The list column shows the script (sub-tab Script)
or the instructions (sub-tab Instructions) instead of the virtual list; the viewer column shows `#dinsp` (one span, one
request, or the overview).
- **Rendering**: the script is split at line ends and at every span and request boundary; each piece is a `<span>` or a
  `<mark>` with its UTF-16 offset (`data-o`), so a selection maps back to offsets exactly. Overlapping spans stack (the
  shortest on top); a paragraph's margin holds one picture per span starting in it. Colour carries status only (the
  token table): the underline is grey (idea dashed, planned), orange (frame, video thicker) or green (approved); the
  user's requests are a dashed orange outline; the words being requested are filled orange until saved.
- **Hover** shows the card (after 140 ms); the margin picture and its words light up together. **Click** fills the viewer.
- **Requests**: select words -> the "B-roll here" button (B) -> the box (Ctrl+Enter saves, Esc cancels) ->
  `POST /document/requests` -> `requests/broll_requests.json` -> drawn as requested until Claude makes a span of it.
- **Live**: the 3 s poll asks `/document?since=<rev>`; a change redraws the script in place (the scroll stays) and the
  viewer unless the user is typing there; the Instructions editor takes Claude's text only when it is not being edited.
- **Search** uses the CSS Custom Highlight API (`::highlight(docq)`): nothing in the script's DOM changes.
- Hash: `#document/script/<span id>`, `#document/instructions`.

## 10. 4K versions of pictures (2026-10-27)

The user: "add another button here for me to get the 4k version of the image ... before giving this another generation",
then: "4k means we just go to that image we are requesting the 4k version and click on download button and then select 4k
and then wait for it to complete and thats it".
- Every image take: a **4K** button on its card (the part in use) and in the viewer's caption, and the key **Q** (also on
  a selection). `POST /api/kits/<slug>/upscale {mid, item, part, take}` -> `app/services/kit_4k.py`.
- It does what a person does, in FlowPilot's browser: the image's tile in the Flow project (the scan tab) -> Download ->
  "4K Upscaled" -> wait until Flow has finished -> the file (`app/engine/batch_download.upscale_image`; never the direct
  upscale call). One at a time. A 4K file FlowPilot already has of the same picture (the ledger, `broll/frames4k`) is
  copied instead. The file lands in `<kit>/4k/<item>_<part>_t<n>_<media8>.<ext>`, indexed in `<kit>/4k/index.json`, and
  is remembered in the ledger so `@4k` and `flow_download` reuse it.
- `GET /upscales` lists done / running / failed; the page polls it every 3 s only while one runs. Tiles carry a "4K"
  badge (orange while it runs, red-orange when it failed).
- The viewer shows the original and the 4K **side by side** (a wide picture: one above the other; or one of them),
  zoomed and moved together (wheel, drag, double-click resets), each labelled with its pixel size.
- When Flow answers with an error, the card and the viewer show **Flow's own words** ("Google Flow said: ...") and a link
  to the screenshot FlowPilot took; nothing is blocked: Try again (Q) asks Flow again at once.

## 11. The Video tab (2026-12-12): the whole ad on its voice-over, clip by clip

The user: "put the entire timeline there clip by clip very well presented and easy to understand and put the entire
video there", "even before all the clips are made. we need this page to understand the actual script". Every kit with
`broll/broll_page.json` gets it after Document (and Timeline); `docs/VIDEO_TAB.md` has the files and the making of the cut.
- `app/services/kit_video.py` (`GET /video?since=`, `GET /video/f/<path>`), `static/kit/js/video.js`, the `.vd-*` rules.
- The list: a row per script section, per script line (the sentence), and one card per clip under the line it carries
  (picture, id, time on the voice-over, Made / Start frame only / Not made yet, the words lit while said, what we see).
- The viewer plays the rendered cut (`video/edit.json` cut); without one the clips play on their timing.
- The dock reuses the Scenes timeline's language with track names on the left: Script, Clips, Voice-over (waveform from
  `peaks`), Words; it shares `#ssdock` with Scenes (`.ssdock.vd` hides the Scenes timeline).
- `tools/kit_dev_server.py` previews the page with the code on disk beside the running FlowPilot (read-only) when a
  restart has to wait for other sessions' generations.
