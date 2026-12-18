"""Reference-ad analysis and caption timing for the MCP (flow_analyze, flow_captions).

Everything runs on ffmpeg/ffprobe (already required for flow_view) plus
faster-whisper when it is installed (word-timed transcription on the CPU;
``pip install faster-whisper``). Nothing here touches the browser.

flow_analyze: probe -> scene cuts (ffmpeg's scene score, threshold chosen so
shots average about 1-3 s unless the caller fixes it) -> one labelled frame per
shot on contact sheets -> optional transcript aligned to the shots -> a beat
table skeleton {n, t0, t1, dur, vo} the agent completes with "what is on
screen". Results are cached next to the video's kit (reference/analysis.json).

flow_captions: word-timed ASR of the final voice track, aligned to the user's
script (so spelling and punctuation are the script's), chunked by the user's
caption rules (3-4 meaningful words, compound terms unsplit, never across a
full stop, contiguous unless the pause is long) and written as SRT.
"""
from __future__ import annotations

import asyncio
import difflib
import hashlib
import json
import math
import re
import tempfile
from pathlib import Path

from app.config import CFG
from app.mcp import media as M

SHEET_BUDGET = 1_600_000
SHEET_MIN_TILE = 200
THRESHOLDS = (0.30, 0.25, 0.20, 0.35, 0.40, 0.15, 0.45, 0.12)
MIN_SHOT_S = 0.35
TARGET_AVG = (0.9, 3.5)

DEFAULT_TERMS = ["blood sugar", "blood vessel", "blood vessels", "nitric oxide", "beer belly", "belly fat", "visceral fat",
                 "insulin resistance", "wake up", "back up", "sell out", "give up", "look down", "went down", "goes down",
                 "ends soon", "money back", "money-back guarantee", "every day", "every morning", "per day", "a day",
                 "tongkat ali", "fadogia agrestis", "panax ginseng", "primal storm", "nano banana", "google flow"]
PHRASAL_RE = re.compile(r"^\d+([.,]\d+)?$")
NUMBER_WORDS = {"one", "two", "three", "four", "five", "six", "seven", "eight", "nine", "ten", "eleven", "twelve", "thirteen", "fourteen",
                "fifteen", "sixteen", "seventeen", "eighteen", "nineteen", "twenty", "thirty", "forty", "fifty", "sixty", "seventy", "eighty",
                "ninety", "hundred", "thousand", "half", "quarter"}


class AnalyzeError(RuntimeError):
    pass


# ---------------------------------------------------------------- cuts
async def scene_candidates(path: Path, min_score: float = 0.08) -> list[tuple[float, float]]:
    """[(t, score)] for every frame whose scene score >= min_score (ffmpeg select+metadata)."""
    args = [M._tool("ffmpeg"), "-hide_banner", "-nostats", "-i", str(path), "-an",
            "-vf", f"select='gte(scene,{min_score})',metadata=print:file=-", "-f", "null", "-"]
    code, out, err = await M._run(args, 600)
    text = out.decode(errors="replace") + "\n" + err.decode(errors="replace")
    cands: list[tuple[float, float]] = []
    t: float | None = None
    for line in text.splitlines():
        m = re.search(r"pts_time:([\d.]+)", line)
        if m:
            t = float(m.group(1))
            continue
        m = re.search(r"lavfi\.scene_score=([\d.]+)", line)
        if m and t is not None:
            cands.append((round(t, 3), float(m.group(1))))
            t = None
    if code != 0 and not cands:
        raise AnalyzeError(f"ffmpeg scene detection failed: {err.decode(errors='replace')[-200:]}")
    return cands


def _merge_close(cuts: list[float], min_gap: float = MIN_SHOT_S) -> list[float]:
    out: list[float] = []
    for t in sorted(cuts):
        if out and t - out[-1] < min_gap:
            continue
        out.append(t)
    return out


