"""Pictures of results for the agent, sized for tokens.

Images: one downscaled JPEG. Videos: ONE contact sheet of evenly spaced frames
(default 6 per 5 s of video) laid out in a grid chosen from the clip's aspect
ratio so the tiles stay legible under a pixel budget (about 1.1 MP, long side
<= 1568). Everything runs through ffmpeg/ffprobe (asyncio subprocesses) and
is cached under dataDir/mcp/previews. Token cost of an image is roughly
width*height/750.
"""
from __future__ import annotations

import asyncio
import hashlib
import json
import math
import os
import re
import shutil
import tempfile
from pathlib import Path

from app.config import CFG

PIXEL_BUDGET = 1_100_000
MAX_SIDE = 1568
MIN_TILE_W = 300
FONT_CANDIDATES = [r"C:/Windows/Fonts/arial.ttf", r"C:/Windows/Fonts/segoeui.ttf"]


class MediaToolError(RuntimeError):
    pass


def _tool(name: str) -> str:
    base = CFG.ffmpegPath
    if base:
        p = Path(base)
        cand = p / f"{name}.exe" if p.is_dir() else p.with_name(f"{name}.exe")
        if cand.exists():
            return str(cand)
    found = shutil.which(name)
    if not found:
        raise MediaToolError(f"{name} not found - install ffmpeg (winget install Gyan.FFmpeg) or set config.json ffmpegPath")
    return found


def ffmpeg_available() -> bool:
    try:
        _tool("ffmpeg"), _tool("ffprobe")
        return True
    except MediaToolError:
        return False


async def _run(args: list[str], timeout_s: float = 120) -> tuple[int, bytes, bytes]:
    proc = await asyncio.create_subprocess_exec(*args, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE)
    try:
        out, err = await asyncio.wait_for(proc.communicate(), timeout=timeout_s)
    except asyncio.TimeoutError:
        proc.kill()
        raise MediaToolError(f"{Path(args[0]).name} timed out after {timeout_s:.0f} s")
    return proc.returncode, out, err


def previews_dir() -> Path:
    d = CFG.mcp_dir / "previews"
    d.mkdir(parents=True, exist_ok=True)
    return d


def _cache_key(path: Path, *parts) -> str:
    st = path.stat()
    raw = f"{path}|{st.st_size}|{int(st.st_mtime)}|" + "|".join(str(p) for p in parts)
    return hashlib.sha1(raw.encode()).hexdigest()[:24]


def tokens_est(w: int, h: int) -> int:
    return int(w * h / 750)


# ---------------------------------------------------------------- probe
async def probe(path: Path) -> dict:
    """{duration, width, height, has_audio, codec}"""
    code, out, err = await _run([_tool("ffprobe"), "-v", "error", "-show_entries",
                                 "format=duration:stream=codec_type,width,height,codec_name", "-of", "json", str(path)], 30)
    if code != 0:
        raise MediaToolError(f"ffprobe failed: {err.decode(errors='replace')[-200:]}")
    data = json.loads(out or b"{}")
    info = {"duration": float((data.get("format") or {}).get("duration") or 0), "width": 0, "height": 0,
            "has_audio": False, "codec": None}
    for s in data.get("streams") or []:
        if s.get("codec_type") == "video" and not info["width"]:
            info["width"], info["height"], info["codec"] = int(s.get("width") or 0), int(s.get("height") or 0), s.get("codec_name")
        if s.get("codec_type") == "audio":
            info["has_audio"] = True
    return info


async def audio_summary(path: Path) -> dict:
    """{audio: bool, mean_db, max_db} via ffmpeg volumedetect (cheap)."""
    try:
        code, _out, err = await _run([_tool("ffmpeg"), "-hide_banner", "-i", str(path), "-vn", "-af", "volumedetect",
                                      "-f", "null", "-"], 60)
    except MediaToolError:
        return {"audio": None}
    text = err.decode(errors="replace")
    mean = re.search(r"mean_volume:\s*(-?[\d.]+) dB", text)
    mx = re.search(r"max_volume:\s*(-?[\d.]+) dB", text)
    if not mean:
        return {"audio": False}
    return {"audio": True, "mean_db": float(mean.group(1)), "max_db": float(mx.group(1)) if mx else None}


