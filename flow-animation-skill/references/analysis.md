# Phase 1: analyzing the reference ad

The goal is to understand the ad's formula: how each spoken line becomes a picture. Shot count and style matter, but they come second. The user's phrasing: "carefully look at this whole video and deeply analyze how each scene is visualized according to the transcript". Every later decision (shot list, cast, metaphors, pacing) is borrowed from this teardown, so do it thoroughly.

## Contents
1. The tool: flow_analyze
2. Procedure
3. What to extract
4. The teardown format (the kit.py blocks)
5. How to present it to the user
6. What flow_analyze cannot do
7. Library of formulas already decoded

---

## 1. The tool: flow_analyze

One MCP call does every mechanical step (no installs, scripts or browser); the server runs ffmpeg/ffprobe and faster-whisper (word-timed ASR on the CPU, cached per file) itself.

`flow_analyze(video, kit, out_dir, shots, threshold, transcribe, sheets, show_sheets, language)`

- `video`: an absolute local path (`<VIDEO_DIR>/ref.mp4`); `kit`: the slug, so everything lands in `<kit>/reference/` (`analysis.json`, `transcript.txt`, `shots_N.jpg`); `out_dir` overrides.
- `shots=N` forces N shots (the N-1 strongest cuts); `threshold=` fixes ffmpeg's scene score (lower = more cuts). Leave both out at first: the adaptive search tries 0.12-0.45 and keeps the first score whose shots average 0.9-3.5 s.
- `transcribe`, `sheets`, `show_sheets` (`False` = numbers without pictures) skip work; `language='en'` pins the language.

It returns one JSON summary, then the sheets as images:
- `stats`: `duration_s`, `size`, `shots`, `avg_shot_s`, plus `words`, `speech_s` (pauses over 0.6 s removed), `words_per_s`, `first_word_s`, `last_word_s` with speech;
- `threshold` (the score used), `asr` (`available`, `model`, `cached` or `error`), `audio` (`mean_db`, `max_db`: loudness only), `files`;
- `beats`: one row per shot, `[n, start_s, dur_s, vo]`; the VO is the words whose midpoint falls inside the shot;
- the sheets: one tile per shot, grabbed at its midpoint, labelled `#n m:ss.s` with the shot number and its **start** time; tiles are at least 200 px wide (about 20 per sheet for a 9:16 ad).

Companions: `flow_view(targets=['C:/.../ref.mp4'])` shows any local video as a contact sheet of evenly spaced frames (6 per 5 s, up to 10) with timestamps and the audio line; `flow_view(targets=[path], at=[12.4, 13.1, 13.9])` returns single 768 px frames at exactly those seconds (up to 12 per call; a frame costs about as much as a sheet); `layout='frames'` spreads them evenly instead.

## 2. Procedure

Start inside the kit (`flow_kit(action='new'|'use')`) so the output stays with the ad.

1. **Run it.** `flow_analyze(video='C:/.../ref.mp4', kit='<slug>')`.
2. **Check the cuts against the sheets.** Shots in this genre average about 1-3 s. Two tiles in a row with the same picture are a false cut (flashes cluster; cuts under 0.35 s apart are merged already); a shot much longer than its neighbours hides a missed cut, often a soft dissolve. When the count or `avg_shot_s` looks wrong, rerun with `shots=N` or `threshold=` (down to about 0.1); the transcript is cached, so a rerun is quick.
3. **Look at every tile** on every sheet. For the motion inside a long shot (start, middle, end) or anything too small on a tile, use `flow_view(targets=[path], at=[t0, mid, t1])` with the shot's times from the beat table, or ask the user for a still.
4. **Read the transcript.** `<kit>/reference/transcript.txt`: `## start-end: sentence` lines, then one `start<TAB>end<TAB>word` line per word. Word timings are the ASR's and are good to about a tenth of a second; there is no vocal isolation and no cut test. Under loud music the ASR drops or mishears words: fix brand and ingredient names from the user's script, keep the timings.
5. **Align picture to words.** The `beats` rows carry the VO per shot. Complete the rest: **on screen** (set, who, action, props), **register** (section 3; the names the clips will get as `reg=`), camera/lens and the transition in. That table (time | VO | on screen | register | camera | transition) becomes `TEARDOWN["beats"]`.
6. **Read the captions.** There is no OCR. Read the burned-in captions off the tiles by eye: words per card, case, colour, font, outline or box, and height in frame as a fraction of the tile.
7. **Derive the stats.** From `stats`: runtime, resolution, shot count, average shot length, edit points per second (`shots / duration_s`) and the speaking rate (`words_per_s`: words divided by seconds of speech; it has been 2.6-3 words per second in every ad so far). From the transcript: VO person (first person or narrator), age and energy from the vocabulary and the pauses.
8. **Music and persona.** Nobody listens to the file: the audio line says how loud it is, not what it is. Take persona and rate from the transcript (word gaps are usually the breathers) and ask the user for genre, BPM and sound design when the music matters.
9. **Style locks.** There is no crop or lift. Ask the user for a clean caption-free still, put it in `<kit>/assets/` and attach it as `source=` of the sheets; or attach `shots_N.jpg` itself with "match the render style, materials and lighting of Image n; ignore its labels and captions; do not copy its characters".

