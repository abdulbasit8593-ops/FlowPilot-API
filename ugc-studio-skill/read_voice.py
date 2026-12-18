"""How the person in a reference video speaks: pace, pauses and voice, measured from a SceneScope analysis.

    <SceneScope folder>\\.venv\\Scripts\\python.exe read_voice.py "<SceneScope output folder of the reference>" [--from 0] [--to 100]

It reads what SceneScope wrote for the reference (scenes.json or *_words.json with the timed words, transcript.txt with the
sentences, *_audio.wav) and prints, in plain words:
  - the pace inside phrases (syllables a second without the pauses) and with the pauses,
  - how long the pauses are after commas, after full stops and inside a phrase, and the longest ones with their words,
  - how much the voice rises and falls (semitones), how sentences end (falling or rising), and the heaviest lines
    (said lower and flatter than the rest),
  - the same per stretch of the video (--from/--to in seconds) to compare the opening with the rest.
Only numpy is needed (SceneScope's own environment has it). SceneScope's WAV is read directly; another audio file needs
ffmpeg on the PATH.
"""
from __future__ import annotations

import argparse
import json
import re
import statistics as st
import subprocess
import sys
import wave
from pathlib import Path

import numpy as np

SR = 16000


# ---------------------------------------------------------------- reading SceneScope's files
def load(folder: Path) -> tuple[list[dict], list[tuple[float, float, str]], Path | None]:
    words = None
    for f in [folder / "scenes.json", *sorted(folder.glob("*_words.json"))]:
        if f.is_file():
            d = json.loads(f.read_text(encoding="utf-8"))
            words = d.get("words") if isinstance(d, dict) else None
            if words:
                break
    if not words:
        sys.exit(f"No timed words in {folder} (scenes.json or *_words.json): run SceneScope on the reference first.")
    segs = []
    tr = folder / "transcript.txt"
    if tr.is_file():
        for line in tr.read_text(encoding="utf-8").splitlines():
            m = re.match(r"## ([\d.]+)-([\d.]+): (.*)", line.strip())
            if m:
                segs.append((float(m[1]), float(m[2]), m[3]))
    audio = None
    for pattern in ("*_audio.wav", "*.wav", "*_audio_original.*", "*.m4a", "*.mp3", "*.aac"):
        audio = next(iter(sorted(folder.glob(pattern))), None)
        if audio:
            break
    return words, segs, audio


def punctuation(words: list[dict], segs: list[tuple[float, float, str]]) -> list[str]:
    """The punctuation after each timed word, taken from the transcript's sentences (same order)."""
    toks = [t for _, _, text in segs for t in text.split()]
    bare = lambda t: re.sub(r"[^a-z0-9']", "", t.lower())
    out, j = [], 0
    for w in words:
        target, k = bare(w["w"]), j
        while k < len(toks) and bare(toks[k]) != target and k < j + 4:
            k += 1
        if k < len(toks) and bare(toks[k]) == target:
            tail = re.findall(r"[.,!?;:]+$", toks[k])
            out.append(tail[0][-1] if tail else "")
            j = k + 1
        else:
            out.append(re.findall(r"[.,!?;:]$", w["w"])[0] if re.findall(r"[.,!?;:]$", w["w"]) else "")
    return out


_SPECIAL = {"the": 1, "every": 3, "everyone": 3, "business": 2, "different": 3, "family": 3, "camera": 3}
_ONES = ("zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen seventeen "
         "eighteen nineteen").split()
_TENS = "_ _ twenty thirty forty fifty sixty seventy eighty ninety".split()