# ---------------------------------------------------------------- images
async def image_jpeg(path: Path, max_px: int = 768, crop45: bool = False) -> dict:
    """{bytes, w, h, path} - the picture downscaled to max_px on its long side.
    crop45=True first centre-crops it to 4:5 (what a 4:5 feed shows of a 9:16 frame)."""
    key = _cache_key(path, "img", max_px, "c45" if crop45 else "")
    out = previews_dir() / f"{key}.jpg"
    if not out.exists():
        vf = f"scale='min({max_px},iw)':'min({max_px},ih)':force_original_aspect_ratio=decrease"
        if crop45:
            vf = "crop='min(iw,ih*4/5)':'min(ih,iw*5/4)'," + vf
        code, _o, err = await _run([_tool("ffmpeg"), "-hide_banner", "-y", "-i", str(path), "-frames:v", "1",
                                    "-vf", vf, "-q:v", "5", str(out)], 60)
        if code != 0 or not out.exists():
            raise MediaToolError(f"ffmpeg failed: {err.decode(errors='replace')[-200:]}")
    info = await probe(out)
    return {"bytes": out.read_bytes(), "w": info["width"], "h": info["height"], "path": str(out)}


# ---------------------------------------------------------------- sheets
def plan_grid(n: int, ar: float, budget: int = PIXEL_BUDGET, max_side: int = MAX_SIDE) -> dict:
    """Columns/rows and tile size that maximise the tile width under the budget."""
    best = None
    for cols in range(1, n + 1):
        rows = math.ceil(n / cols)
        sheet_ar = (cols * ar) / rows
        w = min(max_side, math.sqrt(budget * sheet_ar))
        h = w / sheet_ar
        if h > max_side:
            h = max_side
            w = h * sheet_ar
        tile_w = w / cols
        cand = {"cols": cols, "rows": rows, "tile_w": int(tile_w) // 2 * 2, "tile_h": int(tile_w / ar) // 2 * 2}
        if best is None or cand["tile_w"] > best["tile_w"]:
            best = cand
    return best


def frame_count(duration: float, frames_per_5s: int) -> int:
    return max(1, math.ceil(max(duration, 0.1) / 5.0 * frames_per_5s))


def timestamps(duration: float, n: int) -> list[float]:
    d = max(duration, 0.2)
    return [round(min((i + 0.5) * d / n, d - 0.05), 2) for i in range(n)]


def _font() -> str | None:
    for f in FONT_CANDIDATES:
        if Path(f).exists():
            return f
    return None


def _drawtext_escape(s: str) -> str:
    """Escape a label for ffmpeg's drawtext text='...' (':' separates filter options, '%' expands, quotes close the string)."""
    return (s.replace("\\", "\\\\").replace("'", "’").replace(":", "\\:").replace("%", "%%").replace(",", "\\,")
            .replace("[", "\\[").replace("]", "\\]").replace(";", "\\;"))


async def extract_frame(path: Path, t: float, tile_w: int, out: Path, label: str | None = None) -> None:
    vf = f"scale={tile_w}:-2"
    font = _font()
    if label and font:
        ff = font.replace("\\", "/").replace(":", "\\:")
        vf += (f",drawtext=fontfile='{ff}':text='{_drawtext_escape(label)}':x=6:y=6:fontsize={max(14, tile_w // 18)}:"
               f"fontcolor=white:box=1:boxcolor=black@0.55:boxborderw=4")
    code, _o, err = await _run([_tool("ffmpeg"), "-hide_banner", "-y", "-ss", f"{t:.2f}", "-i", str(path),
                                "-frames:v", "1", "-vf", vf, "-q:v", "4", str(out)], 60)
    if code != 0 or not out.exists():
        raise MediaToolError(f"frame extraction failed at {t}s: {err.decode(errors='replace')[-160:]}")


async def contact_sheets(path: Path, frames_per_5s: int = 6, budget: int = PIXEL_BUDGET) -> dict:
    """{sheets:[{bytes,w,h,path,frames:[t,...]}], n, tile:[w,h], grid:'CxR', info}"""
    info = await probe(path)
    if not info["width"] or not info["duration"]:
        raise MediaToolError("not a readable video")
    n = frame_count(info["duration"], frames_per_5s)
    ts = timestamps(info["duration"], n)
    ar = info["width"] / info["height"]
    key = _cache_key(path, "sheet", frames_per_5s, budget)
    meta_path = previews_dir() / f"{key}.json"
    if meta_path.exists():
        meta = json.loads(meta_path.read_text(encoding="utf-8"))
        if all(Path(s["path"]).exists() for s in meta["sheets"]):
            for s in meta["sheets"]:
                s["bytes"] = Path(s["path"]).read_bytes()
            return {**meta, "info": info}
    # split into two sheets when tiles would get too small
    groups = [list(range(n))]
    grid = plan_grid(n, ar, budget)
    if n > 8 and grid["tile_w"] < MIN_TILE_W:
        half = math.ceil(n / 2)
        groups = [list(range(half)), list(range(half, n))]
        grid = plan_grid(half, ar, budget)
    sheets = []
    with tempfile.TemporaryDirectory(prefix="fp_sheet_") as tmp:
        tmpd = Path(tmp)
        for gi, idxs in enumerate(groups):
            for j, i in enumerate(idxs):
                await extract_frame(path, ts[i], grid["tile_w"], tmpd / f"g{gi}_f{j:02d}.jpg", f"{ts[i]:.1f}s")
            cols, rows = grid["cols"], math.ceil(len(idxs) / grid["cols"])
            out = previews_dir() / f"{key}_{gi}.jpg"
            code, _o, err = await _run([_tool("ffmpeg"), "-hide_banner", "-y", "-framerate", "1", "-i",
                                        str(tmpd / f"g{gi}_f%02d.jpg"), "-frames:v", "1",
                                        "-vf", f"tile={cols}x{rows}:padding=2:margin=2:color=black", "-q:v", "4", str(out)], 120)
            if code != 0 or not out.exists():
                raise MediaToolError(f"tile failed: {err.decode(errors='replace')[-160:]}")
            pi = await probe(out)
            sheets.append({"path": str(out), "w": pi["width"], "h": pi["height"], "frames": [ts[i] for i in idxs]})
    meta = {"sheets": sheets, "n": n, "tile": [grid["tile_w"], grid["tile_h"]], "grid": f"{grid['cols']}x{grid['rows']}",
            "timestamps": ts}
    meta_path.write_text(json.dumps(meta), encoding="utf-8")
    for s in sheets:
        s["bytes"] = Path(s["path"]).read_bytes()
    return {**meta, "info": info}


async def frames(path: Path, at: list[float], max_px: int = 768, label: bool = True) -> list[dict]:
    """Individual frames at the given timestamps, each downscaled to max_px wide (label=False: no burned-in time)."""
    out = []
    with tempfile.TemporaryDirectory(prefix="fp_frames_") as tmp:
        for i, t in enumerate(at):
            key = _cache_key(path, "frame", round(t, 2), max_px, "" if label else "nolabel")
            f = previews_dir() / f"{key}.jpg"
            if not f.exists():
                await extract_frame(path, t, max_px, f, f"{t:.1f}s" if label else None)
            pi = await probe(f)
            out.append({"t": t, "bytes": f.read_bytes(), "w": pi["width"], "h": pi["height"], "path": str(f)})
    return out


def prune_previews(max_bytes: int = 500 * 1024 * 1024) -> int:
    """LRU cap on the preview cache. Returns bytes removed."""
    d = previews_dir()
    files = sorted(d.glob("*"), key=lambda p: p.stat().st_atime)
    total = sum(p.stat().st_size for p in files)
    removed = 0
    for p in files:
        if total <= max_bytes:
            break
        try:
            sz = p.stat().st_size
            p.unlink()
            total -= sz
            removed += sz
        except OSError:
            pass
    return removed
