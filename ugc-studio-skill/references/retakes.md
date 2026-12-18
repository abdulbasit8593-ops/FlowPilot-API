# Re-taking sentences after the edit

When the user has edited the CapCut timeline and says some sentences "are not looking good", are "completely out of
zone or out of loop in terms of continuation" and "break the entire script": find out why, re-take only those sentences,
and swap them into a **new version of their saved project** with everything after each one moved along, so they don't
have to "go back in and rearrange everything". DCT 1356 did this on 2026-10-23 for three sentences (numbers below).

## 1. Look first (the user asks you to "first go in and see for yourself")

- Find the sentence's pieces in their saved project: the Avatar track's segments by time, with the file
  (`material_name`) and in/out. Pieces are numbered by time from 0.
- Is the picture the problem? Check which b-rolls cover the pieces (`ad-edit/scripts/check_splice.py` prints the
  cover). All three DCT 1356 sentences were under b-roll, so the problem was the voice.
- Measure the voice of the pieces and two or three neighbours on each side (`voice_match.py`, SceneScope's python):
  ```
  python voice_match.py --kit <kit> "DCT 1356 Timeline v2" 16 17 18 19 20 21 22
  ```
  What made them stand out: each sat 2-3 semitones lower (about 165-170 Hz against 180-200 Hz around it) and flatter
  (pitch range 3.3-3.6 semitones); "did to her" was also 3-4 dB quieter. Also look for a cut inside a phrase: the
  edit had removed a 0.96 s pause between "for what it all" and "did to her".
- Tell the user what you found in plain words before you spend credits.

## 2. Re-take (Omni x1 costs credits: the user's "regenerate" is the go-ahead)

Two takes per sentence. The same start frame as the line's approved take (A1: re-save the approved frame as a .jpg and
pass its path as `start`), the kit's master, 8 s, 9:16, x1. Raw `flow_generate` items, not the kit's line stage (the
kit's approved takes stay as they are).

**The run-up:** a sentence said alone starts fresh (Omni picks a new pitch and pace). Give her the sentence before it
first, after a calm lead-in, and tell her to carry on:

```
<the kit's master> She says the last sentence in the same voice and at the same pace as the sentence before it,
as the next item of the same list, with no pause inside it.            (or: continuing the same thought / explanation)

She says: "That's it. A stimulant for the fog. An antidepressant for what it all did to her."
```

Make the two takes differ by the lead-in ("That's it." / "And."). Only the last sentence is used.

```
flow_generate(items=[{"tag": "R1-antidep-a", "prompt": ...}, {"tag": "R1-antidep-b", "prompt": ...}, ...],
              defaults={"mode": "video", "model": "Omni 1.1 Flash", "aspect_ratio": "9:16", "seconds": 8,
                        "quantity": "x1", "start": "<kit>/timeline/redo/A1_start.jpg"}, allow_paid=True)
```

Cost: Flow showed 12 credits a take, but the balance fell 6,783 -> 6,522 (261) for six takes. Read the balance before
and after and report the real drop.

## 3. Pick

- `retake_words.py` (any python; it uses FlowPilot's word timer) finds the sentence in each take and gives the pieces to
  splice: where her voice really starts and stops (loudness envelope, head 0.06 s, tail 0.10 s) and any pause inside
  tightened like the rest of the edit:
  ```
  python retake_words.py --out <kit>/timeline/redo/retake_words.json "R1a=<take.mp4>=An antidepressant for what it all did to her." ...
  ```
  A take whose sentence is not found has wrong words: drop it (R3b said "the dead one ones out").
- `voice_match.py --files <take>:<in>:<out> ...` on each candidate; pick the one closest to its neighbours in pitch and
  loudness that is not flat. Look at the take too when any part of it is not under b-roll.
- Copy the picks into `deliver/raw/` under new names (`DCT1356_P1-L06_redo.mp4`); never rename or move the old files.

## 4. Splice, check, hand over

`ad-edit/references/capcut.md` ("Swapping sentences in a saved project"): `splice.py` makes the new version from the
user's saved one, then `check_splice.py`, `render_spots.py` (send the user each spot as before-then-after audio) and
`voice_match.py` on the new project.

## What DCT 1356 got

| Sentence | Old (v2) | Take used | New (v3) | Length |
| --- | --- | --- | --- | --- |
| "An antidepressant for what it all did to her." | 168.5 Hz / "did to her" 157.6 Hz at -32 dB, cut mid-phrase | R1a, two pieces (the pause after "antidepressant" kept at 0.14 s) | 192.3 / 169.6 Hz at -29 dB | 2.63 -> 2.37 s |
| "I watched my husband get fed into the machine." | 177.9 Hz, range 3.6 | R2b | 180.5 Hz, range 2.9 | 2.50 -> 2.53 s |
| "The compression drains the dead ones out." | 169.4 Hz, a 0.3 s gap after "The" | R3a (0.35 s of dead air after "out." trimmed) | 179.7 Hz, no gap | 2.40 -> 2.47 s |

Omni read "I watched my husband..." flat in both takes (range 2.0-2.8): that sentence gained the least. If the user
still hears it as off, the next take needs a different direction for that line, not the same prompt again.
