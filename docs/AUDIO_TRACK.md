# The Audio track (kit page, 2026-10-28)

The user asked for this on 2026-10-28:

> "add the audio track ... pressing tab makes you shift between these tabs ... a button on the card that is showing the amount of seconds ... switches between the duration (4s, 6s, 8s, 10s) ... the selection of model on the very top of the audio track ... Omni Flash ... and VEO 3.1 ... a highlight on the total number of words ... clicking on the lead in words make them switch between different lead in words (that we can set in settings as well)"

## On the page (`/kits/<slug>`, a UGC kit)

- **Navbar.**
  - The tab for the lines is called **Audio track**; a kit's `PAGE = {"tab_lines": "..."}` can rename it.
  - The kit title truncates gracefully.
- **Tab / Shift+Tab** go round the page's tabs. This does not happen while typing in a box, or in the Settings sheet.
- **Every line card shows:**
  - the clip length button: Omni 1.2 goes 3 → 4 → … → 15 s (since 2026-12-11; Omni 1.1 went 4 → 6 → 8 → 10 s), Veo goes 4 → 6 → 8 s;
  - the number of words she says (orange badge, e.g. "16 words (4 lead-in + 12)"). The lead-in is spoken too, so it is counted (the user, 2026-10-28);
  - words/s = every spoken word (lead-in + line) / the clip's seconds;
  - syllables/s (`ugc.pace`, which includes the lead-in);
  - these numbers and the totals on top update the moment the lead-in or the seconds change (counted in the page, `audio.js` `spoken()`);
  - "changed" when the page differs from kit.py.
- **The lead-in words are a button:** a click goes to the next lead-in of the list.
- **On top of the Audio track:**
  - the model of every line: **Omni 1.2** (Flow's "Omni 1.2 Flash"; an older file saying "Omni 1.1 Flash" runs on it) or **Veo 3.1** (Flow's "Veo 3.1 - Lite [Lower Priority]");
  - the number of lines, the seconds of clips and the words.
- **Settings** (the ? sheet, "Keyboard and settings") holds the lead-in list, one per line.

## Files

| File | What |
| --- | --- |
| `<kit>/line_overrides.json` | `{"version": 1, "line_model": "...", "lines": {"<id>": {"seconds": 8, "lead": "Listen.", "was": 10}}, "updatedAt": "..."}`. The page writes it; kit.py is never rewritten. |
| `<kits>/lead_ins.json` | `{"leads": [{"text": "Listen.", "offset": 1.4}, ...]}`. One list for every kit; without it, `ugc.LEADS`. |

**How `line_overrides.json` is used.** `app/mcp/ugc.py` (`UgcKit._read`) applies it over kit.py, so `render`, `validate`, `plan`, `status` and `flow_generate(kit, stage='line')` all use the page's choices.
- **The model:** `line_model` replaces FORMAT `line_model`. A line that sets `model=` in kit.py keeps its own.
- **Back to kit.py:** a line set back to its kit.py value loses its override.
- **Switching to Veo:** lines over 8 s become 8 s, and `was: 12` (their length) is kept. Switching back to Omni restores them.

**What a lead-in's `offset` is for.** It is only the fallback cut, used when a take's words cannot be read (`ugc.lead_offset`: Settings, then the old table, then about 1.0 + 0.26 s a word). The take check finds the cut from the words for any lead-in.

## API (`app/api/kit_ui.py`)

- `POST /api/kits/{slug}/lines/override`
  - `{id, seconds?, lead?}` answers `{line}` with the new numbers.
  - `{model: "omni" | "veo"}` answers `{lines, snapped, restored}`.
- `GET /api/kit-settings/lead-ins`
- `POST /api/kit-settings/lead-ins` with `{leads: [...]}`

The page code is `static/kit/js/audio.js`; the wiring is in `card.js`, `app.js`, `keys.js`, `keymap.js`, `actions.js` and `kit.css`. The model fields come from `app/services/kit_model.py`; the page rebuilds when either file changes.
