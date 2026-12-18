"""The Timeline tab's side-by-side comparison (the user, 2026-12-07): "I want you to play the revised video and the current
video side by side". This gives a kit's revisions.json what the page needs for it:

  1. the version the CLIENT REVIEWED (role "reviewed"): a 540p review copy of the file they saw (--reviewed <file>), or
     an existing version marked as that one (--reviewed-version <id>);
  2. for every other version, the moments that match in both (the same words heard at both times), so the two players
     stay on the same moment even when the new cut is faster (1.1x) or shorter (gaps cut, an end shot trimmed):
     sync[<version id>] = {"to": <reviewed id>, "anchors": [[t_reviewed, t_this], ...], "method": "words"}.
All of it goes to <kit>/timeline_compare.json (its own file: a kit's builder may rewrite revisions.json freely);
app/services/kit_timeline.py merges it into the page's versions.

The words come from FlowPilot's word timer (SceneScope). Run it with FlowPilot's python, from the FlowPilot folder:
  .venv\\Scripts\\python.exe tools\\timeline_compare.py <kit dir> --reviewed "<file the client reviewed>" [--label "..."]
  .venv\\Scripts\\python.exe tools\\timeline_compare.py <kit dir> --reviewed-version v3
  .venv\\Scripts\\python.exe tools\\timeline_compare.py <kit dir>            (only the sync again, e.g. after a new version)
revisions.json is only read."""
import argparse
import asyncio
import datetime as dt
import difflib
import json
import os
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
os.chdir(ROOT)


def dur(p: Path) -> float:
    out = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(p)],
                         capture_output=True, text=True).stdout.strip()
    return round(float(out or 0), 3)


def review_copy(src: Path, dst: Path) -> None:
    """540 px wide, H.264 with the index at the front (seeks at once in the browser), the sound kept"""
    if dst.exists() and dst.stat().st_mtime >= src.stat().st_mtime:
        return
    dst.parent.mkdir(parents=True, exist_ok=True)
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", str(src), "-vf", "scale=540:-2", "-c:v", "libx264", "-preset",
                    "veryfast", "-crf", "23", "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "128k", "-movflags", "+faststart",
                    str(dst)], check=True)


tok = lambda w: re.sub(r"[^a-z0-9]+", "", str(w).lower())


def anchors(ref: list[dict], other: list[dict]) -> list[list[float]]:
    """[[t_ref, t_other]] at the words both versions say, in order: runs of 2+ words that match (a single matching word
    can be a chance hit), then only pairs that move forward in both, at least 0.3 s apart"""
    a, b = [tok(w["w"]) for w in ref], [tok(w["w"]) for w in other]
    pairs = []
    for blk in difflib.SequenceMatcher(None, a, b, autojunk=False).get_matching_blocks():
        if blk.size < 2:
            continue
        for k in range(blk.size):
            if a[blk.a + k]:
                pairs.append((ref[blk.a + k]["s"], other[blk.b + k]["s"]))
    out, la, lb = [], -1.0, -1.0
    for ta, tb in sorted(pairs):
        if ta > la + 0.3 and tb > lb + 0.05:
            out.append([round(ta, 3), round(tb, 3)])
            la, lb = ta, tb
    return out


async def words_of(paths: list[Path], cache_f: Path) -> dict:
    from app.mcp.words import time_words
    cache = json.loads(cache_f.read_text(encoding="utf-8")) if cache_f.exists() else {}
    key = lambda p: f"{p.name}|{p.stat().st_size}|{int(p.stat().st_mtime)}"
    todo = [p for p in paths if key(p) not in cache]
    if todo:
        print(f"hearing {len(todo)} video(s) with SceneScope ...", flush=True)
        res, info = await time_words(todo)
        for p, r in zip(todo, res):
            if not (r or {}).get("available"):
                raise SystemExit(f"{p.name}: not heard - {(r or {}).get('error')}")
            cache[key(p)] = [{"w": w["w"], "s": round(w["s"], 3), "e": round(w["e"], 3)} for w in r["words"]]
        cache_f.write_text(json.dumps(cache, ensure_ascii=False), encoding="utf-8")
    return {p: cache[key(p)] for p in paths}


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("kit")
    ap.add_argument("--reviewed", help="the file the client reviewed (it gets a 540p review copy in the kit)")
    ap.add_argument("--reviewed-version", help="an existing version id that is the one the client reviewed")
    ap.add_argument("--label", default="What the client reviewed")
    a = ap.parse_args()
    kit = Path(a.kit)
    data = json.loads((kit / "revisions.json").read_text(encoding="utf-8"))
    out_f = kit / "timeline_compare.json"                       # read by app/services/kit_timeline.py
    comp = json.loads(out_f.read_text(encoding="utf-8")) if out_f.exists() else {}
    vs = [v for v in data.get("versions") or [] if isinstance(v, dict)]

    if a.reviewed:
        src = Path(a.reviewed)
        rel = f"timeline/review/{src.stem} - client reviewed.mp4"
        review_copy(src, kit / rel)
        comp["reviewed"] = {"id": "reviewed", "label": a.label, "video": rel, "duration": dur(kit / rel),
                            "date": dt.date.fromtimestamp(src.stat().st_mtime).isoformat(), "source": str(src)}
        comp.pop("reviewed_version", None)
    elif a.reviewed_version:
        if not any(v.get("id") == a.reviewed_version for v in vs):
            raise SystemExit(f"no version '{a.reviewed_version}' in revisions.json")
        comp["reviewed_version"] = a.reviewed_version
        comp.pop("reviewed", None)
    if comp.get("reviewed"):
        ref = comp["reviewed"]
        later = [v for v in vs if v.get("id") != ref["id"]]
    elif comp.get("reviewed_version"):
        ref = next(v for v in vs if v.get("id") == comp["reviewed_version"])
        later = [v for v in vs if v is not ref]
    else:
        raise SystemExit("which version did the client review? pass --reviewed <file> or --reviewed-version <id>")
    # the revision times (t, changes[].t0/t1) are on one version: the newest when they were written
    if not data.get("times_on") and not comp.get("times_on") and later:
        comp["times_on"] = later[-1]["id"]

    with_video = [v for v in later if v.get("video") and (kit / v["video"]).exists()]
    words = asyncio.run(words_of([kit / ref["video"]] + [kit / v["video"] for v in with_video],
                                 kit / "timeline" / "review" / "words_cache.json"))
    rw = words[kit / ref["video"]]
    comp["sync"] = {}
    for v in with_video:
        an = anchors(rw, words[kit / v["video"]])
        comp["sync"][v["id"]] = {"to": ref["id"], "anchors": an, "method": "words", "words": len(an)}
        span = f"{an[0][0]:.1f}-{an[-1][0]:.1f} s" if an else "-"
        print(f"{v['id']:>10}: {len(an)} matching moments ({span} of the reviewed cut), "
              f"{v.get('duration') or dur(kit / v['video']):.1f} s vs {ref.get('duration') or dur(kit / ref['video']):.1f} s")
    tmp = out_f.with_name(out_f.name + ".tmp")
    tmp.write_text(json.dumps(comp, indent=1, ensure_ascii=False), encoding="utf-8")
    os.replace(tmp, out_f)
    print("->", out_f)


if __name__ == "__main__":
    main()
