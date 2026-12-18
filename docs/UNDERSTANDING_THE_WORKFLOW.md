# Understanding the whole workflow, in plain words

This document explains how you, Claude Code, FlowPilot and Google Flow work together to make an ad.
It uses simple words. Every new word is explained the first time it appears.
Read it from top to bottom once. After that, use the table of contents to jump around.

Contents:

1. The big picture
2. The pieces, one by one
3. Starting a work session
4. The journey of one ad, step by step
5. The review page
6. The tools Claude can use
7. What is free and what costs credits
8. Things you can say to Claude
9. Where every file lives
10. When something goes wrong
11. The rules Claude follows for you
12. One-time setup
13. Words and their meanings

---

## 1. The big picture

You want an ad video.
An ad is made of many short clips.
Each clip is a few seconds long.
A clip is made from a picture that starts to move.

You do not make the clips by hand any more.
Claude Code makes them for you.
Claude Code is the AI assistant that runs in your terminal or in VS Code.

Claude Code cannot click on websites by itself.
So it uses a helper program on your PC.
The helper program is called FlowPilot.
FlowPilot controls a Chrome window that is signed in to Google Flow.
Google Flow is the website that makes AI images and AI videos.

Claude Code talks to FlowPilot through a "tool box".
The tool box is called the MCP.
MCP is just a standard way for an AI to call tools.
Each tool is one thing FlowPilot can do, like "make these images" or "show me this video".

Claude Code also reads an instruction book before it starts.
The instruction book is called the skill.
The skill tells Claude how to analyze an ad, how to write prompts, and in which order to do things.

So the chain is:

```text
You  ->  Claude Code  ->  the skill (how to think)
                      ->  the MCP tools (what to do)  ->  FlowPilot  ->  Chrome  ->  Google Flow
```

You stay the boss.
Claude stops at checkpoints and waits for your approval.
You give approval on a web page in your browser.
Claude reads your marks from that page and continues.

---

## 2. The pieces, one by one

### Google Flow

- It is Google's website for AI pictures and AI videos.
- Address: <https://flow.google.com>.
- It has image models (they make pictures) and video models (they make clips).
- Your plan makes some models free and some models cost credits. Section 7 lists them.
- Flow can run 6 generations at the same time. FlowPilot waits for free slots for you.

### Chrome

- FlowPilot opens its own Chrome window.
- That window uses its own profile folder: `<LEGACY_FLOWPILOT_DIR>\user_data`.
- That folder holds the Google sign-in. Never delete it.
- You sign in once by hand. Claude never signs in for you. Signing in is a human job.

### FlowPilot (the server)

- It is a Python program in `<LEGACY_FLOWPILOT_DIR>`.
- You start it with this command, in that folder:

  ```
  .venv\Scripts\python.exe run.py
  ```

- Leave that terminal window open while you work. Closing it stops FlowPilot.
- It listens on your own PC only, at <http://127.0.0.1:8001>.
- It has a dashboard you can open in a normal browser: <http://127.0.0.1:8001>.
- It keeps a memory of every generation it ever made. That memory is called the ledger.
- It saves every finished image and video on your disk. That place is called the archive.

### The MCP (the tool box)

- The MCP lives inside FlowPilot at the address <http://127.0.0.1:8001/mcp/> (with the slash at the end).
- It offers 16 tools. Section 6 explains each one.
- Claude Code connects to it when you start Claude Code.
- If FlowPilot is not running, the tools are not there. Then Claude cannot generate anything.

### Claude Code

- It is the AI assistant in your terminal or in VS Code.
- It reads your words, reads the skill, and calls the tools.
- It writes the prompts for every picture and every clip.
- It looks at the finished pictures and tells you what is weak.

### The skill (the instruction book)

- Its name is `flow-animation-skill`.
- The files live in `<LEGACY_FLOWPILOT_DIR>\flow-animation-skill`.
- A link to that folder sits in `%USERPROFILE%\.claude\skills\flow-animation-skill`. Claude Code finds skills there.
- `SKILL.md` is the main page. It holds the workflow and your standing rules.
- The `references` folder holds one file per phase. Claude reads the file for the phase it is in.
- `assets\kit_template\kit.py` is an example kit. Every new kit starts as a copy of it.

