# Phase 2: redesigning the ad for the new script

## Contents
1. Inputs to collect
2. Slice the script
3. Map every slice to shots
4. Cast, props and sheets
5. Metaphor bank
6. The accuracy pass
7. Staging adult themes cleanly
8. Framing rules (4:5 safe area)
9. UGC realism direction
10. Continuity
11. Compliance flags
12. Extra scenes for specific lines
13. Extra hooks
14. Client revision notes
15. IDs and names

---

## 1. Inputs to collect

Most of these come with the first message; look before asking.
- The reference video path.
- The new script, usually 3–5 hooks plus one body, with the product named.
- Product references: the user's jar photo or render, packshots from primal-storm.com, and competitor bottle photos when there's a comparison.
- The style instruction: "exact same art and animation style", "improve on the overall look", "same claymation style", or "indistinguishable from real footage".
- The target models and settings, if given; otherwise the kit defaults (SKILL.md).
- Special staging or framing notes (4:5 safe area, how a gag is staged), and the audience age.
- Existing designed assets: archive zips, supplied sheets, earlier kits. These override anything you'd design yourself; they go into `<kit>/assets/` as sheet `source=`.

## 2. Slice the script

- Split the body into its sentences, then into VO slices of 2–8 words; each slice is one Flow clip (own start frame and video). A fast ad changes the picture every 1–2.5 s.
- Cut length from the speaking rate: `max(1.2, words / 2.8 + 0.2)` s. Shots over about 3 s become two framings (a push-in, then a closer reframe), each its own clip.
- The clip is 4, 6 or 8 s, the shortest that covers the cut length + 0.3 s (up to 9 words 4 s, 10–15 words 6 s, more 8 s). A 2–8-word slice gives 1.2–3 s of usable picture in a 4 s clip; the editor trims. `seconds=` overrides.
- The slices must rebuild the script word for word; `flow_kit(action='validate')` asserts it for hooks and `BODY_MAP` groups (whitespace aside, punctuation included). Every body clip sits in a hook or in `BODY_MAP` unless its `vo` is parenthesised.
- **Hooks:** each hook gets its own opener clip(s), then joins shared clips or the body at B01.
  - Reuse one clip across hooks when the lines share a beat. In View Back, K04, the POV belly gag, served hooks 2, 3 and 5. Each hook carries its slice in `HOOKS`; the shared clip's own `vo` must be a parenthesised placeholder like `"(shared POV: the belly blocks the view)"` when the hooks' slices differ (`validate` refuses a clip whose `vo` equals only one of its slices; then set `seconds=` yourself).
  - Each hook is 4–9 s; `validate` warns outside.

## 3. Map every slice to shots

- **Literal first.** Show the noun or verb the VO is saying, the way the reference does: "cutting carbs" is a plate of lettuce, "10,000 steps" is a power-walk with a smartwatch, "endocrinologist" is the doctor turning a tablet diagram toward him.
- **Borrow the reference beat.** Where a new line parallels a reference line, reuse the reference's visual idea and composition, upgraded. Examples: the mirror X-ray, the supplement-aisle despair, the ingredient triptych, the white flash into the product.
- **Rotate registers** like the reference (story → medical → product → story), and never stay in one for more than about 3 shots.
- **Every claim gets a picture of its mechanism:** an insulin key in a rusted lock, nitric oxide widening a vessel, SHBG chains releasing testosterone. The voice carries the words; the picture proves them.
- **The payoff mirrors the hook.** End on the same POV or composition as the opener, now resolved.
- Record every clip as one `clip(...)`: `id`, the `vo` slice, `reg`; `refs` (CAST and `F_` keys, in Image order) and `dna` (camera, then style block); the `start` frame with `{KEY}` placeholders; the `video` action and `sound`; optional `end`, `vdna`, `seconds`, `realistic`, `section="extra"`; a `note` for anything reused, risky or flagged.

## 4. Cast, props and sheets

- Keep the cast small, with one sheet per look (`SHEETS`) and a `CAST` key each:
  - the hero, with before and after sheets (the after is made from the approved before, `attach=["C1"]`);
  - a partner with night and day looks (main look on the sheet, the other named per scene);
  - an expert (doctor);
  - a narrator if the reference has one;
  - prop sheets for story props that change state (banana states TINY/LIMP/SOFT/HALF-FIRM/FIRM/GOLDEN, the candle, the crown), each with its own `prompt=`;
  - the product sheet.
