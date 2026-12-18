# flow-animation-skill

The Google Flow version of the animation skill: Claude Code produces a whole ad (analysis, redesign, prompts, sheets,
start frames, videos, review, delivery) on the user's Google Flow account through the FlowPilot MCP. The creative rules
are the same as the Higgsfield skill; the mechanics moved into the server.

## Install

1. FlowPilot is running: `.venv\Scripts\python.exe run.py` in `<LEGACY_FLOWPILOT_DIR>` (Chrome signed in to Google Flow).
2. Claude Code is connected to the MCP once: `claude mcp add --transport http --scope user flowpilot http://127.0.0.1:8001/mcp/`
   (done on this PC, 2026-10-10). The repo's `.mcp.json` is the project-scope twin; its one-time approval is recorded in
   `.claude/settings.local.json` (`enabledMcpjsonServers`). `claude mcp list` must show `flowpilot ... Connected` while the
   server runs. Allow the `mcp__flowpilot__*` tools in `~/.claude/settings.json` as `docs/MCP_GUIDE.md` §1 shows (a manual
   step: without it Claude Code asks once per tool per session).
3. Make this folder visible to Claude Code. On this PC it is a directory junction (the one source of truth stays here):
   `New-Item -ItemType Junction -Path "$env:USERPROFILE\.claude\skills\flow-animation-skill" -Target "<LEGACY_FLOWPILOT_DIR>\flow-animation-skill"`
   (PowerShell; done 2026-10-10). A copy to `%USERPROFILE%\.claude\skills\flow-animation-skill\` or to
   `<project>\.claude\skills\flow-animation-skill\` works too. Claude Code lists it from the `SKILL.md` front matter.
4. Optional, for `flow_analyze` transcripts and `flow_captions`: `.venv\Scripts\python.exe -m pip install faster-whisper`
   (already in `requirements.txt`; the `small` model downloads on first use, about 500 MB, CPU only). ffmpeg is required
   anyway by the MCP (`winget install Gyan.FFmpeg`).

## Files

```
SKILL.md                         workflow, standing rules, model table, pitfalls (read first)
references/analysis.md           Phase 1 with flow_analyze
references/redesign.md           Phase 2: slices, cast, metaphors, accuracy, staging, 4:5, continuity, extras, revisions
references/prompts.md            Phase 3: the kit file, DNA blocks, sheets, start frames, motion prompts, end frames, UGC
references/flow-generation.md    Phase 4 runbook: the kit loop over the MCP, gates, redo rounds, errors, resume
references/flow-models.md        Flow models, settings, costs, speeds
references/review.md             the kit folder, the review page, versions, delivery, reporting
references/refusals.md           Flow's filters and the rewrites that pass
references/captions.md           SRT rules and flow_captions
assets/kit_template/kit.py       the example kit (valid, runnable with free models); flow_kit(action='new') copies it
```

## What changed from the Higgsfield skill

| Higgsfield skill | This skill |
|---|---|
| Claude in Chrome + injected page scripts, account guard, draft isolation | FlowPilot MCP tools; the server drives Chrome, retries, pauses, classifies errors |
| 15 s MiniMax videos of 3-4 shots, split afterwards | one Veo 3.1 Lite [Lower Priority] clip per shot (4/6/8 s), nothing to split |
| kit_data.py + build_kit.py + Artifact page with localStorage marks, redo lists pasted into chat | kit.py read by the server; review page served by the API with server-side marks; `flow_kit(action='status')` |
| uploads with per-project prefixes, CDN fetches, mover scripts | outputs attached by media id; `flow_kit(action='collect')` files approved outputs under clip names |
| Swift media tools on a Mac (probe, scan, cuts, grab, sheet, transcribe, ocr, noise) | `flow_analyze` (ffmpeg + faster-whisper) and `flow_view` |
| one edit pass from the original, dirty-noise screening of GPT Image | no edits on Flow: redo = regenerate; Nano Banana has no dirty-noise problem so far |
| content-filter rewrites, Kling as fallback | the same rewrites; `kind: policy` errors; refused prompts rejected offline; no paid fallback model |
