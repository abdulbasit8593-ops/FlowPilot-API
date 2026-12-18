"""Rough cut of a kit's clips: the good part of each clip, in order, as one vertical video.

  python practice_cut.py <cut.json> <out.mp4>
cut.json: [{"id": "B01", "file": "C:/.../media/<id>.mp4", "in": 0.4, "out": 1.9}, ...]   (seconds inside each clip)

Every piece is scaled to 720x1280, 30 fps, its own (Veo) sound kept at low level, joined with hard cuts. Use it to see
whether the shots cut together - the user's real edit happens in CapCut. Needs ffmpeg."""
import json
import subprocess
import sys
from pathlib import Path


def has_audio(f):
    out = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "a", "-show_entries", "stream=index", "-of", "csv=p=0", f],
                         capture_output=True, text=True).stdout
    return bool(out.strip())


def main(cut_file, out):
    cut = json.loads(Path(cut_file).read_text(encoding="utf-8"))
    ins, parts = [], []
    for k, c in enumerate(cut):
        ins += ["-ss", f"{c['in']:.3f}", "-t", f"{c['out'] - c['in']:.3f}", "-i", c["file"]]
        v = f"[{k}:v]scale=720:1280:force_original_aspect_ratio=increase,crop=720:1280,fps=30,setsar=1,format=yuv420p[v{k}]"
        if has_audio(c["file"]):
            a = f"[{k}:a]aresample=48000,aformat=channel_layouts=stereo,volume=0.6[a{k}]"
        else:
            a = f"anullsrc=r=48000:cl=stereo,atrim=0:{c['out'] - c['in']:.3f}[a{k}]"
        parts += [v, a]
    n = len(cut)
    fc = ";".join(parts) + ";" + "".join(f"[v{k}][a{k}]" for k in range(n)) + f"concat=n={n}:v=1:a=1[v][a]"
    subprocess.run(["ffmpeg", "-loglevel", "error", "-y", *ins, "-filter_complex", fc, "-map", "[v]", "-map", "[a]",
                    "-c:v", "libx264", "-crf", "20", "-preset", "veryfast", "-c:a", "aac", "-b:a", "160k", out], check=True)
    print(out, round(sum(c["out"] - c["in"] for c in cut), 2), "s")


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2])
