"""Word timings of generated takes, for the take checks of UGC kits (app/mcp/ugc.py).

1. SceneScope, when it is on this PC: Parakeet + forced alignment, word starts within about 0.03 s, so the lead-in cut
   lands on the word. FlowPilot runs ``scenescope words <takes> --json <file>`` once per batch (the models load once).
2. faster-whisper (analyze.transcribe), when SceneScope is missing or too old: within about 0.1-0.2 s.
3. Neither: the takes are not checked, and the cut comes from the lead-in table (ugc.LEAD_OFFSET).

SceneScope is found from config.json ``scenescopeDir``, else the SCENESCOPE_DIR environment variable, else a folder named
SceneScope next to FlowPilot, on the Desktop or in the home folder. It needs the version with the ``words`` command
(scenescope/takes.py).
"""
from __future__ import annotations

import asyncio
import json
import os
import tempfile
import time
from pathlib import Path

from app.config import BASE_DIR, CFG

BATCH = 40                     # takes per SceneScope call
SCENESCOPE_TIMEOUT_S = 240     # model loading; plus PER_TAKE_S per take
PER_TAKE_S = 20


def _python_of(d: Path) -> Path | None:
    for rel in (".venv/Scripts/python.exe", ".venv/bin/python"):
        p = d / rel
        if p.is_file():
            return p
    return None


def scenescope_dir() -> Path | None:
    cands: list[Path] = []
    if getattr(CFG, "scenescopeDir", None):
        cands.append(Path(CFG.scenescopeDir))
    if os.environ.get("SCENESCOPE_DIR"):
        cands.append(Path(os.environ["SCENESCOPE_DIR"]))
    home = Path.home()
    cands += [BASE_DIR.parent / "SceneScope", home / "Desktop" / "SceneScope", home / "OneDrive" / "Desktop" / "SceneScope",
              home / "SceneScope"]
    for c in cands:
        try:
            if (c / "scenescope" / "__main__.py").is_file() and _python_of(c):
                return c
        except OSError:
            continue
    return None


_STATUS: dict = {}


def engine_status(max_age_s: float = 60.0) -> dict:
    """Which engine the next check will use, and what to do for a better one (looked up at most once a minute)."""
    if _STATUS and time.monotonic() - _STATUS["t"] < max_age_s:
        return dict(_STATUS["v"])
    v = _engine_status()
    _STATUS.update(t=time.monotonic(), v=v)
    return dict(v)


def _engine_status() -> dict:
    d = scenescope_dir()
    if d and (d / "scenescope" / "takes.py").is_file():
        return {"engine": "scenescope", "dir": str(d), "label": "SceneScope (Parakeet + forced alignment)"}
    from app.mcp import analyze as AZ
    fw = AZ.asr_available()
    set_dir = getattr(CFG, "scenescopeDir", None)
    if d:
        note = f"SceneScope at {d} has no 'words' command yet: install the SceneScope update for exact word timing."
    elif set_dir:
        note = (f"scenescopeDir in config.json is {set_dir}, but no SceneScope is there (it needs scenescope\\__main__.py and its .venv): "
                "point it to the folder that holds scenescope.bat.")
    else:
        note = "SceneScope not found: set scenescopeDir in config.json (the SceneScope folder) for exact word timing."
    if not fw:
        note += " faster-whisper is not installed either, so takes cannot be checked (.venv\\Scripts\\python.exe -m pip install faster-whisper)."
    return {"engine": "faster-whisper" if fw else None, "dir": str(d) if d else None,
            "label": "faster-whisper (less exact timing)" if fw else None, "note": note}


async def _scenescope(d: Path, paths: list[Path]) -> list[dict]:
    py = _python_of(d)
    out: list[dict] = []
    for i in range(0, len(paths), BATCH):
        chunk = paths[i:i + BATCH]
        with tempfile.TemporaryDirectory(prefix="fp_words_") as tmp:
            res_file = Path(tmp) / "words.json"
            env = dict(os.environ, PYTHONPATH=str(d), PYTHONIOENCODING="utf-8")
            proc = await asyncio.create_subprocess_exec(str(py), "-X", "utf8", "-m", "scenescope", "words", *[str(p) for p in chunk],
                                                        "--json", str(res_file), cwd=str(d), env=env,
                                                        stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE)
            try:
                _o, err = await asyncio.wait_for(proc.communicate(), timeout=SCENESCOPE_TIMEOUT_S + PER_TAKE_S * len(chunk))
            except asyncio.TimeoutError:
                proc.kill()
                raise RuntimeError("SceneScope timed out")
            if proc.returncode != 0 or not res_file.exists():
                tail = err.decode(errors="replace").strip().splitlines()[-1:] or ["no output"]
                raise RuntimeError(f"SceneScope failed: {tail[0][:200]}")
            data = json.loads(res_file.read_text(encoding="utf-8"))
        label = f"SceneScope · {data.get('model') or 'Parakeet'}" + (f" + {data['aligner']}" if data.get("aligner") else "")
        files = data.get("files") or []
        if len(files) != len(chunk):
            raise RuntimeError("SceneScope returned a different number of files")
        for f in files:
            words = [{"w": w["w"], "s": float(w["start"]), "e": float(w["end"]), "p": 1.0 if w.get("src") == "aligned" else 0.9}
                     for w in f.get("words") or []]
            rec = {"available": True, "words": words, "engine": label, "aligned": bool(data.get("aligner"))}
            if f.get("error") and not words:
                if f["error"] == "no audio track":
                    rec["error"] = "the take has no audio track"      # a fault of the take: final
                else:
                    rec = {"available": False, "words": [], "error": f"SceneScope: {f['error']}"}   # a fault of the check: tried again
            out.append(rec)
    return out


async def time_words(paths: list[Path]) -> tuple[list[dict], dict]:
    """-> (one transcript per path, in order: {available, words:[{w,s,e,p}], engine, error?}, engine info)."""
    info = engine_status(max_age_s=0)
    if info["engine"] == "scenescope":
        try:
            return await _scenescope(Path(info["dir"]), list(paths)), info
        except Exception as err:  # noqa: BLE001 - fall back to faster-whisper, and say why
            from app.mcp import analyze as AZ
            fw = AZ.asr_available()
            info = {"engine": "faster-whisper" if fw else None, "label": "faster-whisper (less exact timing)" if fw else None,
                    "note": f"{err}; " + ("used faster-whisper instead" if fw else "faster-whisper is not installed either, so these takes were not checked")}
    from app.mcp import analyze as AZ
    out = []
    for p in paths:
        try:
            tr = await AZ.transcribe(p)
        except Exception as err:  # noqa: BLE001
            tr = {"available": False, "words": [], "error": str(err)[:200]}
        tr["engine"] = "faster-whisper" if tr.get("available") else None
        if not tr.get("available") and info.get("note"):
            tr["error"] = info["note"]
        out.append(tr)
    return out, info
