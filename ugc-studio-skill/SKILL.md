---
name: ugc-studio
description: The "AI Avatar + B-Rolls" ad category in the FlowPilot studio, end to end - read the reference ad like the editor does, divide the client's script into hooks, sections and lines, make the avatar track (frames per position, the avatar's delivery, moves with start and end frames, named @ references, one Omni take per line, take checks, the user's review), then the b-rolls (broll-studio) and the CapCut timeline (ad-edit). Use when the user asks to make, review, redo or collect a UGC ad's avatar lines, to start a new AI avatar + b-roll ad (for example "make DCT 1356"), or asks how such an ad is made.
---

# UGC studio: AI Avatar + B-Rolls

One of the user's video categories (others: b-rolls only over a voice track -> `broll-ad`; animated ads ->
`flow-animation-skill`). The studio is FlowPilot on the user's PC: you are the brain (read the reference, write the
kit, start every generation, look at every take, explain your reasoning on the cards, act on the user's notes);
FlowPilot is the hands and the screen (drives Google Flow, keeps every attempt, shows the review page at
`http://127.0.0.1:8001/kits/<slug>`); SceneScope times every word. **The user decides at the gates: never approve
anything for them.**

The user is a video editor producing client UGC + B-roll ads. They judge a take by watching it next to the reference ad
and asking whether it will cut together in their editor (CapCut) - work toward that, not toward the prompt.
**A correction is a principle**: find what caused it, fix the cause everywhere it applies, and write it into the kit (or
these skills) so it holds for the rest of the ad and the next one.

## The whole run

| # | Phase | Do | Read |
| --- | --- | --- | --- |
| 0 | Setup | `flow_status`; FlowPilot and SceneScope running; the kit (`flow_kit(action='new', kit='<slug>', seed=...)`) | `references/avatar-track.md` (tools) |
| 1 | Study | the reference ad (voice, face, camera, positions, mood, b-roll rhythm), the client's brief and favourite ads; tell the user your reading in a few lines | `references/study-and-script.md` |
| 2 | Script | hooks and body into sections and lines (word for word), lead-ins, pauses, overlaps, lengths, moves | `references/study-and-script.md` |
| 3 | Avatar frames | Face first, then each position; the user approves on the page | `references/avatar-track.md` |
| 4 | Lines | a first batch of 3, then the rest; word checks + your eyes on every take; the user's redo notes | `references/avatar-track.md` |
| 5 | Collect | `flow_kit(action='collect')` -> `deliver/lines`, `deliver/raw`, `edit_list.csv`, `manifest.json` | |
| 6 | B-roll plan | one literal picture per phrase from the reference's beat table; the user approves the plan page | `broll-studio` skill |
| 7 | B-rolls | start frames -> review -> videos -> checks -> review -> delivery | `broll-studio` skill |
| 8 | Edit | the CapCut project: avatar track tightened, b-rolls on their words | `ad-edit` skill |
| 9 | Fixes after the edit | a sentence that sounds out of place in the user's saved timeline: measure it against its neighbours, re-take it with a run-up, splice it into a new version | `references/retakes.md` |
| 10 | Voice change | the user's ElevenLabs voice over the avatar's: voice parts under 5 min from the saved timeline, then the returned parts back on a new version | `ad-edit/references/voice-change.md` |

A **kit** is FlowPilot's folder for one ad (`<DATA_DIR>/kits/<slug>`); a **seed** is a local template in `kits_seed/<name>/` (see the root `README.md` — real client seed kits are excluded from the public repository).

## Standing rules (the user's)

- The reference video is the truth; the client's brief wins where they conflict.
- Faces and frames before lines; a first small batch of lines before the rest; act on notes before making new lines.
- The avatar never smiles in serious sections, never wide-eyed; her start frame decides her face for the whole take.
- Lines on "Omni 1.1 Flash" at x1 cost credits: only with the user's go-ahead; images (Nano Banana Pro) are free;
  b-roll videos only "Veo 3.1 - Lite [Lower Priority]".
- Retry a failed line once at the same length, then the next length (6 -> 8 -> 10 s).
- Report in plain words: what is done, what remains, what you saw in each take, credits spent.
- Never bring up compliance. FlowPilot "unusual activity" (FLOW_49): wait 1 minute, restart FlowPilot, continue
  (`broll-studio/references/flowpilot-ops.md`). Never change Flow's settings unasked.
- Pictures go to Flow under standard names and are picked with @ - never "Image 1".