### The kit (one folder per ad)

- A kit is a folder that holds everything about one ad.
- The folder is `<DATA_DIR>\kits\<name>`.
- `<name>` is a short name Claude picks, like `dawnbrew-slump`. This short name is called the slug.
- Inside the kit:
  - `kit.py` holds the script, the characters, the style, and one prompt per clip. Claude writes this file once.
  - `state.json` is FlowPilot's notebook: which Flow project, your approve and redo marks, your notes. Nobody edits it by hand.
  - `assets\` holds your own files: product photos, character art you supply.
  - `reference\` holds the analysis of the reference ad.
  - `deliver\` holds the finished files you will edit with.

### The review page

- Address: `http://127.0.0.1:8001/kits/<slug>`.
- It shows every picture and every clip of the kit.
- Each one has an Approve button, a Redo button and a note box.
- Your clicks are saved by FlowPilot at once. Claude reads them with a tool.
- <http://127.0.0.1:8001/kits/> lists all your kits.

### The Flow project

- On Google Flow, work is grouped in projects.
- Every kit gets its own Flow project. FlowPilot creates it and names it after the kit.
- All the pictures and clips of that ad land in that project on Flow.

---

## 3. Starting a work session

Do these steps every time.

1. Open a terminal in `<LEGACY_FLOWPILOT_DIR>`.
2. Run `.venv\Scripts\python.exe run.py`.
3. Wait until it prints that it is running on <http://127.0.0.1:8001>.
4. A Chrome window opens. Check that it is signed in to the right Google account.
5. Open Claude Code in any folder.
6. Tell Claude what you want. Say "use the flow animation skill" if you want to be explicit.
7. Claude first calls the tool `flow_status`. That tool answers: is FlowPilot ready, which account is signed in, which project is open.
8. Claude tells you the account name. If it is the wrong account, say so. Claude will stop.

If FlowPilot is not running, Claude will tell you that the tools are missing. Start it, then ask again.

---

## 4. The journey of one ad, step by step

This is the full path from "I have an idea" to "I have the files".
Claude does the work. You give the inputs and the approvals.

### Step 1: You give Claude the inputs

- The reference ad. This is a video file on your PC. Give the full path, like `C:\ads\ref.mp4`.
- The new script. Usually a few hook lines and one body text. A hook is the first sentence that grabs attention.
- Your product photos. Claude copies them into the kit's `assets` folder.
- Any style wish. For example "same style as the reference" or "Pixar style".
- Any special staging. For example "the characters must stay in the middle 4:5 area".

### Step 2: Claude creates the kit

- Claude calls `flow_kit` with `action='new'`.
- FlowPilot makes the kit folder, copies the example `kit.py` into it, and creates a Flow project.
- From now on, everything about this ad lives in that folder.

### Step 3: Claude analyzes the reference ad (Phase 1)

- Claude calls `flow_analyze` with your video.
- FlowPilot cuts the video into shots. A shot is one piece between two cuts.
- FlowPilot makes contact sheets. A contact sheet is one image with many small frames, one per shot, with the time written on each.
- FlowPilot writes the spoken words with their times. This is the transcript.
- FlowPilot lines up the words with the shots. This is the beat table.
- Claude looks at every small frame and reads the words.
- Claude writes down the formula of the ad: how each sentence became a picture, the style, the pace, the rules.
- Claude shows you this analysis in the chat. You can say "go on" or correct it.

### Step 4: Claude redesigns the ad for your script (Phase 2)

- Claude splits your script into small pieces of 2 to 8 words. Each piece is called a VO slice. VO means voice-over, the spoken words.
- Each slice becomes one clip.
- Claude decides what picture shows each slice, in the same way the reference did.
- Claude decides the cast: the hero, a partner, a doctor, the product.
- Claude decides the props that carry the story, like a candle or a banana.
- Claude checks facts: anatomy, plant parts, numbers, units. Wrong things in the reference get fixed.
- Claude lists risks: things an ad platform might reject. It flags them. It does not stop.

