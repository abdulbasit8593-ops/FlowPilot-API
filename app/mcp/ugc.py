"""UGC kits: the AI UGC + B-Rolls category, avatar track (studio plan, phase 2).

A UGC ad is one kit like any other (``<kits>/<slug>/kit.py`` + ``state.json``), but its kit.py says
``CATEGORY = "ugc"`` and describes an avatar who speaks the script line by line:

    TITLE    = "DCT #1356"
    PRODUCT  = "tavio"
    FORMAT   = {"aspect": "9:16", "line_model": "Omni 1.2 Flash", "frame_model": "Nano Banana 3",
                "frame_quantity": 4, "file_prefix": "DCT1356", "pace": [3.0, 4.4]}   # pace: optional, default 3.3-4.4
    DIRECTION = "How she performs, read from the reference: ..."            # shown at the top of the review page
    SECTIONS = [("H1", "Hook 1"), ("P1", "The business model"), ...]        # page order; H* are hooks
    SCRIPT   = {"H1": "<spoken text of the section>", ...}                  # the lines rebuild it word for word
    REFS     = {"@Tavio_Bottle": "refs/bottle.jpg", ...}                    # the @name IS the image's name in Flow
    AVATAR   = [dict(id="Face", name="Her face", prompt="Photorealistic image. A close-up ..."),
                dict(id="A1", name="Porch, standing", prompt="... The woman in @Face takes a selfie ..."),
                dict(id="A3", name="Porch chair, sitting", prompt="The woman in @A1 is now sitting ..."),
                dict(id="B1", name="Chair, holding the bottle", prompt="The woman in @A3 is holding the bottle in @Tavio_Bottle ...")]
    MASTER   = {"A1": "TEETH OF WOMAN SHOULD NEVER GLITCH. ...{say}\\n\\nShe says: \\"{line}\\"", "*": "<any other frame>"}
    SAY      = {"Tavio": "She says Tavio as TAH-vee-oh."}                  # added to every line holding the word
    LINES    = [line(id="H1-L01", section="H1", lead="Thats it.", text="I'm a holistic doctor. ...", seconds=8, frame="A1"),
                line(id="P6-L03", ..., frame="A1", end="A3", move="She walks to the white chair and sits down while she talks."), ...]

Stages: ``avatar`` (frames made from a prompt; a frame given as a file is approved by definition) and
``line`` (one Omni take per generation, 1x, the line's own length, its frame as the start frame). Omni 1.2 Flash makes 3 to 15 s
(Flow's only Omni since 2026-12-05; a kit that still says "Omni 1.1 Flash" runs on it, the user's choice of 2026-12-11).
Tags: ``AV-A1`` for a frame, the line id itself for a line (``P3-L02``).
A line's ``extra`` is one or two sentences added to its prompt where {say} sits (how Claude acts on a redo note
without touching the master prompt).

Position changes (the user's method): a line with ``end="A3"`` starts from its frame and ends on frame A3 (Flow's start and
end frames); ``move`` says what she does in between ("She walks to the white chair and sits down while she talks.").
The lines after it use frame A3. A line's take made from another picture than its frame's current one (a frame redone or
re-approved) is shown as made from an old frame and is ready for a new take.

Names in Flow: every image a prompt references goes into the Flow project under a standard name (a reference's own
@name: Tavio_Bottle.jpg; a frame's flow_name or <PREFIX>_<id>: DCT1356_A1.png), uploaded once (a changed file goes up as
<name>_v2), and the prompt references it with Flow's own @ menu (@[Tavio_Bottle.jpg](<media id>)), never as "Image 1".
flow_generate does that before it starts a kit's items; flow_kit(action='refs') does it on its own.

Take checks: every take of a line is compared with its words (``checks.json`` in the kit folder, one entry per media):
what was said against the script, where the lead-in ends (the cut), where a repeated joining sentence ends (the review
cut), the end cut off or trailing silence, a late start, the product name. Word timings come from SceneScope when it is on
the PC (app/mcp/words.py), else faster-whisper. The review page starts the checks of new takes by itself; Claude runs
them with flow_kit(action='check').
Delivery (flow_kit(action='collect')): deliver/raw/<PREFIX>_<id>.mp4 as made, deliver/lines/<PREFIX>_<id>.mp4 with the
lead-in cut, deliver/<PREFIX>_review_cut.mp4 (Hook 1 + the body, each joining sentence said once) and edit_list.csv.
"""
from __future__ import annotations

import asyncio
import csv
import difflib
import re
import shutil
import tempfile
import time
from pathlib import Path

from app.config import CFG
from app.engine.settings import (IMAGE_MODELS, OMNI_12, OMNI_SECONDS, VIDEO_MODELS, VIDEO_RATIOS, canonical_model, estimated_credits,
                                 lengths_text)
from app.logger import LOG, iso_now_z
from app.mcp.kit import PROMPT_MAX, TRIGGER_RES, Kit, KitError, _atomic_write, _load_json

UGC_STAGES = ("avatar", "line")
LEADS = ("Listen to me now.", "Listen.", "Thats it.", "Thats it and.", "And.")
LINE_SECONDS = tuple(OMNI_SECONDS)                 # Omni 1.2 Flash: 3 to 15 s (Omni 1.1 Flash made 4, 6, 8, 10 until 2026-12-05)
VEO_SECONDS = (4, 6, 8)
PACE_LO, PACE_HI = 3.3, 4.4                        # syllables a second the avatar must speak to fill the clip
TAIL, PAUSE = 0.45, 0.25                           # speech ends ~0.45 s before the clip ends; ~0.25 s per sentence break
LEAD_OFFSET = {"Listen to me now.": 2.05, "Listen.": 1.4, "Thats it.": 1.4, "Thats it and.": 1.6, "And.": 1.2}
# The review page's Audio track (2026-10-28): the user's choices per line (seconds, lead-in) and the kit's line model live
# in <kit>/line_overrides.json; kit.py stays as Claude wrote it and the overrides win in render, validate, plan and
# generate:  {"version": 1, "line_model": "Omni 1.2 Flash" | "Veo 3.1 - Lite [Lower Priority]",
#             "lines": {"H1-L01": {"seconds": 6, "lead": "Listen."}}, "updatedAt": "..."}
# A line over 8 s switched to Veo is snapped to 8 s and keeps {"was": 12} so switching back to Omni restores it. An older file
# that says "Omni 1.1 Flash" runs on Omni 1.2 (canonical_model).
OVERRIDES_FILE = "line_overrides.json"
LINE_MODEL_KEYS = {"omni": OMNI_12, "veo": "Veo 3.1 - Lite [Lower Priority]"}
REF_RE = re.compile(r"@([A-Za-z][A-Za-z0-9_]*)")
ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]{0,23}$")
WORD_RE = re.compile(r"[A-Za-z0-9']+")
CHECK_EVERY_S = 45                                 # the review page starts checks of new takes at most this often
CHECK_BATCH = 24                                   # takes checked per call, so no call holds the kit for minutes
FIRST_BATCH = 3                                    # lines in the first batch: the user hears the voice before the rest is made
FLOW_NAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]{0,60}$")   # a standard name in Flow (the extension comes from the file)
NAME_BUDGET_S = 150                                # uploads under standard names: one call stops starting new ones after this
_NAME_LOCKS: dict[str, asyncio.Lock] = {}          # per kit: uploads under standard names, one call at a time
_SHA_CACHE: dict[tuple, str] = {}                  # (path, mtime, size) -> sha256: a frame file is hashed once, not per page poll


def lead_ins_file() -> Path:
    """The lead-in choices of the review page's Settings (one list for every kit)."""
    return CFG.kits_dir / "lead_ins.json"


def lead_ins() -> list[dict]:
    """[{text, offset}]: the Settings' list, else LEADS with LEAD_OFFSET. offset = where the line starts after the lead-in
    when the take's words cannot tell (None: estimated from its length)."""
    d = _load_json(lead_ins_file(), None)
    out = []
    for r in (d.get("leads") if isinstance(d, dict) else None) or []:
        if isinstance(r, dict) and isinstance(r.get("text"), str) and r["text"].strip():
            off = r.get("offset")
            out.append({"text": r["text"].strip(), "offset": float(off) if isinstance(off, (int, float)) else None})
    return out or [{"text": t, "offset": LEAD_OFFSET.get(t)} for t in LEADS]


def lead_offset(lead: str | None) -> float:
    """The cut after a lead-in when the words could not find it: the Settings' offset, the old table, else ~1 s + 0.26 s
    a word (fits the table within 0.15 s)."""
    if not lead:
        return 0.0
    for r in lead_ins():
        if r["text"] == lead and r.get("offset") is not None:
            return float(r["offset"])
    return LEAD_OFFSET.get(lead) or round(1.0 + 0.26 * len(WORD_RE.findall(lead)), 2)


def read_overrides(path: Path) -> dict:
    d = _load_json(Path(path) / OVERRIDES_FILE, {})
    return d if isinstance(d, dict) else {}


def write_overrides(path: Path, d: dict) -> None:
    d["version"] = 1
    d["updatedAt"] = iso_now_z()
    _atomic_write(Path(path) / OVERRIDES_FILE, d)


def seconds_allowed(model: str | None) -> tuple:
    return LINE_SECONDS if "omni" in (model or "").lower() else VEO_SECONDS


def script_words(text: str | None) -> int:
    """Words of a text (the script of a line, or its lead-in)."""
    return len(WORD_RE.findall(text or ""))


def wps(lead: str | None, text: str | None, seconds) -> float | None:
    """Words a second: every word she says (the lead-in is spoken too) over the whole clip."""
    try:
        s = float(seconds)
    except (TypeError, ValueError):
        return None
    return round((script_words(lead) + script_words(text)) / max(s, 0.5), 2)


def line(**kw) -> dict:
    """The record helper kit.py uses: line(id=..., section=..., lead=..., text=..., seconds=..., frame='A', ...)."""
    return dict(kw)


# ---------------------------------------------------------------- words, numbers and pace
def tokens(s: str) -> list[str]:
    """Lower-case words without punctuation; apostrophes dropped (that's -> thats) so 'Thats it' matches."""
    return [w.lower().replace("'", "") for w in WORD_RE.findall((s or "").replace("’", "'"))]


# two words and their contraction, so "I have" said as "I've" (or the other way round) is the same word on both sides
_CONTRACT = {("i", "am"): "im", ("i", "have"): "ive", ("i", "will"): "ill", ("i", "would"): "id", ("i", "had"): "id",
             ("you", "are"): "youre", ("you", "have"): "youve", ("you", "will"): "youll", ("you", "would"): "youd", ("you", "had"): "youd",
             ("we", "are"): "were", ("we", "have"): "weve", ("we", "will"): "well", ("we", "would"): "wed", ("we", "had"): "wed",
             ("they", "are"): "theyre", ("they", "have"): "theyve", ("they", "will"): "theyll", ("they", "would"): "theyd", ("they", "had"): "theyd",
             ("he", "is"): "hes", ("he", "has"): "hes", ("she", "is"): "shes", ("she", "has"): "shes", ("it", "is"): "its", ("it", "has"): "its",
             ("that", "is"): "thats", ("that", "has"): "thats", ("there", "is"): "theres", ("there", "has"): "theres",
             ("what", "is"): "whats", ("who", "is"): "whos", ("here", "is"): "heres", ("where", "is"): "wheres", ("how", "is"): "hows",
             ("let", "us"): "lets", ("he", "will"): "hell", ("she", "will"): "shell", ("it", "will"): "itll", ("that", "will"): "thatll",
             ("he", "would"): "hed", ("he", "had"): "hed", ("she", "would"): "shed", ("she", "had"): "shed",
             ("do", "not"): "dont", ("does", "not"): "doesnt", ("did", "not"): "didnt", ("is", "not"): "isnt", ("are", "not"): "arent",
             ("was", "not"): "wasnt", ("were", "not"): "werent", ("have", "not"): "havent", ("has", "not"): "hasnt", ("had", "not"): "hadnt",
             ("can", "not"): "cant", ("could", "not"): "couldnt", ("would", "not"): "wouldnt", ("should", "not"): "shouldnt",
             ("will", "not"): "wont", ("must", "not"): "mustnt"}
