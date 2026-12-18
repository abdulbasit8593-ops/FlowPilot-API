# Kit review page: keyboard spec

Scope: `/kits/<slug>`, the page where the editor reviews 200-300+ items, their parts (start frame, end frame, video,
spoken line) and 1-4 takes per part. This is a spec only: the page builder implements it. The user asked for
"a complete arrow based navigation system ... a complete setup solution", so every review action works without the mouse.

## 1. Principles

| # | Rule | Borrowed from |
|---|------|---------------|
| P1 | **One hand on the keys.** The right hand rests on the arrows (moving). The left hand rests on A R S X Z C F G, the digits 1-4 and Space (deciding). Nothing in a review needs the mouse. | Photo Mechanic culling posture: one finger on T, the other hand on the arrows |
| P2 | **Decisions auto-advance.** It is a setting, and Shift inverts it for one press. | Lightroom Caps Lock / Auto Advance and Shift+P; Gmail auto-advance setting |
| P3 | **Nothing destructive without undo.** Every mark, note, save and batch goes on an undo stack (Z). An action that spends credits (Shift+V) waits 5 s and can be cancelled. | Gmail `z` and "Undo send" |
| P4 | **Typing never fires a shortcut.** This covers text boxes, the IME and AltGr. | Gmail, GitHub and TanStack hotkeys ignore form fields; MDN IME guard |
| P5 | **One cursor.** The mouse and the keys move the same cursor. Actions apply to the cursor, or to the selection, never to the card under the mouse pointer. | Gmail, Linear |
| P6 | **One keymap source.** A single `KEYMAP` array drives the key handler, the `?` overlay, the Ctrl+K palette and every button tooltip ("Approve (A)"). | Superhuman palette: shows each command's key so you learn it |
| P7 | **Shortcuts can be switched off** in `?` and in Ctrl+K. | WCAG 2.1.4 Character Key Shortcuts; Gmail "Keyboard shortcuts on/off" |

## 2. Focus model: a ragged grid

The cursor is `{section, item, part, take}`. Each row is an item. The row's cells are its takes, grouped by part in the
order the card shows them: `Start t1 t2 | End t1 t2 | Video t1 t2 | Line t1`.

| Axis | Keys | Moves through |
|------|------|---------------|
| Items | Up / Down | Items in the current view (filter + section). The cursor **keeps the part** (sticky column). |
| Takes | Left / Right | The item's takes, flowing across part boundaries. The cursor stops at both ends and never wraps into another item. |
| Parts | Ctrl+Left / Ctrl+Right | Jumps a whole part at a time, the way Ctrl+arrow jumps a word in a text editor. |

**Landing rule.** When the cursor enters an item, it lands on the same part as before. If the item has no such part,
it lands on the item's first part. Within the part it lands on the part's **shown take**: the approved take, else the
last take viewed, else take 1.

**Why this model.**

| Model | Cost for 300 items | Verdict |
|-------|--------------------|---------|
| **Ragged grid (chosen)** | 0 extra keys: Down, then Left/Right | Takes are what you compare most, and they sit one key apart, as in a Lightroom filmstrip or the Frame.io asset slider. Pressing Down along one column reviews "all start frames" in a row, like Linear or a spreadsheet. |
| Hierarchy: item, then part, then take (Enter to go in, Esc to go out) | +2 keys an item, about 600 extra | Rejected |
| Strict grid (one cell per part, takes on another axis) | A third set of keys for takes | Rejected: it hides the takes, which matter most |
| One flat filmstrip (Right through everything) | Over 1,000 stops | Rejected: it loses the item and part structure |

**DOM.** The list is one Tab stop: `role="grid"`, `tabindex="0"`, and `aria-activedescendant` set to the id of the
cursor take's tile. The cursor ring is a class the page draws itself. aria-activedescendant is used instead of a roving
tabindex because the 3 s poll patches card DOM. With a roving tabindex, a patched tile drops focus to `<body>` and the
keys stop working; a digiKam bug report describes exactly that during culling. The container is never re-rendered, so
focus never drops, and the page does its own scrolling (WAI-ARIA APG). The cursor is mirrored in `location.hash`
with `history.replaceState`, so a reload returns to the same take.

## 3. Keymap (the one table to turn into `KEYMAP`)

The **When** column uses these contexts:
- `any`: anywhere outside a text box.
- `vid`: the cursor take is a video. These keys act on the inspector, overlay or compare player.
- `sel`: with a selection, the action applies to the selected takes; without one, it applies to the cursor.
- `note`: the note box has focus.

