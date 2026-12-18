# Phase 3: writing the kit (prompts)

## Contents
1. Principles
2. The kit file: what you write, what the server adds
3. Style DNA blocks
4. Character, prop and product sheets (16:9)
5. Start frames (9:16)
6. Video motion prompts (Veo, frames mode)
7. End frames
8. UGC realism blocks and the realistic clip
9. Redos (there are no edits on Flow)
10. Pre-flight checklist

Everything is written once into `kit.py` (copy `assets/kit_template/kit.py`; its comments document every block).
`flow_kit(action='validate')` checks it; `flow_kit(action='render', ids=[...])` shows the exact text the server sends.

---

## 1. Principles

- **Describe what the camera sees, concretely.** Name the set, the time of day and light, who is where, what they wear,
  the exact action pose, and the props with their state. Image models follow literal descriptions, not story intent.
- **One frame, one moment.** A start frame is the first frame of a moving shot, so pose characters at the start of the
  action ("has just opened the cabinet; a few bottles are starting to topple").
- **References by index, in refs order.** `refs=["MAYA", "LEO", "JAR"]` makes Maya Image 1, Leo Image 2, the jar
  Image 3. `{MAYA}` expands to her long identity tag with that number on first mention and to her name afterwards.
- **Text:** every DNA block ends with "No captions, subtitles, watermarks or extra text". When text must appear
  (labels, a meter reading, a panel label), spell it out exactly in quotes and allow nothing else. Numbers on screens:
  `'187 mg/dL'`.
- **Video prompts describe motion in order:** what moves first, then next, then how it ends, then the camera. A 4 s
  clip holds one clear beat (two or three small actions), not a mini-story; 6 or 8 s hold two beats.
- **Voice-over ads:** characters don't speak. The server appends "No speech, no music, nobody lip-syncs"; keep "his
  mouth stays closed" in the motion text when a face is close.
- **Keep identity:** the frames carry it. The CHAR video DNA says "keep the character designs, no face morphing, no
  extra people"; the frame's sheets are attached by the server.
- **Products in motion:** steady, label to camera, "The label stays sharp and unchanged", "nothing appears or disappears".
- **Unique wording per prompt.** The server rejects two clips that render to the same text; Flow's tracking matches
  by prompt too.

## 2. The kit file: what you write, what the server adds

| You write | The server adds |
|---|---|
| `start="..."` with `{KEY}` placeholders | "Use the attached reference images..." preamble, "Image n is my approved B03 frame..." continuity lines, the numbered identity tags, the DNA blocks (`dna=[...]`), the SAFE block when `FORMAT["safe_45"]` |
| `video="..."` motion with plain names or `{KEY}` | "Sound: <sound>. No speech, no music, nobody lip-syncs." and the `VDNA` tail (`vdna=` or CHAR) |
| `end="..."` (the end state only) | "Image 1 is the start frame of this exact shot: keep the same set, camera... Change only what follows:" and the DNA |
| a sheet's `card`, `pose`, `expr`, `body` | `SHEET_HEAD` filled in, the card as quoted uppercase lines, `DNA["SHEET"]` |
| `seconds=` (optional) | 4 / 6 / 8 from the VO length when omitted |
| `refs=[...]` | the approved sheet images and continuity frames, attached in that order |

Placeholders: `{MB}` (cast key), `{#MB}` ("Image n" only), `{F_B03}` ("Image n" of the approved B03 frame; `CONT`
maps `F_B03` to `B03`). In video text a cast placeholder becomes the plain name; `{F_...}` is not allowed there (frames
mode attaches only the start frame), so describe the set in words.

Clip fields: `id`, `vo`, `reg`, `refs`, `dna`, `start`, `video`, `sound`, optional `end`, `vdna`, `seconds`,
`aspect`, `image_model`, `model`, `realistic`, `quantity`, `section`, `note`.

## 3. Style DNA blocks

Write one block per look in `DNA` and append it to every clip in that look through `dna=[camera, style]`. These are
real blocks that worked; adapt the words to the reference's style.

**Pixar 3D:**
> Style: a stylized 3D animated character still from a premium Pixar/Disney feature film (in the spirit of Up, The
> Incredibles, Inside Out or Elemental), clearly an animated cartoon and not photorealistic: simplified, rounded,
> appealing shapes, big expressive eyes with large irises, stubble and hair sculpted in soft simplified clumps; warm
> cinematic lighting with soft golden window light and practical lamps, gentle bloom, shallow depth of field, cozy
> detailed suburban interiors, rich warm color grade, clean noise-free render with smooth surfaces. Vertical 9:16. No
> captions, subtitles, watermarks or extra text.

(Heavyset or older men drift photoreal with words like "detailed skin" or "finely detailed stubble"; the wording above
keeps them cartoon. Compare every sheet against a reference frame before moving on.)