def pick_cuts(cands: list[tuple[float, float]], duration: float, want_shots: int | None = None,
              threshold: float | None = None) -> tuple[list[float], float | None]:
    """-> (cut times, threshold used). Adaptive: the first threshold whose shots average 0.9-3.5 s, else the one closest to 1.8 s."""
    cands = [(t, s) for t, s in cands if t > 0.15 and t < duration - 0.1]
    if want_shots:
        n = max(0, int(want_shots) - 1)
        picked: list[float] = []
        for t, _s in sorted(cands, key=lambda x: -x[1]):
            if len(picked) >= n:                 # shots=1 means no cut at all
                break
            if all(abs(t - p) >= MIN_SHOT_S for p in picked):
                picked.append(t)
        return sorted(picked), None
    if threshold is not None:
        return _merge_close([t for t, s in cands if s >= threshold]), threshold
    best, best_th, best_gap = None, None, 1e9
    for th in THRESHOLDS:
        cuts = _merge_close([t for t, s in cands if s >= th])
        avg = duration / (len(cuts) + 1)
        if TARGET_AVG[0] <= avg <= TARGET_AVG[1]:
            return cuts, th
        gap = abs(avg - 1.8)
        if gap < best_gap:
            best, best_th, best_gap = cuts, th, gap
    return best or [], best_th


def shots_from_cuts(cuts: list[float], duration: float) -> list[dict]:
    bounds = [0.0] + list(cuts) + [duration]
    out = []
    for i in range(len(bounds) - 1):
        t0, t1 = bounds[i], bounds[i + 1]
        out.append({"n": i + 1, "t0": round(t0, 2), "t1": round(t1, 2), "dur": round(t1 - t0, 2)})
    return out


# ---------------------------------------------------------------- sheets
def _tc(t: float) -> str:
    m, s = divmod(t, 60)
    return f"{int(m)}:{s:04.1f}"


async def shot_sheets(path: Path, shots: list[dict], out_dir: Path, ar: float, prefix: str = "shots") -> list[dict]:
    """Contact sheets with one frame per shot (midpoint), labelled 'n · m:ss.s'."""
    out_dir.mkdir(parents=True, exist_ok=True)
    n = len(shots)
    if not n:
        return []
    grid = M.plan_grid(min(n, 40), ar, SHEET_BUDGET)
    per_sheet = n
    while per_sheet > 1 and M.plan_grid(per_sheet, ar, SHEET_BUDGET)["tile_w"] < SHEET_MIN_TILE:
        per_sheet = math.ceil(per_sheet / 2)
    groups = [shots[i:i + per_sheet] for i in range(0, n, per_sheet)]
    sheets = []
    with tempfile.TemporaryDirectory(prefix="fp_shots_") as tmp:
        tmpd = Path(tmp)
        for gi, grp in enumerate(groups):
            grid = M.plan_grid(len(grp), ar, SHEET_BUDGET)
            for j, sh in enumerate(grp):
                t = min(sh["t0"] + sh["dur"] / 2, sh["t1"] - 0.05)
                await M.extract_frame(path, max(0.0, t), grid["tile_w"], tmpd / f"g{gi}_f{j:02d}.jpg", f"#{sh['n']} {_tc(sh['t0'])}")
            cols, rows = grid["cols"], math.ceil(len(grp) / grid["cols"])
            out = out_dir / f"{prefix}_{gi + 1}.jpg"
            code, _o, err = await M._run([M._tool("ffmpeg"), "-hide_banner", "-y", "-framerate", "1", "-i", str(tmpd / f"g{gi}_f%02d.jpg"),
                                          "-frames:v", "1", "-vf", f"tile={cols}x{rows}:padding=2:margin=2:color=black", "-q:v", "4", str(out)], 180)
            if code != 0 or not out.exists():
                raise AnalyzeError(f"tile failed: {err.decode(errors='replace')[-160:]}")
            pi = await M.probe(out)
            sheets.append({"path": str(out), "w": pi["width"], "h": pi["height"], "shots": [s["n"] for s in grp], "grid": f"{cols}x{rows}",
                           "tile": [grid["tile_w"], grid["tile_h"]]})
    return sheets