- **Step 0 is always the product sheet.** `S0`, `kind="product"`, `source=` the user's real photo or render (absolute path): front view, three-quarter view and a capsule on a seamless background. Copy every label detail exactly into the prompt. Every product shot attaches it (its CAST key in `refs`).
- **Identity tags** are the CAST entries (`name`, `sheet`, `long`): `long` = `Marcus from Image {n} (52-year-old Black man, heavyset, big hard round belly over his waistband, short salt-and-pepper hair, full salt-and-pepper beard, warm brown skin, tired kind eyes)`. Write `{MARCUS}`; the server uses the long tag on the first mention only, then the plain `name` (there is no separate short tag).
- **"After" bodies stay realistic:** about 30 lb lighter, a flatter stomach, a belt buckle visible, and not a bodybuilder.
- **Progress devices** carry the story visibly, and every prompt names the current state:
  - a crown that is tarnished and crooked in the low state, polished and upright when restored;
  - banana states;
  - the candle (wilted until "Resurrect");
  - the belly halfway between the two sheets, written out by hand in the two clips that need it (no `{MID}` placeholder);
  - week labels.

## 5. Metaphor bank

These have been used and approved; reuse or riff on them.
- **Erection or "manhood":**
  - a black candle (tall and lit → wilted, shrivelled, melted; lying in a casket at the funeral home);
  - a banana at a skeleton's pelvis;
  - a D battery shrinking to a C battery ("from a D to a C");
  - a candle stub measured with a tape measure at about 2 inches.
- **Diabetes, sugar:**
  - a glucometer with a strip and a blood dot reading 210 (or 187 → 118 mg/dL over time);
  - sugar cubes;
  - a sugar-cube python strangling the candle ("diabetes choked your BBC");
  - a sugar-crystal brute (dropped by the user, so keep it optional).
- **Insulin resistance:** a bent golden insulin key that can't turn a rusted cell lock while sugar cubes pile up. It reverses later: the key turns and the door opens.
- **Visceral fat:**
  - buttery-yellow fat wrapped around the organs in a glossy toy-like anatomy model;
  - a fat cell as a bunker stuffed with cans and sacks, door padlocked ("storing fat like it's preparing for the apocalypse");
  - a roll-up door on the belly ("walking storage unit").
- **Testosterone:**
  - golden orbs locked in a chained vault ("locked away and useless");
  - SHBG grey claws releasing golden molecules;
  - hormone cells relighting one by one.
- **Circulation:** red cells bunched in a narrow vessel, then a nitric-oxide glow widening it; "pipes" opening.
- **Cortisol:** spiky red particles from the adrenal glands on top of the kidneys, calmed by a golden glow.
- **Tried everything:**
  - an overstuffed supplement cabinet that avalanches;
  - an endless supplement aisle;
  - bottles in the trash;
  - pop-up ad windows swarming his phone or TV ("a million supplements all claiming...").
- **Results:**
  - a belt pulled one notch tighter;
  - a tape measure;
  - an old photo versus the mirror;
  - a gap appearing between belly and table edge;
  - family photos on the hallway wall;
  - a Day 1 → Week 12 grid;
  - the doctor follow-up with a glucose chart trending down.

## 6. The accuracy pass

The user wants it "more correct and accurate where possible". Check (fixes go into `IMPROVEMENTS`):
- **Anatomy:** visceral fat sits inside the abdomen around the intestines, liver and stomach, and pushes the wall out. Subcutaneous fat is the pinchable layer. Cortisol comes from the adrenals, on top of the kidneys.
- **Mechanisms:**
  - insulin resistance means cells can't take up glucose, so it piles up in the blood and gets stored as fat;
  - visceral fat releases inflammatory signals that worsen resistance (the vicious cycle);
  - SHBG binds testosterone, and free T is the usable part;
  - nitric oxide relaxes and widens vessels.
- **Ingredients:** show the plant part actually used, spelled correctly.
  - *Eurycoma longifolia* (Tongkat Ali): root.
  - *Fadogia agrestis*: stem, a savanna shrub.
  - *Panax ginseng*: root; five-leaflet leaves, red berries.
  - Beetroot (*Beta vulgaris*): root.
  - Piperine: from black pepper fruit (*Piper nigrum*, peppercorns).
