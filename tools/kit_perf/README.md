# Kit page speed checks (docs/UI_ARCHITECTURE.md section 6)

Run with FlowPilot up, from the Api folder (`.venv\Scripts\python.exe tools\kit_perf\<script>`):

| Script | Measures |
| --- | --- |
| `measure_page.py URL "#scroller" [--filter=SELECTOR]` | cold and warm open (first card, visible thumbnails), DOM nodes, a 12 s steady scroll (frame times, long tasks), a jump to 70 %, filter clicks |
| `measure_thumbs.py SLUG "/api/kits/{slug}/thumb/{mid}.webp" [LIMIT] [CONCURRENCY]` | every b-roll take's thumbnail at the browser's 6 connections (Git Bash: set `MSYS_NO_PATHCONV=1`) |
| `preview_test.py` | time from Down to the next take on screen in the inspector (video and picture parts) |
| `hold_test.py` | frame times while Down is held for 2 s |
| `compare_test.py URL` | compare (C): time until every take plays, drift between panes, sound on the focused pane only, shared controls, videos released and browser memory after closing, scrolling afterwards |

Numbers from 2026-10-26 (sacred-oil, 213 b-rolls, 869 takes) are in UI_ARCHITECTURE.md.