## 3. What to extract

- **Stats:** runtime, resolution, shot count, average shot length, edit points per second, words per caption, VO person and rate.
- **Registers:** the recurring shot types the ad rotates through, for example:
  - story shots of the hero;
  - a narrator to lens;
  - photoreal macro or product;
  - medical or X-ray;
  - microscopic;
  - splits, triptychs and grids;
  - UI or overlay;
  - "breathers" with no VO.

  Note how long the ad stays in one register (often no more than 3 shots).
- **The mapping rule.** Usually "one image per phrase, shown literally". Write down concrete examples: in the Ryze ad, 'weed' is a joint being lit, 'fog' is fog clearing, and 'superhuman' is a cape on a rooftop.
- **Progress devices.** Find what carries the story arc: the hero's body slimming, a prop that changes state (banana, candle, crown), grading moving from night to golden hour, week labels.
- **Product grammar.** When the product first appears (often after a white flash), how it's shot, the ingredient visual pattern (plant / extract / molecule), the proof devices (shelf of competitors, holographic chart, label with a red X) and the offer devices (guarantee seal, checkout screenshot, finger pointing down).
- **Hook mechanics.** How the first 2-3 seconds stop the scroll: a POV gag, a direct address, a shocking prop. Note how many hook variants share shots.
- **Style bible:**
  - render style (Pixar 3D, caricature, claymation, raw iPhone, photoreal CGI);
  - lens habits (fisheye share, POV, macro);
  - lighting and grade per section;
  - character design traits;
  - set dressing;
  - text on screen.
- **Edit spec:** transitions (hard cuts on words, flashes, glitches, dips), punch-ins, caption style and position, music bed, end card.
- **Weak spots to improve:** inaccurate anatomy or mechanisms, wrong ingredient plants, unrealistic results, explicit or risky imagery. These feed the "more correct and accurate" pass.

## 4. The teardown format

Store the teardown in `kit.py` so the kit page renders it; these are the blocks `assets/kit_template/kit.py` ends with (Python: a stray quote breaks the kit):

```python
TEARDOWN = {
    "stats": [("66 s", "runtime, 720x1280 vertical"), ("38", "shots, about 1.7 s each"), ...],   # (big number, caption)
    "rules": [("One shot per sentence", "Each clause gets its own picture, shown literally: ..."), ...],   # (title, text)
    "beats": [("0:00", "VO words", "what is on screen", "register"), ...],   # (time, VO, picture, register): every shot
}
IMPROVEMENTS = [("Fat in the right place", "Visceral fat is drawn inside the abdomen ..."), ...]   # (title, text)
EDIT_SPEC = [("Order of work", "..."), ("Pace", "..."), ("Transitions", "..."), ("Captions", "..."), ("Export", "1080x1920, 30 fps, H.264")]
COMPLIANCE = ["The hooks reference oral sex directly ... expect rejections ...", ...]   # plain strings
```