# ---------------------------------------------------------------- ASR
def asr_available() -> bool:
    try:
        import faster_whisper  # noqa: F401
        return True
    except Exception:
        return False


def _asr_cache_dir() -> Path:
    d = CFG.mcp_dir / "asr"
    d.mkdir(parents=True, exist_ok=True)
    return d


async def _wav16k(path: Path, out: Path) -> None:
    code, _o, err = await M._run([M._tool("ffmpeg"), "-hide_banner", "-y", "-i", str(path), "-vn", "-ac", "1", "-ar", "16000",
                                  "-c:a", "pcm_s16le", str(out)], 300)
    if code != 0 or not out.exists():
        raise AnalyzeError(f"audio extraction failed: {err.decode(errors='replace')[-160:]}")


def _pcm_f32(wav: Path):
    """The 16 kHz mono WAV as a float32 numpy array (decoded by ffmpeg, so PyAV's version does not matter)."""
    import subprocess

    import numpy as np
    r = subprocess.run([M._tool("ffmpeg"), "-hide_banner", "-loglevel", "error", "-i", str(wav), "-f", "f32le", "-ac", "1", "-ar", "16000", "-"],
                       capture_output=True, timeout=600)
    if r.returncode != 0:
        raise AnalyzeError(f"pcm decode failed: {r.stderr.decode(errors='replace')[-160:]}")
    return np.frombuffer(r.stdout, dtype=np.float32).copy()


def _transcribe_sync(wav: Path, model_name: str, language: str | None) -> dict:
    from faster_whisper import WhisperModel
    model = WhisperModel(model_name, device="cpu", compute_type="int8")
    segments, info = model.transcribe(_pcm_f32(wav), word_timestamps=True, language=language, vad_filter=True,
                                      vad_parameters={"min_silence_duration_ms": 300})
    words, segs = [], []
    for seg in segments:
        # plain Python floats: faster-whisper hands back numpy scalars, which break json/empty checks downstream
        segs.append({"s": round(float(seg.start), 2), "e": round(float(seg.end), 2), "text": seg.text.strip()})
        for w in seg.words or []:
            words.append({"w": w.word.strip(), "s": round(float(w.start), 2), "e": round(float(w.end), 2), "p": round(float(w.probability or 0), 2)})
    return {"words": words, "segments": segs, "text": " ".join(s["text"] for s in segs), "language": getattr(info, "language", None),
            "model": model_name}


async def transcribe(path: Path, model_name: str | None = None, language: str | None = None) -> dict:
    """{available, words:[{w,s,e,p}], segments, text, model} cached by file + model."""
    if not asr_available():
        return {"available": False, "words": [], "segments": [], "text": "",
                "error": "faster-whisper is not installed: .venv\\Scripts\\python.exe -m pip install faster-whisper"}
    model_name = model_name or CFG.whisperModel
    key = M._cache_key(path, "asr", model_name, language or "")
    cache = _asr_cache_dir() / f"{key}.json"
    if cache.exists():
        try:
            return json.loads(cache.read_text(encoding="utf-8")) | {"cached": True}
        except Exception:
            pass
    with tempfile.TemporaryDirectory(prefix="fp_asr_") as tmp:
        wav = Path(tmp) / "a16k.wav"
        await _wav16k(path, wav)
        try:
            res = await asyncio.to_thread(_transcribe_sync, wav, model_name, language)
        except AnalyzeError:
            raise
        except Exception as err:  # model download / DLL / runtime problems inside faster-whisper
            raise AnalyzeError(f"faster-whisper failed ({type(err).__name__}: {str(err)[:160]}). Cache the model once while online: "
                               f".venv\\Scripts\\python.exe -c \"from faster_whisper import WhisperModel; WhisperModel('{model_name}', device='cpu', compute_type='int8')\" "
                               f"- or pass transcribe=False") from err
    res["available"] = True
    cache.write_text(json.dumps(res, ensure_ascii=False), encoding="utf-8")
    return res


