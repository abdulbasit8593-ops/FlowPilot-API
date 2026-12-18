# Animated videos with Nano Banana Pro + Veo 3.1 on Google Flow (via FlowPilot)

The rules for making animation ads the user's way, written as a skill reference. Version 1, 2026-10-23.

**Sources.** Each rule is tagged with where it comes from:
- **[user]**: the user's own explanation of how these videos are made.
- **[ref N]**: the analysis of reference video N (12 studies).
- **[tested]**: the art-style tests on Flow (12 styles, about 100 images).
- **[practice]**: the practice remake of video 3 (about 70 images and 25 Veo clips). Practice of the other 11 kits has not started yet.

Where to look:
- **Pages:** http://127.0.0.1:8001/studies/ (one per video).
- **Studies:** `flow-pilot-testing-data\studies\animNN`.
- **Practice kits:** `kits\pracNN`.

---

## 0. What worked and what did not (summary)

**Worked**
- **Clips stay simple** [user][ref][practice]. Each clip is one clean start frame and one small movement, and only 0.6-2 s of it is kept. 25 of 27 shots in video 3 are like that, and almost every practice clip of that kind came out usable on the first take: a look, a smile, a door closing, a car driving off, a light changing, a toy swinging.
- **Start + end frames handle real actions** [user][practice]. The cover reveal was the hardest shot in video 3. In practice it worked on the first take: the cover flies off, the minivan appears, she stands up.
- **The start frame holds the action** [user][ref][practice]. She is already half seated, the door is already open with her inside, they are already in the doorway.
- **Reference frames hold the art style** [tested]. With two clean reference frames attached, 11 of 12 styles matched the film. Described in words only, the common Pixar-like look held, but the special looks drifted.
- **Character sheets are usually clean** [tested]. About 85% of 40+ sheets met the standard in section 3 on the first try.
- **Veo can speak** [ref 6, 7, 9, 13]. It lip-syncs one quoted line per clip. FlowPilot's kit code now lets talking clips speak (section 10).

**Did not work, or needed a workaround**
- **Naming a film or franchise** [tested][practice]. Prompts that named a film were refused by Flow's IP filter (FLOW_47 / FLOW_41). So were designs that look like a famous character or a real car: a yellow muscle car with black stripes, a red sports car, a toy car with eyes on its windshield.
- **Bodies get normalized** [tested]. Extreme proportions came out normal (legs one third of the height, a "heavier" woman). Spell the body out, and expect to fight for short legs.
- **Faces drift in shots with several characters** [practice]. The less prominent character went off-model (Ray turned slim and beardless).
- **Random people appear in inserts** [practice]. Strangers and families showed up in shots meant to have no one in them.
- **"Mouth stays closed" is not always obeyed** [practice]. A transition from a smile to a stern look made her talk. Put the look in the start frame instead.
- **Physics wobbles** [practice]. A hanging toy flips around and a string changes length. Use only the stable second of such clips.
- **Burned-in captions** [tested]. Captions in a reference frame would leak into the image, so crop them off first.

---

## 1. The core idea

- **The storyboard is the skill; Veo is the weak link** [user]. A good animation is a chain of simple shots. Nothing complex happens inside a clip; the work is planning the frames so Veo only has easy motion to add. In the user's words: "its correct prompt with no complex action at all".
- **Generate long, keep short** [user][ref 3]. Generate 4-8 s and keep the best 1-2 s. Regenerate until each shot is right. Video 3 has 27 shots in 30 s.
- **Generate every frame first** [user]. Each frame is generated, downloaded and given back to Flow as the start frame. Frames mode (a start frame, plus an end frame when needed) is the default for every shot.
- **Break scenes into several shots** [user]. Almost every scene needs several start frames, and each one must match the environment of the frame before it.

## 2. Art style

- **One style block per video.** Write a style block (DNA) covering render type, proportions, eyes, face shapes, skin and materials, light, palette and render quality. Add "clearly a stylized cartoon, not photorealistic" and append the block to every image prompt. The 12 blocks are on the study pages.
- **References decide the style** [user][tested]. Attach 2 clean frames of the reference video: "Images 1 and 2 are frames from the animated film whose exact art style must be matched ... Do not copy their characters." Text-only prompts drift toward:
  - a generic kids' 3D look (ref 3);
  - a photo (ref 6: "semi-realistic" pulled toward a real face);
  - a human face instead of the mascot's skull (ref 5).
