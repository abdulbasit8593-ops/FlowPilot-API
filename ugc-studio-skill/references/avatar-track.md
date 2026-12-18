# The avatar track: kit, frames, masters, lines, checks

## What the first run of DCT #1356 taught (why these rules exist)

The first takes smiled at the end and sounded energetic while the reference narrator is disturbed and sad. Causes:
Frame A smiled broadly (a video continues the face of its start frame); the master asked for a "confident" voice that
"punches the important words" with "relevant gestures"; the lead-ins were urgent ("Listen to me now."); clips with spare
seconds after the last word invite a smile or nod. Frame A also looked plastic (smooth skin, portrait-mode background),
and the bottle prompt said "Image 1" instead of naming the pictures. The user then restarted the ad from scratch.

## Frames (images are free; 4 takes each, the user picks)

- Faces first: one simple close-up (`Face`) to judge the skin and fix the identity; then one frame per position of the
  reference, each written as an edit of the frame before ("The woman in @A1 has sat down in the white rocking chair
  that stands behind her ... The chair stays where it is ... and faces the same way.").
  Hands-free frames `A1, A2...`, frames holding the product `B1...`.
- Image prompts start with "Photorealistic image." and stay minimal: who, what, where.
- Real skin: say the age and "Real skin with visible pores, fine wrinkles and age spots, no
  makeup". A portrait-mode blurred background is an AI tell for a phone video: describe the place; keep "Soft out of
  focus background" for close-ups.
- A selfie: "She holds the phone at arm's length in her right hand: her right arm reaches toward the camera at the
  bottom left, the phone itself is not visible. Her left hand is raised in front of her chest as she talks."
- Speaking frames show the teeth and a hand ("She is mid-sentence and not smiling, her teeth visible"), never an
  expression adjective. Never pick a smiling frame for a serious section.
- Age: the client's brief said 52, the plan's Frame A came out 62 and the user approved it and asked for 60+ - so on
  DCT #1356 the user's approval overrode the brief's age. Ask when the brief's age and the approved look disagree.
- Naming: the plan page called her two looks "Frame A" (hands free) and "Frame B" (with the bottle); in the kit they
  became `A1` (porch, standing), `A3` (porch chair), `A4` (office, white coat), `B1` (office, bottle). `A2` (the side
  yard, walking) was dropped when the client's white coat changed the plan.
- Holding the product (the user's Frame B rule): an edit of the hands-free frame with the bottle attached, the in-hand
  photo "only as a reference" for size, "Make sure that the reflections from the bottle are adjusted according to the
  <place>.", the label text listed line by line. Approve only a take whose label reads exactly (the first read "TAVO"). Or fix the label without regenerating the
  frame: "Keep this image @frameB exactly the same. Only fix the label on the bottle so it matches this bottle @bottle.
  Make sure the following text is properly visible:" + the label lines.
- A chair, a room, a direction must match between frames (the user: "the chair's direction is different from what is
  in the image we selected for A1 so we need to redo with a better yet simpler prompt").
- Costume from the client's brief: DCT #1356 needed a white doctor's coat -> porch frames for her story, then her office
  in the coat for the proof (P8), then the bottle (P9-P10). The user stopped the run to change this ("NO no please stop
  here") - read the brief's avatar description before the first frame.

## Masters (the video prompt; one per mood stretch)

Keep the user's lines: "TEETH OF WOMAN SHOULD NEVER GLITCH." first; no ring or watch; "She must complete all her lines
perfectly."; at most two voice adjectives; the product-text lines for frames holding it; "She says Tavio as
TAH-vee-oh." (`SAY`) for lines with the product name. Describe the delivery as behaviour: "The woman speaks with a low,
tired American woman voice. She pauses between phrases, and her voice drops at the end of every sentence. What she is
saying troubles her. She never smiles, not even after her last word, never wide-eyed or shocked. Her free hand moves
only a little." (tired for the problem and the story; calm for the fix and the results). Office masters add "Her white
coat is plain, with no name, text or logo on it." (Omni embroidered invented names on the coat). Lines ending on a
one-word sentence add `extra="There are no subtitles or captions on screen."` (Omni burned in "Tavio." as a caption).

## Lines

One Omni take per line ("Omni 1.1 Flash", x1 - it costs credits, so `allow_paid=True` with the user's go-ahead), the
line's own length. A first small batch (3 lines) for the user to hear the voice and see the look, then the rest after
they approve. Never regenerate an approved line.

When the b-rolls are being made the user said: "Also no need to redo them we will add b rolls mostly on top so it
wont matter much." Read as: small flaws in a take are fine where b-roll will cover it (it is ambiguous - ask before
skipping a redo the user asked for).

The user's notes on DCT #1356 lines:
- P3-L07: "sometimes the 6s are not enough so if the next try fails as well then move on to 8s" -> retry once at the
  same length, then the next length.
- P10-L01: "set the duration to 8s and then redo it."
- P6-L04: "It added a caption in the video when she said tavio" -> no-captions line.
- P6-L03 (sitting down): "the way she sits down at the chair is really bad" -> 10 s, she sits first in silence, then
  talks; fallback: a silent sit-down clip of its own, then the line from the seated frame.
- P9-L05: changed wording ("Forty four percent off right now. Small company. They sell out constantly. If they're out
  when you click, sign up for the restock.") -> split into P9-L05 + P9-L06 because it overran.

## Names in Flow (the standard)

Every picture a prompt references is in the Flow project under a standard name and referenced with Flow's @ menu,
never "Image 1": references by their `REFS` key (`"@Tavio_Bottle": "refs/bottle.jpg"` -> `Tavio_Bottle.jpg`), frames as
`<PREFIX>_<id>` once approved. `flow_generate` uploads them before a kit's items; `flow_kit(action='refs')` on its own.

## Tools (FlowPilot MCP)

| Call | What it does |
| --- | --- |
| `flow_kit(action='new', kit='<slug>', seed='dct1356'/'ugc')` | a kit from a seed and its Flow project (`force=True` refreshes kit.py, keeps takes and marks) |
| `flow_kit(action='validate' / 'plan' / 'status', kit=...)` | errors and warnings; what is ready/blocked; the user's marks and notes |
| `flow_generate(kit=..., stage='avatar')` | the frames (free, 4 takes each) |
| `flow_generate(kit=..., stage='line', ids=[...], allow_paid=True)` | Omni takes, at most 50 per call |
| `flow_view(targets=['P3-L02'], layout='first_last')` | first and last frame (a smile at the end? a big gesture?) |
| `flow_kit(action='check', kit=..., ids=[...])` | word checks (SceneScope) |
| `flow_kit(action='think', kit=..., ids=[...], text='...')` | your note on a card: short and plain ("Every word, lead-in ends at 2.04 s, serious to the last frame. Approve.") |
| `flow_kit(action='collect', kit=...)` | approved takes -> `deliver/lines/` (lead-in cut), `deliver/raw/` (full), `edit_list.csv`, `manifest.json`, a review cut |

## Flags of the word check

| Flag | What to do |
| --- | --- |
| `ENDS_EARLY` / `CUT_OFF` | more time or split the line |
| `NO_SPEECH`, `OFF_SCRIPT` | one new take without waiting (say so on the card); if it repeats, simplify the wording |
| `WORDS` / `WORDS_MINOR` | listen; minor is often the engine mishearing a rare word |
| `PRODUCT_NEAR` / `PRODUCT_NAME` | strengthen the SAY sentence / new take |
| `LEAD_MISSING` / `LEAD_UNCLEAR` | fine if the line itself is clean |
| `TAIL_SILENCE` / `LATE_START` | look at the end: dead air is where smiles appear |
| `NOT_CHECKED` | never a reason for a new take (SceneScope not found: set `scenescopeDir` in FlowPilot's config) |

The checks hear words, not mood. Look at every take yourself: a contact sheet (not only first/last) catches text on
clothes and burned-in captions.

## Troubleshooting

- PAID_REFUSED: lines run on Omni -> `allow_paid=True`.
- "frame A1 not approved": the user approves a frame first; a move line waits for both frames.
- MENTION_NOT_FOUND / REFERENCES_REJECTED: the picture was deleted in Flow -> `flow_kit(action='refs')` (`force=True`).
- A redo changed nothing: the prompt was the same - change the kit first.
- A finished video archived as its .jpg poster: move it aside and download it again (fixed in FlowPilot 2026-10-22).
- The kit page and every tool frozen: FlowPilot's console is in QuickEdit mode - Esc.
