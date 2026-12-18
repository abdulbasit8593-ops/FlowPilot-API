# SRT captions for the finished ad (song or VO)

The user's rules, stated 2026-10-01:
- **3–4 words on screen at a time,** and every chunk must be a meaningful phrase.
- **Compound terms count as one word and are never split:**
  - "blood vessel", "nitric oxide", "beer belly";
  - brand and ingredient names: Primal Storm, Fadogia agrestis, tongkat ali, Panax ginseng;
  - phrasal verbs: wake up, back up, sell out;
  - numbers with units: 30 days, three capsules.

  So "took Primal Storm every day," counts as 4.
- **Never cross a full stop:** no words from the next sentence on the previous sentence's caption. A 2-word caption ("every day,", "in years.") is better than breaking meaning or going over 4.
- **Very precise timing for every caption.** Keep the script's spelling and punctuation, not the speech recognizer's mishearings.
- **Contiguous captions:** no gaps unless the break is longer than about 0.6 s. After a long break, end the caption about 0.3 s after the last word.

An old auto-made SRT chunked purely by word count ("me for the", "was done until"). That's exactly what not to do.

## Timing method: `flow_captions`

Once the user has the final voice track (or the exported edit), one call does it:

```
flow_captions(audio=<the final VO track or the exported video, absolute path>,
              script=<the exact spoken text: hook line + body, as the user wrote it>,
              kit=<slug>, terms=["<extra compound terms>"])
```

Any audio or video format works. `kit` defaults to the current kit; the SRT lands in `<kit>/deliver/<audio name>.srt` (next to the audio without a kit; `out=` overrides). What it guarantees:
- **Word-timed ASR** with faster-whisper on the CPU (`small`), cached per file.
- **The script wins:** its tokens are aligned to the ASR words with `difflib` on normalised forms ("Storm," matches "storm"); unmatched script words get interpolated times. Spelling and punctuation stay the script's.
- **Units:** compound terms are one word: the built-in list (the examples above plus belly fat, every day, money-back guarantee, ...), the kit's `CAST` names and `BRAND`, and `terms=`; longest match first, case-insensitive. A number (digits or words: "30 days", "three capsules") plus the next content word is one unit; a following article is not grouped ("half an hour" stays three units, so pass it in `terms` if it matters).
- **Never across a sentence.** A sentence ends at a token ending in `.`, `!`, `?` or an ellipsis (closing quotes or brackets may follow, straight or curly); a comma doesn't count. Titles and abbreviations do not end one: `Dr.`, `Mrs.`, `St.`, `vs.`, `etc.`, `e.g.`, and every dotted form such as `p.m.` or `U.S.` - so a sentence that really ends in one of those merges with the next caption; write it out ("Doctor", "in the evening") when a break is wanted there. Plain words like "us." and "no." DO end a sentence. **At most `max_words` (4) units per caption, 3-4 preferred, 2 allowed, and no caption ends on a function word** (a, the, my, and, to, of, in, at, for, that, is...) unless it is the end of the sentence: "Every day at three | my brain just | switched off." rather than "...three my | brain just switched off." The split is chosen per sentence to satisfy all of this at once.
- **Contiguous timing:** a caption ends where the next starts, unless the gap is over 0.6 s; then (and at the very end) it ends 0.3 s after its last word.
- **Result:** the `path`, `captions` count, `sizes` (how many 2-, 3- and 4-word captions), the `first` four lines with start times, the `last` end time, and with a script the alignment quality: `matched` / `match_ratio` (the share of script words the ASR heard as written) plus a `warning` under 60 % - the wrong take, the wrong language or buried vocals; the unheard words carry estimated times, so listen before delivering.
- An explicit `kit=` that does not exist or cannot load is an error (`KIT_ERROR`); only the implicit current kit is skipped, with a `kit_note` in the result.

## What you still check by eye

- Open the SRT and compare 2–3 captions against the audio in the editor (first line, one mid-body, the last). Fix a non-phrase with a term or the script's punctuation and re-run; don't hand-edit times.
- **Numbers:** "30" in the script vs "thirty" from the ASR (or "three" vs "3") don't match, so those captions get interpolated times: check them. Number + unit is grouped whether the number is digits or a word (not across an article: "half an hour").
- **A song with heavy music** may transcribe poorly: give `language='en'` and the script, and listen before delivering if the `first` times look odd.
- **No speech found:** the tool says so (`CAPTIONS_FAILED: no speech recognised`): instrumental or silent file, or buried vocals. Use the VO track.
- A dot ends a sentence for the chunker unless the token is a title or a dotted abbreviation (`Dr.`, `Mrs.`, `etc.`, `p.m.`, `U.S.`): write "Doctor" or "in the evening" where a break IS wanted. Without `script=` the SRT is the ASR's own words, mishearings included: never the deliverable.

## Options

- **Extra compound terms:** `terms=["Omega 3", "slow down", "lion's mane"]` (multi-word, case-insensitive). Cast and brand names come from the kit automatically; add the ad's other ingredients, product-name variants and phrasal verbs that are not in the built-in list.
- **Dense edit:** `max_words=3` for a fast cut or big type (more 2- and 3-word captions).
- **Re-running overwrites** the SRT at the same path; `out=` keeps two versions side by side.