def transcript_text(res: dict) -> str:
    lines = []
    for seg in res.get("segments") or []:
        lines.append(f"## {seg['s']:.2f}-{seg['e']:.2f}: {seg['text']}")
    for w in res.get("words") or []:
        lines.append(f"{w['s']:.2f}\t{w['e']:.2f}\t{w['w']}")
    return "\n".join(lines) + "\n"


def align_words_to_shots(words: list[dict], shots: list[dict]) -> None:
    """Fill shot['vo'] with the words whose midpoint falls in the shot."""
    for sh in shots:
        sh["vo"] = ""
    if not shots:
        return
    for w in words:
        mid = (w["s"] + w["e"]) / 2
        for sh in shots:
            if sh["t0"] <= mid < sh["t1"] or (sh is shots[-1] and mid >= sh["t0"]):
                sh["vo"] = (sh["vo"] + " " + w["w"]).strip()
                break


def speech_stats(words: list[dict]) -> dict:
    if not words:
        return {}
    spans, cur = [], [words[0]["s"], words[0]["e"]]
    for w in words[1:]:
        if w["s"] - cur[1] > 0.6:
            spans.append(cur)
            cur = [w["s"], w["e"]]
        else:
            cur[1] = max(cur[1], w["e"])
    spans.append(cur)
    speech = sum(e - s for s, e in spans)
    return {"words": len(words), "speech_s": round(speech, 1), "words_per_s": round(len(words) / speech, 2) if speech else None,
            "first_word_s": words[0]["s"], "last_word_s": words[-1]["e"]}


# ---------------------------------------------------------------- analyze
async def analyze(video: Path, out_dir: Path, *, want_shots: int | None = None, threshold: float | None = None,
                  asr: bool = True, sheets: bool = True, language: str | None = None) -> dict:
    if not video.exists():
        raise AnalyzeError(f"video not found: {video}")
    out_dir.mkdir(parents=True, exist_ok=True)
    info = await M.probe(video)
    if not info["duration"] or not info["width"]:
        raise AnalyzeError("not a readable video")
    cands = await scene_candidates(video)
    cuts, th = pick_cuts(cands, info["duration"], want_shots, threshold)
    shots = shots_from_cuts(cuts, info["duration"])
    res: dict = {"video": str(video), "probe": info, "threshold": th, "cuts": cuts, "shots": shots,
                 "stats": {"shots": len(shots), "avg_shot_s": round(info["duration"] / max(1, len(shots)), 2),
                           "duration_s": round(info["duration"], 2), "size": f"{info['width']}x{info['height']}"}}
    if asr and info.get("has_audio"):
        tr = await transcribe(video, language=language)
        res["asr"] = {k: tr.get(k) for k in ("available", "model", "language", "error", "cached") if tr.get(k) is not None}
        if tr.get("available"):
            align_words_to_shots(tr["words"], shots)
            res["stats"] |= speech_stats(tr["words"])
            (out_dir / "transcript.txt").write_text(transcript_text(tr), encoding="utf-8")
            res["transcript"] = str(out_dir / "transcript.txt")
            res["text"] = tr.get("text")
    elif asr:
        res["asr"] = {"available": False, "error": "the video has no audio track"}
    if sheets:
        sh = await shot_sheets(video, shots, out_dir, info["width"] / info["height"])
        res["sheets"] = sh
    au = await M.audio_summary(video) if info.get("has_audio") else {"audio": False}
    res["audio"] = au
    (out_dir / "analysis.json").write_text(json.dumps(res, ensure_ascii=False, indent=1), encoding="utf-8")
    res["analysis"] = str(out_dir / "analysis.json")
    return res


def beats_markdown(shots: list[dict]) -> str:
    lines = ["| # | start | dur | VO | on screen (fill in) |", "|---|---|---|---|---|"]
    for sh in shots:
        lines.append(f"| {sh['n']} | {_tc(sh['t0'])} | {sh['dur']:.1f} | {sh.get('vo', '')} |  |")
    return "\n".join(lines)


# ---------------------------------------------------------------- captions
def _norm_tok(s: str) -> str:
    return re.sub(r"[^a-z0-9]", "", s.lower())