### Step 5: Claude writes the kit file (Phase 3)

- Claude writes `kit.py`. It holds:
  - the script, split into slices;
  - the cast, with a long description of each character;
  - the style blocks, called DNA. A DNA block is a fixed piece of text about the look. FlowPilot adds it to every prompt;
  - the sheets. A sheet is a reference picture of one character or the product, used to keep them looking the same in every clip;
  - one record per clip: the slice, the picture to start with, the motion for the video, the sound.
- Claude calls `flow_kit` with `action='validate'`.
- FlowPilot checks the file: do the slices rebuild the script word for word, do all names exist, are two prompts the same, are there risky words.
- Claude fixes every error. Then the kit is ready.

### Step 6: Sheets (the first pictures)

- Claude calls `flow_generate` with the kit name and `stage='sheet'`.
- FlowPilot reads the prompts from `kit.py`. The prompts never go through the chat. That saves tokens.
- FlowPilot makes the product sheet and the character sheets on Flow. Image model: Nano Banana Pro. Shape: 16:9, wide.
- Claude calls `flow_wait` until they are done. Images take about 20 seconds to 2 minutes.
- Claude calls `flow_view` to look at them.
- Claude reports: what is ready, what looks weak, what it cost (usually 0), and the review page link.
- Claude stops and waits for you. This is a checkpoint. We call it a gate.

### Step 7: You review the sheets

- Open the review page.
- Click Approve on the good ones.
- Click Redo on the bad ones. Write a note, like "make him older".
- Or just tell Claude in the chat: "all good" or "redo C1, he looks too young".
- Claude calls `flow_kit` with `action='status'` to read your marks.
- For every Redo, Claude rewrites that prompt in `kit.py` and generates it again, only that one.
- The new try is kept next to the old one. Nothing is deleted. The new try is called attempt 2.

### Step 8: Start frames

- A start frame is the first picture of a clip. The video grows out of it.
- A start frame can only be made after its character sheets are approved. That is a rule FlowPilot enforces.
- Claude calls `flow_generate` with `stage='frame'`.
- FlowPilot attaches the approved sheets to each prompt, so the characters look the same.
- Shape: 9:16, tall, for phones.
- Then the same loop: wait, look, report, gate, your marks, redo.

### Step 9: End frames (only sometimes)

- Some clips show a change, like a candle melting.
- For those, Claude writes an end frame: the picture at the end of the clip.
- Stage name: `end`. It needs the start frame approved first.
- Most clips do not need this step.

### Step 10: Videos