**Hip-hop caricature:**
> Style: premium stylized 3D CGI animation still, hip-hop caricature character design rendered at Pixar/DreamWorks
> quality: oversized heads (about a quarter to a third of body height), exaggerated but appealing features, big glossy
> expressive eyes, full lips, broad noses; hyper-detailed physically based materials with skin pores and subsurface
> scattering on warm brown skin, individual fur and fabric fibers, glossy gold jewelry with sharp specular highlights;
> moody cinematic low-key lighting with colored practical lights and a strong rim light; shallow depth of field, rich
> contrast, clean noise-free render. Vertical 9:16. No captions, subtitles, watermarks or extra text.

**Lens and look modifiers (camera keys in DNA):**
- WIDE: "Camera: wide shot, 24mm lens, eye level." MEDSHOT: "Camera: medium shot, 35mm lens." CLOSE: "Camera: close-up,
  85mm lens, shallow depth of field." POV: "Camera: first-person point of view from his own eyes, looking straight
  down his body, slight wide angle."
- FISHEYE: "Lens: ultra-wide 180-degree fisheye, strong barrel distortion, subject close to the lens, round black
  circular vignette around the frame edges, 1990s hip-hop music-video look."
- VHS: "Look: worn early-2000s VHS home-video footage, soft focus, color bleed, horizontal scanlines, slight chromatic
  aberration and tracking noise."

**Medical and abstract registers (match them to the main style):**
- MED: "Pixar-quality 3D medical animation still: stylized but anatomically correct organs with soft glossy surfaces,
  warm coral-pink tissue, buttery-yellow fat, clean readable shapes, soft volumetric light..."
- MICRO: "Pixar-quality 3D microscopic animation still: glossy stylized cells and molecules with clean readable shapes,
  soft inner glow, volumetric light and floating particles..."
- XRAY: "translucent glassy blue human body with clearly modeled glowing organs inside, soft volumetric glow on a dark
  background."
- VESSEL: "cinematic 3D medical animation inside a blood vessel, glossy deep-red tunnel walls, floating red blood
  cells, volumetric light shafts..."
- PRODUCT: "photoreal premium product shot that matches a Pixar-style 3D ad: warm morning window light, soft shadows,
  shallow depth of field, crisp label detail."

**Sheet DNA (`DNA["SHEET"]`):** the same style plus "Clean studio lighting with a soft rim light. Landscape 16:9."

**SAFE (4:5 feeds; `FORMAT["safe_45"] = True` appends `DNA["SAFE"]` to every frame):** group or seated shots: "Composition:
this 9:16 frame will also be shown centre-cropped to 4:5, so only the middle two-thirds of its height counts. Pull the
camera back far enough that every character fits completely inside that middle band: the top of each head sits at least
a fifth of the frame height below the top edge, with plain wall or ceiling above it, and the bottom fifth of the frame
holds only floor, bedding or furniture." Solo standing figures need the stronger wording: "Wide full-length shot from
across the room. Every character is small in the frame: each whole body, head to feet, spans only the middle half of
the frame's height. The top quarter of the frame is empty wall and ceiling above the heads, and the bottom quarter is
open floor in front of the feet."

**Grain:** never ask for "film grain", "grain", "noise", "gritty" or "texture overlay"; describe clean, smooth
surfaces. Intended phone noise in UGC prompts is a different case and stays.

**Video DNA (`VDNA`):**
- CHAR (default): "Keep the exact Pixar-style look, character designs, lighting and composition of the first frame.
  Natural, expressive character animation; gentle cinematic camera. His mouth stays closed. No captions or on-screen
  text, no extra characters, no face morphing. 9:16."
- MED: "Keep the exact look of the first frame. Smooth, soft, continuous Pixar-style medical animation; no labels, no text. 9:16."
- PROD: "Keep the exact look of the first frame. The product stays steady with the label facing the camera; the label
  stays sharp and unchanged; nothing appears or disappears. No captions or on-screen text. 9:16."

## 4. Character, prop and product sheets (16:9)

**The required character-sheet layout (user rule, 2026-10-05).** The structure is fixed; the render style, outfit and
look come from the project's DNA and the character description.

- Landscape 16:9 on a seamless dark charcoal studio background with a soft vignette and soft even studio light.
- Left column (about the left quarter): a large close-up from the head to mid-chest, slightly turned, with a
  characteristic expression and friendly gesture, fading softly into the background; below it the name in large bold
  white uppercase letters with wide letter spacing, a thin light divider with a small star, then the character card
  in small clean uppercase sans-serif: AGE, OCCUPATION, HOMETOWN, PERSONALITY, LOVES, FEARS (non-humans: ROLE, POWER,
  WEAKNESS).
- Rest of the frame: a four-view full-body turnaround (front, three-quarter, back, right side profile), evenly spaced,
  same scale, one baseline, relaxed neutral pose, feet visible, identical face/hair/outfit in every view.