_CONTRACT1 = {"cannot": "cant"}


def collapse(toks: list[tuple[str, float, float]]) -> list[tuple[str, float, float]]:
    """Contractions and their two-word forms made the same word (times merged), folded until nothing changes, so
    "we are not" and "we're not" both end as one word."""
    while True:
        folded = _collapse_once(toks)
        if len(folded) == len(toks):
            return folded
        toks = folded


def _collapse_once(toks: list[tuple[str, float, float]]) -> list[tuple[str, float, float]]:
    out: list[tuple[str, float, float]] = []
    i = 0
    while i < len(toks):
        t = toks[i]
        if i + 1 < len(toks) and (t[0], toks[i + 1][0]) in _CONTRACT:
            out.append((_CONTRACT[(t[0], toks[i + 1][0])], t[1], toks[i + 1][2]))
            i += 2
            continue
        out.append((_CONTRACT1.get(t[0], t[0]), t[1], t[2]))
        i += 1
    return out


def norm_tokens(s: str) -> list[str]:
    """A script text as the word check compares it."""
    return [t for t, _, _ in collapse([(t, 0.0, 0.0) for t in tokens(spoken_digits(s))])]


ONES = ("zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen seventeen "
        "eighteen nineteen").split()
TENS = "_ _ twenty thirty forty fifty sixty seventy eighty ninety".split()


def int_words(n: int) -> str:
    """The script engine's reading of a number: US style, no 'and', no hyphens ('41' -> forty one)."""
    if n < 0:
        return "minus " + int_words(-n)
    if n < 20:
        return ONES[n]
    if n < 100:
        t, o = divmod(n, 10)
        return TENS[t] + ("" if o == 0 else " " + ONES[o])
    if n < 1000:
        h, r = divmod(n, 100)
        return ONES[h] + " hundred" + ("" if r == 0 else " " + int_words(r))
    if n < 1_000_000:
        th, r = divmod(n, 1000)
        return int_words(th) + " thousand" + ("" if r == 0 else " " + int_words(r))
    m, r = divmod(n, 1_000_000)
    return int_words(m) + " million" + ("" if r == 0 else " " + int_words(r))


def _num_words(tok: str) -> str:
    tok = tok.replace(",", "")
    if "." in tok:
        a, b = tok.split(".", 1)
        return int_words(int(a or 0)) + " point " + " ".join(ONES[int(c)] for c in b if c.isdigit())
    return int_words(int(tok))


def _year_words(n: int) -> str:
    hi, lo = divmod(n, 100)
    if lo == 0:
        return int_words(hi) + " hundred"
    return int_words(hi) + (" oh " + ONES[lo] if lo < 10 else " " + int_words(lo))


def spoken_digits(s: str) -> str:
    """What a transcript writes as digits, read out the way the script is written ('41 years' -> forty one years,
    '100%' -> one hundred percent, '3 a.m.' and '3am' -> three am, '1990' -> nineteen ninety)."""
    s = (s or "").replace("’", "'")
    s = re.sub(r"\b([ap])\.\s?m\.?", r"\1m", s, flags=re.I)
    s = re.sub(r"\b(\d+)(?:st|nd|rd|th)\b", lambda m: int_words(int(m.group(1))), s)
    s = re.sub(r"(\d)([A-Za-z])", r"\1 \2", s)
    s = re.sub(r"\b(\d{1,2}):00\b", lambda m: int_words(int(m.group(1))), s)
    s = re.sub(r"\b(\d{1,2}):(\d\d)\b", lambda m: int_words(int(m.group(1))) + " " + (int_words(int(m.group(2))) if int(m.group(2)) >= 10
                                                                                      else "oh " + ONES[int(m.group(2))]), s)
    s = re.sub(r"\$(\d[\d,]*(?:\.\d+)?)", lambda m: _num_words(m.group(1)) + " dollars", s)
    s = re.sub(r"(\d[\d,]*(?:\.\d+)?)\s*%", lambda m: _num_words(m.group(1)) + " percent", s)
    s = re.sub(r"\b(1[1-9]\d\d)\b", lambda m: _year_words(int(m.group(1))), s)
    return re.sub(r"\d[\d,]*(?:\.\d+)?", lambda m: _num_words(m.group(0)), s)


def heard_tokens(word: str) -> list[str]:
    return tokens(spoken_digits(word))


_SPECIAL = {"the": 1, "every": 3, "everyone": 3, "business": 2, "different": 3, "family": 3, "probably": 3, "camera": 3,
            "vegetable": 4, "naturally": 4, "parasites": 3, "parasite": 3, "parasitology": 6, "parasitologist": 6,
            "biofilm": 3, "ricinoleic": 5, "fenbendazole": 4, "linzess": 2, "prescriptions": 3, "prescription": 3,
            "antidepressant": 5, "pharmaceutical": 5, "colonoscopy": 5, "tavio": 3, "castor": 2, "doctorate": 3,
            "realize": 3, "area": 3, "idea": 3, "ruth": 1, "tom": 1, "cdc": 3, "ibs": 3}


def syllables(word: str) -> int:
    w = word.lower().strip("'")
    if not w:
        return 0
    if w in _SPECIAL:
        return _SPECIAL[w]
    if word.isupper() and len(word) <= 4:
        return len(word)
    w = re.sub(r"'s$", "", w)
    w = re.sub(r"[^a-z]", "", w)
    if len(w) <= 3:
        return 1
    w = re.sub(r"(?:[^laeiouy]es|ed|[^laeiouy]e)$", "", w)
    w = re.sub(r"^y", "", w)
    return max(1, len(re.findall(r"[aeiouy]{1,2}", w)))


def pace(said: str, seconds: float) -> float:
    """Syllables a second needed to fill the clip: the model stretches speech to the clip, so a line that is too short
    for its length gets slow and mispronounced, one that is too long gets rushed."""
    body = said.strip()
    breaks = len(re.findall(r"[.!?;:,](?=\s)", body))
    syl = sum(syllables(w) for w in WORD_RE.findall(body))
    usable = float(seconds) - TAIL - PAUSE * (breaks + 1)
    return round(syl / max(usable, 0.5), 2)


# ---------------------------------------------------------------- take analysis (pure: unit-tested)
def _cut_before(heard: list[tuple[str, float, float]], j: int) -> float:
    """A cut in the gap before heard word j: up to 0.10 s before the word, never before the previous word has ended,
    never inside the word."""
    ws = heard[j][1]
    lo = heard[j - 1][2] + 0.03 if j > 0 else 0.0
    return round(max(0.0, min(max(lo, ws - 0.10), ws - 0.02)), 2)


def _heard_at(opcodes: list, k: int, n_heard: int) -> int:
    """Where expected word k sits among the heard words, also when it was misheard (the word heard in its place) or not
    heard at all (the next word that was)."""
    for op, i1, i2, j1, j2 in opcodes:
        if op == "insert" or not (i1 <= k < i2):
            continue
        if op == "equal":
            return j1 + (k - i1)
        if op == "replace":
            return j1 + (k - i1) * (j2 - j1) // (i2 - i1)
        return j1                                          # delete: not heard
    return n_heard