def number_words(n: int) -> str:
    """41 -> 'forty one', 2000 -> 'two thousand' (how a number is said, for counting its syllables)."""
    if n < 20:
        return _ONES[n]
    if n < 100:
        return _TENS[n // 10] + ("" if n % 10 == 0 else " " + _ONES[n % 10])
    for size, word in ((10 ** 9, "billion"), (10 ** 6, "million"), (1000, "thousand"), (100, "hundred")):
        if n >= size:
            rest = n % size
            return number_words(n // size) + " " + word + ("" if not rest else " " + number_words(rest))
    return str(n)


def syllables(word: str) -> int:
    digits = re.sub(r"[,$%]", "", word)
    if re.fullmatch(r"\d{1,12}", digits):
        return sum(syllables(x) for x in number_words(int(digits)).split()) + (2 if "%" in word else 0) + (2 if "$" in word else 0)
    w = word.lower().strip("'")
    if not w:
        return 0
    if w in _SPECIAL:
        return _SPECIAL[w]
    if word.isupper() and len(word) <= 4:
        return len(word)
    w = re.sub(r"'s$", "", w)
    w = re.sub(r"[^a-z]", "", w)
    if not w:
        return 1 if re.search(r"\d", word) else 0
    if len(w) <= 3:
        return 1
    w = re.sub(r"(?:[^laeiouy]es|ed|[^laeiouy]e)$", "", w)
    w = re.sub(r"^y", "", w)
    return max(1, len(re.findall(r"[aeiouy]{1,2}", w)))


# ---------------------------------------------------------------- pitch (YIN, numpy only)
def read_audio(path: Path) -> np.ndarray:
    """Mono float audio at 16 kHz. A PCM WAV (what SceneScope writes) is read here; anything else goes through ffmpeg."""
    if path.suffix.lower() == ".wav":
        try:
            with wave.open(str(path), "rb") as w:
                ch, width, rate, n = w.getnchannels(), w.getsampwidth(), w.getframerate(), w.getnframes()
                data = w.readframes(n)
            if width in (2, 4):
                x = np.frombuffer(data, dtype=np.int16 if width == 2 else np.int32).astype(np.float32) / (32768.0 if width == 2 else 2147483648.0)
                x = x.reshape(-1, ch).mean(axis=1) if ch > 1 else x
                if rate != SR:                             # linear resampling is plenty for pitch and pauses
                    x = np.interp(np.arange(0, len(x) / rate, 1 / SR) * rate, np.arange(len(x)), x).astype(np.float32)
                return x
        except (wave.Error, EOFError, ValueError):
            pass                                           # not plain PCM: ffmpeg below
    raw = subprocess.run(["ffmpeg", "-v", "error", "-i", str(path), "-ac", "1", "-ar", str(SR), "-f", "f32le", "-"],
                         capture_output=True, check=True).stdout
    return np.frombuffer(raw, dtype=np.float32)


def pitch_track(x: np.ndarray, fmin: float = 60, fmax: float = 400, win: int = 1024, hop: int = 160) -> tuple[np.ndarray, np.ndarray]:
    """F0 (Hz, 0 = unvoiced) every 10 ms, with the YIN difference function."""
    tmin, tmax = int(SR / fmax), int(SR / fmin)
    n = 1 + max(0, (len(x) - win - tmax) // hop)
    f0 = np.zeros(n)
    rms = np.zeros(n)
    for i in range(n):
        fr = x[i * hop: i * hop + win + tmax].astype(np.float64)
        a = fr[:win]
        rms[i] = np.sqrt(np.mean(a * a)) if len(a) else 0
    gate = max(1e-4, np.percentile(rms[rms > 0], 60) * 0.25) if np.any(rms > 0) else 1
    for i in range(n):
        if rms[i] < gate:
            continue
        fr = x[i * hop: i * hop + win + tmax].astype(np.float64)
        a = fr[:win]
        # d(tau) = sum (a[j] - fr[j + tau])^2, for tau in [0, tmax]
        energy = np.cumsum(np.concatenate([[0.0], fr * fr]))
        e_shift = energy[np.arange(tmax + 1) + win] - energy[np.arange(tmax + 1)]
        corr = np.correlate(fr, a, mode="valid")[: tmax + 1]
        d = np.sum(a * a) + e_shift - 2 * corr
        d[0] = 0
        cum = np.cumsum(d[1:])
        dn = np.ones_like(d)
        dn[1:] = d[1:] * np.arange(1, tmax + 1) / np.maximum(cum, 1e-12)
        cand = np.where(dn[tmin:tmax] < 0.15)[0]
        if not len(cand):
            continue
        t = cand[0] + tmin
        while t + 1 < tmax and dn[t + 1] < dn[t]:
            t += 1
        if 1 <= t < tmax:                       # parabolic interpolation of the minimum
            y0, y1, y2 = dn[t - 1], dn[t], dn[t + 1]
            den = y0 - 2 * y1 + y2
            t = t + (0.5 * (y0 - y2) / den if den else 0)
        f0[i] = SR / t
    times = (np.arange(n) * hop + win / 2) / SR
    return times, f0


# ---------------------------------------------------------------- the report
def q(xs, p):
    xs = sorted(xs)
    return xs[min(len(xs) - 1, int(p * len(xs)))] if xs else float("nan")


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("folder", type=Path, help="the SceneScope output folder of the reference")
    ap.add_argument("--from", dest="t0", type=float, default=None, help="only from this second")
    ap.add_argument("--to", dest="t1", type=float, default=None, help="only up to this second")
    ap.add_argument("--no-pitch", action="store_true", help="skip the voice (pitch) part")
    a = ap.parse_args()
    words, segs, audio = load(a.folder)
    punct = punctuation(words, segs)
    t0, t1 = a.t0 if a.t0 is not None else -1, a.t1 if a.t1 is not None else 1e9
    keep = [i for i, w in enumerate(words) if t0 <= w["start"] <= t1]
    if len(keep) < 5:
        sys.exit("Fewer than 5 words in that stretch.")
    span = f"{words[keep[0]]['start']:.1f}-{words[keep[-1]]['end']:.1f} s"
    print(f"REFERENCE VOICE  ({len(keep)} words, {span})\n")

    gaps = {"inside a phrase": [], "after a comma": [], "after a full stop": []}
    rows = []
    for i in keep[:-1]:
        g = words[i + 1]["start"] - words[i]["end"]
        kind = "after a full stop" if punct[i] and punct[i] in ".!?" else "after a comma" if punct[i] else "inside a phrase"
        gaps[kind].append(g)
        rows.append((g, kind, i))
    print("PAUSES (seconds)")
    for kind, xs in gaps.items():
        if xs:
            print(f"  {kind:18s} typical {st.median(xs):.2f}, often up to {q(xs, .75):.2f}, longest {max(xs):.2f}"
                  f"   ({sum(1 for v in xs if v >= .3) / len(xs):.0%} of them 0.3 s or more)")
    print("  the longest pauses inside a phrase (hesitations before a heavy word):")
    for g, kind, i in sorted([r for r in rows if r[1] == "inside a phrase"], reverse=True)[:6]:
        print(f"    {words[i]['end']:6.1f} s  {g:.2f} s   ...{words[i]['w']} | {words[i + 1]['w']}...")

    # pace inside phrases (runs without a 0.25 s pause) and per sentence with the pauses
    runs, cur = [], [keep[0]]
    for g, kind, i in rows:
        if g >= 0.25:
            runs.append(cur)
            cur = [i + 1]
        else:
            cur.append(i + 1)
    runs.append(cur)
    syl = sum(syllables(words[i]["w"]) for r in runs if len(r) >= 3 for i in r)
    dur = sum(words[r[-1]]["end"] - words[r[0]]["start"] for r in runs if len(r) >= 3)
    sent, start = [], keep[0]
    for i in keep:
        if (punct[i] and punct[i] in ".!?") or i == keep[-1]:
            ws = words[start:i + 1]
            d = ws[-1]["end"] - ws[0]["start"]
            if len(ws) >= 3 and d > 0.5:
                sent.append(sum(syllables(w["w"]) for w in ws) / d)
            start = i + 1
    print("\nPACE (syllables a second)")
    if dur:
        print(f"  inside phrases {syl / dur:.2f}   (normal talk is about 4 to 5)")
    if sent:
        print(f"  whole sentences, pauses included: typical {st.median(sent):.2f}, slowest quarter {q(sent, .25):.2f}, slowest {min(sent):.2f}")
    print("  the kit's pace number (syllables / (clip - 0.45 s - 0.25 s per break)) comes out close to the 'whole sentences'"
          " value; the slowest sentences show how low FORMAT['pace'] may go.")

    if a.no_pitch or not audio:
        if not audio:
            print("\n(no *_audio.wav in the folder: the voice part is skipped)")
        return
    try:
        x = read_audio(audio)
    except (OSError, subprocess.CalledProcessError) as err:
        print(f"\n(the audio could not be read: {err}; put ffmpeg on the PATH or use SceneScope's *_audio.wav)")
        return
    times, f0 = pitch_track(x)
    voiced = f0[(f0 > 0) & (times >= t0) & (times <= t1)]
    if len(voiced) < 50:
        print("\n(too little voiced audio for the voice part)")
        return
    base = float(np.median(voiced))
    print(f"\nVOICE (pitch; the speaker's middle is {base:.0f} Hz)")
    srows = []
    for s0, s1, text in segs:
        if s1 < t0 or s0 > t1:
            continue
        sel = (times >= s0) & (times <= s1) & (f0 > 0)
        if sel.sum() < 20:
            continue
        semis = 12 * np.log2(f0[sel] / base)
        lo, hi = np.percentile(semis, [10, 90])
        fsel = (times >= s1 - 0.6) & (times <= s1) & (f0 > 0)
        end = float(np.median(12 * np.log2(f0[fsel] / base)) - np.median(semis)) if fsel.sum() > 5 else float("nan")
        srows.append((s0, float(np.median(semis)), float(hi - lo), end, text))
    if not srows:
        print("  (no sentences with enough voice)")
        return
    rng = [r[2] for r in srows]
    ends = [r[3] for r in srows if r[3] == r[3]]
    print(f"  rise and fall inside a sentence: typical {st.median(rng):.1f} semitones (narrow = flat, heavy; lively speech moves more)")
    if ends:
        falling = sum(1 for e in ends if e < -0.5) / len(ends)
        print(f"  sentence endings: {falling:.0%} fall at the end (typical {st.median(ends):+.1f} semitones)")
    print("  the heaviest lines - said lower and flatter than the rest:")
    for s0, med, r, end, text in sorted(srows, key=lambda r: r[1] + r[2] / 2)[:6]:
        print(f"    {s0:6.1f} s  {med:+.1f} st, moves {r:.1f} st   {text[:90]}")


if __name__ == "__main__":
    main()