- **Clean the reference frames first** [tested]:
  - crop burned-in captions off (keep the area above the caption band) or blur the band;
  - crop off narrator overlays (ref 5's doctor in the corner);
  - avoid frames with motion blur, newspapers or signs.
- **Never name a film, studio character or franchise** [tested]. Naming "The Incredibles" got giant-jawed men refused (FLOW_47) on refs 11 and 13. Describe the shape language instead ("bold mid-century graphic caricature, top-heavy ...") and give the character features that move it away from the famous one: glasses, a mustache, a different hairline. "Pixar/Disney-style 3D" passed in 100+ prompts.
- **Framing** [tested]. "Close-up, head and shoulders" was ignored (it framed from the hips). "The frame cuts at her collarbones" / "mid-chest" works.
- **Mouths** [tested]. Keep them simple: "a gap-toothed grin" became a mouth full of odd small teeth.
- **Names** [tested]. In frame prompts write names in normal case or leave them out. "COACH DALE" in capitals was printed on the image as a title.
- **A living product** [tested ref 7] (a real product with a cartoon face and gummy limbs) works from text alone.

## 3. Characters and character sheets

- **A close-up AND a sheet per character** [user]. Make both for every character, and one sheet per look when the look changes (before / during / after).
- **The sheet layout** [Higgsfield skill] is 16:9 on a dark charcoal background:
  - left column: a large close-up, the name in big spaced capitals, a thin divider with a star, and a card (AGE, OCCUPATION, HOMETOWN, PERSONALITY, LOVES, FEARS; ROLE / MADE OF / WEAKNESS for non-humans);
  - right: the four-view turnaround.
- **The standard for a good sheet** [tested]. Check every one before approving:
  1. 16:9, the left column complete, every card line spelled exactly, no other text.
  2. EXACTLY four full-body views in ONE row (front, three-quarter, back, right profile), at one scale on one baseline, feet visible.
  3. Face, hair, outfit, colours and props identical in all five pictures, close-up included.
  4. Five fingers per hand and no hand touching the face (a finger "pushing up glasses" poked the nose twice; a thumbs-up away from the face fixed it).
  5. Each prop exactly once (glasses named in two places came out as two pairs).
  6. The body exactly as written (check bellies, heights, legs).
- **What went wrong on sheets** [tested]:
  - a product sheet broke into two rows of five views;
  - a lid changed between the close-up and the turnaround;
  - a second pair of glasses;
  - a "heavier" body came out slim;
  - short legs came out normal.

  The fixes:
  - write "exactly four views in one row";
  - fix every part's state once ("the dipper lies flat on the lid");
  - spell the body out ("a round soft belly, full arms, a soft double chin", "legs much shorter than the torso");
  - for extreme proportions, attach a full-body reference that shows them.
- **A second character's sheet** attaches the first approved sheet as Image 1, so the render matches.

## 4. Start frames (Nano Banana Pro, 9:16)

- **Stage the action already happening** [user][ref][practice]:
  - in the open doorway instead of walking out;
  - already half seated;
  - the car door already open with her inside;
  - already holding the tube;
  - the emotion already on the face.
- **Match the previous frame of the same set** [user]. Same room, furniture, light and camera. For the same camera, attach the approved frame as a continuity reference. For a new angle, describe the set in words; attaching a frame makes Nano Banana keep its camera.
- **Say what may be in the frame and what may not** [practice]. Inserts without character references got random strangers. Write "only the mirror, the string and the toy: no people, no hands" for every insert.
- **Restate each character's key traits in every frame with two or more people, and check each face at full size before approving** [practice]. A thumbnail hid that Ray had turned slim and beardless, and the video carried the wrong man.
- **Vehicles and products** [practice]:
  - write "a plain body with no badge, emblem, stripes or lettering", or the car will get one;
  - design shapes that are clearly your own (a rounded jellybean coupe);
  - realistic sports cars, a yellow car with black stripes and a toy car "with a cartoon look" (it got eyes) were refused or went off-model.
- **Keep what a character looks at outside the frame** in face close-ups (the belly below the frame) [ref 3].
- **Light is the style** [ref 1, 3, 7, 11]. One lighting setup per sequence (golden hour, candles, lamp against moonlight), written into every frame prompt.

## 5. Videos (Veo 3.1 - Lite [Lower Priority], frames mode)

- **Say what must NOT happen as well as what should** [user]: "she brings the pen near the paper, about to write, but does not write anything yet"; "the door behind them does not move".
- **One small action per clip.** Real actions get a start AND an end frame [user][practice]:
  - throwing a cover over a car: start = him seating his wife, end = the car fully covered;
  - the cover reveal;
  - a prop landing;
  - a light changing;
  - a hand pulling something out of a bag.

  The swap happens under a cover, behind a flash or across a whip-blur, so Veo never morphs one object into another.
- **The trailing buffer action** [user]. Veo performs the last action worst, so add one more small action after the one you need and cut before it. This works only for small actions (a look, a tap, a nod), not for a book or writing.
- **Extend from the last good frame** [user]. When a clip is good up to some point, take that frame as the next start frame and generate on.
- **Never animate writing on paper** [user]. Show the pen going to the paper, then a side view of the pen moving with the paper out of view, then a new shot where the words are already written.
- **Face close-ups need 3-4 takes** for eye-line acting [user][practice]. Ray's "look down at the belly and back up" landed on the first take; the stern look did not until it was put in the start frame.
- **What works almost every time** [ref][practice]:
  - small looks, smiles and nods;
  - vehicles driving off;
  - doors closing;
  - lights changing;
  - camera-only moves (push-in, tracking, drone, POV);
  - near-static inserts.
- **What to avoid or hide** [ref][practice]:
  - hugs in close-up (wide and short works);
  - sit-downs from standing;
  - impacts (hide them with blur, a frame edge or a wide shot);
  - eating, opening jars, writing, mascara strokes (show a reaction or the result instead);
  - reflections in mirrors (show only the reflection);
  - hanging objects (they flip and change length).
- **Hide transitions in the edit**: dissolves, whip-blur, a sped-up push-in as a crash zoom, a flash, a fade to black, split screens. Veo never makes a transition [ref 4, 5, 12].

## 6. Talking characters

- **One line per clip** [ref 6, 7, 9, 13]. One quoted sentence per clip, with the same voice description every time ("in a gruff, booming 50-year-old coach's voice"). Name who speaks; everyone else stays silent.
- **Long speeches.** One sentence per clip on the SAME start frame, jump-cut together. Several one-word answers can share one 8 s clip and be cut apart. Write numbers as words.
- **Emotion.** The emotion is in the start frame; Veo adds the line, a breath and blinks. Crying while speaking is the hardest case.
- **Shot / reverse-shot.** Give each character one master close-up per set, reused for every line in that set.
- **A narrator voicing everyone.** When one narrator voices every character (ref 4), generate with mouths closed, or keep faces off-camera.
- **Non-talking clips.** These must say "mouth stays closed". It is not always obeyed, so put the expression in the start frame and ask for only a tiny change.

## 7. Continuity

- **Master frames.** One master frame per set. Compare every new angle with it, including what shows through the windows.
- **Return shots.** Reuse the approved wide shot (one edit, e.g. the wrench added).
- **Check the story's state in every frame**: outfits, props, which car, what they hold.
  - The references kept slips: a bag changing colour, empty seats filling up.
  - Practice caught several: the wrong car interior, a pink door on a teal van.
- **Changing props and characters.** A prop or product that changes state needs its own reference per state. A character who changes across the story needs one sheet per stage, each built from the previous stage's face.

## 8. Glitch check (every image and every clip)

- **Images:**
  - blurred letterbox bands;
  - extra fingers or a hand on the face;
  - a prop drawn twice;
  - a brand badge;
  - text or titles printed on the image;
  - strangers in the frame;
  - the wrong car or room;
  - an off-model second character.
- **Clips** (look at a contact sheet of every one):
  - faces changing between frames;
  - characters talking when they should not;
  - bodies merging;
  - objects passing through each other;
  - props flipping, popping or changing size;
  - cars changing shape.

  Mark the usable seconds of each clip.

## 9. Flow errors met and what to do

| Error | What happened | What to do |
| --- | --- | --- |
| FLOW_47 / FLOW_41 (IP filter) | A film named in the prompt, a famous-looking character, a realistic sports car, a Bumblebee-like car, or a reference frame showing one | Rewrite the design so it is clearly your own and do not attach the reference that carries it; never resend the same prompt |
| FLOW_49 (unusual activity) | Flow suspects automation | Wait 1 minute, restart FlowPilot, then `flow_recover(level='resume')` |
| PROMPT_MISMATCH | Creating or switching Flow projects while items generate | Never create kits during generation; FlowPilot retries |
| Stuck at 99% | One image hung for 30 minutes | `flow_cancel(tags=[...], forget_running=true)`, then resend it reworded |

## 10. The process, step by step (what was built for it)

1. **Analyze** each reference:
   - run `flow_analyze(video, out_dir=studies/animNN/reference)`;
   - run `study_frames.py` (in `flow-animation-skill/scripts`) for the first, middle and last frame of every shot plus motion sheets;
   - rerun at threshold 0.12 (0.08) when cuts are merged.
2. **Write the study** (`build_study.py` -> `study.json`): the art style at the top, the characters, 7-10 rules, the scenes, and one card per shot (what happens, how it was made, how I would make it, what to watch out for). It shows on the FlowPilot Studies page.
3. **Test the style** on Flow:
   - `style_refs.py` gives full-size reference frames (crop off any captions);
   - generate a close-up as text only and with references, plus a sheet;
   - `study_tests.py` puts the results on the page.
4. **Practice** with a kit (`kits/pracNN/kit.py`):
   - your own characters and story, about 45 s, 20-24 clips;
   - sheets -> frames -> end frames -> videos, reviewing every image and clip;
   - `practice_cut.py` makes a rough cut from the good seconds of each clip.
5. **FlowPilot changes made on 2026-10-23:**
   - the Studies pages (`Api/app/api/studies.py`, `Api/static/study.html`);
   - talking clips (`Api/app/mcp/kit.py` `video_prompt`): clips whose VDNA key starts with TALK (or `talk=True`) are told to speak the quoted line instead of "No speech ... nobody lip-syncs".
   - Backups are in `Api/_backup_studies`, `Api/_backup_talk_clips`.