def analyze_take(expected: str, lead: str | None, transcript: dict | None, duration: float | None,
                 overlap: str | None = None, product_words: tuple[str, ...] = ("tavio",), end_level: dict | None = None) -> dict:
    """Compare what a take says with its line. expected = the line as said (lead-in + text);
    transcript = {available, words:[{w, s, e}], engine}; end_level = {end_db, mean_db} of the take's audio.
    -> {flags:[{level, code, text}], wer, missing, extra, heard, trim_in, after_overlap, speech_end, duration, engine, retry}
    The lead-in is not part of the word check (skipping it is not a fault); the cut is placed where the script begins,
    even when its first word was misheard."""
    flags: list[dict] = []
    out: dict = {"duration": round(duration, 2) if duration else None}
    if transcript and transcript.get("engine"):
        out["engine"] = transcript["engine"]
    if not transcript or not transcript.get("available", True) or not transcript.get("words"):
        unavailable = bool(transcript) and transcript.get("available") is False
        why = (transcript or {}).get("error") or "no speech found in the take"
        flags.append({"level": "info" if unavailable else "bad", "code": "NOT_CHECKED" if unavailable else "NO_SPEECH",
                      "text": ("Words not checked: " if unavailable else "No speech heard: ") + str(why)[:220]})
        out["flags"] = flags
        if unavailable or not transcript:
            out["retry"] = True                           # checked again once a word-timing engine is there
        return out
    raw: list[tuple[str, float, float]] = []
    for w in transcript["words"]:
        for t in heard_tokens(w.get("w", "")):
            raw.append((t, float(w.get("s", 0)), float(w.get("e", 0))))
    heard = collapse(raw)                                  # one entry per word, with its times
    if not heard:
        out["flags"] = [{"level": "bad", "code": "NO_SPEECH", "text": "No speech heard in the take"}]
        return out
    got = [h[0] for h in heard]
    lead_s = (lead or "").strip()
    text = expected.strip()
    if lead_s and text.startswith(lead_s):
        text = text[len(lead_s):]
    lead_t, text_t = norm_tokens(lead_s), norm_tokens(text)
    exp = lead_t + text_t
    lead_n = len(lead_t)
    ops = difflib.SequenceMatcher(None, exp, got, autojunk=False).get_opcodes()
    j0 = _heard_at(ops, lead_n, len(got))                  # where the script begins in the take
    speech_end = heard[-1][2]
    out["speech_end"] = round(speech_end, 2)
    out["heard"] = " ".join(got)[:600]

    # the script part on its own: words against the text, the lead-in left out
    got_s = got[j0:]
    sm = difflib.SequenceMatcher(None, text_t, got_s, autojunk=False)
    pos: dict[int, int] = {}
    missing, extra, errors = [], [], 0
    for op, i1, i2, k1, k2 in sm.get_opcodes():
        if op == "equal":
            for k in range(i2 - i1):
                pos[i1 + k] = k1 + k
            continue
        if op == "replace":
            said_w, heard_w = "".join(text_t[i1:i2]), "".join(got_s[k1:k2])
            if said_w == heard_w:                      # "healthcare" heard as "health care": the same words
                for k in range(i2 - i1):
                    pos[i1 + k] = k1 + min(k, k2 - k1 - 1)
                continue
            if i2 - i1 <= 2 and difflib.SequenceMatcher(None, said_w, heard_w).ratio() >= 0.6:
                missing.extend(text_t[i1:i2])          # a rare word heard in pieces ("Fen bend as all"): one difference
                extra.extend(got_s[k1:k2])
                errors += 1
                continue
        if op in ("delete", "replace"):
            missing.extend(text_t[i1:i2])
        if op in ("insert", "replace"):
            extra.extend(got_s[k1:k2])
        errors += max(i2 - i1, k2 - k1)
    n = max(len(text_t), 1)
    out |= {"wer": round(errors / n, 3), "missing": missing[:12], "extra": extra[:12]}

    def timing_flags() -> None:
        if duration:
            loud_end = bool(end_level and end_level.get("end_db") is not None and end_level.get("mean_db") is not None
                            and end_level["end_db"] >= end_level["mean_db"] - 3 and duration - speech_end < 0.6)
            if duration - speech_end < 0.12 or loud_end:
                flags.append({"level": "bad", "code": "CUT_OFF", "text": "She is still speaking at the last frame: the end may be cut off"})
            elif duration - speech_end > 1.6:
                flags.append({"level": "warn", "code": "TAIL_SILENCE", "text": f"{duration - speech_end:.1f} s of silence at the end"})
        if heard[0][1] > 1.0:
            flags.append({"level": "warn", "code": "LATE_START", "text": f"Speech starts late ({heard[0][1]:.1f} s)"})

    matched = len(pos)
    if text_t and (not got_s or (len(text_t) > 4 and len(got_s) <= 2 and matched < len(text_t) - 2)):
        # (almost) nothing after the lead-in: a take that stops at once, not a different text
        flags.append({"level": "bad", "code": "ENDS_EARLY", "text": "She says only the lead-in: the line itself is missing" if not got_s
                      else f"She stops after '{' '.join(got_s)}': the rest of the line is missing"})
        timing_flags()
        out["flags"] = flags
        return out
    if matched / n < 0.5 and matched / max(len(got_s), 1) < 0.6:
        # another text altogether (not a line that stops early): no cut can be placed from words that were never said
        flags.append({"level": "bad", "code": "OFF_SCRIPT", "text": f"She says something else: heard '{' '.join(got[:14])}{' ...' if len(got) > 14 else ''}'"})
        timing_flags()
        out["flags"] = flags
        return out

    # the cut: where the script begins (after the last lead-in word, before the first script word, heard right or not)
    if lead_n:
        lead_heard = sum(1 for op, i1, i2, _, _ in ops if op == "equal" for i in range(i1, i2) if i < lead_n)
        if j0 >= len(got):
            flags.append({"level": "warn", "code": "LEAD_MISSING", "text": "No script word was heard after the lead-in: check the cut by eye"})
        else:
            out["trim_in"] = _cut_before(heard, j0)
            merged = any(op == "replace" and i1 < lead_n < i2 for op, i1, i2, _, _ in ops)
            if j0 == 0 and merged:
                flags.append({"level": "warn", "code": "LEAD_UNCLEAR", "text": "The lead-in ran into the first word: the cut keeps both, check it by eye"})
            elif j0 == 0:
                flags.append({"level": "warn", "code": "LEAD_MISSING", "text": "She did not say the lead-in: the line starts straight away"})
            elif lead_heard == 0:
                flags.append({"level": "warn", "code": "LEAD_UNCLEAR", "text": "The lead-in was not heard clearly: the cut sits before the first script word"})
    ov_n = len(norm_tokens(overlap or ""))
    if ov_n and ov_n < len(text_t):
        j_after = _heard_at(ops, lead_n + ov_n, len(got))
        if j0 < j_after < len(got):
            out["after_overlap"] = _cut_before(heard, j_after)

    # words: the end missing (she stopped) is told apart from words misheard at the end (she said them)
    last_i = max(pos) if pos else -1
    tail = text_t[last_i + 1:]
    heard_after = (len(got_s) - 1 - pos[last_i]) if pos else len(got_s)
    ends_early = bool(tail) and heard_after < max(1, len(tail) // 2)
    if ends_early:
        flags.append({"level": "bad", "code": "ENDS_EARLY", "text": f"The take stops before the line ends: missing '{' '.join(tail[:8])}'"})
    mid_missing = missing[:len(missing) - len(tail)] if ends_early and missing[-len(tail):] == tail else list(missing)
    mid_err = errors - (len(tail) if ends_early else 0)
    mid_extra = list(extra)
    prod = []
    for pw in product_words:
        if pw in text_t and pw not in got:
            near = difflib.get_close_matches(pw, got, n=1, cutoff=0.5)
            prod.append({"level": "warn" if near else "bad", "code": "PRODUCT_NEAR" if near else "PRODUCT_NAME",
                         "text": f"'{pw.title()}' heard as '{near[0]}': listen to how she says it" if near else f"'{pw.title()}' not heard"})
            if near and pw in mid_missing and near[0] in mid_extra:   # told once, by the product flag
                mid_missing.remove(pw)
                mid_extra.remove(near[0])
                mid_err -= 1
    # one word off is a slip or the engine mishearing a rare word; real trouble is several words off
    if mid_err >= 3 or len(mid_missing) >= 3 or (mid_err >= 2 and mid_err / n > 0.12):
        flags.append({"level": "bad", "code": "WORDS", "text": "Words differ from the script" + (f": missing '{' '.join(mid_missing[:6])}'" if mid_missing else "")
                      + (f"; heard '{' '.join(mid_extra[:6])}'" if mid_extra else "")})
    elif mid_missing or mid_extra:
        flags.append({"level": "warn", "code": "WORDS_MINOR", "text": "Small word difference" + (f": missing '{' '.join(mid_missing[:4])}'" if mid_missing else "")
                      + (f"; heard '{' '.join(mid_extra[:4])}'" if mid_extra else "")})
    timing_flags()
    flags.extend(prod)
    out["flags"] = flags
    return out


# ---------------------------------------------------------------- check runs (one at a time per kit)
_LOCKS: dict[str, asyncio.Lock] = {}
_RUNNING: dict[str, dict] = {}       # slug -> {media: [...], started}
_LAST_RUN: dict[str, dict] = {}      # slug -> {words_by, note, at}
_KICKED: dict[str, float] = {}       # slug -> monotonic time the page last started checks
_TASKS: set = set()                  # background check runs in progress
_NOT_LOCAL: dict[str, float] = {}    # media id -> monotonic time a take was not on disk (skipped for a while)
NOT_LOCAL_WAIT_S = 300
_COLLECTING: set[str] = set()        # kits being collected (one collect at a time per kit)
COLLECT_BUDGET_S = 110
_FORCE_SINCE: dict[str, tuple[float, str]] = {}   # slug -> (monotonic, iso) start of a force re-check
FORCE_SESSION_S = 1800
RETRY_AFTER_S = 600                  # collect checks a take whose last check failed again only after this


def _lock(slug: str) -> asyncio.Lock:
    return _LOCKS.setdefault(slug, asyncio.Lock())


def kick_checks(k: "UgcKit") -> bool:
    """Start checking new takes in the background (the review page calls this on every refresh): only takes never checked,
    at most every CHECK_EVERY_S seconds, never two runs at once, never the browser (a take not on disk yet waits)."""
    slug = k.slug
    if not k.project or _lock(slug).locked() or time.monotonic() - _KICKED.get(slug, 0.0) < CHECK_EVERY_S:
        return False
    done, now = k.checks(), time.monotonic()
    if not any(o["mediaId"] not in done and now - _NOT_LOCAL.get(o["mediaId"], -1e9) >= NOT_LOCAL_WAIT_S
               for lid in k.line_ids for o in k._outputs_full("line", lid)):
        return False
    _KICKED[slug] = time.monotonic()
    path = k.path

    async def job() -> None:
        try:
            await Kit(slug, path).load().run_checks(allow_browser=False, limit=CHECK_BATCH)
        except Exception as err:  # noqa: BLE001 - a background check never breaks the page
            LOG.warn(f"kit {slug}: background take checks failed: {err}")
    task = asyncio.get_running_loop().create_task(job())
    _TASKS.add(task)                                  # a task nobody holds can be collected before it ends
    task.add_done_callback(_TASKS.discard)
    return True


async def _end_level(path: Path) -> dict | None:
    """Loudness of the last 0.25 s against the whole take (speech still going at the end = cut off)."""
    from app.mcp import media as M
    try:
        whole = await M.audio_summary(path)
        code, _o, err = await M._run([M._tool("ffmpeg"), "-hide_banner", "-sseof", "-0.25", "-i", str(path), "-vn", "-af", "volumedetect",
                                      "-f", "null", "-"], 60)
    except Exception:  # noqa: BLE001
        return None
    m = re.search(r"mean_volume:\s*(-?[\d.]+) dB", err.decode(errors="replace"))
    if code != 0 or not m or not whole.get("audio"):
        return None
    return {"end_db": float(m.group(1)), "mean_db": whole.get("mean_db")}


# ---------------------------------------------------------------- the kit
class UgcKit(Kit):
    stages = UGC_STAGES
    category = "ugc"

    # ------------------------------------------------------------ reading kit.py
    def _read(self, mod) -> None:
        def need(cond: bool, msg: str) -> None:
            if not cond:
                raise KitError(msg)
        fmt = getattr(mod, "FORMAT", {}) or {}
        need(isinstance(fmt, dict), "FORMAT must be a dict")
        title = getattr(mod, "TITLE", None) or self.state.get("title") or self.slug
        self.format = {"aspect": "9:16", "line_model": OMNI_12, "frame_model": "Nano Banana 3", "frame_quantity": 4,
                       "file_prefix": re.sub(r"[^A-Za-z0-9]", "", str(title)) or self.slug} | dict(fmt)
        band = self.format.get("pace") or (PACE_LO, PACE_HI)
        need(isinstance(band, (list, tuple)) and len(band) == 2 and all(isinstance(x, (int, float)) for x in band) and 0 < band[0] < band[1],
             "FORMAT pace must be [lowest, highest] syllables a second, e.g. [3.0, 4.4]")
        self.pace_band = (float(band[0]), float(band[1]))
        direction = getattr(mod, "DIRECTION", None)
        need(direction is None or isinstance(direction, str), "DIRECTION must be text (how the avatar performs, read from the reference)")
        self.direction = (direction or "").strip() or None
        sections = getattr(mod, "SECTIONS", []) or []
        need(isinstance(sections, (list, tuple)) and all(isinstance(s, (list, tuple)) and len(s) == 2 and all(isinstance(x, str) for x in s) for s in sections),
             "SECTIONS must be a list of (section id, name)")
        self.sections = [tuple(s) for s in sections]
        script = getattr(mod, "SCRIPT", {}) or {}
        need(isinstance(script, dict) and all(isinstance(k, str) and isinstance(v, str) for k, v in script.items()), "SCRIPT must be a dict of section id -> text")
        self.script = dict(script)
        refs = getattr(mod, "REFS", {}) or {}
        need(isinstance(refs, dict) and all(isinstance(k, str) and k.startswith("@") and isinstance(v, str) for k, v in refs.items()),
             "REFS must be a dict of '@name' -> file path (relative to the kit folder or absolute)")
        self.refs = dict(refs)
        master = getattr(mod, "MASTER", {}) or {}
        need(isinstance(master, dict) and all(isinstance(v, str) for v in master.values()), "MASTER must be a dict of frame id -> prompt template")
        self.master = dict(master)
        say = getattr(mod, "SAY", {}) or {}
        need(isinstance(say, dict) and all(isinstance(k, str) and isinstance(v, str) for k, v in say.items()), "SAY must be a dict of word -> sentence")
        self.say = dict(say)
        # a song animation: no avatar lines - characters are AVATAR frames, the scenes are on the B-rolls tab
        self.scenes_only = bool(getattr(mod, "SCENES_ONLY", False))
        page = getattr(mod, "PAGE", {}) or {}
        need(isinstance(page, dict) and all(isinstance(v, str) for v in page.values()), "PAGE must be a dict of label -> text")
        self.page_labels = dict(page)
        self.avatars, self.avatar_ids = {}, []
        for a in list(getattr(mod, "AVATAR", []) or []):
            need(isinstance(a, dict) and isinstance(a.get("id"), str) and ID_RE.match(a["id"]), "every AVATAR entry needs a short string id ('A', 'B')")
            need(bool(a.get("file") or a.get("prompt")), f"frame {a['id']}: give file=... (a frame you made) or prompt=... (to generate it)")
            for f in ("file", "prompt", "name", "model", "note", "aspect", "flow_name"):
                need(a.get(f) is None or isinstance(a[f], str), f"frame {a['id']}: {f} must be text")
            need(a.get("quantity") is None or (isinstance(a["quantity"], int) and 1 <= a["quantity"] <= 4), f"frame {a['id']}: quantity must be 1 to 4")
            need(a["id"] not in self.avatars, f"frame {a['id']} is defined twice")
            self.avatars[a["id"]] = a
            self.avatar_ids.append(a["id"])
        self.lines, self.line_ids, self.dup_line_ids = {}, [], []
        for ln in list(getattr(mod, "LINES", []) or []):
            need(isinstance(ln, dict) and isinstance(ln.get("id"), str), "every line needs a string id (use line(id=..., ...))")
            for f in ("section", "lead", "text", "frame", "end", "move", "energy", "overlap", "note", "model", "extra"):
                need(ln.get(f) is None or isinstance(ln[f], str), f"line {ln['id']}: {f} must be text")
            need(isinstance(ln.get("seconds"), (int, float, str)), f"line {ln['id']}: seconds is required (3 to 15 on Omni 1.2, 4, 6 or 8 on Veo)")
            if ln["id"] in self.lines:
                self.dup_line_ids.append(ln["id"])
            else:
                self.line_ids.append(ln["id"])
            self.lines[ln["id"]] = ln
        # the review page's choices (line_overrides.json) win over kit.py: the kit's line model, a line's seconds and lead-in
        self.kit_lines = {lid: dict(ln) for lid, ln in self.lines.items()}       # as kit.py wrote them
        self.overrides = read_overrides(self.path)
        om = self.overrides.get("line_model")
        if isinstance(om, str) and om.strip():
            self.format["line_model"] = canonical_model(om.strip()) or om.strip()
        for lid, o in (self.overrides.get("lines") or {}).items():
            if lid in self.lines and isinstance(o, dict):
                ln = dict(self.lines[lid])
                if isinstance(o.get("seconds"), (int, float)) and not isinstance(o.get("seconds"), bool):
                    ln["seconds"] = int(o["seconds"])
                if isinstance(o.get("lead"), str):
                    ln["lead"] = o["lead"]
                self.lines[lid] = ln
        # the animation blocks stay empty, so the inherited helpers have nothing to trip on
        self.clips, self.clip_ids, self.dup_clip_ids, self.sheets, self.sheet_ids, self.dup_sheet_ids = {}, [], [], {}, [], []
        self.cast, self.cont = {}, {}
        self.state["title"] = title
        self.state["brand"] = getattr(mod, "PRODUCT", None)
        self.state["category"] = "ugc"
        self.state.setdefault("thinking", {})
        if getattr(mod, "PROJECT", None) and not self.state.get("project"):
            self.state["project"] = getattr(mod, "PROJECT")

    # ------------------------------------------------------------ ids, tags, files
    def tag(self, stage: str, cid: str) -> str:
        base = {"avatar": f"AV-{cid}", "line": cid}.get(stage)
        if base is None:
            raise KitError(f"stage must be one of {self.stages}")
        return (self.state.get("tag_prefix") or "") + base

    def ids_of(self, stage: str) -> list[str]:
        if stage == "avatar":
            return [a for a in self.avatar_ids if self.avatars[a].get("prompt")]
        if stage == "line":
            return list(self.line_ids)
        return []

    def file_path(self, rel: str) -> Path:
        p = Path(rel)
        return p if p.is_absolute() else (self.path / p)

    def seconds_of(self, lid: str) -> int:
        return int(float(str(self.lines[lid].get("seconds")).strip().rstrip("s")))

    def _secs(self, lid: str) -> int | None:
        try:
            return self.seconds_of(lid)
        except ValueError:
            return None

    def model_of(self, lid: str) -> str:
        return canonical_model(self.lines[lid].get("model") or self.format["line_model"]) or ""

    def frame_of(self, lid: str) -> str:
        return self.lines[lid].get("frame") or "A"

    def end_of(self, lid: str) -> str | None:
        """The frame a position-change line ends on (end=...), else None."""
        return self.lines[lid].get("end") or None

    def master_of(self, fid: str) -> str | None:
        """The master prompt of a frame: MASTER[frame], else MASTER['*']."""
        return self.master.get(fid) or self.master.get("*")

    def stage_state(self, stage: str, cid: str) -> dict:
        if stage == "avatar":
            a = self.avatars.get(cid) or {}
            if a.get("file") and not a.get("prompt"):
                return {"state": "approved", "file": a["file"]}
            return super().stage_state(stage, cid)
        s = super().stage_state(stage, cid)
        if stage == "line" and cid in self.lines and s["state"] in ("generated", "approved"):
            n = s.get("approved_attempt") if s["state"] == "approved" else s.get("attempt")
            if self.old_frame(cid, n):
                s["old_frame"] = True
                if s["state"] == "generated":
                    s["state"] = "stale"          # made from a picture that is no longer the frame: ready for a new take
        return s

    # ------------------------------------------------------------ which picture a take was made from
    def _attempt(self, stage: str, cid: str, n: int | None) -> dict | None:
        """Attempt n of an item, or its latest attempt when n is None."""
        if n is None:
            return self._latest(stage, cid)
        return next((a for a in (self._shot(stage, cid) or {}).get("attempts") or [] if a.get("n") == n), None)

    def frame_refs(self, fid: str) -> set[str]:
        """Everything that stands for the current PICTURE of a frame: the file you gave or the approved take, and every
        upload of that same picture under the standard name (re-uploading it never makes its takes old)."""
        cur = self.frame_media(fid)
        if not cur:
            return set()
        return {str(cur).lower()} | {r["mediaId"].lower() for r in self._matching_names(fid)}

    def frame_known_refs(self, fid: str) -> set[str]:
        """Every picture this frame has ever had: its file, all its takes, every upload of it."""
        a = self.avatars.get(fid) or {}
        out = {r["mediaId"].lower() for r in self._name_records(fid)}
        if a.get("file") and not a.get("prompt"):
            out.add(str(self.file_path(a["file"])).lower())
        else:
            out |= {o["mediaId"].lower() for o in self._outputs_full("avatar", fid)}
        return out

    def old_frame(self, lid: str, attempt_n: int | None = None) -> bool:
        """Was this take (the latest one, or attempt n) made from another picture than the line's frame now is - another take
        of the frame approved, the frame redone, a frame of an earlier version of the kit? While the frame has no approved
        picture, only a take made from a picture this frame never had is old. A take without a recorded start frame is
        never called old; a move line's take made without its end frame is."""
        a = self._attempt("line", lid, attempt_n)
        if not a:
            return False
        for role, fid in (("start", self.frame_of(lid)), ("end", self.end_of(lid))):
            if not fid:
                continue
            used = {str(v).lower() for v in ((a.get("refs") or {}).get(role), (a.get("resolved_refs") or {}).get(role)) if v}
            if not used:
                if role == "start":
                    return False
                return True                               # the line moves now, the take was made without the end frame
            cur = self.frame_refs(fid)
            if cur:
                if not (used & cur):
                    return True
            elif not (used & self.frame_known_refs(fid)):
                return True
        return False

    def frame_media(self, fid: str) -> str | None:
        """What a line attaches as its start frame: the file you gave, or the approved take of a generated frame."""
        a = self.avatars.get(fid)
        if not a:
            return None
        if a.get("file") and not a.get("prompt"):
            return str(self.file_path(a["file"]))
        return self.media_of("avatar", fid, need_approved=True)

    def _ref_media(self, ref: str) -> str:
        key = ref.lstrip("@")
        if key in self.avatars:
            m = self.frame_media(key)
            if not m:
                raise KitError(f"@{key}: frame {key} is not approved yet")
            return m
        if f"@{key}" in self.refs:
            return str(self.file_path(self.refs[f"@{key}"]))
        raise KitError(f"@{key} is neither a frame in AVATAR nor a reference in REFS")

    # ------------------------------------------------------------ standard names in Flow (the @ menu)
    def flow_base(self, key: str) -> str:
        """The standard name of an image in the Flow project, without the extension: a reference's own @name
        (@Tavio_Bottle -> Tavio_Bottle), a frame's flow_name, else <PREFIX>_<id> (DCT1356_A1)."""
        k = key.lstrip("@")
        if k in self.avatars:
            return self.avatars[k].get("flow_name") or f"{self.format.get('file_prefix') or self.slug}_{k}"
        return k

    def named(self, key: str) -> dict | None:
        """The newest upload under the standard name recorded for this frame / reference (whatever picture it showed)."""
        recs = self._name_records(key)
        return recs[0] if recs else None

    def _name_records(self, key: str) -> list[dict]:
        """Every upload made for this frame / reference, newest first (the record and its history)."""
        rec = (self.state.get("flow_names") or {}).get(key.lstrip("@"))
        if not isinstance(rec, dict):
            return []
        out = [rec] + [h for h in rec.get("history") or [] if isinstance(h, dict)]
        return [r for r in out if r.get("mediaId") and r.get("name")]

    def _matching_names(self, key: str) -> list[dict]:
        """The uploads (newest first) that show the current picture of this frame / reference."""
        k = key.lstrip("@")
        recs = self._name_records(k)
        if not recs:
            return []
        if k in self.avatars:
            cur = self.frame_media(k)
            if not cur:
                return []
            is_file = Path(str(cur)).is_absolute()
            sha = self._file_sha(Path(str(cur))) if is_file else None
            return [r for r in recs if str(r.get("source") or "").lower() == str(cur).lower() and (not is_file or r.get("sha") == sha)]
        if f"@{k}" in self.refs:
            sha = self._file_sha(self.file_path(self.refs[f"@{k}"]))
            return [r for r in recs if r.get("sha") == sha]
        return []

    def _file_sha(self, path: Path) -> str | None:
        try:
            st = path.stat()
        except OSError:
            return None
        key = (str(path), st.st_mtime_ns, st.st_size)
        if key not in _SHA_CACHE:
            from app.mcp.refs import sha256_file
            if len(_SHA_CACHE) > 512:
                _SHA_CACHE.clear()
            _SHA_CACHE[key] = sha256_file(path)
        return _SHA_CACHE[key]

    def named_current(self, key: str) -> dict | None:
        """The newest upload under the standard name that shows the current picture: the same approved take of a frame, the
        same content of a file (going back to an earlier take reuses its upload; a changed file goes up as <name>_v2)."""
        recs = self._matching_names(key)
        return recs[0] if recs else None

    def named_keys(self, stage: str, cid: str) -> list[str]:
        """The frames and references an item puts in front of Flow: the @names of a frame's prompt, a line's start (and end)
        frame."""
        if stage == "avatar":
            return list(dict.fromkeys(REF_RE.findall(self.avatars[cid].get("prompt") or "")))
        return [f for f in (self.frame_of(cid), self.end_of(cid)) if f]

    def _asset_known(self, media_id: str) -> bool:
        from app.mcp import kit as KM                 # the kits' ledger (the same object the base kit reads)
        return bool(self.project) and media_id.lower() in (KM.ledger.project(self.project).get("assets") or {})

    def _free_flow_name(self, base: str, ext: str, sha: str | None, live: dict | None = None) -> str:
        """base+ext, or base_v2+ext, _v3... when the project already holds ANOTHER picture under that name (Flow's @ menu
        would show two images with one name). live: {media id: title} of the project now, when Flow's listing answered."""
        from app.mcp import backend, kit as KM
        taken: dict[str, set] = {}
        assets = KM.ledger.project(self.project).get("assets") or {}
        for a in assets.values():
            if a.get("title"):
                taken.setdefault(a["title"], set()).add(a.get("sha256"))
        try:
            titles = dict(backend.registry_media_titles(self.project) or {})
        except Exception:  # noqa: BLE001 - the registry is a cache; without it the ledger decides
            titles = {}
        titles.update(live or {})
        for mid, t in titles.items():
            if t and mid.lower() not in assets:
                taken.setdefault(t, set()).add(None)        # a picture of the project we did not upload: never reuse its name
        n = 1
        while True:
            name = f"{base}{'' if n == 1 else f'_v{n}'}{ext}"
            have = taken.get(name)
            if not have or have == {sha}:
                return name
            n += 1

    async def _local_source(self, key: str, allow_browser: bool) -> tuple[Path, str]:
        """The file to upload for a frame / reference, and what it stands for (the frame's file or approved take)."""
        from app.mcp import backend
        if key in self.avatars:
            cur = self.frame_media(key)
            if not cur:
                raise KitError(f"frame {key} is not approved yet")
            p = Path(str(cur))
            if p.is_absolute():
                if not p.is_file():
                    raise KitError(f"frame {key}: file {p} not found")
                return p, str(cur)
            r = await backend.ensure_local_media(self.project, cur, allow_browser=allow_browser)
            if not r.get("ok"):
                raise KitError(f"frame {key}: the approved take is not on this PC yet ({str(r.get('error') or 'not downloaded')[:120]})")
            return Path(r["path"]), str(cur)
        p = self.file_path(self.refs[f"@{key}"])
        if not p.is_file():
            raise KitError(f"@{key}: file {self.refs['@' + key]} not found")
        return p, str(p)

    def _remember_name(self, key: str, rec: dict) -> None:
        """Record an upload under its standard name without overwriting marks made on the page meanwhile."""
        fresh = _load_json(self.state_file, None)
        if isinstance(fresh, dict):
            fresh.setdefault("events", [])
            fresh.setdefault("marks", {})
            self.state = fresh
        names = self.state.setdefault("flow_names", {})
        old = names.get(key) if isinstance(names.get(key), dict) else None
        if old:
            hist = [{k2: v for k2, v in old.items() if k2 != "history"}] + [h for h in old.get("history") or [] if isinstance(h, dict)]
            rec = rec | {"history": [h for h in hist if h.get("mediaId") != rec.get("mediaId")][:24]}
        names[key] = rec
        self.event(f"{key} is in Flow as {rec['name']}")

    async def ensure_named(self, keys: list[str], *, allow_browser: bool = True, budget_s: float = NAME_BUDGET_S, force: bool = False) -> dict:
        """Put each frame / reference into the Flow project under its standard name, once: Flow names an upload after its
        file, and the prompt's @[name](id) is typed through Flow's own @ menu, which finds it by that name. A frame
        re-approved or a file changed goes up again as <name>_v2. Returns {named: {key: name}, errors: [...]}."""
        from app.mcp import refs as R
        if not self.project:
            raise KitError("the kit has no Flow project yet")
        named: dict[str, str] = {}
        errors: list[dict] = []
        todo = [k for k in dict.fromkeys(k.lstrip("@") for k in keys if k)]
        async with _NAME_LOCKS.setdefault(self.slug, asyncio.Lock()):   # two calls never upload one picture twice
            t0 = time.monotonic()
            live = await R.live_snapshot(self.project) if todo else None    # one look at the project: is each upload still there?
            pending: list[tuple] = []                                       # (key, path, source, sha, name) to upload
            for key in todo:
                if key not in self.avatars and f"@{key}" not in self.refs:
                    errors.append({"key": key, "error": f"@{key} is neither a frame in AVATAR nor a reference in REFS"})
                    continue
                # an upload of the current picture that is still in the project (the newest such one first)
                ok_rec = next((r for r in self._matching_names(key)
                               if (r["mediaId"].lower() in live if live is not None else (self._asset_known(r["mediaId"]) and not force))), None)
                if ok_rec:
                    if ok_rec is not self.named_current(key):          # a newer upload of it was deleted in Flow: use this one
                        self._remember_name(key, {k2: v for k2, v in ok_rec.items() if k2 != "history"})
                    named[key] = ok_rec["name"]
                    continue
                if time.monotonic() - t0 > budget_s:
                    errors.append({"key": key, "error": "not uploaded yet: this call used its time; call again", "retry": True})
                    continue
                try:
                    path, source = await self._local_source(key, allow_browser)
                    ext = path.suffix.lower().replace(".jpeg", ".jpg")
                    if ext not in (".png", ".jpg", ".webp", ".gif"):
                        errors.append({"key": key, "error": f"{path.name}: Flow takes png, jpg, webp or gif pictures"})
                        continue
                    sha = self._file_sha(path)
                    name = self._free_flow_name(self.flow_base(key), ext, sha, live)
                except KitError as err:
                    errors.append({"key": key, "error": str(err)})
                    continue
                except Exception as err:  # noqa: BLE001 - the browser busy, closed or lost: report it, keep the others
                    errors.append({"key": key, "error": f"{type(err).__name__}: {str(err)[:160]}", "retry": True})
                    continue
                pending.append((key, path, source, sha, name))
            # every picture at once (2026-10-29): the hand-overs take turns, Flow's answers are awaited together (at most
            # the user's "uploads at once"); each picture keeps its own standard name, so none can take another's id
            ups = await asyncio.gather(*(R.upload_once(self.project, path, name=name, live=live, trust_ledger=not force)
                                         for key, path, source, sha, name in pending), return_exceptions=True)
            for (key, path, source, sha, name), up in zip(pending, ups):
                if isinstance(up, BaseException):     # the browser busy, closed or lost: report it, keep the others
                    errors.append({"key": key, "name": name, "error": f"{type(up).__name__}: {str(up)[:160]}", "retry": True})
                    continue
                if not up.get("ok"):
                    e = up.get("error") or {}
                    errors.append({"key": key, "name": name, "error": str(e.get("msg") or e.get("message") or e.get("code") or e)[:200] if isinstance(e, dict) else str(e)[:200]})
                    continue
                if live is not None:
                    live[up["mediaId"].lower()] = name
                self._remember_name(key, {"name": name, "mediaId": up["mediaId"].lower(), "sha": sha, "source": source, "at": iso_now_z()})
                named[key] = name
        return {"named": named, "errors": errors}

    def _mention(self, key: str, for_flow: bool) -> str:
        """@[Tavio_Bottle.jpg](<media id>) - Flow's @ mention of the image under its standard name. for_flow=False: what
        the prompt box shows (@[Tavio_Bottle.jpg]), or the name to come (@[DCT1356_A1]) before the upload."""
        rec = self.named_current(key)
        if rec:
            return f"@[{rec['name']}]({rec['mediaId']})" if for_flow else f"@[{rec['name']}]"
        if for_flow:
            raise KitError(f"@{key} is not in the Flow project under its standard name yet: flow_kit(action='refs')")
        return f"@[{self.flow_base(key)}]"

    # ------------------------------------------------------------ prompts
    def said(self, lid: str) -> str:
        """The lead-in and the line as she says them; a closing comma becomes a full stop (as the Prompt Generator did)."""
        ln = self.lines[lid]
        s = re.sub(r"[\s,;:]+$", "", f"{(ln.get('lead') or '').strip()} {(ln.get('text') or '').strip()}".strip())
        return s if s[-1:] in ".!?" else s + "."

    def say_text(self, lid: str) -> str:
        """What goes where {say} sits: the move of a position-change line, the SAY sentences of words in the line, its extra."""
        ln = self.lines[lid]
        text = ln.get("text") or ""
        out = (" " + ln["move"].strip()) if (ln.get("move") or "").strip() else ""
        out += "".join(" " + v.strip() for w, v in self.say.items() if re.search(rf"\b{re.escape(w)}\b", text, re.I))
        if (ln.get("extra") or "").strip():
            out += " " + ln["extra"].strip()
        return out

    def line_prompt(self, lid: str) -> str:
        tpl = self.master_of(self.frame_of(lid))
        if not tpl:
            raise KitError(f"{lid}: MASTER has no template for frame {self.frame_of(lid)} (and no '*' template)")
        return tpl.replace("{say}", self.say_text(lid)).replace("{line}", self.said(lid)).strip()

    def avatar_prompt(self, aid: str, for_flow: bool = False) -> tuple[str, list[str]]:
        """The frame's prompt with each @name as Flow's @ mention of that image under its standard name
        (@[Tavio_Bottle.jpg](<media id>)), never 'Image 1': FlowPilot types it through Flow's own @ menu, which attaches the
        image. for_flow=False: as the prompt box shows it (names only), also before the uploads."""
        order: list[str] = []

        def rep(m: re.Match) -> str:
            key = m.group(1)
            if key not in order:
                order.append(key)
            return self._mention(key, for_flow)
        prompt = REF_RE.sub(rep, self.avatars[aid].get("prompt") or "")
        return prompt.strip(), [f"@{k}" for k in order]

    def rendered(self, stage: str, cid: str) -> tuple[str, list[str]]:
        if stage == "avatar":
            return self.avatar_prompt(cid)
        if stage == "line":
            return self.line_prompt(cid), [f"@{f}" for f in (self.frame_of(cid), self.end_of(cid)) if f]
        raise KitError(f"stage must be one of {self.stages}")

    def _frame_ref(self, fid: str) -> str | None:
        """What a line attaches for a frame: its upload under the standard name when that shows the current picture, else
        the frame itself (the file you gave, or the approved take)."""
        rec = self.named_current(fid)
        return rec["mediaId"] if rec else self.frame_media(fid)

    def item(self, stage: str, cid: str) -> dict:
        if stage == "avatar":
            a = self.avatars[cid]
            prompt, _refs = self.avatar_prompt(cid, for_flow=True)      # the @ mentions attach the images: no ingredients list
            return {"tag": self.tag(stage, cid), "prompt": prompt, "mode": "image", "model": canonical_model(a.get("model") or self.format["frame_model"]),
                    "aspect_ratio": a.get("aspect") or self.format["aspect"], "quantity": int(a.get("quantity") or self.format["frame_quantity"])}
        if stage != "line":
            raise KitError(f"stage must be one of {self.stages}")
        start = self._frame_ref(self.frame_of(cid))
        if not start:
            raise KitError(f"{cid}: frame {self.frame_of(cid)} is not approved yet")
        if self._secs(cid) is None:
            raise KitError(f"{cid}: seconds must be a number ({lengths_text(seconds_allowed(self.model_of(cid)))} s)")
        it = {"tag": self.tag(stage, cid), "prompt": self.line_prompt(cid), "mode": "video", "model": self.model_of(cid),
              "aspect_ratio": self.format["aspect"], "seconds": self.seconds_of(cid), "quantity": 1, "start": start}
        end_f = self.end_of(cid)
        if end_f:
            end = self._frame_ref(end_f)
            if not end:
                raise KitError(f"{cid}: its end frame {end_f} is not approved yet")
            it["end"] = end
        return it

    # ------------------------------------------------------------ planning
    def _deps_ok(self, stage: str, cid: str) -> tuple[bool, str | None]:
        if stage == "avatar":
            for key in REF_RE.findall(self.avatars[cid].get("prompt") or ""):
                if key in self.avatars and key != cid and self.stage_state("avatar", key)["state"] != "approved":
                    return False, f"frame {key} not approved"
            return True, None
        for f in (self.frame_of(cid), self.end_of(cid)):
            if not f:
                continue
            if f not in self.avatars:
                return False, f"frame {f} is not in AVATAR"
            if self.stage_state("avatar", f)["state"] != "approved":
                return False, f"frame {f} not approved"
        return True, None

    def plan(self, stage: str | None = None) -> dict:
        """The base plan, with the lines' next step in the user's order: a first small batch, their review, the user's notes
        acted on before anything new is made, then the rest."""
        p = super().plan(stage)
        full = {lid: self.stage_state("line", lid) for lid in self.line_ids} if stage in (None, "line") else {}
        st = {lid: s["state"] for lid, s in full.items()}
        old = [lid for lid, s in full.items() if s.get("old_frame")]
        if old:
            p["old_frame"] = old                      # takes made from a picture that is no longer their frame
        kept = [lid for lid in old if st[lid] == "approved"]
        if kept:
            p["ask_user"] = (f"{len(kept)} approved line(s) were made from an old frame ({', '.join(kept[:8])}{', ...' if len(kept) > 8 else ''}): "
                             "ask the user whether to remake them - they mark them Redo on the page; never remake an approved line on your own")
        nxt = p.get("next") or ""
        if "stage='line')" not in nxt:
            return p
        ready = (p.get("ready") or {}).get("line") or []
        # a take made from an old frame does not count, approved or not: after a new frame the first small batch comes again
        fresh = {lid for lid in self.line_ids if not full[lid].get("old_frame")}
        started = [lid for lid in self.line_ids if self._latest("line", lid) and lid in fresh]
        fix = [lid for lid in started if st[lid] in ("redo", "failed")]
        approved = [lid for lid in self.line_ids if st[lid] == "approved" and lid in fresh]
        inflight = [lid for lid in self.line_ids if st[lid] in ("queued", "generating")]
        if not started:
            first = ready[:FIRST_BATCH]
            rest = len(ready) - len(first)
            p["next"] = (f"flow_generate(kit='{self.slug}', stage='line', ids={first!r}, allow_paid=True)  # a first small batch: the user "
                         "hears the voice and sees the look" + (f" before the other {rest} line(s) are made" if rest else ""))
        elif fix:
            p["next"] = (f"act on the user's notes before making anything new: {len(fix)} line(s) sent back or failed ({', '.join(fix[:6])}"
                         f"{', ...' if len(fix) > 6 else ''}). Change kit.py for each note (flow_kit(action='status') lists them; a failed take "
                         f"shows Flow's error), validate, then flow_generate(kit='{self.slug}', stage='line', ids={fix[:12]!r}, allow_paid=True)")
        elif not approved:
            p["next"] = ("flow_wait(all=true): the first takes are still generating; then the user reviews them on the kit page" if inflight else
                         "the first takes wait for the user's review on the kit page; once they approve the voice and look: "
                         f"flow_generate(kit='{self.slug}', stage='line', allow_paid=True)  # {len(ready)} item(s)")
        else:
            p["next"] = nxt.replace("stage='line')", "stage='line', allow_paid=True)")
        return p

    def redo_list(self) -> dict[str, list[dict]]:
        """Redo notes of frames and lines still in the kit (a line split or removed leaves its old note behind)."""
        live = {"avatar": set(self.ids_of("avatar")), "line": set(self.line_ids)}
        out: dict[str, list[dict]] = {}
        for key, m in self.state["marks"].items():
            if m.get("mark") != "redo":
                continue
            st, cid = key.split(":", 1)
            if cid in live.get(st, ()) and self.stage_state(st, cid)["state"] == "redo":
                out.setdefault(st, []).append({"id": cid, "note": m.get("note")})
        return out

    def set_mark(self, stage: str, cid: str, mark: str, note: str | None = None, media_id: str | None = None) -> dict:
        if mark in (None, "", "clear") and stage in self.stages and cid not in self.ids_of(stage) and f"{stage}:{cid}" in self.state["marks"]:
            self.state["marks"].pop(f"{stage}:{cid}")          # the mark of a line that is no longer in the kit
            self.event(f"unmark {stage} {cid} (no longer in the kit)")
            return {"mark": "", "note": None, "removed": True}
        return super().set_mark(stage, cid, mark, note, media_id)

    # ------------------------------------------------------------ validation
    def validate(self) -> dict:
        errors: list[str] = []
        warnings: list[str] = []
        if not self.line_ids and not self.scenes_only:
            errors.append("LINES is empty")
        for d in self.dup_line_ids:
            errors.append(f"line {d} is defined twice")
        if not self.avatar_ids:
            errors.append("AVATAR is empty: give at least frame A")
        if self.format.get("aspect") not in VIDEO_RATIOS:
            errors.append(f"FORMAT aspect '{self.format.get('aspect')}' must be one of {VIDEO_RATIOS}")
        if canonical_model(self.format.get("line_model")) not in VIDEO_MODELS:
            errors.append(f"FORMAT line_model '{self.format.get('line_model')}' is not a Flow video model ({' | '.join(VIDEO_MODELS)})")
        if canonical_model(self.format.get("frame_model")) not in IMAGE_MODELS:
            errors.append(f"FORMAT frame_model '{self.format.get('frame_model')}' is not a Flow image model ({' | '.join(IMAGE_MODELS)})")
        if not FLOW_NAME_RE.match(str(self.format.get("file_prefix") or self.slug)) or len(str(self.format.get("file_prefix") or "")) > 40:
            errors.append(f"FORMAT file_prefix '{self.format.get('file_prefix')}' must be up to 40 letters, digits, _ or - (it names the files and the frames in Flow)")
        for key in self.refs:
            if key.lstrip("@") in self.avatars:
                errors.append(f"REFS {key}: a frame has the same id - give the reference another name")
            elif not REF_RE.fullmatch(key) or len(key) > 61:
                errors.append(f"REFS {key}: the name must be up to 60 letters, digits and _ (it is the picture's name in Flow)")
        for aid in self.avatar_ids:
            a = self.avatars[aid]
            if a.get("flow_name") and not FLOW_NAME_RE.match(a["flow_name"]):
                errors.append(f"frame {aid}: flow_name '{a['flow_name']}' must be letters, digits, _ or - (no extension)")
            if a.get("file") and not a.get("prompt") and not self.file_path(a["file"]).exists():
                errors.append(f"frame {aid}: file {a['file']} not found in {self.path}")
            if a.get("model") and canonical_model(a["model"]) not in IMAGE_MODELS:
                errors.append(f"frame {aid}: model '{a['model']}' is not a Flow image model")
            if re.search(r"\bImages? \d\b", a.get("prompt") or ""):
                warnings.append(f"frame {aid}: the prompt says 'Image n' - reference each picture by its @name (it goes to Flow as an @ mention of the named image)")
            for key in REF_RE.findall(a.get("prompt") or ""):
                if key == aid:
                    errors.append(f"frame {aid}: its prompt attaches itself (@{key})")
                elif key not in self.avatars and f"@{key}" not in self.refs:
                    errors.append(f"frame {aid}: @{key} is neither a frame nor a reference in REFS")
        for key, rel in self.refs.items():
            if not self.file_path(rel).exists():
                errors.append(f"REFS {key}: file {rel} not found")
        for fid, tpl in self.master.items():
            if "{line}" not in tpl:
                errors.append(f"MASTER {fid}: the template needs {{line}} where the line goes")
        sec_ids = [s for s, _ in self.sections]
        by_section: dict[str, list[str]] = {}
        for lid in self.line_ids:
            ln = self.lines[lid]
            where = f"line {lid}"
            if not ID_RE.match(lid):
                errors.append(f"{where}: id must be short letters, digits, - or _")
            sec = ln.get("section") or ""
            if sec_ids and sec not in sec_ids:
                errors.append(f"{where}: section '{sec}' is not in SECTIONS")
            by_section.setdefault(sec, []).append(lid)
            if not (ln.get("text") or "").strip():
                errors.append(f"{where}: text is empty")
                continue
            try:
                sec_n = self.seconds_of(lid)
            except ValueError:
                errors.append(f"{where}: seconds must be a number")
                continue
            model = self.model_of(lid)
            if model not in VIDEO_MODELS:
                errors.append(f"{where}: model '{ln.get('model')}' is not a Flow video model")
            allowed = seconds_allowed(model)
            if sec_n not in allowed:
                errors.append(f"{where}: {sec_n} s is not a length {model} makes ({lengths_text(allowed)} s)")
            f = self.frame_of(lid)
            if f not in self.avatars:
                errors.append(f"{where}: frame {f} is not in AVATAR")
            elif not self.master_of(f):
                errors.append(f"{where}: MASTER has no template for frame {f} (and no '*' template)")
            end_f = self.end_of(lid)
            if end_f:
                if end_f not in self.avatars:
                    errors.append(f"{where}: end frame {end_f} is not in AVATAR")
                elif end_f == f:
                    errors.append(f"{where}: the end frame is its own start frame - a position change needs another frame")
                if not (ln.get("move") or "").strip():
                    warnings.append(f"{where}: it moves from frame {f} to {end_f} but has no move=... - say what she does in between "
                                    "('She walks to the white chair and sits down while she talks.')")
            elif (ln.get("move") or "").strip():
                warnings.append(f"{where}: move= without end= has no picture to land on - give end='<frame>' or put the action in extra=")
            lead = ln.get("lead") or ""
            known_leads = [r["text"] for r in lead_ins()]
            if lead and lead not in known_leads:
                warnings.append(f"{where}: lead-in '{lead}' is not one of {', '.join(known_leads)}")
            pc = pace(self.said(lid), sec_n)
            lo, hi = self.pace_band
            if pc > hi:
                warnings.append(f"{where}: {pc} syllables a second to fill {sec_n} s - rushed (aim {lo}-{hi}); shorten it or give it more time")
            elif pc < lo and not end_f:                # a position change takes time of its own: a slow line is fine there
                warnings.append(f"{where}: {pc} syllables a second to fill {sec_n} s - too few words for the clip (aim {lo}-{hi}); a shorter clip or a longer lead-in")
            ov = ln.get("overlap")
            if ov and not norm_words(ln["text"]).startswith(norm_words(ov)):
                errors.append(f"{where}: the overlap must be the first words of the line")
            tpl = self.master_of(f) or ""
            if tpl and "{say}" not in tpl:
                if (ln.get("move") or "").strip():
                    errors.append(f"{where}: its MASTER has no {{say}}, so the move sentence would be left out of the prompt")
                elif self.say_text(lid).strip():
                    warnings.append(f"{where}: its MASTER has no {{say}}, so its extra= / SAY sentences are left out of the prompt")
            if self.master_of(f):
                p = self.line_prompt(lid)
                if len(p) > PROMPT_MAX:
                    errors.append(f"{where}: prompt is {len(p)} characters (limit {PROMPT_MAX})")
                for w, rx in TRIGGER_RES:
                    if rx.search(p):
                        warnings.append(f"{where}: '{w}' has tripped Flow's filter before")
        # the lines rebuild each section of the script word for word (an overlap is said twice on purpose: counted once)
        for sec, text in self.script.items():
            ids = by_section.get(sec, [])
            if not ids:
                errors.append(f"section {sec}: no line speaks it")
                continue
            spoken: list[str] = []
            for lid in ids:
                ln = self.lines[lid]
                words = tokens(ln.get("text") or "")
                ov = tokens(ln.get("overlap") or "")
                if ov and words[:len(ov)] == ov and spoken[-len(ov):] == ov:
                    words = words[len(ov):]
                spoken.extend(words)
            want = tokens(text)
            if spoken != want:
                sm = difflib.SequenceMatcher(None, want, spoken, autojunk=False)
                op = next((o for o in sm.get_opcodes() if o[0] != "equal"), None)
                if op:
                    _, i1, i2, j1, j2 = op
                    errors.append(f"section {sec}: the lines do not rebuild the script near '{' '.join(want[max(0, i1 - 3):i2 + 3])}' "
                                  f"(lines say '{' '.join(spoken[max(0, j1 - 3):j2 + 3])}')")
        for sec in by_section:
            if self.script and sec not in self.script:
                warnings.append(f"section {sec}: not in SCRIPT, so its words are not checked against the script")
        total, credits = 0, 0
        for lid in self.line_ids:
            try:
                total += self.seconds_of(lid)
            except ValueError:
                continue
            credits += estimated_credits(self.model_of(lid), self.seconds_of(lid)) or 0
        # one take of every line as Flow's panel prices Omni 1.2 at 720p (3 credits a second up to 10 s, 6 above); Veo lines
        # are not counted (a few credits each)
        return {"ok": not errors, "errors": errors, "warnings": warnings, "lines": len(self.line_ids), "frames": len(self.avatar_ids),
                "seconds_of_takes": total, "models": sorted({self.model_of(lid) for lid in self.line_ids}), "credits_est": credits}

    # ------------------------------------------------------------ checks store (checks.json: never raced by the page's marks)
    @property
    def checks_file(self) -> Path:
        return self.path / "checks.json"

    def checks(self) -> dict:
        data = _load_json(self.checks_file, {})
        return data if isinstance(data, dict) else {}

    def _store_checks(self, new: dict) -> None:
        cur = self.checks()
        cur.update(new)
        _atomic_write(self.checks_file, cur)

    def _event_fresh(self, text: str) -> None:
        """Log an event after a long await without overwriting marks made on the page meanwhile."""
        fresh = _load_json(self.state_file, None)
        if isinstance(fresh, dict):
            fresh.setdefault("events", [])
            fresh.setdefault("marks", {})
            self.state = fresh
        self.event(text)

    # ------------------------------------------------------------ status, page, thinking
    def status(self, detail: str = "brief") -> dict:
        checks = self.checks()
        rows = []
        for aid in self.avatar_ids:
            s = self.stage_state("avatar", aid)
            rec = self.named_current(aid)
            rows.append({"id": f"frame {aid}", "frame": "file" if s.get("file") else self._short(s)} | ({"in_flow_as": rec["name"]} if rec else {})
                        | ({"note": s["note"]} if s.get("note") else {}))
        for lid in self.line_ids:
            s = self.stage_state("line", lid)
            row = {"id": lid, "said": self.said(lid)[:46], "s": self._secs(lid),
                   "frame": self.frame_of(lid) + (f" -> {self.end_of(lid)}" if self.end_of(lid) else ""), "line": self._short(s)}
            if s.get("old_frame"):
                row["old_frame"] = True
            mid = self.chosen_media("line", lid)
            flags = ((checks.get(mid) or {}).get("flags") or []) if mid else []
            if flags:
                row["flags"] = [f["code"] for f in flags]
            elif mid and mid not in checks:
                row["flags"] = ["NOT_CHECKED"]
            if s.get("note"):
                row["note"] = s["note"][:140]
            if detail == "full":
                row["media8"] = s.get("media8")
            rows.append(row)
        counts: dict[str, dict[str, int]] = {}
        for st in self.stages:
            c: dict[str, int] = {}
            for cid in self.ids_of(st):
                k = self.stage_state(st, cid)["state"]
                c[k] = c.get(k, 0) + 1
            if c:
                counts[st] = c
        out = {"kit": self.slug, "title": self.state.get("title"), "category": "ugc", "project8": (self.project or "")[:8] or None,
               "page": f"http://127.0.0.1:{CFG.port}/kits/{self.slug}", "counts": counts, "rows": rows, "redo": self.redo_list() or None,
               "plan": self.plan().get("next")}
        if self.slug in _RUNNING:
            out["checking"] = len(_RUNNING[self.slug]["media"])
        return out

    def set_thinking(self, stage: str, cid: str, text: str) -> dict:
        if stage not in self.stages:
            raise KitError(f"stage must be one of {self.stages}")
        if cid not in (self.avatar_ids if stage == "avatar" else self.line_ids):
            raise KitError(f"{cid} is not a {stage} id of this kit")
        key = f"{stage}:{cid}"
        text = (text or "").strip()
        if text:
            self.state.setdefault("thinking", {})[key] = {"text": text[:4000], "at": iso_now_z()}
        else:
            self.state.setdefault("thinking", {}).pop(key, None)
        self.save()
        return {"id": cid, "stage": stage, "thinking": text[:120] or None}

    def page_state(self) -> dict:
        from app.mcp import words as WD
        checks = self.checks()
        thinking = self.state.get("thinking") or {}
        avatars = []
        for aid in self.avatar_ids:
            a = self.avatars[aid]
            rec = self.named_current(aid)
            row = {"id": aid, "name": a.get("name") or f"Frame {aid}", "note": a.get("note"), "stage": self.stage_state("avatar", aid),
                   "thinking": thinking.get(f"avatar:{aid}"), "flow_name": rec["name"] if rec else self.flow_base(aid), "in_flow": bool(rec)}
            if a.get("file") and not a.get("prompt"):
                row["file"] = a["file"]
            else:
                try:
                    row["prompt"], refs = self.avatar_prompt(aid)
                    row["refs"] = [r.lstrip("@") for r in refs]
                except KitError as err:
                    row["prompt"] = f"(cannot render: {err})"
                row["outputs"] = self._outputs_full("avatar", aid)
            avatars.append(row)
        references = []
        for key, rel in self.refs.items():
            rec = self.named_current(key)
            references.append({"key": key.lstrip("@"), "file": rel, "flow_name": rec["name"] if rec else self.flow_base(key), "in_flow": bool(rec)})
        lines = []
        for lid in self.line_ids:
            ln = self.lines[lid]
            outs = self._outputs_full("line", lid)
            for o in outs:
                if o["mediaId"] in checks:
                    o["checks"] = checks[o["mediaId"]]
            try:
                prompt = self.line_prompt(lid)
            except KitError as err:
                prompt = f"(cannot render: {err})"
            sec_n = self._secs(lid)
            stage = self.stage_state("line", lid)
            waits = None
            if stage["state"] in ("missing", "failed", "redo", "stale"):
                ok_dep, why = self._deps_ok("line", lid)
                waits = None if ok_dep else why
            lines.append({"id": lid, "section": ln.get("section"), "lead": ln.get("lead") or "", "text": ln.get("text") or "", "waits": waits,
                          "said": self.said(lid), "seconds": sec_n, "model": self.model_of(lid), "frame": self.frame_of(lid),
                          "end": self.end_of(lid), "move": ln.get("move"),
                          "energy": ln.get("energy"), "overlap": ln.get("overlap"), "note": ln.get("note"), "extra": ln.get("extra"),
                          "pace": pace(self.said(lid), sec_n) if sec_n else None, "prompt": prompt, "stage": stage, "outputs": outs,
                          "words_n": script_words(ln.get("lead")) + script_words(ln.get("text")),
                          "lead_words": script_words(ln.get("lead")),
                          "wps": wps(ln.get("lead"), ln.get("text"), sec_n) if sec_n else None,
                          "kit_seconds": (self.kit_lines.get(lid) or {}).get("seconds"),
                          "kit_lead": (self.kit_lines.get(lid) or {}).get("lead") or "",
                          "override": (self.overrides.get("lines") or {}).get(lid) or None,
                          "line_model_set": bool(ln.get("model")),
                          "thinking": thinking.get(f"line:{lid}")})
        run = _RUNNING.get(self.slug)
        return {"slug": self.slug, "title": self.state.get("title"), "brand": self.state.get("brand"), "category": "ugc",
                "project": self.project, "format": self.format, "sections": [{"id": s, "name": n} for s, n in self.sections],
                "pace_band": list(self.pace_band), "references": references, "direction": self.direction,
                "page": getattr(self, "page_labels", {}), "scenes_only": getattr(self, "scenes_only", False),
                "avatars": avatars, "lines": lines, "marks": self.state["marks"], "redo": self.redo_list(),
                "counts": self.status()["counts"], "updatedAt": self.state.get("updatedAt"), "events": self.state.get("events", [])[-8:],
                "checking": {"media": run["media"], "started": run["started"]} if run else None,
                "words": _LAST_RUN.get(self.slug) or WD.engine_status()}

    # ------------------------------------------------------------ take checks
    def product_words(self) -> tuple[str, ...]:
        """The product name the checks listen for: kit.py PRODUCT_WORDS (a list), else PRODUCT."""
        words = getattr(self.kd, "PRODUCT_WORDS", None) or ([self.state["brand"]] if self.state.get("brand") else [])
        if isinstance(words, str):
            words = [words]
        return tuple(t for w in words for t in norm_tokens(str(w)))

    async def run_checks(self, ids: list[str] | None = None, force: bool = False, allow_browser: bool = True, limit: int | None = None,
                         media: set[str] | None = None) -> dict:
        """Check the finished takes of the given lines (default: all) that have no check yet (or only one made without a
        word-timing engine). force=True checks every take again; media= only these takes. limit: at most this many takes in
        one call (the rest is reported as `remaining`, so a call stays short). A take not on disk yet is skipped for a few
        minutes, so it never holds up the others."""
        from app.mcp import backend, media as M, words as WD
        if not self.project:
            raise KitError("the kit has no Flow project yet")
        product_words = self.product_words()
        force_since = None
        if force:                                         # one re-check of every take, over as many calls as it takes
            fs = _FORCE_SINCE.get(self.slug)
            if not fs or time.monotonic() - fs[0] > FORCE_SESSION_S:
                fs = (time.monotonic(), iso_now_z())
                _FORCE_SINCE[self.slug] = fs
            force_since = fs[1]
        async with _lock(self.slug):
            have = self.checks()
            todo, failed, skipped = [], [], 0
            now = time.monotonic()
            for lid in ids or self.line_ids:
                if lid not in self.lines:
                    failed.append({"id": lid, "error": "not a line of this kit"})
                    continue
                for o in self._outputs_full("line", lid):
                    mid = o["mediaId"]
                    if media is not None and mid not in media:
                        continue
                    prev = have.get(mid)
                    if prev and not prev.get("retry") and (not force or (prev.get("at") or "") > force_since):
                        skipped += 1
                        continue
                    if not allow_browser and now - _NOT_LOCAL.get(mid, -1e9) < NOT_LOCAL_WAIT_S:
                        continue                             # tried a moment ago and not on disk yet
                    todo.append((lid, o.get("attempt"), mid))
            if not todo:
                return {"checked": None, "already_checked": skipped or None, "failed": failed or None, "remaining": None}
            _RUNNING[self.slug] = {"media": [m for _, _, m in todo[:limit or len(todo)]], "started": iso_now_z()}
            done: list[dict] = []
            engine = WD.engine_status()
            remaining = 0
            try:
                ready, tries = [], 0
                for n, (lid, att, mid) in enumerate(todo):
                    if limit and (len(ready) >= limit or tries >= limit + 6):   # failing downloads never make a call endless
                        remaining = len(todo) - n
                        break
                    tries += 1
                    r = await backend.ensure_local_media(self.project, mid, allow_browser=allow_browser)
                    if not r.get("ok"):
                        _NOT_LOCAL[mid] = time.monotonic()
                        failed.append({"id": lid, "take": att, "media8": mid[:8], "error": str(r.get("error") or "not on disk yet")[:160]})
                        continue
                    _NOT_LOCAL.pop(mid, None)
                    ready.append((lid, att, mid, Path(r["path"])))
                _RUNNING[self.slug] = {"media": [m for _, _, m, _ in ready], "started": _RUNNING[self.slug]["started"]}
                transcripts: list[dict] = []
                if ready:
                    transcripts, engine = await WD.time_words([p for *_, p in ready])
                results = {}
                for (lid, att, mid, path), tr in zip(ready, transcripts):
                    try:
                        dur = float((await M.probe(path)).get("duration") or 0) or None
                    except Exception:  # noqa: BLE001 - a probe failure leaves the duration checks out, nothing more
                        dur = None
                    lvl = await _end_level(path) if tr.get("words") else None
                    ln = self.lines[lid]
                    res = analyze_take(self.said(lid), ln.get("lead"), tr, dur, ln.get("overlap"), product_words, lvl)
                    results[mid] = res | {"line": lid, "attempt": att, "at": iso_now_z()}
                    done.append({"id": lid, "take": att, "flags": [f["code"] for f in res.get("flags", [])] or None})
                if results:
                    self._store_checks(results)
                _LAST_RUN[self.slug] = {"engine": engine.get("engine"), "label": engine.get("label"), "note": engine.get("note"), "at": iso_now_z()}
            finally:
                _RUNNING.pop(self.slug, None)
        return {"checked": done or None, "already_checked": skipped or None, "failed": failed or None, "remaining": remaining or None,
                "words_by": engine.get("label"), "note": engine.get("note")}

    # ------------------------------------------------------------ delivery
    async def collect_ugc(self, which: str = "approved") -> dict:
        """Approved takes -> deliver/raw/<PREFIX>_<id>.mp4 (as made) and deliver/lines/<PREFIX>_<id>.mp4 (lead-in cut before
        the first script word), one review cut of Hook 1 + the body (deliver/<PREFIX>_review_cut.mp4, each joining sentence
        said once) and deliver/edit_list.csv. Files already made from the same take and cut are kept, so a second collect
        only makes what changed; one call stops starting new cuts after COLLECT_BUDGET_S (collect again to finish)."""
        if not self.project:
            raise KitError("the kit has no Flow project yet")
        if self.slug in _COLLECTING:
            return {"busy": True, "next": "a collect of this kit is already running: wait for it to finish, then collect again"}
        _COLLECTING.add(self.slug)
        try:
            return await self._collect(which)
        finally:
            _COLLECTING.discard(self.slug)

    async def _collect(self, which: str) -> dict:
        from app.mcp import backend, media as M
        prefix = self.format.get("file_prefix") or self.slug
        d = self.path / "deliver"
        raw_d, lines_d = d / "raw", d / "lines"
        raw_d.mkdir(parents=True, exist_ok=True)
        lines_d.mkdir(parents=True, exist_ok=True)
        manifest_path = d / "manifest.json"
        manifest = _load_json(manifest_path, {})
        ffmpeg = M._tool("ffmpeg")
        rows, failed, missing, pending = [], [], [], []
        take = {lid: self.chosen_media("line", lid) for lid in self.line_ids}
        wanted = [lid for lid in self.line_ids if take[lid] and (self.stage_state("line", lid)["state"] == "approved"
                                                                 or (which == "all" and self.stage_state("line", lid)["state"] == "generated"))]
        have = self.checks()
        stale = _iso_ago(RETRY_AFTER_S)
        need = [lid for lid in wanted if take[lid] not in have or (have[take[lid]].get("retry") and (have[take[lid]].get("at") or "") < stale)]
        if need:                                          # the chosen takes only, so every cut is placed from the words
            await self.run_checks(need, media={take[lid] for lid in need})
            have = self.checks()
        t0 = time.monotonic()                             # the budget is for cutting: slow checks never starve it
        made = 0
        for lid in self.line_ids:
            if lid not in wanted:
                missing.append(lid)
                continue
            mid, ln = take[lid], self.lines[lid]
            chk = have.get(mid) or {}
            lead = ln.get("lead") or ""
            trim_in, how = chk.get("trim_in"), "words"
            if trim_in is None:
                trim_in, how = lead_offset(lead), ("lead-in table" if lead else "none")
            review_in = chk["after_overlap"] if ln.get("overlap") and chk.get("after_overlap") is not None else trim_in
            cut = lines_d / f"{prefix}_{lid}.mp4"
            prev = manifest.get(f"line:{lid}") or {}
            raw = Path(prev["raw"]) if prev.get("raw") else None
            if not (prev.get("mediaId") == mid and abs(float(prev.get("trim_in", -1)) - trim_in) < 0.005 and cut.exists() and raw and raw.exists()):
                if time.monotonic() - t0 > COLLECT_BUDGET_S:
                    pending.append(lid)
                    continue
                try:
                    r = await backend.ensure_local_media(self.project, mid, allow_browser=True)
                    if not r.get("ok"):
                        failed.append({"id": lid, "error": str(r.get("error") or "not on disk")[:160]})
                        continue
                    src = Path(r["path"])
                    raw = raw_d / f"{prefix}_{lid}{src.suffix.lower() or '.mp4'}"
                    shutil.copy2(src, raw)
                    await _ffmpeg_cut(ffmpeg, raw, cut, trim_in)
                except (OSError, KitError, M.MediaToolError) as err:
                    hint = " (is the file open in Resolve? close it, then collect again)" if isinstance(err, PermissionError) else ""
                    failed.append({"id": lid, "error": f"{err}"[:200] + hint})
                    continue
                made += 1
                manifest[f"line:{lid}"] = {"mediaId": mid, "raw": str(raw), "file": str(cut), "trim_in": trim_in, "at": iso_now_z()}
            rows.append({"id": lid, "section": ln.get("section"), "file": str(cut), "raw": str(raw), "trim_in": round(trim_in, 2),
                         "trim_from": how, "review_in": round(review_in, 2), "media8": mid[:8], "said": self.said(lid),
                         "flags": [f["code"] for f in chk.get("flags", [])]})
        # review cut: Hook 1 then the body, in script order, each joining sentence said once
        sec_order = [s for s, _ in self.sections] or sorted({r["section"] for r in rows})
        hooks = [s for s in sec_order if s.upper().startswith("H")]
        body = [s for s in sec_order if not s.upper().startswith("H")]
        cut_secs = (hooks[:1] + body) if hooks else body
        done_ids = {r["id"] for r in rows}
        ordered = [r for sec in cut_secs for r in rows if r["section"] == sec]
        gaps = [lid for lid in self.line_ids if self.lines[lid].get("section") in cut_secs and lid not in done_ids]
        review, review_note = None, None
        if ordered and not gaps:
            review_path = d / f"{prefix}_review_cut.mp4"
            parts_sig = [[r["id"], r["media8"], r["review_in"]] for r in ordered]
            prev_r = manifest.get("review_cut") or {}
            if prev_r.get("parts") == parts_sig and review_path.exists():
                review = review_path
            else:
                parts = [(Path(r["file"]), 0.0) if abs(r["review_in"] - r["trim_in"]) < 0.005 else (Path(r["raw"]), r["review_in"]) for r in ordered]
                try:
                    await _ffmpeg_review_cut(ffmpeg, parts, review_path)
                    manifest["review_cut"] = {"parts": parts_sig, "file": str(review_path), "at": iso_now_z()}
                    review = review_path
                except (OSError, KitError, M.MediaToolError) as err:
                    review_note = f"the review cut failed: {err}"[:240]
        with open(d / "edit_list.csv", "w", newline="", encoding="utf-8-sig") as fh:   # Excel: one row per line, accents kept
            w = csv.writer(fh)
            w.writerow(["line", "section", "file", "trim_in_s", "trim_from", "flags", "said"])
            for r in rows:
                w.writerow([r["id"], r["section"], Path(r["file"]).name, r["trim_in"], r["trim_from"], " ".join(r["flags"]), r["said"]])
        _atomic_write(manifest_path, manifest)
        self._event_fresh(f"collect: {len(rows)} line(s), {made} made" + (", review cut" if review else ""))
        if pending:
            nxt = f"collect again: {len(pending)} line(s) left (each call stops after about {COLLECT_BUDGET_S} s; made files are kept)"
        elif review_note:
            nxt = review_note
        elif gaps:
            nxt = f"the review cut needs every line of Hook 1 and the body ({len(gaps)} missing, e.g. {gaps[0]})"
        else:
            nxt = None
        old = [r["id"] for r in rows if self.stage_state("line", r["id"]).get("old_frame")]
        return {"dir": str(d), "lines": len(rows), "made": made, "kept": len(rows) - made, "review_cut": str(review) if review else None,
                "edit_list": str(d / "edit_list.csv"), "not_approved": missing or None, "failed": failed or None, "left": pending or None,
                "made_from_an_old_frame": old or None,
                "warning": (f"{len(old)} delivered line(s) were approved from an old frame ({', '.join(old[:8])}): tell the user they "
                            "may not match the other lines") if old else None,
                "next": nxt}


def _iso_ago(seconds: float) -> str:
    """The iso_now_z() string of `seconds` ago (check times are compared as these strings)."""
    import datetime as dt
    t = dt.datetime.now(dt.timezone.utc) - dt.timedelta(seconds=seconds)
    return t.strftime("%Y-%m-%dT%H:%M:%S.") + f"{t.microsecond // 1000:03d}Z"


def norm_words(s: str) -> str:
    return " ".join(tokens(s))


async def _ffmpeg_cut(ffmpeg: str, src: Path, dst: Path, start: float) -> None:
    """Frame-accurate cut from `start` to the end (re-encoded: a keyframe copy would start early, lead-in and all)."""
    from app.mcp import media as M
    args = [ffmpeg, "-y", "-v", "error", "-ss", f"{max(0.0, start):.3f}", "-i", str(src), "-c:v", "libx264", "-preset", "veryfast",
            "-crf", "16", "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "192k", "-movflags", "+faststart", str(dst)]
    rc, _out, err = await M._run(args, timeout_s=300)
    if rc != 0:
        raise KitError(f"ffmpeg could not cut {src.name}: {err.decode(errors='replace')[-200:]}")


def _concat_line(p: Path) -> str:
    """One line of an ffmpeg concat list (an apostrophe in a path, like a user name D'Souza, is escaped)."""
    return "file '" + p.as_posix().replace("'", "'\\''") + "'\n"


async def _ffmpeg_review_cut(ffmpeg: str, parts: list[tuple[Path, float]], dst: Path) -> None:
    """Joins the parts in order; a part with a start of 0 is used as it is (a delivered line), the others are cut first."""
    from app.mcp import media as M
    with tempfile.TemporaryDirectory(prefix="fp_review_", ignore_cleanup_errors=True) as tmp:
        tmp_d = Path(tmp)
        listed = []
        for i, (src, start) in enumerate(parts):
            if start <= 0.0005:
                listed.append(src)
                continue
            seg = tmp_d / f"{i:03d}.mp4"
            await _ffmpeg_cut(ffmpeg, src, seg, start)
            listed.append(seg)
        lst = tmp_d / "list.txt"
        lst.write_text("".join(_concat_line(p) for p in listed), encoding="utf-8")
        args = [ffmpeg, "-y", "-v", "error", "-f", "concat", "-safe", "0", "-i", str(lst), "-c:v", "libx264", "-preset", "veryfast",
                "-crf", "18", "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "192k", "-movflags", "+faststart", str(dst)]
        rc, _out, err = await M._run(args, timeout_s=900)
        if rc != 0:
            raise KitError(f"ffmpeg could not join the review cut: {err.decode(errors='replace')[-200:]}")
