# The Final edit tab (2026-12-12, revision 2 2026-12-13; was "Video")

The user: "create me the complete video panel inside the kit page just create another tab and put the entire timeline
there clip by clip very well presented and easy to understand and put the entire video there", "the entire page which
will from now on contain the entire timeline clips by clips even before all the clips are made. we need this page to
understand the actual script."

Every kit with b-roll shots (`broll/broll_page.json`) gets the tab, right after Document (and Timeline when the kit has
revisions). The page still lands on the first review section (store.js skips Document and Video for the landing).

## What it shows

```
+-- list column: the script, clip by clip -----------------------+-- viewer ----------------------------+
| Video  [All 111] [Made 111] [Start frame only 0] [Not made 0]   |                                      |
|        [Change shots 5]                     Follow  Hover       |   the whole cut, with the voice-over |
| head: length, clips, videos made, the voice-over tightened      |                                      |
| ── Hook - a man over 50 with thinning hair   0:00 – 0:04 · 3    |--------------------------------------|
|  1  If you're a man over 50 and your hair is thinning, ...      | S001  If you're a man over 50  (the  |
|     +- [picture] S001 0:00.00 – 0:01.20  Made                 + |       word said now in paper)        |
|     |            If you're a man over 50   (lit while said)   | | > 0:00.40 / 2:53  S001 · Made  < >   |
|     |            He pushes his fringe back ... (what we see)  | |                                      |
+-----------------------------------------------------------------+--------------------------------------+
| dock (full width, drag line above it): ruler | Script: sections + line ticks | Clips: posters |       |
|   Voice-over: waveform | Words: the timed words | playhead                                            |
+-----------------------------------------------------------------------------------------------------------+
```

- **List** (virtual list, one card per row): a row per script section, a row per line of the script (its number, the
  whole sentence, where it starts), and under each line the clips that carry its words. A clip card: the picture (the
  video's poster, else the start frame, else the words on a hatched tile), its length; the id, where it sits on the
  voice-over, Made / Start frame only / Not made yet, "Start → end frame" (a change shot: the cut shows the end of its
  clip) or "Split screen, left/right"; the exact words (each word lights up while it is said, a click plays from it);
  what we see. Change shots also show their start and end frame.
- **Viewer**: the rendered cut (`video/edit.json` → `cut.file`), the words of the clip playing under it (the word said
  now in paper), play, time, previous / next clip, speed, sound, full screen. Without a cut the clips play on their timing
  instead: the voice-over (`voice.tight`) is the clock when there is one, else a timer over the planned seconds; a
  video plays at the edit speed from its in point, a start frame holds, a planned shot shows its words.
- **Dock**: the Scenes tab's editor timeline with track names on the left: Script (the sections as bands, a tick per
  line), Clips (poster blocks, width = time on screen; orange foot = start frame only, hatched = not made, a corner mark =
  change shot, a white edge = the left half of a split screen), Voice-over (the waveform, the part already played in
  paper), Words. Wheel scrolls, Ctrl+wheel zooms around the pointer (up to 260 px a second), drag scrubs, a click on a
  clip selects it in the list, the line above the dock changes its height (remembered).
- **Follow** (on by default): the list keeps the clip playing in view (a wheel scroll pauses it for 2.5 s).
- **Filters**: All, Made, Start frame only, Not made yet, Change shots. Clips that do not match leave the list and fade
  on the timeline. Search: words, what we see, or a clip id.
- Keys: Space / K play, J / L 1 s, Left / Right one frame, Up / Down the clip before / after, Home / End, + − 0 zoom,
  M sound, F full screen, Esc pause. Hash: `#video/<clip id>`.

## Files (read-only for the page)