The **Rpt** column says whether the action runs again while the key is held (`e.repeat`).

| Keys | id | Does | When | Rpt | From |
|------|----|------|------|-----|------|
| **Navigate** | | | | | |
| Down / Up | nav.item | Next / previous item in the view, on the same part | any | yes | Gmail j/k, Linear, Lightroom grid |
| Right / Left | nav.take | Next / previous take, across the item's parts. Stops at both ends. | any | yes | Lightroom filmstrip, Frame.io slider, Google Photos |
| Ctrl+Right / Ctrl+Left | nav.part | Next / previous part, landing on its shown take | any | yes | Word jump in text editors |
| Home / End | nav.takeEdge | First / last take of the item | any | no | APG grid |
| Ctrl+Home / Ctrl+End | nav.itemEdge | First / last item in the view | any | no | APG grid |
| PgDn / PgUp | nav.section | Next / previous section, returning to that section's remembered cursor | any | no | APG grid "page" keys |
| N / Shift+N | nav.todo | Next / previous item still To review, in any filter | any | yes | Gmail auto-advance target |
| 1-4 | nav.takeN | Show take N of the cursor's part | any | no | Old page; Bridge and Photo Mechanic number keys |
| Enter | view.overlay | Open / close the large overlay on the cursor take. Every key keeps working inside it. | any | no | Gmail Enter/o, Lightroom loupe |
| / | palette.jump | Opens the palette in "go to" mode: type an item id (C12) or words from its spoken line | any | no | Linear, Gmail, YouTube `/` |
| Tab / Shift+Tab | (native) | Move between regions: filter bar, list, inspector buttons | any | no | APG: Tab between widgets, arrows within one |
| **Review** | | | | | |
| A | rev.approve | Approve the cursor take; approving a take also picks it for its part. Then auto-advance. If the take is already approved, only advance. | any, sel | no | Old page A; Lightroom P |
| Shift+A | rev.approveFlip | Approve, with the auto-advance setting inverted for this press | any, sel | no | Lightroom Shift+P / Caps Lock |
| Shift+1-4 | rev.approveN | Approve take N of the cursor's part without moving to it first, then auto-advance | any | no | darktable and Photo Mechanic number keys |
| R | rev.redoNote | Mark redo **now** and open the note box, filled with the saved note or a draft | any, sel | no | Old page R |
| Shift+R | rev.redoPlain | Redo with the same prompt and no note, then auto-advance | any, sel | no | Lightroom X with advance |
| U | rev.clear | Clear the part's mark, putting it back in To review | any, sel | no | Lightroom U |
| S | lib.save | Save / unsave the take(s) to the library | any, sel | no | Gmail s (star) |
| Shift+V | gen.videos | Make videos from both frames: each item's start and end take, selected or else approved. Items missing a frame are skipped and named. Sends after a 5 s countdown; Z or Esc cancels. | any, sel | no | Gmail "Undo send" |
| E | prompt.edit | Change the prompt in use in place, as double-clicking it does (the frame prompt on a frame, the video prompt on a video, also a planned one): `edited_prompt` in `prompt_notes.json`. Ctrl+Enter or clicking away saves, Esc cancels | any | no | The user's notes, 2026-10-26 (revision 3) |
| Shift+E | prompt.note | Give Claude an optional prompt or note for this part (the pencil button): `comment` in `prompt_notes.json` | any | no | The user's notes, 2026-10-26 (revision 3) |
| Q | gen.upscale | Get the 4K version of this picture from Google Flow (free; the cursor take or every selected image take). The viewer then shows the original and the 4K side by side. A refusal (Flow's code 49) says when to try again. | any, sel | no | The user's notes, 2026-10-27 |
| **Note box** | | | | | |
| Enter or Ctrl+Enter | note.save | Save the note as a redo with note, then auto-advance. An empty Enter gives a plain redo and also advances. | note | no | Frame.io comment box |
| Shift+Enter | (native) | New line | note | yes | Chat apps |
| Esc | note.cancel | Close the box. The plain "redo, same prompt" mark stays and the typed text is kept as a draft for the next R. No advance. | note | no | The user's rule |
| Tab | (native) | Leave the box without closing it | note | no | Frame.io Tab |
| **Play** | | | | | |
| Space or K | play.toggle | Play / pause. On an image take, Space opens / closes the overlay. | any | no | YouTube and Frame.io K; Bridge Space |
| J / L | play.seek | Back / forward 1 s | vid | yes | YouTube / Frame.io J and L, scaled down to 6 s clips |
| , / . | play.frame | One frame back / forward (1/24 s unless the file says otherwise); pauses first | vid | yes | YouTube , . ; Frame.io arrows |
| < / > | play.speed | Slower / faster: 0.25, 0.5, 1, 2x | vid | no | YouTube |
| 0 | play.restart | Back to the first frame | vid | no | YouTube 0 |
| O | play.loop | Loop on / off (on by default) | vid | no | Frame.io R loop |
| M | play.mute | Mute on / off (the choice is remembered) | any | no | YouTube / Frame.io M |
| F | view.full | Fullscreen the inspector stage or the overlay; F exits | any | no | YouTube / Frame.io F; old page F |
| **Inspector and compare** | | | | | |
| I | view.inspector | Show / hide the inspector panel. The inspector always shows the cursor take. | any | no | Lightroom loupe linked to the grid |
| C | view.compare | Opens all takes of the cursor's part side by side (2-up, or 2x2), described below | any | no | Lightroom C/N; Frame.io S split |
| **Select and batch** | | | | | |
| X | sel.toggle | Add / remove the cursor take (selection is a set of takes, KIT_STANDARD §4) | any | no | Gmail, Linear, Google Photos x |
| Shift+Down / Shift+Up | sel.rows | Extend from the anchor down or up the column, adding each item's shown take of the same part. Reversing shrinks the range. | any | yes | Linear Shift+arrow |
| Shift+Right / Shift+Left | sel.takes | Extend across the item's takes | any | yes | Spreadsheets |
| Shift+X | sel.item | Select the shown take of every part of the item, for example both frames | any | no | |
| Ctrl+A | sel.column | Select the cursor part's shown take in every item in the view ("select all in view") | any | no | Linear and Google Photos Ctrl+A |
| **Go: G, then one key within 1.5 s; a small popup lists the targets** | | | | | |
| G A / G T / G R / G D / G I / G S | go.filter | Filter: All / To review / Redo / Approved (Done) / In progress / Saved | any | no | Linear G-views, Gmail g i |
| G P / G V | go.redoImages / go.redoVideos | Redo, only the items whose pictures (start / end frames) or whose videos went back or were redone. With Redo on, the bar shows All / Images / Videos next to its chip, each with its count; G R and the Redo chip show all of them again (2026-10-29). | any | no | |
| G 1-9 | go.section | Section N, in page order | any | no | Browser Ctrl+1-9 tabs |
| G G | go.top | First item in the view | any | no | Vim gg |
| **Undo, help, palette** | | | | | |
| Z or Ctrl+Z | undo | Undo the last change (stack of 50 per session); the cursor jumps back to that change | any | no | Gmail z |
| Shift+Z, Ctrl+Y or Ctrl+Shift+Z | undo.again | Re-apply what was just undone | any | no | |
| ? | help | Shortcut overlay built from `KEYMAP`, with the shortcuts on/off switch and the settings | any | no | Gmail / Linear ? |
| Ctrl+K (Cmd+K on Mac) | palette | Every action and setting. Fuzzy search with synonyms ("reject" finds redo); each row shows its key; also "go to item". | any | no | Superhuman / Linear |
| Esc | esc | One step back per press, in this order: note box, palette / help / G popup, compare, overlay, selection | any | no | Linear (Esc clears the selection) |

**Batch.** When takes are selected, A, Shift+A, R, Shift+R, U, S and Shift+V act on all of them.
- If two selected takes belong to one part, A skips that part and names it in the toast.
- A bar shows what will happen: "12 takes in 12 items: A approve, R redo, S save, Shift+V videos, Esc clear".
- Each batch is a single entry on the undo stack.

**Compare (C).** C opens every take of the cursor's part side by side:
- Left / Right or 1-4 choose the active pane.
- A approves the active pane, closes compare and auto-advances.
- Space plays all the takes in sync from 0.
- Up / Down move to the previous / next item, keeping compare open on the same part.
- C or Esc closes compare.
- Compare is the only place that holds more than one `<video>` (at most 4, in the overlay only, unloaded on close). The grid still holds none (KIT_STANDARD §5).

### The Scenes and Document tabs (2026-10-27)
These two tabs have their own keys (scenes.js, document.js); of the table above only ?, Ctrl+K, Esc, PgUp / PgDn, G 1-9
and F still work there.

| Scenes | |
|---|---|
| Space, K | Play / pause the viewer (the whole video) |
| S | Screenshot: the frame on screen, cut from the source video at full resolution |
| Left / Right, `,` `.` | One frame back / forward |
| Shift+Left / Right, J / L | 1 s back / forward |
| Up / Down | Previous / next scene (the viewer goes there); in the refs view, the refs |
| Home / End | First / last scene |
| + / - / 0 | Zoom the timeline in, out, to the whole video |
| B | Switch between the scenes and the b-roll refs |
| Enter | The scene's screenshots (a ref's pictures), large; arrows move, Esc closes |
| M, F | Mute, full screen |
| Esc | Pause |
| / | Search: words, a scene number or a ref id |

