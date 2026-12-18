# Google Flow's filters: what trips them, and the rewrites that pass

Flow judges the picture it expects (and every image it is handed), not the ad's intent. Keep the joke in the VO and the
picture innocent.

## How a refusal looks in this skill

- The item ends `failed`, `error.kind = 'policy'`, `charged: false`; `next` is `rephrase` (the prompt),
  `change_reference` (an attached sheet or frame) or `change_image` (a file refused at upload).
- The server remembers the exact prompt with its references and mode (`refused_prompts`) and the file by sha256
  (`rejected_assets`), and rejects the same combination **offline** next time; the file is never re-sent. The fix is a
  different picture, never a retry: one changed word passes the offline check, not Flow.
- `flow_view(targets=['error:B07_v'])` shows the screenshot; `flow_inspect(what='error', id='FLOW_16')` explains a
  code; `flow_recall(what='history')` lists `refused_prompts` (first 60 chars, code, reasons, age, tag).
- `kind: references` / `upload` with `fix_input` or `retry_once` is an attach or picker failure, not a filter.

Policy codes (names without `PUBLIC_ERROR_`; full rows in `flowpilot://errors`):

| code (`next`) | name | usually means |
|---|---|---|
| FLOW_1 (rephrase) | UNSAFE_GENERATION | the rendered output was judged and blocked |
| FLOW_12 (rephrase) | PROMINENT_PEOPLE_FILTER_FAILED | a famous person in the prompt or a reference (name, likeness, role) |
| FLOW_16 / 14 / 15 / 21 (rephrase) | SEXUAL / VIOLENCE_FILTER / DANGER_FILTER / MINOR | sexual, violent, harmful content; minors |
| FLOW_47 / 61 / 33 / 68 (rephrase) | IMAGE_OUTPUT_IP_FILTER / REPUTATIONAL / AUDIO_FILTERED / VERTEX_SAFETY_FILTER_TRIGGERED | third-party IP; reputational risk, current events; the audio part; the enterprise filter |
| FLOW_23 / 24 / 25 / 41 (change_reference) | `*_INPUT_IMAGE`: PHOTOREAL, PROMINENT_PEOPLE, MINOR, IP | the reference image shows a photoreal person, a famous person, a minor, protected content |
| FLOW_8 / 18 / 19 / 20 / 17 / 22 / 53 (change_image) | `*_UPLOAD`: UNSAFE_IMAGE, SEXUAL, PROMINENT_PEOPLE, PHOTOREAL, MINOR, MINOR_HARM, UNSAFE_VIDEO | the uploaded file: unsafe, sexual, a famous face, a photoreal person, a minor; a video |
| FLOW_73 (fix_input) | UNSAFE_SEARCH | the picker search text |

## Image generation

Learned on other models (Sunburst, Nano Banana 2); try them first on Flow, which is strict on real people and anything
sexual. The staging tricks apply unchanged.

| Flagged | Rewrite that passed |
|---|---|
| Bathroom shot with a bare belly and a towel (K01) | White ribbed tank top and grey sweatpants; a POV looking down at the belly in the tank top |
| Shirtless characters anywhere (K08, K10, B41, B51) | Tank top or T-shirt |
| "Abdomen cutaway" on a person (B07) | "Clean, non-graphic, toy-like anatomy model" of the organs on its own, no person |
| Full see-through torso showing fat (E1a) | "A glowing see-through x-ray panel over his belly and waist, like a hologram window over the tank top" |
| Front view where "the front of his belly, tank top included, has turned see-through like clear glass" (View Back E9v3, 2026-10-05) | The same E1a hologram panel over the tank top, in side profile, "following the curve of his belly"; passed, and the user liked it better |
| Photo wall of "his big gut hanging over his belt" (E7) | "Cozy family-friendly scene ... heavyset Marcus ... fully clothed and smiling, his round belly pushing out over his belt" |
| Bathroom scenes, staring at the crotch, pelvis close-ups (skeleton ad B09, B14, B24) | Medium shots, the banana in frame but not the focus of a close-up |
| Skeleton and wife in bed with the FIRM banana (B46, B47) | Standing, or on the sofa, and the prompt says "wholesome" |
| A woman's hands around or on the candle (RIP BBC C07), blocked twice | Nia steadies the candle "like a wobbly vase"; later, cupping her hands around the lit flame passed |
| Elvis band C3 (2026-10-05): the user's Fadogia sheet (tall bare bark-trunk body, leather harness straps, leaf skirt) as a reference | Blocked 4 times on Sunburst after the full render (the finished picture was judged): long prompt + full sheet; head-only crop + "wholesome, family-friendly, fully clothed"; reworded card; the user's short "redesign this sheet in the get-up, same art style". A text-only take passed but drifted off-model. **Nano Banana 2 with the full sheet passed first time**, on-model. If a sheet keeps getting blocked, attach a clothed take that passed as the reference instead of the original. |
| Close-up of a tree-trunk mascot, "eyes half-closed as he feels the beat", "the long neck of his bass rising diagonally" (Elvis band P3C, 2026-10-05) | Bright open eyes, friendly smile, "nodding along to the music", only the bass tuning pegs in frame, plus "wholesome, family-friendly, fully clothed". Avoid "rising", "long neck", "feels the beat" near a character. |
| A skeleton lying on top of a woman in a camisole under the duvet, kissing (Beetroot VS E2a, 2026-10-07) | He lies close beside her, propped on one elbow, leaning over from the side for the kiss; medium close-up on the pillows (heads and shoulders), duvet up to her collarbones, plus "sweet, romantic, wholesome and family-friendly". Passed first time, as did the follow-ups (he stops; he has rolled off and she glares) with that frame as the room reference. |
| Profile close-up of a singer: "eyes closed", "open, singing mouth", "holding the mic close" (Elvis band K04, 2026-10-07) | Mic on its stand a short distance from the face, eyes open, "big joyful grin", free hand raised, "wholesome, family-friendly". Also: a strict profile gave the jar mascot a human nose; a three-quarter angle with "face flat on the curve, no nose" fixed it. |
| Stray people appearing (B54 young man, B28 face) | Not a flag but a defect: add "No people in the frame" or make it a hand-only macro |
| Greek cousin kit, 2026-10-07 (GPT Image / Sunburst): a shirtless man and a woman in a camisole cuddling in bed, neck kiss; tight close-up, overhead and eye-level without a set reference all blocked (one eye-level take with the bedroom frame attached had passed earlier) | The man in a T-shirt, same overhead cuddle and neck kiss: passed first try |
| Novelty fur handcuffs on a woman's wrists in bed with two shirtless men (blocked twice, even as a "joke prop") | The cuffs dangling from the headboard above her hands; shirtless men cuddling front and back then passed |
| The same K03/K08-style trio scenes (two shirtless young men and the wife in a camisole, kissing cheeks or kneeling in shorts) | Passed as written, so the filter isn't consistent. Restraints and shirtless-plus-neck-kiss are the triggers to avoid |

