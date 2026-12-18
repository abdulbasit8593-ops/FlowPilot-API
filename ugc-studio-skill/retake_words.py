"""Find the sentence you asked for in each re-take of a line: its words, where her voice really starts and stops, any
pause inside it, and the in/out points to splice into the saved timeline (head 0.06 s, tail 0.10 s, pauses tightened
to 0.14 s mid-sentence / 0.20 s after . ? !, as ad-edit cuts). A re-take says the sentence before it as a run-up, so
only the target is used.
Run with any python: it re-runs itself with FlowPilot's python for the word timer (FLOWPILOT_DIR or ~/Desktop/Api).
  python retake_words.py --out retake_words.json "R1a=<take.mp4>=An antidepressant for what it all did to her." ...
Edges come from the loudness envelope (20 ms frames over -40 dB), not ffmpeg's silencedetect: its peak threshold
missed 0.35 s of dead air after "out." in DCT 1356's R3a, and the aligner had stretched "out." over it."""
import array
import asyncio
import json
import math
import re
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "ad-edit" / "scripts"))
import common  # noqa: E402

LOUD, STEP = -40.0, 0.02
HEAD, TAIL, CUT_ABOVE, PAUSE_COMMA, PAUSE_SENTENCE = 0.06, 0.10, 0.28, 0.14, 0.20


def envelope(f):
    raw = subprocess.run(["ffmpeg", "-loglevel", "error", "-i", str(f), "-vn", "-ac", "1", "-ar", "16000", "-f", "s16le", "-"],
                         capture_output=True).stdout
    x = array.array("h")
    x.frombytes(raw[: len(raw) // 2 * 2])
    n = int(16000 * STEP)
    return [20 * math.log10(math.sqrt(sum(v * v for v in x[i:i + n]) / n) / 32768 + 1e-9) for i in range(0, len(x) - n + 1, n)]


def find(words, target):
    toks = common.tokens(target)
    w = [common.norm(x["w"]) for x in words]
    for exact in (True, False):          # then tolerate one transcription difference
        for i in range(len(w) - len(toks) + 1):
            hits = sum(a == b for a, b in zip(w[i:i + len(toks)], toks))
            if hits == len(toks) or (not exact and hits >= len(toks) - 1):
                return i, i + len(toks) - 1
    return None


def edges(env, lo, hi):
    """first and last loud frame (two in a row) between the word before the sentence and the word after it"""
    loud = [k for k in range(int(lo / STEP), min(int(hi / STEP), len(env) - 1)) if env[k] > LOUD and env[k + 1] > LOUD]
    return (loud[0] * STEP, (loud[-1] + 2) * STEP) if loud else (None, None)


async def main(args):
    out = Path(args[args.index("--out") + 1]) if "--out" in args else Path("retake_words.json")
    specs = [a.split("=", 2) for a in args if a.count("=") >= 2]
    from app.mcp.words import time_words
    res, _ = await time_words([Path(f) for _, f, _ in specs])
    result = {}
    for (tag, f, target), r in zip(specs, res):
        words = [{"w": x["w"], "s": round(x["s"], 3), "e": round(x["e"], 3)} for x in r.get("words") or []]
        info = {"file": f, "target": target, "heard": " ".join(x["w"] for x in words), "words": words, "pieces": None}
        span = find(words, target)
        if span:
            i0, i1 = span
            dur = common.duration(f)
            lo = words[i0 - 1]["e"] if i0 else 0.0
            hi = words[i1 + 1]["s"] if i1 + 1 < len(words) else dur
            onset, offset = edges(envelope(f), max(lo, words[i0]["s"] - 0.3), min(hi, words[i1]["e"] + 0.5))
            onset, offset = onset or words[i0]["s"], offset or words[i1]["e"]
            inside = [(q0, q1) for q0, q1 in common.silences(f, -30) if onset < q0 and q1 < offset and q1 - q0 > CUT_ABOVE]
            pieces, cut_in = [], max(0.0, onset - HEAD)
            for q0, q1 in inside:
                x = max((w for w in words if w["s"] < q0), key=lambda w: w["s"])
                keep = PAUSE_SENTENCE if re.search(r"[.?!]$", x["w"]) else PAUSE_COMMA
                pieces.append([round(cut_in, 3), round(q0 + 0.6 * keep, 3)])
                cut_in = q1 - 0.4 * keep
            pieces.append([round(cut_in, 3), round(min(dur, offset + TAIL), 3)])
            info.update(onset=round(onset, 3), offset=round(offset, 3), pieces=pieces,
                        pauses_inside=[(round(a, 2), round(b, 2)) for a, b in inside])
        result[tag] = info
        print(f"{tag}: {info['heard']}\n   pieces {info['pieces']}  pauses inside {info.get('pauses_inside')}"
              + ("" if span else "  <- TARGET NOT FOUND (wrong words?): do not use this take"))
    out.write_text(json.dumps(result, indent=1, ensure_ascii=False), encoding="utf-8")


if __name__ == "__main__":
    common.run_in_flowpilot(None)
    asyncio.run(main(sys.argv[1:]))
