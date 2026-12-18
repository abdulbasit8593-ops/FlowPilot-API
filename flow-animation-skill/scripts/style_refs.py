"""Full-size style references for a study: the frames listed in study.json art_style.ref_frames (360-px tiles named
frames/sNN_a|b|c.jpg, or t<seconds>.jpg) grabbed again from the video at 1080 px wide into <study>/style/ref_*.jpg,
ready to attach to Nano Banana Pro as style locks ("Images 1-2 show the exact art style; do not copy their characters").

  python style_refs.py <study dir> [frame names...]      (default: every art_style.ref_frames entry)
Prints the written paths. Needs ffmpeg."""
import json
import re
import subprocess
import sys
from pathlib import Path


def main(args):
    study = Path(args[0])
    s = json.loads((study / "study.json").read_text(encoding="utf-8"))
    a = json.loads((study / "reference" / "analysis.json").read_text(encoding="utf-8"))
    shots = {x["n"]: x for x in a["shots"]}
    end = float(a.get("probe", {}).get("duration") or a["shots"][-1]["t1"]) - 0.15
    names = args[1:] or s["art_style"].get("ref_frames", [])
    out_dir = study / "style"
    out_dir.mkdir(exist_ok=True)
    for name in names:
        stem = Path(name).stem
        m = re.fullmatch(r"s(\d+)_([abc])", stem)
        if m:
            sh = shots[int(m.group(1))]
            edge = min(0.1, sh["dur"] * 0.12)
            t = {"a": sh["t0"] + edge, "b": (sh["t0"] + sh["t1"]) / 2, "c": min(end, sh["t1"] - edge)}[m.group(2)]
        elif stem.startswith("t"):
            t = float(stem[1:])
        else:
            print("skip", name)
            continue
        out = out_dir / f"ref_{stem}.jpg"
        subprocess.run(["ffmpeg", "-loglevel", "error", "-y", "-ss", f"{t:.3f}", "-i", a["video"], "-frames:v", "1",
                        "-vf", "scale='min(1080,iw)':-2,format=yuvj420p", "-q:v", "2", str(out)], check=True)
        print(out)


if __name__ == "__main__":
    main(sys.argv[1:])