`broll/broll_page.json` (broll-studio's page.py): `sections [{id, name, read}]`, `shots [{id, section, words, idea,
seconds, frame{takes, picked}, end{...}, video{takes, picked, status}}]` in script order.

`video/edit.json` (the kit's `video/tools/vo_cut.py`; B369 is the first):

```
{"version": 1, "made": "...", "duration": 173.03, "speed": 1.04,
 "voice": {"provider": "ElevenLabs", "name": "Brian - ...", "voice_id": "...", "model": "eleven_multilingual_v2",
           "take": "<file>", "tight": "video/vo/<take>_tight.wav", "why": "..."},
 "pauses": {"before": 204.2, "after": 173.1, "cut": 84, "kept": [], "rule": "..."},
 "words": [{"w": "If", "t0": 0.0, "t1": 0.12}, ...],          every written word of the script on the tight voice-over
 "lines": [{"n": 1, "text": "...", "w0": 0, "w1": 13, "t0": 0.0, "t1": 4.1}, ...],
 "shots": [{"id": "S001", "w0": 0, "w1": 5, "t0": 0.0, "t1": 1.2, "seconds": 1.2, "words": "..."}, ...],
 "splits": {"S005": "S006"},                                   before (black and white, left) | after (colour, right)
 "peaks": {"rate": 100, "b64": "..."},                         the waveform: 100 values a second, 0-255
 "cut": {"file": "video/B369_cut_v1.mp4", "duration": 173.03, "made": "...",
         "clips": {"S001": {"src": "video", "mid": "...", "src_in": 0.0}, ...}}}