ABBREV = {"dr", "mr", "mrs", "ms", "st", "vs", "etc", "jr", "sr", "eg", "ie", "approx", "inc", "ltd", "co"}
# . ! ? or an ellipsis, with closing quotes / brackets (straight or curly) allowed after it
_END_RE = re.compile(r"(?:[.!?…]|\.\.\.)['\"’”)\]]*$")
# dotted abbreviations: p.m., e.g., U.S., i.e. (letters separated by dots) - never a sentence end on their own
_DOTTED_RE = re.compile(r"^['\"(\[‘“]*(?:[A-Za-z]\.){2,}['\")\]’”]*$")


def is_sentence_end(raw: str) -> bool:
    """A token ends a sentence when it ends with . ! ? or an ellipsis (closing quotes may follow) and is not an abbreviation:
    a dotted one ("p.m.", "e.g.", "U.S.") or a title ("Dr.", "Mrs."). Plain words such as "us." and "no." DO end a sentence."""
    if not _END_RE.search(raw):
        return False
    if _DOTTED_RE.match(raw):
        return False
    return _norm_tok(raw) not in ABBREV


def script_tokens(script: str) -> list[dict]:
    """Tokens with the script's own spelling and punctuation; 'end' marks a sentence end. A token with no letter or digit
    ("&", "-", "...") rides along with the word before it (or the next one at the very start), so "Ben & Jerry's" and a
    standalone ellipsis keep their place in the captions."""
    toks: list[dict] = []
    prefix = ""
    for raw in re.findall(r"\S+", script or ""):
        n = _norm_tok(raw)
        if n:
            toks.append({"w": f"{prefix} {raw}".strip() if prefix else raw, "norm": n, "end": is_sentence_end(raw)})
            prefix = ""
        elif toks:
            toks[-1]["w"] += " " + raw
            if _END_RE.search(raw):
                toks[-1]["end"] = True
        else:
            prefix = f"{prefix} {raw}".strip()
    return toks


def align_script(tokens: list[dict], words: list[dict]) -> list[dict]:
    """Give every script token a start/end from the ASR words (difflib on normalised forms; `hit` = heard as written).
    Tokens the ASR never produced are interpolated: evenly between two heard neighbours, 0.3 s a word before the first
    heard word and after the last one (never squeezed into a fraction of a second)."""
    a = [t["norm"] for t in tokens]
    b = [_norm_tok(w["w"]) for w in words]
    sm = difflib.SequenceMatcher(a=a, b=b, autojunk=False)
    for tok in tokens:
        tok["s"] = tok["e"] = None
        tok["hit"] = False
    for tag, i1, i2, j1, j2 in sm.get_opcodes():
        if tag == "equal" or (tag == "replace" and (i2 - i1) == (j2 - j1)):
            for k in range(i2 - i1):
                tokens[i1 + k]["s"], tokens[i1 + k]["e"] = words[j1 + k]["s"], words[j1 + k]["e"]
                tokens[i1 + k]["hit"] = tag == "equal"
        elif tag == "replace" and j2 > j1:
            # spread the ASR span over the script tokens
            s, e = words[j1]["s"], words[j2 - 1]["e"]
            n = i2 - i1
            for k in range(n):
                tokens[i1 + k]["s"] = round(s + (e - s) * k / n, 2)
                tokens[i1 + k]["e"] = round(s + (e - s) * (k + 1) / n, 2)
    n = len(tokens)
    i = 0
    while i < n:
        if tokens[i]["s"] is not None:
            i += 1
            continue
        j = i
        while j < n and tokens[j]["s"] is None:
            j += 1
        run = list(range(i, j))
        prev_e = tokens[i - 1]["e"] if i > 0 else None
        next_s = tokens[j]["s"] if j < n else None
        if prev_e is not None and next_s is not None:
            start, step = prev_e, max(0.0, next_s - prev_e) / len(run)
        elif prev_e is not None:                      # after the last heard word
            start, step = prev_e, 0.3
        elif next_s is not None:                      # before the first heard word
            start = max(0.0, next_s - 0.3 * len(run))
            step = max(0.0, next_s - start) / len(run)
        else:                                         # nothing was heard at all
            start, step = 0.0, 0.3
        for k, idx in enumerate(run):
            tokens[idx]["s"] = round(start + step * k, 2)
            tokens[idx]["e"] = round(start + step * (k + 1), 2)
        i = j
    return tokens