| Document | |
|---|---|
| Up / Down (N / Shift+N) | Previous / next highlight in the script |
| B | A b-roll on the selected words (the box: Ctrl+Enter saves, Esc cancels) |
| Enter | The span's pictures, large |
| 1 / 2 | Script / Instructions |
| Esc | Close the box or the button, then back to the overview |
| / | Find words in the script |

## 4. Behaviours

| Topic | Rule | Why / from |
|-------|------|------------|
| Auto-advance target | After A, Shift+1-4, Shift+R, or Enter in the note box, the cursor goes to the next part of this item that is still To review, in card order. If there is none, it goes to the next To review item in the view, on its first to-review part and its shown take. Items In progress are skipped. The setting is **Next to review** (default), Next item, or Off. While the cursor moves, the decided card flashes its new state for 300 ms. An open overlay follows the cursor. | Gmail auto-advance (newer / older / back to list); Lightroom Auto Advance |
| Filtered views | A decided item **stays visible**, dimmed and showing its new mark, until the cursor leaves it; then it drops out. The next target is computed from the list as it was *before* the mark is sent. | Lightroom bug: flagging in an "Unflagged" filter jumps to the first photo |
| End of the list | No wrap: Down on the last item gives a small bump. After the last decision, an end card takes the cursor: "To review done in B-rolls. Enter: next section with work. G A: show all. Up: back". If earlier items are still waiting, it says so instead: "3 earlier items still to review. Enter goes to the first." | Gmail and Superhuman inbox-zero end state; APG grids don't wrap |
| Sections | Sections are tabs, and each tab remembers its own cursor. Down stops at the end of a section. If the page shows every section in one scroll, Down crosses into the next section and nothing else changes. | KIT_STANDARD §3 |
| Scroll into view | Scroll only when the cursor's item is not fully visible. Then place its top under the sticky filter bar plus a quarter of the viewport, so the next item peeks out below. Items taller than the screen align to the top. Scrolling is instant when the key is held (`e.repeat`) or `prefers-reduced-motion` is set; otherwise it is smooth. | APG: with activedescendant the page scrolls itself |
| Cursor off-screen | If the user scrolled away with the mouse wheel, the next arrow press puts the cursor on the first fully visible item instead of scrolling back. | Avoids jumps between the mouse and the keys |
| Mouse | A click puts the cursor on that take. Hovering moves nothing. | One cursor (P5) |
| Key repeat | Arrows, seek and frame keys repeat. Decision and selection keys ignore `e.repeat`: holding A must never approve 30 items. While an arrow is held, the inspector shows the poster and loads the media only after 120 ms without a keypress. The previous and next items' shown takes are preloaded. | Photo Mechanic and FastRawViewer: speed comes from instant previews; KIT_STANDARD §5 |
| Live updates | The 3 s poll patches cards but never moves the cursor. If the cursor take is replaced, the cursor goes to that part's newest take. If its item leaves the view, the cursor goes to the next item. A text box that has focus or unsaved text is never re-rendered. | APG: after a removal, focus the next item; digiKam bug where arrows stopped working |
| Note box | R marks redo immediately; the box only adds a note. The box opens where the eyes are: under the overlay image if the overlay is open, otherwise under the card, so the take stays in view. R on an item already marked redo edits its note. Enter saves and advances. Esc closes the box: the plain redo stays, the text is kept as a local draft, and the cursor does not move. Z undoes the redo itself. | The user's rule; Frame.io C / Tab comment box |
| Typing guard | Shortcuts are ignored when: the target is `input`, `textarea`, `select` or `[contenteditable]`; `e.isComposing` or `keyCode 229` (IME); `e.altKey` is set (AltGr on Windows reports Ctrl+Alt); Ctrl or Meta is held with a key not in `KEYMAP`. Esc and Enter in the note box are handled by the box. If a text box loses focus any other way than Enter, Esc, Tab or a click (for example a re-render), focus goes back to it and letter keys are dropped for 1 s. | MDN keydown IME guard; Gmail and TanStack ignore fields |
| Non-US layouts | Letters match `e.key.toLowerCase()`, the letter printed on the key, so AZERTY and QWERTZ work. Shift is read only from `e.shiftKey`, so Caps Lock never changes what a key means. Digits match `e.code` `Digit0-9` / `Numpad0-9`, because AZERTY digits need Shift. `? < > , . /` match `e.key`. Every key can be remapped in `KEYMAP`. | Chrome and Mozilla notes on key vs code; Lightroom Shift+P broke in Spanish, Italian and Swedish |
| Browser keys | Space, the arrows, PgUp / PgDn, Home / End, `/`, Ctrl+A and Ctrl+K call `preventDefault()` outside text boxes. Esc in browser fullscreen belongs to the browser: it only leaves fullscreen and the overlay stays open. | APG: avoid browser conflicts unless an action is used constantly |
| Focus style | The cursor take gets a 3 px solid `--accent` outline at 2 px offset, and its card gets a 4 px `--accent` bar on the left (row + cell, as in spreadsheets). Selected takes get a filled check badge and a tinted background, never the outline. Marks keep their own colour **and** icon. Focus, selection and state never share a cue. Contrast is at least 3:1 in light and dark. | APG: focus always visible, "selected" distinct from focus; WCAG 2.4.7 / 2.4.11 |
| Settings | Auto-advance (Next to review, Next item, Off); Autoplay the cursor video (on); Loop (on); Start muted (off); Shortcuts (on). They live in `?` and Ctrl+K and are stored in localStorage, with every read and write in try/catch. | WCAG 2.1.4; Gmail settings |