```

The server (`app/services/kit_video.py`) merges both at every request (rev = the two files' mtimes): the shots' takes
come live from broll_page.json, so a new take shows on the timeline at once; the cut lists the clips that have a newer
take than the one rendered (`cut.newer`) and the head of the tab says so.

## Routes

| Route | |
|---|---|
| `GET /api/kits/<slug>/video?since=<rev>` | the model above (`{same: true}` when nothing changed) |
| `GET /api/kits/<slug>/video/f/<path>` | a file of the kit's `video/` folder: the cut, the voice-over (range requests) |

## Making the cut (b-roll ads over an ElevenLabs voice-over)

1. Voice: the closest voice to the reference's narrator. B369: 45 ElevenLabs voices' free previews measured against the
   reference narration (MFCC Bhattacharyya distance + median pitch): premade "Brian" first by a clear margin.
2. `vo_words.py take.mp3 large-v3` (faster-whisper, word times) and `vo_cut.py <kit> diff take.mp3`: every word heard
   against the text sent. ElevenLabs Multilingual v2 adds or changes words on long texts (B369: "Your follicle" for
   "But a follicle", "nothing at all. Nothing more than..."): splice the right sentence from the other take or a re-made
   line (`vo_splice.py`: cuts in measured silence, never on the word timer's end times - they can end a word early).
3. `vo_cut.py <kit> edit take.wav`: every real silence (26 dB under the speech, >= 70 ms) and the quiet core of every
   breath is shortened by the punctuation before it (0.16 s after . ? ! :, 0.10 s after a comma, 0.07 s between words;
   "--keep word" keeps a 0.30 s beat). Each shot starts 0.04 s before its first word and runs to the next shot.
4. Check the tight voice-over word by word (a phrase the long-file pass misses: transcribe that stretch alone).
5. `vo_cut.py <kit> render --out video/<name>.mp4`: 720x1280, each clip at 1.04x from its first frame (change shots: the
   end of the clip), split screens for the pairs, the tight voice-over; then the tab plays it.

## Revision 2 (2026-12-13): "Final edit", notes, editing, no black bars

The user: rename it "Final edit"; "add a note button ... so i can come to claude code and easily tell it that we need to
do this revision on this clip"; "no need to show the black bars ... all the videos will be 9:16"; "When i click on the
card it will show me all the details"; "change the starting and the ending time of the clip ... see the entire clip ...
increase or decrease the speed of the clip"; "a small button that allows me to see the captions instead of the
screenshots"; "some clip to go over the next clip duration as well and i dont want to use the next clip at all";
higher contrast colours, kept minimal.

- **Layout**: list | clip panel (`--vd-side-w`) | player exactly 9:16 (`--vd-view-w` = the height left for the player
  x 9/16, recomputed on resize and when the dock changes height) | the dock under all three.
- **Clip panel** (the card clicked, or the clip playing): the script line with the clip's words in bold, what we see,
  the whole clip with the part used marked (drag it = slip; "Use from here / the start / the end"; "Part used" plays the
  slot at the clip's speed), speed (- / +, presets 0.94-2x, never under 0.94x), its place on the timeline ("Cover S021",
  "Bring back", "Reset"), notes, start / end frames (click = large), every video take, the prompts, the media ids.
- **Notes**: the card's Note button (or N while it plays) -> the panel's note box; Enter saves to `video/notes.json` with
  the cut time `t` and the time inside the clip `tc`. Cards show the last note and a count; pins on the timeline.
  **Claude acts on them**: read video/notes.json, do each "new" note, then set `status: "done"` and an `answer`.
- **Edits** (`video/edit_user.json`, POST /video/edits, the whole state each time): `clips {id: {src_in, speed}}`,
  `starts {id: t0}` (a moved cut), `removed [id]` (covered by the clip before). Dragging a clip's right edge on the
  timeline is a roll edit (the next clip keeps the same frames at the same moments; past its end it is covered); a clip
  can never run past the end of its own file. Undo / redo (Ctrl+Z / Ctrl+Shift+Z), the Edited filter.
- **Live edit** (the default in the player): the voice-over is the clock; two video buffers (the next clip loaded and
  seeked before its cut), split screens as two halves (left in black and white); "Rendered cut" plays the file.
  `video/tools/vo_cut.py render` applies the user's edits the same way (function `effective`), so the next render matches
  what the live edit shows.
- **Timeline**: Pictures / Words (W) shows each clip's words instead of its posters.
- **Contrast** (kit.css revision 5, every tab): page #121211, cards #262624, borders #4A4843, grey labels 5.3:1 and
  secondary text 8.5:1 on a card (were 3.6:1 and 6.4:1).
- Before FlowPilot restarted with the new routes, notes and edits were kept in the browser (localStorage) and are sent
  to the kit on the first load that can save them.

## Reused clips and clips in pieces (2026-12-14, DCT 1631)

The user: "Yes, fix the tab" (the Final edit tab showed DCT 1631's 5 reused montage clips as "Not made yet", and its
live edit played the 55 clips that Claude's cut shows in pieces as one piece).

- **Reuse slots.** A broll_page shot with `"kind": "reuse", "reuse": "<id>"` shows the takes of the shot it reuses
  (frame, end frame, video, take lists): it counts as made, keeps its own words, and the record says `"reuse": "<id>"`.
  The clip panel says "Reuses <id>'s clip for these words."
- **Pieces.** `video/edit.json` `shots[].parts` = `[{t0, t1, src_in, speed?, scale?, mid? | shot?}]`, times on the cut:
  one entry per placement of the clip in Claude's cut (cinematic-story: a long stretch = the action, then its end,
  `scale` 1.15 when frames repeat; or an earlier shot reused for the same words, `shot` = that shot). `mid` (a full
  media id) wins; else the video of `shot` (a reuse slot resolves to the shot it reuses). The server returns
  `parts: [{t0, t1, srcIn, speed, scale, mid, src, len, from}]` (speed inside 0.94-3x, scale 1-3, pieces without a
  length or a video dropped, sorted by t0).
- **The live edit** plays a list of units (`PLAY`): each clip, or each piece of it. Two buffers as before, keyed by unit
  (`<id>#<k>`), the next unit preloaded, `scale` as a CSS transform on the buffer. The pieces follow the clip's place
  (the first starts at the clip's start, the last runs to its end, pieces past a moved cut are dropped). Once the user
  changes this clip's in point, speed or start, it plays as one piece from their in point (the panel says so).
- The clip panel: "On the timeline ... in N pieces" and "Claude's cut shows it in N pieces: 0:03.17 from 0.30 s ·
  0:04.70 from 2.53 s".
- Kit tool that writes them for DCT 1631: `kits/dct1631/video/tools/kitpage_1631.py edit` (`part_of`).
- Tests: `tests/unit/test_kit_video.py` `KitVideoReuseAndPieces`. Old copies: `_backup_final_edit_parts\`.
- Live proof (after the restart at 03:28 local): the 5 reuse slots are Made (162/162); in the live edit H1-3's second
  piece jumps to 2.53 s of its clip at 0:04.70, B9-8 switches to B4-6's clip at 7:06.10, B9-6's second piece is 15%
  closer, B9-2 plays H2-3's clip.

## Clips from files, and the b-roll track (2026-12-14, B2255)

B2255 (the Pig & Wolf skit) is not made on Flow: its clips are 15 parts of the reference video, 87 talking clips from
MiniMax H3 Max (Revana) and 58 b-rolls, all files in the kit's `video/clips/`.

- **Clips from files.** A shot in `video/edit.json` with `"file": "video/clips/<name>.mp4"` (+ `src_in`, `speed`, `len`)
  plays that file when Flow has no video for it: the record gets `video.src` / `thumb` =
  `/api/kits/<slug>/video/f/<file>`, `inCut: "file"` and one part. Shots of `edit.json` that are not on the B-rolls page
  (the reference parts, the talking clips) are added too, then every shot is sorted by `t0`. Files are served from the
  kit's `video/` folder only.
- **The b-roll track.** The user: "b rolls on one timeline and the entire video (along with the one that we have
  copied from the reference video on the other one)". A shot with `"track": "broll"` lies OVER the main video; every
  other shot is `"track": "main"` (the server sends `track` on every shot). The main track is the whole base video, clip
  after clip with no gaps (B2255: R01-R15 and L01-L80 whole, 102 clips); the b-roll track holds the b-rolls at their own
  times (58).
- **Timeline.** With b-rolls on their own track the dock gets a "B-rolls" lane above the main lane (labelled "Main"
  instead of "Clips"): rows `18px 26px minmax(36px,1fr) minmax(36px,1fr) 46px 22px`, class `has-brolls` on the dock.
  Kits without a b-roll track look exactly as before. The info line says "102 clips + 58 b-rolls"; the head counts
  both in "clips used".
- **Player.** `SEQ` = the main track (cuts, covers and stepping work on it as before); `OVER` = the b-roll track
  (`ED.starts` / `ED.clips` edits apply to a b-roll too). `PLAY` cuts each main unit around the b-rolls: a b-roll shows
  where one lies, else the main clip under it, at the place it would be at that time (`srcIn + (t - t0) * speed`).
  Every piece has its own unit id (`<uid>`, `<uid>~2`, ...), so the piece after a b-roll is preloaded at its own in
  point. The clip panel of a b-roll says it is on the b-roll track; the list card has a "B-roll" tag.
- **Kit tool:** `<PROJECT_DIR>\_tools\kitpage_tool.py <cut.mp4>` writes the two tracks.
- **Tests:** `tests/unit/test_kit_video.py` `KitVideoFiles` (file clips, cut-only shots, `track`). Old copies:
  `_backup_final_edit_files\`, `_backup_final_edit_tracks\`.
- **Testing playback:** the player switches clips on animation frames. A browser window that is not in front runs them
  about once a second, and then every cut looks up to a second late. Test with a timer loop instead
  (`requestAnimationFrame = cb => setTimeout(() => cb(performance.now()), 16)` for the test only). Live proof
  (2026-12-14, B2255, 118-134 s and 47-61 s): every cut on time within 0-54 ms, median picture drift 18 ms; the
  user's own L04 edit (in point 0.00 s) is honoured.
