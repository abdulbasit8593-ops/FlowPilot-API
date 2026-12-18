# The Document tab (2026-10-27)

The user: "Create another tab called document tab where the original script of ours will be present the instructions will
be in another tab (inside the document tab) and script in another and over here i want the text to be highlighted where
the B Roll will be appearing and on hovering or clicking over this highlighted text will be the claude thinking visible
and also if there is some reference frame that we have gathered will be visible over here ... The user can select the
text himself and add a b roll ... This tab will later down the road will become the thinking canvas for me from here we
will be deciding the entire project the entire flow and everything else."

Every kit page has it as its first tab (the page still opens on the first review section; `#document` lands on it).
Code: `app/services/kit_document.py`, the routes in `app/api/kit_ui.py`, the page `static/kit/js/document.js`.

## What the user sees

- **Two sub-tabs** in the filter row: **Script** and **Instructions** (keys 1 and 2).
- **Script**: our script as written, with:
  - every span Claude planned highlighted on its words: a light veil and an underline whose colour and style is the
    span's status (idea dashed grey, planned grey, frame / video orange, approved green). Avatar spans are only underlined
    (no b-roll there);
  - a **margin** beside each paragraph: one small picture per span that starts in it (its first frame made, else its
    first reference frame), with the span id and a status dot. Hovering a picture or a highlight lights up the other;
  - **hover** a highlight: a quick card (id, status, kind, title, the start of Claude's thinking, up to four pictures);
  - **click**: everything in the viewer column on the right: the title, the quoted words, Claude's thinking (Markdown),
    every reference frame and every frame made (click one to enlarge, arrows move), and other spans or requests on the
    same words. A second click on stacked highlights moves to the next one;
  - **filters**: All, B-rolls, Hooks, Product, Graphics, Avatar, Your requests (the others fade);
  - **search** (`/`): the words found light up in the script.
- **Select words, then "B-roll here"** (or B): a small box asks what the b-roll should show; Save (Ctrl+Enter) writes a
  request for Claude. The words then carry a dashed orange outline ("requested") until Claude turns the request into a
  span. In the viewer a request can be changed or withdrawn.
- **Instructions**: the whole `claude_instructions.md` in a large editor, autosaved 0.7 s after typing stops. It is the
  same file as the "Instructions for Claude" box on top of the other tabs; each shows the other's changes.
- **Live**: the page asks for changes every 3 s (`?since=<rev>`): when Claude rewrites `document.json`, edits the script
  or the instructions, the tab redraws in place (the scroll stays; a note being typed is never touched).
- Keys: ↑ ↓ (or N, Shift+N) the highlights in order · B a b-roll on the selected words · Enter the span's pictures ·
  Esc closes the box, the button, then the span (back to the overview) · 1 Script · 2 Instructions · / search ·
  G 1-9 and PgUp / PgDn still change tabs.

## The files (all in the kit folder)

### `document.json`: Claude writes it, the page only reads it

```json
{
  "updated": "2026-10-27T15:30:48+00:00",
  "script_file": "brief/script_doc.txt",
  "spans": [
    {"id": "S006",
     "quote": "every single day of his life",
     "start": 433, "end": 461,
     "kind": "broll",
     "title": "the dog rolls on his back on the lawn, scratching",
     "thinking": "**The reference (scene 6):** ...\n\n**Ours:** ...",
     "refs":   [{"id": "R17", "label": "R17 · reference #6 · ...", "path": "refs/shots/RefShot_R17.jpg"}],
     "frames": [{"label": "take 1", "path": "broll/frames/S006_1.jpg"}, {"label": "take 2", "media": "3f2a9c1e"}],
     "status": "planned"}
  ]
}
```

| Field | Meaning |
|---|---|
| `updated` | when Claude last wrote it (shown as "Claude updated it 3 min ago") |
| `script_file` | the script, relative to the kit (default `brief/script.txt`, then `script.txt`) |
| `id` | short and unique: `H1` hooks, `S006` / `B05` b-rolls, anything up to 24 characters |
| `quote` | the exact words of the script the span covers |
| `start`, `end` | character offsets of the quote: Python `str` indices into the script as `Path.read_text()` reads it (line ends as `\n`). When they no longer hold the quote, the page finds the quote again (the nearest match, then a loose match that ignores curly quotes, dashes, case and spacing). A span that cannot be found is listed under the script as "not in the script any more". |
| `kind` | `hook`, `broll`, `avatar`, `product` or `graphic` |
| `title` | one short line |
| `thinking` | Markdown (no raw HTML): why this picture, what the reference does, what we change |
| `refs` | reference frames: `{id?, label, path}` with `path` relative to the kit (`refs/shots/RefShot_R17.jpg`); optional `clean_path` (`refs/shots/Clean_R17.jpg`) and / or `clean_media` (a Flow media id): the same reference with its captions removed. The viewer column shows the reference and its clean copy side by side; the margin and the hover card use the clean copy. |
| `frames` | frames made for it: `{label, path}` (a file in the kit) or `{label, media}` (a Flow media id, full or its first 8 characters; the page shows the take's thumbnail and the full picture). Generated frames go here as soon as they exist, so the document stays current. |
| `status` | `idea`, `planned`, `frame`, `video` or `approved` |
| optional | `section`, `line`, `item`, `scene` are shown when present |

Write it atomically (a temp file, then replace): the page re-reads it on the next poll.

### `requests/broll_requests.json`: the page writes it, Claude answers

```json
[{"id": "U01", "quote": "every single day of his life", "start": 433, "end": 461,
  "note": "Poppy scratching on the couch, low camera", "at": "2026-10-27T15:50:55.722Z", "status": "new", "by": "page"}]
```

- `start` / `end` are Python `str` indices like the spans (the page counts UTF-16 units; the server converts).
- `status`: `new` (waiting for Claude), `done` (Claude made it a span), `withdrawn` (the user took it back; it stays in
  the file, nothing is deleted).
- Claude reads the `new` ones, adds a span to `document.json` for each, and sets `status` to `done`; optional fields it
  may add: `span` (the span id it became) and `answer` (one line shown to the user).
- A changed note sets the request back to `new`. The tab's badge and the header's request count show the `new` ones.

### `claude_instructions.md`

The Instructions sub-tab and the box on the other tabs both save it through `POST /api/kits/<slug>/instructions`.

## The API

| Route | |
|---|---|
| `GET /api/kits/<slug>/document?since=<rev>` | `{rev, scriptFile, script, updated, hasDocument, spans, requests, instructions: {text, at}, problems}` or `{same: true}`. Each placed span and request carries `start`/`end` (code points) and `s16`/`e16` (UTF-16, for the page); pictures carry `src` and `thumb` URLs. `rev` changes when document.json, the script, the requests or the instructions change. |
| `POST /api/kits/<slug>/document/requests` | `{action: "add", s16, e16, quote, note}`, `{action: "note", id, note}`, `{action: "withdraw", id}` |
| `GET /api/kits/<slug>/kfile/<path>?thumb=1` | a picture inside the kit folder (jpg, png, webp, gif), never another file, never outside the kit; `thumb=1` a cached 360 px WebP |

## Growing it into the canvas

Kept deliberately open: `kind` and `status` are the only fixed vocabularies; anything Claude adds to a span is kept by
the server and can be drawn later (`section`, `scene`, `item` already show). Next steps that fit the same file: avatar
lines as spans (`kind: avatar`) with their takes in `frames`, a span per hook variant, the edit order.