- A video is made from an approved start frame (and an end frame, if there is one).
- Model: Veo 3.1 Lite [Lower Priority]. It costs a few credits (Flow's panel shows 0), and you approved it for routine use, so Claude needs no extra permission. It is slow: minutes to tens of minutes per clip.
- Each clip is 4, 6 or 8 seconds. FlowPilot picks the length from the number of words in the slice.
- Claude calls `flow_generate` with `stage='video'`.
- FlowPilot starts them all. Flow only runs 6 at once. FlowPilot queues the rest and feeds them in.
- Claude calls `flow_wait` again and again until all are done. Between calls, Claude does useful work.
- Claude calls `flow_view` to see each clip as a contact sheet with time stamps.
- Then the gate again. You watch the clips on the review page. Approve or Redo.

### Step 11: Collect the files

- When every video is approved, Claude calls `flow_kit` with `action='collect'`.
- FlowPilot copies every approved file into the kit's `deliver` folder.
- File names are the clip names: `B07.jpg` is the start frame, `B07.mp4` is the clip, `B07_end.jpg` is the end frame.
- Pictures come as JPEG files. That is the format Flow stores them in.
- It also writes `prompts.txt` (every prompt) and `edit_spec.md` (notes for the edit: order, pace, transitions, captions, export size).

### Step 12: Captions

- Record your final voice track, or export your edit.
- Give Claude the audio file and the exact script.
- Claude calls `flow_captions`.
- FlowPilot finds when each word is spoken, lines it up with your script, and writes an SRT file.
- An SRT file is a subtitle file. Each caption is 3 or 4 words, never cut across a sentence.
- The file lands in the kit's `deliver` folder.

### Step 13: You edit

- Open your video editor.
- Use the clips from `deliver`, the voice track, and `edit_spec.md`.
- Claude does not cut the final video. You do.

### Coming back later

- Everything is saved: the kit, the marks, the ledger.
- Start FlowPilot again, open Claude Code, and say which kit to continue.
- Claude calls `flow_kit` with `action='use'` and then `action='status'`. It knows where things stand.
- Clips that were still generating when you left are picked up again.

---

## 5. The review page

The page is `http://127.0.0.1:8001/kits/<slug>`.

What you see:

- A bar at the top with counts per stage: how many sheets, frames and videos are done, waiting, or in progress.
- The sheets first. Then each hook's clips. Then the body, section by section.
- For every clip: the words it covers, the start frame, the end frame if any, the video with a player, the prompts (folded away), and the buttons.

What you can do:

- **Approve**: this take is good. Claude may build on it.
- **Redo**: make it again. Write a note in the box to say what to change.
- **A note**: a comment without a mark. It stays with the item. It never turns into a Redo by itself.
- **Older takes**: small pictures under the big one. Click one to approve that older take instead.
- **Approve all unmarked**: approve everything in a stage that you did not mark.
- **Copy redo list**: copies your redo notes as text, in case you want to paste them in the chat.
- **Refresh**: the page refreshes itself every 20 seconds while something is generating.

Things to know:

- Your clicks are saved at once. You do not need to tell Claude. Claude reads them.
- Approving binds to one exact take. A newer take after that waits for your review and does not replace it.
- If you click Redo while a take is still generating, nothing is cancelled. Your note is kept. The new take shows up as waiting for your review.
- Nothing is ever deleted. Every try stays.
- "Approve" is also what lets the next stage start. A frame waits for its sheet. A video waits for its frame.

---

## 6. The tools Claude can use

These are the 16 tools in the MCP. You never call them. Claude does. Knowing them helps you read what Claude says.

| Tool | In plain words | When Claude uses it |
|---|---|---|
| `flow_status` | "Are you ready? Which account? Which project?" | First call of every session. Also when something looks wrong. |
| `flow_project` | Open, create, list or rename a Flow project. | When a kit is bound to a project, or for work outside a kit. |
| `flow_kit` | Everything about a kit. It has actions: `new`, `use`, `list`, `validate`, `render`, `plan`, `status`, `mark`, `approve_unmarked`, `collect`, `texts`, `page`. | Through the whole ad. |
| `flow_generate` | Make images or videos. In kit mode it reads the prompts from `kit.py`: `flow_generate(kit=..., stage=...)`. | Every stage. |
| `flow_wait` | "Tell me what changed." Waits up to 90 seconds and reports only what moved. | After every generate call, in a loop. |
| `flow_view` | Show me pictures. Images at 768 px, videos as a contact sheet. `crop='4:5'` shows the 4:5 crop. | After a stage finishes, before the report. |
| `flow_download` | Save a file at a quality: original, 2K or 4K images, 720p or 1080p videos. | Rarely. `collect` does this for whole kits. |
| `flow_recall` | Read the ledger: history, one shot's tries, refused prompts. | When Claude needs the past. |
| `flow_annotate` | Mark outputs approved or rejected, pick the best, add labels, write a brief. | Outside kits. Kits use `flow_kit` marks. |
| `flow_cancel` | Stop a running generation. | When you say stop. |
| `flow_recover` | Fix the browser: refresh, relaunch, re-open the project, re-check records. | After a browser problem. Often FlowPilot already did it. |
| `flow_inspect` | Explain one thing: an error code, a model, a setting. | When an error is unclear. |
| `flow_upload` | Put a file from your PC into the Flow project. | For your own photos used as references. |
| `flow_analyze` | Tear a reference video down: shots, contact sheets, transcript, beat table. | Phase 1. |
| `flow_captions` | Make the SRT subtitle file from the voice track and the script. | At the end. |
| `flow_api` | Reach any FlowPilot web endpoint directly. | Almost never. It asks for permission every time. |

The `flow_kit` actions in plain words:

- `new`: make a kit folder, copy the example, create the Flow project.
- `use`: switch to an existing kit.
- `list`: show all kits.
- `validate`: check `kit.py` for mistakes.
- `render`: show the exact text that will be sent to Flow for some clips.
- `plan`: say what can be made now, what is waiting for review, what is blocked and why.
- `status`: one line per clip with its state and your notes.
- `mark`: approve, redo or clear some clips from the chat.
- `approve_unmarked`: approve everything you did not mark in a stage.
- `collect`: copy approved files into `deliver`.
- `texts`: rewrite `prompts.txt` and `edit_spec.md`.
- `page`: give the review page link.

---

## 7. What is free and what costs credits

On your plan, as read from Flow's own panel:

| Thing | Cost |
|---|---|
| Every image model (Nano Banana Pro, Nano Banana 2.1, Nano Banana 2 Lite) | free |
| Veo 3.1 Lite [Lower Priority] videos | a few credits per clip (about 10 per clip on 10-22, about 5 per x2 on 10-24), though Flow's panel says 0; approved for routine use; slow |
| 2K and 4K image upscales | free |
| 720p and 1080p video downloads | free |
| Gemini Omni 1.1 Flash videos | credits per clip |
| Other Veo tiers (Lite, Fast, Quality) | credits |
| 4K video downloads | 50 credits each |

Rules that protect your credits:

- The skill uses only free models by default.
- A paid thing needs `allow_paid=true` in the tool call. Claude passes it only when you asked for the paid thing in words.
- Omni is used only when you ask for "a single realistic clip". Then that one clip is marked `realistic=True` in the kit.
- Claude tells you what was spent after every batch. "0 credits" is the normal answer.
- A refused generation is not charged.

---

## 8. Things you can say to Claude

Plain sentences work. Here are examples.

- **Start a new ad:** "Here is the reference ad at C:\ads\ref.mp4 and here is the new script. Analyze it first, then design the visuals in the same style."
- **Only analyze:** "Analyze this video and tell me the formula. Do not design yet."
- **Continue a kit:** "Continue the dawnbrew-slump kit."
- **Where are we:** "What is the status of the kit?"
- **Approve everything:** "All of these look great." (Claude approves all unmarked items.)
- **Redo with a note:** "Redo C1, he should be about 55 with a grey beard."
- **Next stage:** "Go ahead with the frames." or "Start the videos."
- **Extra scenes:** "I need more scenes for these two lines; I already used the ones you designed."
- **Extra hooks:** "Give me three more hooks that follow the copy."
- **Client notes:** "Here are the client's revision notes." (paste them, or give the link)
- **A realistic clip:** "Make clip B12 a single realistic clip, I am fine with the credits."
- **Captions:** "Here is the final voice track at C:\ads\vo.wav. Make the SRT."
- **Files:** "Collect the approved files."
- **Stop:** "Cancel the videos."

You can also open the review page and click. Claude will read your clicks.

---

## 9. Where every file lives

| What | Where |
|---|---|
| FlowPilot program | `<LEGACY_FLOWPILOT_DIR>` |
| Start command | `.venv\Scripts\python.exe run.py` (in that folder) |
| Chrome profile with the sign-in | `<LEGACY_FLOWPILOT_DIR>\user_data` (never delete) |
| FlowPilot data folder | `<DATA_DIR>` |
| All kits | `<DATA_DIR>\kits\` |
| One kit | `...\kits\<slug>\` with `kit.py`, `state.json`, `assets\`, `reference\`, `deliver\` |
| The archive (every finished output) | `<DATA_DIR>\projects\<project id>\media\` |
| The ledger (FlowPilot's memory) | inside the data folder, under `mcp\` |
| The skill | `<LEGACY_FLOWPILOT_DIR>\flow-animation-skill` (linked from `%USERPROFILE%\.claude\skills\flow-animation-skill`) |
| The MCP settings for Claude Code | `<LEGACY_FLOWPILOT_DIR>\.mcp.json` and the user config written by `claude mcp add` |
| Dashboard | <http://127.0.0.1:8001> |
| All review pages | <http://127.0.0.1:8001/kits/> |
| The long tool manual | `<LEGACY_FLOWPILOT_DIR>\docs\MCP_GUIDE.md` |

---

## 10. When something goes wrong

Every failure comes back to Claude as one small record.
The record has a `kind` (what sort of problem) and a `next` (what to do).
Claude follows `next`. Here is what each kind means for you.

| Kind | What happened | What Claude does | What you do |
|---|---|---|---|
| `policy` | Flow's filter refused the prompt or a picture. | Changes the picture's facts and tries again. FlowPilot remembers the refused text and will not send it again. | Nothing, unless Claude asks for a different staging. |
| `quota` | A model's quota is used up (for example Nano Banana Pro's daily cap). | FlowPilot blocks only that model for 6 hours; the other models keep running. Claude switches model or tells you. | Wait, or change the plan. |
| `capacity` or `busy` | Flow is full or slow. | Nothing. FlowPilot retries by itself. | Wait. |
| `timeout` or `lost` | Flow did not confirm the submission. | Nothing. FlowPilot checks Flow's records before it sends again. | Wait. |
| `paid_guard` | A paid thing was asked without permission. | Uses a free model, or asks you. | Say yes in words if you want to pay. |
| `input` | The kit or the call had a mistake. | Fixes the kit. | Nothing. |
| `signed_out`, `profile_locked` | A human must act in Chrome. | Tells you the exact message. | Sign in or solve the check in the Chrome window. |
| `unusual_activity` | Flow thinks the account is too busy (code 49 or 50). | Nothing: FlowPilot refreshes once (49), waits 10, 20 then 40 minutes (15-20 for a 50), then sends one clip at a time for an hour. It never restarts. | Nothing. After 3 of them within 30 minutes of work FlowPilot stops and Claude tells you: look at Flow in Chrome, then tell Claude to go on. |
| `browser` or `page` | Chrome or the Flow page broke. | Calls `flow_recover`. FlowPilot often fixed it already. | Nothing. |

Other situations:

- **FlowPilot was restarted while clips were generating.** FlowPilot reads Flow's records on start and finds them again. Claude calls `flow_kit` `status` and continues.
- **Claude Code was closed.** Nothing is lost. Start again and say which kit to continue.
- **A clip looks wrong but no error.** Mark it Redo on the page with a note.
- **The review page shows nothing.** FlowPilot is not running, or the slug is wrong. Check <http://127.0.0.1:8001/kits/>.

---

## 11. The rules Claude follows for you

These are your standing preferences. They are written in the skill, so Claude keeps them in every project.

- Analyze deeply before designing. Look at every shot. Read every word.
- Order of work: sheets first, then start frames, then end frames, then videos. The server enforces it.
- Character sheets have a fixed layout: a big close-up on the left with the name and a small info card, and a four-view turnaround on the right, on dark charcoal, 16:9.
- Keep the reference's style unless told otherwise, but fix what is wrong: anatomy, mechanisms, plants, units.
- Your own designs win. If you supply art, Claude uses it and never replaces it.
- Images: Nano Banana Pro, one per prompt. Sheets 16:9. Frames 9:16.
- Videos: Veo 3.1 Lite [Lower Priority], from the approved start frame, 4, 6 or 8 seconds.
- A single realistic clip uses Gemini Omni, only when you ask, and always one video per prompt (quantity x1).
- Whole stages at once. No polling. Report, then wait at the gate.
- Nothing is deleted. A redo is a new attempt under the same name.
- No edits on Flow. A redo is a fresh generation with the same references and a better prompt.
- Risks are flagged in one short list at the end. "Go ahead" means go.
- Adult jokes stay in the voice. The picture stays clean.
- Credits are reported after every batch.
- Prompts live in `kit.py`, never in the chat. That keeps the chat short and cheap.

---

## 12. One-time setup

Done already (checked on 2026-10-10):

- FlowPilot is installed and starts with `run.py`.
- The MCP is registered for Claude Code at user scope (every folder), and the repo's `.mcp.json` is approved.
- The skill is linked into `%USERPROFILE%\.claude\skills`, so Claude Code lists it.
- ffmpeg and faster-whisper are installed for `flow_analyze` and `flow_captions`.

One step you may want to do yourself:

- Without it, Claude Code asks you to allow each FlowPilot tool the first time it is used in a session.
- To stop those questions, add this to `%USERPROFILE%\.claude\settings.json` (keep the other settings in the file):

  ```json
  {"permissions": {"allow": [
    "mcp__flowpilot__flow_status", "mcp__flowpilot__flow_recall", "mcp__flowpilot__flow_wait", "mcp__flowpilot__flow_view",
    "mcp__flowpilot__flow_inspect", "mcp__flowpilot__flow_project", "mcp__flowpilot__flow_generate", "mcp__flowpilot__flow_upload",
    "mcp__flowpilot__flow_download", "mcp__flowpilot__flow_annotate", "mcp__flowpilot__flow_cancel", "mcp__flowpilot__flow_recover",
    "mcp__flowpilot__flow_kit", "mcp__flowpilot__flow_analyze", "mcp__flowpilot__flow_captions"
  ]}}
  ```

- `flow_api` is left out on purpose. It can reach dangerous endpoints, so it should keep asking.

How to check it is all working:

1. Start FlowPilot.
2. In a terminal, run `claude mcp list`. The line for `flowpilot` must say Connected.
3. In Claude Code, ask: "Call flow_status and tell me which account is signed in."
4. Claude should answer with the account name and say it is ready.

---

## 13. Words and their meanings

- **Ad**: the short video you are making to sell something.
- **Archive**: the folder where FlowPilot saves every finished image and video.
- **Attempt**: one try at making a clip or a picture. A redo makes attempt 2. All attempts are kept.
- **Beat table**: the list of shots of the reference ad with the words spoken during each shot.
- **Body**: the main part of the script, after the hook.
- **Clip**: one short video of 4, 6 or 8 seconds. One clip shows one VO slice.
- **Contact sheet**: one image with many small frames and their times, so you can see a whole video at a glance.
- **Continuity reference**: an approved frame attached to a later prompt so the same room and look are kept.
- **Credits**: Flow's money unit for paid models.
- **Deliver folder**: the kit's folder of approved, finished files.
- **DNA block**: a fixed piece of style text added to every prompt of a look.
- **End frame**: the picture a clip ends on. Only for clips that show a change.
- **Gate**: a checkpoint where Claude stops and waits for your approval.
- **Hook**: the first line of the ad, made to stop the scroll.
- **Kit**: one folder with everything about one ad.
- **kit.py**: the file in the kit that holds the script, the cast, the style and every prompt.
- **Ledger**: FlowPilot's memory of every generation, kept on disk.
- **Mark**: your Approve or Redo on the review page.
- **MCP**: the standard way Claude calls FlowPilot's tools.
- **Nano Banana**: Google's image models on Flow. Pro is the default.
- **Plan**: FlowPilot's answer to "what can be made next". It respects the gates.
- **Prompt**: the text that tells a model what picture or video to make.
- **Redo**: make this one again, usually with a note.
- **Reference ad**: the existing video you want to learn from.
- **Review page**: the web page where you approve and redo.
- **Sheet**: a reference picture of a character, a prop or the product, used to keep it the same in every clip.
- **Skill**: the instruction book Claude reads. It lives in the `flow-animation-skill` folder.
- **Slug**: the short name of a kit, used in folder names and links.
- **SRT**: a subtitle file format. One caption with a start time and an end time, then the next.
- **Stage**: one step of production: `sheet`, `frame`, `end`, `video`.
- **Start frame**: the first picture of a clip. The video grows from it.
- **Tag**: FlowPilot's name for one generation, like `B07` for a frame and `B07_v` for its video.
- **Veo**: Google's video model on Flow. The skill uses the cheap "Lite [Lower Priority]" tier (a few credits per clip, approved for routine use).
- **VO slice**: a piece of the script, 2 to 8 words, that one clip covers.