## 5. Build notes

- `KEYMAP` holds one entry per row of section 3: `{keys, id, when, repeat, label}`. The handler, `?`, Ctrl+K and the tooltips all read from it.
- The G sequence lasts 1500 ms. An unknown second key cancels it silently and is not replayed.
- The undo stack stores the previous mark and note for each change. Undo POSTs that previous state back.
- Migration from the old `ugc_review.html`:
  - J/K (next / previous line) move to Down/Up, because J/K now seek video, as in Frame.io and YouTube.
  - The take keys 1-9 become 1-4.
  - A, R, F and Space keep their meaning.

## Sources

Frame.io shortcuts: help.frame.io/en/articles/7785-keyboard-shortcuts-legacy -
Lightroom flags and Shift+P: helpx.adobe.com/lightroom-classic/help/flag-label-rate-photos.html, photofocus.com, imagen-ai.com/valuable-tips/lightroom-culling-shortcuts -
Lightroom Compare / Survey: jkost.com/blog/2024/06/using-compare-and-survey-view-in-lightroom-classic.html -
Lightroom filter bug and Shift+P localisation: community.adobe.com (threads 15476376, 13011266) -
Photo Mechanic: docs.camerabits.com, home.camerabits.com Photo_Mechanic_prefs.pdf -
FastRawViewer: fastrawviewer.com/usermanual14/keyboard-shortcuts -
darktable: docs.darktable.org/usermanual/5.6/en/lighttable/overview -
digiKam: docs.digikam.org/en/setup_application/shortcuts_settings.html, bugs.kde.org/show_bug.cgi?id=371635 -
Gmail: support.google.com/mail/answer/6594, gmail.googleblog.com/2010/10/new-in-labs-auto-advance-to-next.html -
Superhuman: blog.superhuman.com/how-to-build-a-remarkable-command-palette, help.superhuman.com/article/478-superhuman-command -
Linear: linear.app/docs/select-issues, linear.app/enablement/guide/navigating-linear -
YouTube: support.google.com/youtube/answer/7631406 -
Accessibility: w3.org/WAI/ARIA/apg/practices/keyboard-interface, w3.org/WAI/WCAG21/Understanding/character-key-shortcuts.html -
Keys: developer.mozilla.org/en-US/docs/Web/API/Element/keydown_event (isComposing / 229),
hacks.mozilla.org/2017/03/internationalize-your-keyboard-controls, developer.chrome.com/blog/keyboardevent-keys-codes -
Sequences: github.com/github/hotkey, tanstack.com/hotkeys (sequence timeouts, ignore inputs).