In the kit: `SHEET_HEAD` is the template (copy it from the example); each sheet gives `card_name`, `pose` (the
close-up's gesture), `expr` (its expression), `card` (label/value pairs, 2-5 words each), `body` ("Character, NAME:
age, build and height; skin; hair; face details; distinctive marks. Outfit: ...") and the server appends `DNA["SHEET"]`.

- **Two outfits** (a wife's night and day looks): one sheet per look, or the main look on the sheet and the other
  outfit named in every scene prompt; identity comes from the face.
- **After-sheet from an approved before:** `attach=["C1"]` and a body that starts "Image 1 is Marcus's approved
  character sheet: keep his face, beard, hair, skin tone and height identical, and the same sheet layout. Character,
  MARCUS AFTER: the same man about 30 pounds lighter... a realistic healthy 52-year-old, not a bodybuilder." The plan
  waits for C1 to be approved before it generates C2.
- **Product sheet (S0)**, `kind="product"`, built from the user's photo (`source="<absolute path>"`, uploaded once):
  > Image 1 is our Primal Storm supplement jar. Make a clean photoreal product reference sheet on a seamless light-grey
  > studio background with soft even light: on the left the jar in straight front view, on the right the same jar in
  > three-quarter view, and between them one glossy black two-piece capsule lying on its side. Keep every label detail
  > identical to Image 1: ... 'PRIMAL' in bold white, 'STORM' in bold orange, '90 CAPSULES' in bold white. Do not invent
  > or change any text. Landscape 16:9.
- **Redesigning the user's existing characters (new get-up):** `source=` their sheet, keep the prompt short: "Image 1 is
  the character sheet of NAME. Redesign this same character sheet with him dressed as ..., keeping exactly the same art
  style, render quality, character design, sheet layout and background as Image 1", then the new get-up and the card.
- **Creatures and mascots** are characters: the standard layout with a fitting card. **Props** that change state use a
  states row instead (banana TINY -> GOLDEN, candle tall -> melted): give the sheet its own `prompt=`.
- **Style locks:** when matching a reference look, add 1-2 caption-free reference frames (`source=[...]`) and say
  "match the render style, materials and lighting of Images 1-2; do not copy their characters".

## 5. Start frames (9:16)

What the server sends for a clip with `refs=["LEO", "F_B05"]`:

```
Use the attached reference images for exact character and product design.        <- any cast ref
Image 2 is my approved B05 frame: keep the same set, design and camera angle.   <- each F_ ref, by position
<your start text, {LEO} -> "Leo from Image 1 (...)">
<dna blocks in order: camera, then style>                                         <- + SAFE when FORMAT.safe_45
```

Write the scene as: place + light, who with their outfit, pose and expression, props with their states, background.
Real example (View Back E3, refs `["MB", "F_B07"]`):
> Evening: {MB}, in a grey T-shirt, has just opened a tall kitchen cabinet crammed floor to ceiling with dozens of
> half-used supplement bottles and tubs he has tried over the years, all mismatched made-up brands with dusty lids
> and faded labels; a few bottles are starting to topple off the shelf edge toward him, and his face shows weary,
> knowing skepticism.

Notes:
- **Perspective-safe staging.** Bed scenes: a straight overhead top-down shot, or a tight face close-up with the
  background out of focus. Rooms: "correct, natural room perspective: straight vertical walls, level floor". Driving:
  a hood-mounted camera, or "the road runs straight toward a vanishing point at the center of the windshield". A
  continuity reference with a bad angle passes the error on; regenerate the set reference first.
- **Follow-up shots from a set reference:** lock the camera: "Keep exactly the same camera position, height, angle and
  lens as Image 2, so the headboard, print, lamp and nightstand appear in the same places" and say who is on which
  side. When a new angle is really needed, describe the set in words and attach only the character sheets.
- **Competitor products:** made-up brands with faded labels, or the user's photo when a comparison is intended.
- **Split screens, triptychs and grids:** describe each panel in order, "thin dividing lines", allow only the panel
  labels you spell out.
- **Product label in every front-facing shot:** spell every label line in order and frame down past the last line;
  tight crops and 60° three-quarters lose words; stay within 30°.
- **Phone or app screens:** list every visible word in quotes and add "The only readable words anywhere in the image are
  exactly these"; draw fine print as "rows of very thin pale-grey lines, far too small to read". Put every screen change
  on a hard cut (one frame per screen state).
- **Mood words give objects faces** ("glowing smugly" grew a face on a capsule): describe light and state only and add
  "it stays a plain, faceless capsule with no face, eyes or mouth".
- **Stray people:** add "No people in the frame" or make it a hand-only macro.

## 6. Video motion prompts (Veo, frames mode)

The start frame carries the look; the prompt carries the motion. What the server sends:

```
<your video text with plain names>  Sound: <sound>. No speech, no music, nobody lip-syncs.  <VDNA tail>
```

- One beat per 4 s: "Leo's eyelids droop and his head slips off his hand; he jolts upright, blinks hard and stares
  at the untouched coffee. Slow push-in."
- Two beats for 6-8 s, in order, ending with the camera move. Keep products steady; "The label stays sharp and unchanged."
- POV staging: "First-person view: he leans left and right trying to see past his own belly, but it hides
  everything below; he sucks it in for a second, it doesn't help, and he lets it out with a sigh. Slight handheld drift."
- Split screens: "both halves animate at the same time ... the labels stay fixed and unchanged. Static camera."
- `sound=` is foley only ("bathroom echo, a long exhale"); native audio is on, the VO is added in the edit.
- Seconds come from the VO slice (`max(1.2, words/2.8 + 0.2) + 0.3` -> 4, 6 or 8); set `seconds=` only to override.

## 7. End frames

`end="..."` on a clip adds an `end` stage item: Image 1 = the approved start frame (same set, camera, lighting,
characters), the cast sheets after it, then the clip's continuity frames (`F_` refs, so `{F_B03}` works in end text
too), and your text describes **only the end state**: "The same frame a moment later:
the last line of the to-do list is ticked, Leo leans back with his hands clasped behind his head and a satisfied grin,
and the clock reads three." The video then runs start -> end. Use it for transformations the editor cannot cut
around; most clips need no end frame.

## 8. UGC realism blocks and the realistic clip

**Image (REALISM), appended to every UGC frame through DNA:**
> It must look like a real, unedited frame from a casual vertical video someone shot on their iPhone, not a photoshoot
> and not cinematic. Ordinary available light exactly as it is in that place, with the phone's auto exposure: slightly
> blown-out windows or sky, slightly muddy shadows, white balance a little off. Typical phone-camera look: deep depth
> of field with only slight natural background softness, default smartphone sharpening and HDR, faint digital noise and
> compression. Imperfect handheld framing, tilted a few degrees, nothing perfectly centered or symmetrical. Real,
> unretouched people: natural skin texture with pores, wrinkles, blemishes, uneven skin tone and stray hairs, everyday
> clothes with creases. A normal lived-in background with everyday clutter. No color grading, no studio or rim lighting,
> no dramatic contrast, no glossy advertising look, no beauty filter, no film look.

**Video (VID_REAL) as a VDNA key:**
> Raw, unedited vertical iPhone footage that looks like a real customer filmed it: real-time natural movement, no slow
> motion, no cinematic camera moves, no zooms, no color grading, natural available light with the phone's auto
> exposure and slight compression. Keep the people, room and lighting exactly as in the first frame. Natural body
> language with small unplanned movements, blinks and breathing; nobody talks. The product keeps its exact label,
> sharp and steady, with no morphing, warping or new text. Hands stay natural with five fingers.

- UGC frames use `image_model="Nano Banana 2.1"`; state the camera situation in each clip ("filmed handheld by his
  wife from the other end of the couch", "a phone propped on the counter", "arm's-length front-camera selfie").
- **The realistic clip** the user asks for: `realistic=True` (Gemini Omni 1.1 Flash x1, credits, `allow_paid=true`).
  Everything else stays on Veo Lite [Lower Priority].
- Mirror selfies render label text backwards: keep text small or turned away from the mirror.
- Overlays (offer header pills, badges, price cards) are made in the edit, not in the generated frames.

## 9. Redos (there are no edits on Flow)

- A redo is a **fresh generation** of the same id: the same references, the prompt rewritten with the user's note.
  Give it new wording, keep the id; the server files it as the next attempt.
- To keep a set or a composition, attach the approved frame as a **continuity reference** (`F_<clip>`) and describe
  the new composition ("keep the room, furniture, colors and lighting exactly, but use the new composition described
  here"). That is a fresh generation, not an edit.
- "Generate from scratch": attach no set frame, only the character sheets, and describe the set in words.
- Label or text fixes: regenerate with the text spelled out exactly and the product sheet attached; never try to
  "change only the label" on Flow.

## 10. Pre-flight checklist

`flow_kit(action='validate')` checks the script rebuild, the references, the DNA keys, prompt uniqueness and length,
filter-risk words and the no-text clause. Before you run it, check by eye:
- the attachments match the Image numbers in each prompt (refs order);
- every look has its DNA, every clip its camera block, every UGC clip the REALISM block, SAFE when 4:5 matters;
- characters have their long tag on first mention (`{KEY}`); props state their current state;
- products: the product sheet is in `refs`, the label is spelled out, the product is steady in video;
- wording avoids the known filter triggers (`refusals.md`);
- sheets 16:9, frames 9:16, seconds reasonable (`validate` warns).
