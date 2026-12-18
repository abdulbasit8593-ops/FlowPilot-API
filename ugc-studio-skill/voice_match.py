"""How does a stretch of the avatar's voice sound next to its neighbours? Measures loudness (dB), median pitch (Hz),
pitch range (semitones, 10th-90th percentile), pace (syllables a second, when the words are known) and how it ends
(pitch over its last 0.5 s vs its median, in semitones: negative = falling).
Use it to find WHY a sentence sounds "out of the loop" in the edit (DCT 1356: the three bad sentences sat 2-3
semitones lower and flatter than their neighbours, one 3-4 dB quieter), and to pick the re-take that fits.
Run with a python that has numpy (SceneScope's .venv):
  python voice_match.py --kit <kit folder> "<CapCut project>" 18 19 20 21    (Avatar-track pieces, numbered by time)
  python voice_match.py --files take.mp4:4.37:7.14 other.mp4:1.2:3.0         (any stretch of any file)"""
import json
import subprocess
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
from read_voice import pitch_track, syllables  # noqa: E402

DRAFTS = Path.home() / "AppData" / "Local" / "CapCut" / "User Data" / "Projects" / "com.lveditor.draft"
SR = 16000


def audio(f, a, b):
    raw = subprocess.run(["ffmpeg", "-loglevel", "error", "-ss", str(a), "-to", str(b), "-i", str(f), "-vn", "-ac", "1", "-ar", str(SR),
                          "-f", "s16le", "-"], capture_output=True).stdout
    return np.frombuffer(raw, dtype=np.int16).astype(np.float32) / 32768.0


def measure(f, a, b, words):
    x = audio(f, a, b)
    if len(x) < SR // 4:
        return None
    frame = SR // 50
    rms = np.sqrt(np.mean(x[: len(x) // frame * frame].reshape(-1, frame) ** 2, axis=1) + 1e-12)
    loud = 20 * np.log10(rms)
    voiced_db = float(np.median(loud[loud > np.percentile(loud, 40)]))
    t, f0 = pitch_track(x)
    ok = f0 > 0
    if ok.sum() < 5:
        return {"db": round(voiced_db, 1)}
    hz = f0[ok]
    st = 12 * np.log2(hz / np.median(hz))
    end = f0[(t > t[-1] - 0.5) & ok]
    end_st = float(12 * np.log2(np.median(end) / np.median(hz))) if len(end) else 0.0
    syl = sum(syllables(w) for w in words)
    speech = max(0.3, (b - a) - 0.25)
    return {"db": round(voiced_db, 1), "hz": round(float(np.median(hz)), 1), "range": round(float(np.percentile(st, 90) - np.percentile(st, 10)), 1),
            "pace": round(syl / speech, 2) if words else None, "end": round(end_st, 1)}


def pieces(kit, project, idx):
    d = json.loads((DRAFTS / project / "draft_content.json").read_text(encoding="utf-8"))
    mats = {x["id"]: x for x in d["materials"]["videos"]}
    track = next((t for t in d["tracks"] if t.get("name") == "Avatar"), d["tracks"][0])
    av = sorted(track["segments"], key=lambda s: s["target_timerange"]["start"])
    wf = kit / "timeline" / "words.json"
    words = json.loads(wf.read_text(encoding="utf-8")) if wf.exists() else {}
    for i in idx:
        s = av[i]
        m = mats[s["material_id"]]
        name = m["material_name"]
        line = Path(name).stem.split("_", 1)[-1]                      # DCT1356_P1-L06.mp4 -> P1-L06
        f = kit / "deliver" / "raw" / name
        if not f.exists():                                             # a file copied into the project
            f = Path(str(DRAFTS / project) + "/" + m["path"].split("/", 1)[1]) if "_draftpath_placeholder_" in m["path"] else Path(m["path"])
        a = s["source_timerange"]["start"] / 1e6
        b = a + s["source_timerange"]["duration"] / 1e6
        ws = [w["w"] for w in words.get(line, []) if a <= (w["s"] + w["e"]) / 2 < b]
        yield i, line, f, a, b, ws


if __name__ == "__main__":
    args = sys.argv[1:]
    if args[0] == "--files":
        for spec in args[1:]:
            f, a, b = spec.rsplit(":", 2)
            print(Path(f).name, a, b, measure(f, float(a), float(b), []))
    else:
        kit = Path(args[args.index("--kit") + 1])
        rest = [x for k, x in enumerate(args) if x != "--kit" and (k == 0 or args[k - 1] != "--kit")]
        for i, line, f, a, b, ws in pieces(kit, rest[0], [int(x) for x in rest[1:]]):
            print(f"#{i:3d} {line:12s} {measure(f, a, b, ws)}  {' '.join(ws)[:60]}")
