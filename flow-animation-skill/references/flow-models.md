# Google Flow models through FlowPilot: settings, costs, quirks

Account facts (re-check with `flow_status` and `flowpilot://models`, they drift):
- **Plan:** the user's Google AI plan makes every image model, `Veo 3.1 - Lite [Lower Priority]` and 2K/4K image
  upscales free (creditCost 0 read from Flow's panel, 2026-10-09). Other Veo tiers, Gemini Omni 1.1 Flash and 4K video
  downloads cost credits.
- **6 at once:** Flow runs at most 6 generations at the same time per account, counting other tabs and people. The
  server queues the rest and waits for slots; you never see the limit.
- **Refusals:** a filtered prompt ends with `kind: policy` (`FLOW_12` prominent people, unsafe content, references
  rejected); nothing is charged. The server remembers the exact prompt and rejects it offline next time.
- **Where files are:** the archive `<dataDir>/projects/<projectId>/media/<mediaId>.<ext>` holds every finished output;
  the kit's `deliver/` gets the approved ones under clip names.

## Image models

| Model | Use | Notes |
|---|---|---|
| **Nano Banana Pro** | sheets and start frames (default) | strongest on identity from attached sheets, clean label text when it is spelled out; 16:9 for sheets, 9:16 for frames |
| **Nano Banana 2.1** | photoreal UGC frames, quick variants | the server's default only for raw `flow_generate(items=...)` items without a model; kits default to Nano Banana Pro unless `FORMAT` or a clip's `image_model` says otherwise; alias of the old "Nano Banana 2" / "Imagen 4" |
| **Nano Banana 2 Lite** | drafts, many variants | fastest, least detail |

- Ratios: images 16:9, 4:3, 1:1, 3:4, 9:16 with every model; since 2026-12-04 also 4:5, 2:3, 3:2, 5:4, 21:9, 4:1, 1:4, 8:1, 1:8 but ONLY with Nano Banana 2.1 (Flow switches Pro / 2 Lite to 2.1 for them; FlowPilot refuses them with another model). Videos 16:9, 9:16 only. Quantity x1-x4 (kits use x1; `FORMAT["frame_quantity"]=2` gives two takes per frame).
- References: attach up to several images; the attach order is the Image numbering the prompt refers to. Reference
  images that Flow rejects are remembered by hash and never sent again.
- Images are complete when Flow accepts them: 20-120 s. Flow's percent is not shown for images.
- **Upscales:** `flow_download(quality='2k'|'4k')` runs Flow's upscale and saves a file; free for images. Rarely needed
  for video: Flow's frames mode uses the generated frame directly.

## Video models

| Model | Use | Settings | Cost |
|---|---|---|---|
| **Veo 3.1 - Lite [Lower Priority]** | every normal clip | frames mode: start (+ end) frame, 4 / 6 / 8 s, 9:16 or 16:9, 720p; ingredients mode: 8 s only, up to 3 images | free |
| Veo 3.1 - Lite / Fast / Quality | not used by this skill | same controls, higher priority or quality | credits |
| **Gemini Omni 1.1 Flash** (Flow's panel: `Omni 1.1 Flash`; a kit may write either name) | a single realistic clip the user asks for | x1, 4 / 6 / 8 / 10 s, start frame | credits per clip (the server reads the exact cost from Flow's panel and refuses without `allow_paid`) |

- **Frames mode** is the kit's video stage: Image = the approved start frame (and the end frame when the clip has
  `end=`). The look, set and characters come from the frame; the prompt describes the motion only.
- **Seconds** are chosen from the VO slice: `max(1.2, words/2.8 + 0.2) + 0.3` rounded up to 4, 6 or 8 (the editor trims).
  `seconds=` on a clip overrides it; `validate` warns when it is too short.
- **Native audio** is on (ambient sound). Prompts say "No speech, no music, nobody lip-syncs"; the VO is added in the edit.
- **Speed:** low priority means minutes to tens of minutes per clip, longer at busy hours. The ledger learns durations
  per model and shows `eta_s` in `flow_wait` rows once it has history.
- **Output:** 720p (1280x720 or 720x1280), about 4.0 / 6.0 / 8.0 s. `flow_download(quality='1080p')` fetches Flow's
  1080p download for a clip (free); 4K video is 50 credits and refused without `allow_paid`.

## Which model when

| Situation | Pick |
|---|---|
| Character, prop and product sheets | Nano Banana Pro, 16:9 |
| Stylized start frames (Pixar, caricature, claymation, skeletons) | Nano Banana Pro, 9:16 |
| UGC realism frames | Nano Banana 2.1, 9:16, REALISM block |
| Every shot of the ad | Veo 3.1 - Lite [Lower Priority], frames mode, 4/6/8 s |
| Transformations (start -> end) | the same, with `end=` on the clip |
| "a single realistic clip" (the user's words) | Gemini Omni 1.1 Flash x1, `realistic=True`, `allow_paid=true` |
| A shot that needs reference images but no start frame | Veo ingredients mode via `flow_generate(items=...)`, 8 s |

## Credit math to report

- Images, Veo Lite [Lower Priority] clips, 2K/4K image upscales, 720p/1080p downloads: 0 credits. Say so.
- Omni clips: an item's `cost` field says `credits` (free items say `free`) and, once the server has read Flow's
  `creditCost` for that model, `cost_credits` carries the number per clip. Before any Omni item has run,
  `flow_inspect(what='settings')` shows the `creditCost` of the settings applied last. Add the `cost_credits` of the Omni
  items up; say "0 credits" when every item is `free`. (`flowpilot://models` says which models cost credits, not how many.)
- A refused job charges nothing (`charged: false` in the error).

## Flow quirks the server already handles

- The settings panel is applied and verified before every Generate; a wrong chip is corrected, not submitted.
- A first Generate click that Flow ignores is detected and repeated; a lost click is verified against Flow's records
  before any resubmit, so no duplicates.
- Flow renames models now and then (2026-10-09: Nano Banana 2 -> 2.1 and 2 Lite); aliases keep old kit names working.
- English prompts only (Flow code 7); line breaks in prompts become spaces; a bare `@` after a space is dropped.
