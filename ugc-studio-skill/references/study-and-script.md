# Reading the reference, and dividing the script

Do this before writing a kit, and again whenever the user says the takes do not feel like the reference.

## 1. Read the reference ad (the reference video is the truth)

The user judges a take by watching it next to the reference: same kind of person, same mood, same rhythm of speech,
same camera, and will it cut together. Defaults below are what worked before; when the reference shows something else,
follow it and say in one line where you departed and why.

1. **Voice.** SceneScope's analysis of the reference holds the timed words, `transcript.txt` and the audio. Run
   `read_voice.py` (this skill's folder) with SceneScope's python:
   `"<SceneScope>/.venv/Scripts/python.exe" "<skill>/read_voice.py" "<reference's SceneScope folder>"` and again with
   `--to <end of the opening in seconds>`. It prints the pace inside phrases, the pauses after commas and full stops,
   hesitations, how much the voice rises and falls, how sentences end and the heaviest lines. Normal talk is about 4-5
   syllables a second; ~5 semitones inside a sentence with falling endings sounds heavy and serious.
   (No SceneScope analysis yet? FlowPilot's `flow_analyze(video, kit)` or SceneScope's app makes one. SceneScope on the
   user's main PC: `<SCENESCOPE_DIR>`; its python is `.venv\Scripts\python.exe` there.)
2. **Face and body** - frames or contact sheets of each avatar scene: expression per section, where the eyes go, where
   a smile appears, gesture size, whether the free hand shows.
3. **Camera** - selfie or tripod; handheld (phone arm in the picture?); distance, angle; still or walking.
4. **Positions** - every place and pose with its time range, and how the person gets between them (a cut covered by
   b-roll, or a move inside one shot).
5. **Mood arc** - e.g. disturbed through the problem, calmer at the fix, smiling only at the results.
6. **B-roll rhythm** - which words are on the face and which on b-roll (the beat table in
   `broll-studio/references/planning.md`).

Write what you found into the kit's `DIRECTION` (plain words, numbers, timestamps). DCT #1356's DIRECTION came with
the kit's seed (there was no SceneScope analysis of its reference on the user's PC) - for a new ad, measure it. DCT
#1356's reference (a retired
funeral director, 5:54): normal speed inside phrases (~5 syll/s), pauses ~0.3-0.45 s after commas and full stops, up to
0.9 s after the heaviest phrases, 1 s hesitation before "Tavio"; a low flat voice (4-5 semitones), 3 of 4 sentences
falling; brows drawn, wincing at the worst details, no smile in the opening; an arm's-length handheld selfie, phone arm
bottom left; porch standing -> side yard walking -> sits down in a porch chair while talking -> seated for the results ->
holding the bottle.

**Show your reading before you spend** - tell the user in a few plain lines (mood, pauses, camera, positions) so they
can correct it while it is cheap. And follow the client's brief over the reference where they conflict (DCT #1356: the
client wanted a white doctor's coat, so the story moves from the porch to her office).

## 2. Dividing the script

The client's doc gives hooks and a body. Structure used on DCT #1356 (70 lines):

- **Sections**: each hook is its own section (`H1`, `H2`, `H3` - alternative openings, only one is used per version);
  the body in sections by story beat (`P1` The business model, `P2` Why your doctor misses it, `P3` Tom, `P4` Ruth: it
  is parasites, `P5` Castor oil packs, `P6` The mess, then Tavio, `P7` Tom's results, `P8` Patients and proof, `P9` The
  offer, `P10` The close).
- **Lines**: one avatar take per line, `<section>-L<nn>`. The lines must rebuild the script word for word (punctuation
  included) - copy the user's sentences, split them, never paraphrase.
- **Length**: a line fits its clip (Omni: 4, 6, 8 or 10 s) at the reference's pace with its pauses. Split at a full
  stop when a line is too full ("They sell out constantly." ran to 9.6 s of 10 -> split). Earlier rule of thumb: lines
  of 18-24 words at most. Spare time after the last word invites a smile or a nod: keep it short.
- **Where to split**: so the emotion lands at the end of a clip ("I watched my husband get fed into the machine"
  closes one); a list gets room for a pause after each item; a symptom list starts its own clip.
- **Lead-ins** (said first and cut away; they set the tone): calm ones for a serious voice - "Thats it.", "And.",
  "Thats it and."; "Listen to me now." only when the reference itself is urgent. A long lead-in can eat 2.5-3 s.
- **Pauses** go into the text where the reference pauses: commas, full stops, "..." before a heavy word. Never
  "(pause)" - she would say it.
- **Overlaps**: a line may open with the end of the line before ("Different specialists who never talked.", "It's
  parasites.", "Tavio.") so the editor can cut mid-sentence. They are deliberate - and the edit must keep the phrase
  only once (`ad-edit` does it).
- **Pace band**: `FORMAT["pace"]` in syllables a second, from the reference (its heaviest lines went 2.6-3.1, so
  DCT #1356 accepts 3.0-4.4).
- **Moves** (a position change inside a shot): the user's method - the frame before and the frame after; the line where
  the move happens gets start + end frame and a move text, 8-10 s. What finally worked for sitting down (P6-L03):
  "First, without saying anything, she turns, walks back to the white rocking chair behind her on the right and sits
  down in it, still holding the phone at arm's length. Only once she is seated does she start talking." (10 s). Every
  later line uses the new frame. A move the edit covers with b-roll needs no move line - just the new frame.