def _units(tokens: list[dict], terms: list[str]) -> list[dict]:
    """Group tokens into caption units: compound terms and number+unit count as one word."""
    term_seqs = sorted({tuple(_norm_tok(x) for x in t.split()) for t in terms if t.strip()}, key=lambda s: -len(s))

    def term_at(j: int) -> int:
        """the length of the compound term starting at token j, or 0 (a term never spans a sentence end)"""
        for seq in term_seqs:
            L = len(seq)
            if L > 1 and j + L <= len(tokens) and tuple(t["norm"] for t in tokens[j:j + L]) == seq and not any(t["end"] for t in tokens[j:j + L - 1]):
                return L
        return 0

    units, i = [], 0
    while i < len(tokens):
        taken = term_at(i) or 1
        if (taken == 1 and (PHRASAL_RE.match(tokens[i]["norm"] or "x") or tokens[i]["norm"] in NUMBER_WORDS) and i + 1 < len(tokens)
                and not tokens[i]["end"] and tokens[i + 1]["norm"] not in FUNCTION_WORDS and tokens[i + 1]["norm"] not in NUMBER_WORDS
                and not term_at(i + 1)):   # never swallow the first word of a compound term ("3 Primal Storm")
            taken = 2                      # "30 days", "three capsules" style number + unit (not "three my")
        grp = tokens[i:i + taken]
        units.append({"text": " ".join(t["w"] for t in grp), "s": grp[0]["s"], "e": grp[-1]["e"], "end": grp[-1]["end"]})
        i += taken
    return units


FUNCTION_WORDS = {"a", "an", "the", "my", "your", "his", "her", "our", "their", "its", "and", "or", "but", "so", "to", "of", "in",
                  "on", "at", "for", "with", "from", "by", "as", "than", "that", "this", "these", "those", "if", "when", "while",
                  "because", "into", "over", "under", "about", "like", "not", "no", "very", "is", "are", "was", "were", "be", "it's",
                  "i", "you", "we", "he", "she", "they", "who", "which", "what", "how", "then"}


def _split_sizes(n: int, max_words: int) -> list[int]:
    if n <= max_words:
        return [n]
    k = math.ceil(n / max_words)
    base, extra = divmod(n, k)
    return [base + (1 if i < extra else 0) for i in range(k)]


def _last_word(text: str) -> str:
    """the last real word of a unit (a riding symbol such as "-" or "&" does not count): "the -" -> "the" """
    ws = [w for w in text.lower().split() if _norm_tok(w)]
    return _norm_tok(ws[-1]) if ws else text.lower()


def _best_chunks(sent: list[dict], max_words: int) -> list[list[dict]]:
    """Split one sentence's units into captions of at most max_words, preferring 3-4 units and never ending a caption
    on a function word ("...three my | brain just...") when another split avoids it (dynamic programming)."""
    n = len(sent)
    if n <= max_words and not any(_last_word(u["text"]) in FUNCTION_WORDS for u in sent[:-1]):
        return [sent]
    size_pen = {1: 3.0, 2: 1.0, 3: 0.0, 4: 0.0}
    best: list[tuple[float, int]] = [(0.0, -1)] + [(float("inf"), -1)] * n
    for end in range(1, n + 1):
        for size in range(1, max_words + 1):
            start = end - size
            if start < 0:
                break
            cost = size_pen.get(size, 0.2 * size)
            last = sent[end - 1]
            if end < n and _last_word(last["text"]) in FUNCTION_WORDS:
                cost += 2.5
            if end < n and last["text"].rstrip().endswith((",", ";", ":")):
                cost -= 0.8                # a comma is a natural caption break
            total = best[start][0] + cost
            if total < best[end][0]:
                best[end] = (total, start)
    groups, end = [], n
    while end > 0:
        start = best[end][1]
        groups.append(sent[start:end])
        end = start
    return list(reversed(groups))


