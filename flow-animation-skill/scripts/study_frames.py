"""Frames for studying how a reference animation was made, shot by shot.

flow_analyze gives ONE frame per shot; that hides the motion. This grabs three frames of every shot - its first frame
(what the start frame must have been), the middle and the last frame (where the action ended) - and lays them out on
"motion sheets" (6 shots a sheet, each shot a row of first | middle | last), so you can see what each clip animated.

  python study_frames.py <study dir>            (needs <study dir>/reference/analysis.json from flow_analyze(out_dir=...))
  python study_frames.py <study dir> --at 12.4 13.1 13.9   (extra single frames -> frames/t12.40.jpg ...)

Writes <study dir>/frames/sNN_a.jpg|_b.jpg|_c.jpg (360 px wide) and <study dir>/reference/motion_N.jpg; prints the paths.
Needs ffmpeg and Pillow."""
import json
import subprocess
import sys
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

W = 240                  # tile width on the sheets
PER_SHEET = 6


def grab(video, t, out, width=360):
    """one frame at t; if nothing comes out (the last frames, or audio longer than the picture), step back up to 2 s"""
    out.parent.mkdir(parents=True, exist_ok=True)
    for back in (0.0, 0.25, 0.5, 1.0, 2.0):
        subprocess.run(["ffmpeg", "-loglevel", "error", "-y", "-ss", f"{max(0.0, t - back):.3f}", "-i", str(video), "-frames:v", "1",
                        "-vf", f"scale={width}:-2,format=yuvj420p", "-q:v", "3", str(out)])
        if out.exists() and out.stat().st_size > 0:
            return
    raise SystemExit(f"no frame at {t:.2f} s in {video}")


def font(size):
    for f in ("C:/Windows/Fonts/segoeuib.ttf", "C:/Windows/Fonts/arialbd.ttf", "C:/Windows/Fonts/arial.ttf"):
        try:
            return ImageFont.truetype(f, size)
        except OSError:
            pass
    return ImageFont.load_default()


def tc(t):
    return f"{int(t // 60)}:{t % 60:04.1f}"


def main(args):
    study = Path(args[0])
    a = json.loads((study / "reference" / "analysis.json").read_text(encoding="utf-8"))
    video = a["video"]
    frames = study / "frames"
    if "--at" in args:
        for t in [float(x) for x in args[args.index("--at") + 1:]]:
            grab(video, t, frames / f"t{t:.2f}.jpg", 720)
            print(frames / f"t{t:.2f}.jpg")
        return
    shots = a["shots"]
    end = float(a.get("probe", {}).get("duration") or shots[-1]["t1"]) - 0.15     # the very last frame often fails to decode
    for s in shots:
        edge = min(0.1, s["dur"] * 0.12)
        for k, t in (("a", s["t0"] + edge), ("b", (s["t0"] + s["t1"]) / 2), ("c", min(end, s["t1"] - edge))):
            f = frames / f"s{s['n']:02d}_{k}.jpg"
            if not f.exists():
                grab(video, t, f)
    f_big, f_small = font(17), font(14)
    sheets = []
    for i in range(0, len(shots), PER_SHEET):
        group = shots[i:i + PER_SHEET]
        th = int(W * 16 / 9)
        row_h = th + 24
        rows = (len(group) + 1) // 2
        sheet = Image.new("RGB", (W * 6 + 10, rows * row_h), (18, 18, 18))
        d = ImageDraw.Draw(sheet)
        for j, s in enumerate(group):
            x0, y0 = (j % 2) * (W * 3 + 10), (j // 2) * row_h
            for k, key in enumerate("abc"):
                im = Image.open(frames / f"s{s['n']:02d}_{key}.jpg").convert("RGB")
                im = im.resize((W, int(W * im.height / im.width)))
                sheet.paste(im.crop((0, 0, W, min(th, im.height))), (x0 + k * W, y0))
                d.text((x0 + k * W + 4, y0 + th - 20), ("first", "mid", "last")[k], fill=(255, 255, 255), font=f_small)
            d.rectangle((x0, y0, x0 + 150, y0 + 22), fill=(0, 0, 0))
            d.text((x0 + 4, y0 + 2), f"#{s['n']} {tc(s['t0'])} {s['dur']:.1f}s", fill=(255, 210, 90), font=f_big)
            d.text((x0 + 4, y0 + th + 3), (s.get("vo") or "-")[:70], fill=(220, 220, 220), font=f_small)
        out = study / "reference" / f"motion_{i // PER_SHEET + 1}.jpg"
        sheet.save(out, quality=88)
        sheets.append(str(out))
    print(json.dumps({"shots": len(shots), "sheets": sheets}))


if __name__ == "__main__":
    main(sys.argv[1:])
