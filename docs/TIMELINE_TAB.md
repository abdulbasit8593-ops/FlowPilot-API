# The Timeline tab = the revision review, side by side (2026-12-07)

**2026-12-07, the user (replacing the 2026-12-01 card list):** "I want you to play the revised video and the current video
side by side. The timeline looks really bad i dont even understand what does things means at all! The entire ui looks so
much ai generated and really bad. the Video player does not even have the volume controls and other useful controls.
What revision was actually being done was not even found. I wanted the revisions that belong to the entire video not just
one to be given at top and the revisions that are effects some part of the video given as revision on the timeline ...
There is no need to show the clips in the revisions box please donot do that".

So:
- NO clips, thumbnails or mini players inside a note. The two big videos ARE the comparison.
- The client's notes only, word for word (2026-12-01: "i need only the clients revisions All of them listed even if
  there are some that are meant for the whole video").

A kit gets the tab (second, after Document) as soon as it has a `revisions.json`.

**Same day, second pass (the user):** the control bar was hidden under the line ("the timeline and the buttons are
overlapping"), and "since all the videos are going to be 9:16 we can use the extra black space ... design is minimal and
we give maximal area available to the video". So the videos are sized to their own shape (`fit()`: as tall as the page
allows, never black bars beside them), the width left over is the notes panel, and the kit's bar above the page is hidden
on this tab. The root class is `.rvw`, never `.cmp` (`.cmp` is the item compare overlay, `position: fixed`: sharing it
put the tab over the whole window and squashed the control bar).

## On the page (`static/kit/js/timeline.js`, styles `.rvw` / `.cmp-*` in `static/kit/kit.css`)
- **Left:** BEFORE (the version the client reviewed) | AFTER (the revised version), each exactly its video's size.
- **Right, the notes panel (all the width left over):** the counts (also the colour key: green done, orange to do) and
  "Add a note"; then "For the whole video": every note with `"scope": "whole"` (speed, captions ...): the note, "What we
  changed", its status; then "On the timeline".
  - The two videos play together and stay on the same moment, also when the new cut is faster (1.1x) or shorter (gaps cut,
    an end shot trimmed): the page maps every moment through `version.sync` anchors (below). The follower changes its
    speed a little and re-seeks if it drifts; past its end it dims.
  - One side's sound at a time (the speaker button on a video, or Sound: Before / After, key H); the side you hear leads.
  - With more than two versions each side gets a version picker.
  - The list: one row per note (number, the client's time → the time in the After video, the note). Click a row: it
    opens (the client's words, "What we changed", the places in the After video as time buttons, the status, notes) and
    both videos jump there. While playing, the note under the playhead opens by itself.
- **Control bar (for both, one row, under the videos):** previous / next note (K / J), back / on 2 s (← / →), one frame
  back / on (, / . or Shift+← / →), play / pause (Space), the Before and After times, speed (0.5x-2x), mute (M) and volume,
  full screen (F). Which side you hear: the speaker on each video (H). "Add a note here" (N) puts the user's own note on the After video.
- **The line:** the After video's timeline, full width under the control bar (at most 5 rows of blocks shown, then it
  scrolls). Every place a note changed is its own numbered block, at least as wide as its number (a note like "the
  belly looks pregnant again at 0:11, 0:13, 0:35 ..." is several blocks, never one bar across them): green done, orange
  to do. Click a block, a place, or anywhere on the line to go there.

## Files (`app/services/kit_timeline.py`, routes in `app/api/kit_ui.py`)

**`<kit>/revisions.json`**: Claude writes it; the page never writes it.

```json
{"title": "...", "sub": "...", "cut": {"label": "Hook 1 + Body", "file": "1376.1.mp4"},
 "times_on": "rev7",
 "rounds": [{"id": "client", "label": "Client", "from": "Reviewer on Frame.io (17 notes on 1376.1.mp4)", "date": "2026-11-29"}],
 "versions": [
   {"id": "reviewed", "role": "reviewed", "label": "What the client reviewed", "video": "timeline/review/1376.1 - client reviewed.mp4",
    "duration": 198.4, "date": "2026-10-26", "source": "C:/.../1376.1.mp4"},
   {"id": "rev7", "label": "Now (rev7)", "video": "timeline/review/1376.1 rev7.mp4", "duration": 166.49, "date": "2026-11-30",
    "sync": {"to": "reviewed", "anchors": [[1.3, 1.2], [2.1, 1.93]], "method": "words", "words": 264}}],
 "revisions": [{"id": "c-03", "round": "client", "n": "#3", "t": 17.23, "scope": "whole (only for whole-video notes)",
                "text": "the note word for word", "label": "Client's time 00:19 on the cut they reviewed (3:18)",
                "did": "what we changed", "status": "todo|doing|done|wont", "status_at": 1764540000,
                "notes": [{"text": "Claude's answer to a note", "at": 1764540000}],
                "changes": [{"t0": 17.23, "t1": 19.4}, {"t0": 35.0, "t1": 37.1}]}]}
```

- **`role: "reviewed"`** = the version the client watched (the left side by default). **`times_on`** = the version the
  revision times (`t`, `changes[].t0/t1`) are on (default: the newest). Every place in `changes` becomes a block.
- **`sync.anchors`** = `[t on the reviewed version, t on this version]` where the same words are heard in both.
  Versions of the same length without anchors are taken as the same timing.
- `label` holds the client's own time ("00:19"); the page shows it in the list.
- Old fields (`changes[].before/after` clips, `versions[].clips` thumbnails) are no longer shown.

**`tools/timeline_compare.py`** makes the reviewed version and the anchors (FlowPilot's python, SceneScope word times):
```
.venv\Scripts\python.exe tools\timeline_compare.py <kit> --reviewed "<the file the client reviewed>"
.venv\Scripts\python.exe tools\timeline_compare.py <kit> --reviewed-version v3
.venv\Scripts\python.exe tools\timeline_compare.py <kit>                     (anchors again after a new version)
```
Run it after every builder run that rewrites `versions` (a builder that rebuilds the list drops the reviewed version
and the anchors).

**`<kit>/revisions_user.json`**: the page writes it; Claude reads it and never overwrites it.
- `status`: `{id: {status, at}}`
- `notes`: `{id: [{id, text, at, removed?}]}`
- `added`: the user's own notes, `[{id: "u-…", t, end?, text, at, status, version, withdrawn?}]` (`t` on `version`)

When both files set a status, the later `at` wins. Claude answers a user note by adding one to that revision's `notes`
in `revisions.json`, and marks a user-added note done by giving it a `status` there.

**API:**
- `GET /api/kits/<slug>/timeline[?since=rev]`
- `POST /api/kits/<slug>/timeline`, `action`: `status {id, status}`, `note {id, text}`, `unnote {id, note}`,
  `add {t, end?, text, version?}`, `withdraw {id}`

## Builders (in the kits)
- `kits/dct1376/timeline/rev1/tools/revisions_timeline.py`
- `kits/dct1536/timeline/tools/revisions_timeline_1536.py`

Every new round: update the builder, run it, then `tools/timeline_compare.py <kit>`; the page shows it within 3 s.
Tests: `tests/test_kit_timeline.py`.