def chunk_captions(tokens: list[dict], terms: list[str] | None = None, max_words: int = 4, gap_s: float = 0.6, tail_s: float = 0.3) -> list[dict]:
    units = _units(tokens, list(DEFAULT_TERMS) + list(terms or []))
    sentences, cur = [], []
    for u in units:
        cur.append(u)
        if u["end"]:
            sentences.append(cur)
            cur = []
    if cur:
        sentences.append(cur)
    caps = []
    for sent in sentences:
        for grp in _best_chunks(sent, max(2, max_words)):
            caps.append({"start": grp[0]["s"], "end": grp[-1]["e"], "text": " ".join(u["text"] for u in grp), "words": len(grp)})
    for i, c in enumerate(caps):
        nxt = caps[i + 1]["start"] if i + 1 < len(caps) else None
        if nxt is not None and nxt - c["end"] <= gap_s:
            c["end"] = nxt
        else:
            c["end"] = round(c["end"] + tail_s, 2) if nxt is None else round(min(c["end"] + tail_s, nxt), 2)
        c["start"] = round(max(0.0, c["start"]), 2)
        if c["end"] - c["start"] < 0.2:
            c["end"] = round(c["start"] + 0.2, 2)          # never a zero-length cue
            if i + 1 < len(caps) and caps[i + 1]["start"] < c["end"]:
                caps[i + 1]["start"] = c["end"]            # and never two cues overlapping: the next one starts where this ends
    return caps


def srt_time(t: float) -> str:
    t = max(0.0, float(t))
    ms = int(round(t * 1000))
    h, ms = divmod(ms, 3600000)
    m, ms = divmod(ms, 60000)
    s, ms = divmod(ms, 1000)
    return f"{h:02d}:{m:02d}:{s:02d},{ms:03d}"


def write_srt(caps: list[dict], path: Path) -> None:
    lines = []
    for i, c in enumerate(caps, start=1):
        lines += [str(i), f"{srt_time(c['start'])} --> {srt_time(c['end'])}", c["text"], ""]
    path.write_text("\n".join(lines), encoding="utf-8")


async def captions(audio: Path, script: str | None, out: Path, terms: list[str] | None = None, max_words: int = 4,
                   language: str | None = None) -> dict:
    tr = await transcribe(audio, language=language)
    if not tr.get("available"):
        raise AnalyzeError(tr.get("error") or "transcription unavailable")
    words = tr["words"]
    if not words:
        raise AnalyzeError("no speech recognised in the audio")
    quality: dict = {}
    if script and script.strip():
        tokens = align_script(script_tokens(script), words)
        if not tokens:
            raise AnalyzeError("the script has no words")
        hits = sum(1 for t in tokens if t.get("hit"))
        ratio = round(hits / len(tokens), 2)
        quality = {"matched": hits, "match_ratio": ratio}
        if ratio < 0.6:
            quality["warning"] = (f"only {int(ratio * 100)}% of the script's words were heard as written: check that this is the right take and "
                                  f"language (the unheard words carry estimated times)")
        source = "script aligned to ASR"
    else:
        tokens = [{"w": w["w"], "norm": _norm_tok(w["w"]), "end": is_sentence_end(w["w"]), "s": w["s"], "e": w["e"]} for w in words]
        source = "ASR words"
    caps = chunk_captions(tokens, terms, max_words)
    write_srt(caps, out)
    sizes = [c["words"] for c in caps]
    return {"path": str(out), "captions": len(caps), "source": source, "asr_model": tr.get("model"),
            "words": len(tokens), **quality, "sizes": {str(k): sizes.count(k) for k in sorted(set(sizes))},
            "first": [f"{srt_time(c['start'])} {c['text']}" for c in caps[:4]], "last": f"{srt_time(caps[-1]['end'])}" if caps else None}