- **Numbers and units:** US glucose in mg/dL. 187 is a realistic high reading and 118 a better one; 210 is used for the hooks. Medication is a generic, unbranded metformin bottle.
- **Product role:** it sits alongside diabetes care and never replaces it. Show the jar next to the metformin, not instead of it.
- **Script inconsistencies:** flag them briefly with a fix. Examples: "five ingredients" with only four named; "two weeks later" against "not overnight"; "tub" when the product is a bottle.

## 7. Staging adult themes cleanly

The pictures stay non-explicit and the VO carries the joke. Two reasons: Flow's filter blocks literal imagery (`refusals.md`), and ad review checks the picture.
- **"BJ" hooks (the user's exact staging):**
  - first-person POV looking down past his big belly;
  - his wife kneels on the floor with her head leaned into his torso, and only the top of her afro shows past the belly;
  - in video, her head moves slowly and steadily forward and back, not fast;
  - his POV moves around, leaning left, right and forward, but can't see past his own belly.
- **Payoff:** the same POV with a flat stomach. In View Back's B57, she slides both hands from his belly down to the jeans waistband, looks seductive and winks at the end.
- **Banana and candle states** use plain, non-graphic verbs: droops, straightens, stands upright, glows, wilts, melts.
- **Bodies:** tank tops and T-shirts, never shirtless or bare-bellied in bathrooms. Couples are clothed. Where a pairing gets flagged, use sofas or standing shots instead of beds (see `refusals.md`).
- **Reactions do the work:** her unimpressed raised eyebrow, his mortified face, a lamp clicking off.

## 8. Framing rules (4:5 safe area)

When the user says the characters must stay in the central 4:5 area, the 9:16 frame will also be centre-cropped to 4:5. That crop keeps only the middle ~70% of the height and cuts 14.8% at the top and bottom. Set `FORMAT["safe_45"] = True`: the server appends `DNA["SAFE"]` to every start frame from the first prompt on:
- **Group or seated shots (`DNA["SAFE"]`):** "Composition: this 9:16 frame will also be shown centre-cropped to 4:5, so only the middle two-thirds of its height counts. Pull the camera back far enough that every character fits completely inside that middle band: the top of each head sits at least a fifth of the frame height below the top edge, with plain wall or ceiling above it, and the bottom fifth of the frame holds only floor, bedding or furniture."
- **Solo standing figures** needed the strongest wording (`DNA["SAFE_SOLO"]`, via `dna=`; full text in `prompts.md` §3): a wide full-length shot from across the room, each whole body spanning only the middle half of the frame's height, empty wall and ceiling above, open floor below.
- **Video** (in every `VDNA` tail): "gentle camera moves that keep every character and product inside the central 4:5 area, never pushing a head or a label toward the top or bottom edge."
- **Checking:** `flow_view(targets=[...], crop='4:5')` shows the 4:5 crops.

## 9. UGC realism direction

Use this for offer and testimonial ads that must be "indistinguishable from real videos".
- Every image prompt includes the REALISM block from `prompts.md` §8 (`image_model="Nano Banana 2.1"`, `vdna="VID_REAL"` for the video).
- Use a different person and place per clip (mixed ages and ethnicities, about 1 in 4 women) and a range of camera situations: mirror selfie, POV, a friend filming, a phone propped on the counter. Nobody recurs, so no character sheets.
- **The whole package is in every clip:** the Primal Storm jar AND the free FlowRevive bottle, plus the ebook cover on a phone screen wherever the camera isn't that phone. The user stressed: "thats the whole point that people will be receiving the whole package".
- **True product sizes:** the Primal Storm jar is 1.41× as tall as wide; FlowRevive is 1.58×, about the jar's height and 0.92× its width. A size-chart reference image fixed oversized FlowRevive renders (a product sheet). Edits don't change object sizes, so redraw instead.
- **Mirror selfies:** these render label text backwards. Keep text small or turned from the mirror.
- **Overlays** (offer header pills, badges, price cards) are made separately for the edit, not in the generated frames.

## 10. Continuity

- When a new shot happens in a set that already exists, attach the approved frame of that set as a continuity reference: `CONT = {"F_B05": "B05"}` and `refs=[..., "F_B05"]`. The server attaches it and writes the continuity sentence; add yourself: "keep the room, furniture, colors and lighting exactly, but use the new composition described here".
- The frame waits (`blocked`) until B05 is approved.
- If a source frame is redone, its dependants must be redone too.
- One bedroom, one kitchen and so on per character. Each set's look is decided by its first approved frame.
- Wardrobe: the sheet sets the face and body. Outfits can change per scene, but name them explicitly every time.

## 11. Compliance flags

List these in the kit's `COMPLIANCE`, briefly, and keep working.
- **Meta's personal-attributes rule:** second-person lines asserting a health condition or race ("you're diabetic", "Black men hit the hardest", "your penis is shrinking").
- **Weight-loss ads:** before/after images, unrealistic timelines and results. Keep a cut without them. In the past these were splits, week grids, before/after cuts, and a small before/after inside a pop-up ad.
- **ED and treatment claims** ("heal", "restored", "opening the pipes") invite FTC exposure. A softer VO can run over the same pictures.
- **Naming a competitor** with negative claims (Lanham Act or defamation; trademark risk from showing the label).
- **"Clinically dosed" or "real clinical doses"** needs substantiation; "works alongside your metformin" reads as drug-interaction advice.
- **Real logos and leagues** (UFC, ESPN, sponsors) must be removed from references; regenerate without them.

## 12. Extra scenes for specific lines

When the user says "I need more scenes for these lines; I've already used every scene you designed for them":
1. Find each line in `BODY`, and note which clips cover it (`BODY_MAP`) and the clips on either side.
2. Design new scenes that are accurate to that exact line, not just the topic, and that cut well next to the existing shots.
   - Prefer the existing sets and cast, attaching those set frames as continuity references (`CONT` and `F_` refs).
   - Add one or two fresh mechanism or metaphor ideas.
   - A line that is central or long can get two scenes (E1a, E1b).
3. Append one `clip(...)` per scene after the end card: id `E1a`, `E2`, ..., `section="extra"`, the line's words in `vo`, a `note` with the line and the clip it follows; no `BODY_MAP` entry.
4. `validate`, then `flow_generate(kit, stage='frame', ids=['E1a', 'E2'])`, review, then the videos. Each extra scene is its own 4–8 s clip, never grouped.
5. No separate module or files; the page lists them under "Other body clips".

## 13. Extra hooks

"Come up with clips that will have maximum hook potential and follow the copy":
- Add the hook line to `HOOK_LINES`, its slices to `HOOKS`, with new opener clips (`N1A`, `N1B`, ...).
- Two shots per hook line, cut on the phrase.
- The first frame must stop the scroll by itself: a striking prop, a funny or shocking composition, a direct gaze.
- Reuse the shipped cast and props from the user's designed images (an archive zip). Keep any idea the user liked from an earlier pass, and replace what they rejected.
- Extra hooks replace the opener shots and then cut into the same body.

## 14. Client revision notes

Typically a Frame.io review link with timestamped comments.
1. Read the notes (`WebFetch` on the share page, or the user pastes them). The player may not stream, so ask for screenshots of each clip if you can't see them.
2. Find each comment's clip id from its timestamp and the clip order.
3. Work per clip:
   - rewrite the start prompt with the change (same references, the original sentences otherwise; Flow has no edit pass) and show both takes.
   - add an end frame when the note describes a transformation (a tall candle that melts): `end="..."`, the end state only. The server builds it from the approved start frame, never from an intermediate picture.
   - if a revised frame still needs work, rewrite once more with everything combined; never chain changes through intermediate pictures.
   - `flow_generate(kit, stage, ids=[...])`; videos: Veo 3.1 Lite [Lower Priority], frames mode (start, or start + end), 4/6/8 s.
4. Originals stay as earlier attempts under the same id; `flow_kit(action='collect')` delivers one file per clip. Note which comments are edit fixes, so no generation is needed for them.

## 15. IDs and names

- **Ids:** sheets `S0` (product), `C1…` (characters), `P1…` (props); hooks `K01…`; body `B01…`; extras `E1a…`; extra hooks `N1A…`. No video ids: the video of `B07` is the tag `B07_v`, its end frame `B07_end`.
- **No upload names.** The server attaches outputs by media id; the user's own files live in `<kit>/assets/` and are referenced by absolute path.
- **Versions** are attempts under the same id, never `B07v2`: the page shows the latest take large and older ones small. Nothing is deleted or moved.