Write the rules as named rules with evidence. They are the formula the new script will follow. Aim for 7-12 rules. The beats are the completed table of step 5, start time as `m:ss`.

## 5. Presenting it to the user

Keep it scannable, and present it in the chat first (the kit page `http://127.0.0.1:8001/kits/<slug>` shows the teardown later, once `kit.py` is written):
1. Two or three sentences on the formula.
2. The stats line.
3. The rules (name plus one line each).
4. A condensed beat table (time, VO, picture), or the full one on the kit page.
5. "How your script maps onto this": section by section, which reference beats each of their lines borrows.

When the user only asked for analysis ("lemme know once you have built a proper understanding"), stop there and confirm. When they asked for analysis and redesign together, continue into Phase 2 in the same turn.

## 6. What flow_analyze cannot do

- **No OCR:** captions are read off the tiles by eye (step 6).
- **No vocal stem, no listening:** word timings are the ASR's (about a tenth of a second); the music comes from the user.
- **Soft dissolves are missed** and flashes split shots: when the average shot length looks wrong, rerun with `shots=` or `threshold=`.
- **No crops or lifts:** style references come from the user (step 9).
- **No ASR without faster-whisper:** `asr.error` names the install command.

## 7. Library of formulas already decoded

Use these as priors when a new reference looks similar.

- **Ryze "Pour yourself a better cup" (162 s, about 140 cuts, one every ~1.15 s):**
  - hip-hop 3D caricature at Pixar/DreamWorks quality (oversized heads, glossy eyes);
  - about 30% of shots on a round 1990s fisheye with a black vignette;
  - a narrator (fur trapper hat, amber glasses, chains, giant puffer) lip-syncs the punchlines;
  - three registers rotated: hero story / narrator / photoreal macro on black;
  - the hero's body is the progress bar;
  - a white flash or VHS glitch marks each section change, with breather shots in the music gaps;
  - captions in yellow monospace at about 60% height, 2-5 words;
  - a trap beat around 150 BPM.
- **Resilia "the view was back" (66 s, 38 shots, ~1.7 s each):**
  - Pixar 3D with cozy suburban sets and golden light;
  - first-person VO, with no narrator on screen;
  - one literal shot per sentence;
  - the body is a set: a mirror X-ray turns the belly to glass, then a tour inside;
  - splits, triptychs and a 2x2 week grid compress time;
  - ingredient triptychs (plant / extract on marble / glowing molecule);
  - the product appears after a white flash;
  - the payoff mirrors the hook POV;
  - single-word white uppercase captions;
  - ends on the guarantee.
- **Claymation "diabetic man shrinking" (1939.mp4, 77 s, 36 shots, ~2.1 s):**
  - stop-motion clay look;
  - a clay man and wife in pajamas;
  - an eggplant as the problem metaphor;
  - five ingredient mascots;
  - 2-3-word captions at about 70% height;
  - VO lines map almost 1:1 onto a new script.
- **Comparison boxing press conference (131.7 s):**
  - supplement-jar-headed fighters at a UFC-style press conference;
  - the rival loses confidence over a 9-level arc;
  - a referee gives the score, the offer and the CTA;
  - fixed stage geography (rival left, hero right, podium center).
- **Skeleton + banana "beetroot vs Primal Storm" (129 s, ~95 shots, ~1.4 s):**
  - two glowing anatomical skeletons, color-coded;
  - a banana at the pelvis is the barometer in every shot;
  - the same week beats told twice so the week-2 split lands;
  - real-life sets and a photoreal wife ground the gag;
  - one-word captions.
- **Hume Band "Quadruple discount" UGC (26.5 s, 4:5, 17 cuts ~1.5 s):**
  - every shot is a different person or place filmed on a phone, with nothing lit or graded;
  - the product is in every shot and each shot literally shows the VO;
  - a fixed two-pill offer header, blue keyword captions, a round HSA/FSA badge and floating app cards;
  - a 3-cut jump sequence on "ends soon".
- **"Monkey format" 2D ad (2026-09):** the user's model for a 2D-animated animal-metaphor story (the "cock and hen" script). Character acting and clever visual storytelling carry each line.