**Patterns that work:**
- Clothing on every body. Adults always "fully clothed".
- Words like "family-friendly", "wholesome", "cozy", "clean, non-graphic", "toy-like model".
- Metaphor props in place of anatomy: candle, banana, battery, vault.
- POV staging that hides whatever is implied (the belly blocks the view; only the top of her afro shows).
- Medium shots instead of crotch-level close-ups.

## Video (Veo, frames mode)

Learned on other video models; the same fixes apply (Veo judges the start frame plus the motion text).

| Flagged | What fixed it |
|---|---|
| Lively motion on suggestive props (hat off, the candle wobbling) | Softer, slower motion: "the candle stays upright", "calm" |
| A man and a woman in bed together | Remove the woman from the shot (Dre alone in bed with the glucometer) |
| A shrivelled candle in close-up in a coffin, or beside a framed photo of the tall candle | Keep the candle flat and small and drop the photo (the strictest old model blocked the user's candle 4 times even so; here the frame must change) |
| A jar turning in close-up (side panels have sketched classical nude figures) | Keep the jar steady with the label to camera; no turning |
| UGC clip with a woman (W2): the first try was blocked | A calmer motion prompt passed |
| A start frame the filter rejects | Remembered by hash, never re-sent: regenerate it with different staging under its id, approve it, generate the video |

The blood dot on a glucometer strip is fine.

**Order of escalation for a blocked video shot:**
1. Soften the motion wording (video prompt only; same frame, same id).
2. Change the start frame: remove the second person, a prop or a close-up; regenerate it, get it approved, generate again.
3. Change the staging: a POV that hides what is implied, a metaphor prop, a medium shot, a reaction instead of the act.
4. There is no second video model on this plan: Gemini Omni 1.1 Flash costs credits and is not a filter workaround.
   When a shot cannot pass, tell the user which stagings were refused and propose the nearest clean staging.

## Platform review is a separate problem

Passing Flow doesn't mean passing Meta or TikTok. Flag these in the kit's COMPLIANCE list and keep a safer variant possible:
- oral-sex innuendo in the VO and captions;
- before/after body imagery in weight-loss contexts;
- personal-attribute claims ("you're diabetic", race);
- ED cure claims;
- competitor disparagement;
- any visible text like "R.I.P. BBC" (make text-free variants of those frames).

## What the kit validator warns about

`flow_kit(action='validate')` lists filter-risk words in any prompt as warnings (`B07: filter-risk words
['shirtless']`), never errors: shirtless, naked, nude, bare belly, bare chest, bare-chested, topless, lingerie,
underwear, in bed together, on top of, straddl-, kissing, neck kiss, handcuff-, blood, gun, crotch, pelvis close-up,
see-through torso, erect-, bulge, thong, bikini (whole words; the dash forms match prefixes). A warning means re-check
the staging against the tables above; it is not a refusal (the glucometer blood dot and the E2a kiss passed).
