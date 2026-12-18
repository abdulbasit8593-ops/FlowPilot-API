"""One writer for the data folder (FlowPilot-Extension, 2026-10-28).

The original FlowPilot (<LEGACY_FLOWPILOT_DIR>, port 8001) and this extension copy read and write the SAME data
folder (kits, projects, the MCP ledger). Two servers writing mcp/state.json or a kit's state.json at once would undo each
other's writes. The original cannot be changed, so this copy does all the checking, once at start:

  * the original is running (port 8001 answers, or a python of its .venv exists)
        -> TEST mode: this copy uses its own folder (testDataDir) and only port 8002. The shared folder is never opened.
  * the original is not running
        -> SHARED mode: this copy locks <dataDir>/flowpilot-writer.lock (an OS lock, freed when the process dies),
           listens on 8002 AND on 8001, so Claude sessions configured for 8001 keep working and the old app cannot
           start by mistake (its port is taken).
  * another extension copy already holds the lock -> refuse to start.

While in SHARED mode a watchdog looks for the original every 10 s. If it appears (someone started the old app), this copy
stops at once (exit code 76, the supervisor does not restart it): the old app is then the only writer.

config.json: "dataMode": "auto" (default) | "shared" | "test"; "sharedDataDir"; "testDataDir"; "originalAppDir";
"originalPort"; "takeOverOriginalPort".
"""
from __future__ import annotations

import json
import os
import shutil
import socket
import subprocess
import sys
import time
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

EXIT_STAND_DOWN = 76
LOCK_NAME = "flowpilot-writer.lock"
INFO_NAME = "flowpilot-writer.json"


@dataclass
class DataMode:
    mode: str = "test"                      # "shared" | "test"
    data_dir: str = ""
    shared_dir: str = ""
    ports: list[int] = field(default_factory=list)
    why: str = ""
    seeded: bool = False

    def public(self) -> dict:
        return {"mode": self.mode, "dataDir": self.data_dir, "sharedDataDir": self.shared_dir, "ports": self.ports,
                "why": self.why}


MODE = DataMode()
_lock_fh = None


def port_open(port: int, host: str = "127.0.0.1", timeout: float = 0.6) -> bool:
    try:
        with socket.create_connection((host, port), timeout=timeout):
            return True
    except OSError:
        return False


def original_processes(app_dir: str) -> list[int]:
    """Python processes started from the original app's .venv (its supervisor and its server)."""
    if sys.platform != "win32" or not app_dir:
        return []
    venv = str(Path(app_dir) / ".venv").replace("'", "''")
    cmd = ("Get-CimInstance Win32_Process -Filter \"Name='python.exe'\" | Where-Object { $_.ExecutablePath -like "
           f"'{venv}*' }} | ForEach-Object {{ $_.ProcessId }}")
    try:
        r = subprocess.run(["powershell", "-NoProfile", "-Command", cmd], capture_output=True, text=True, timeout=30,
                           creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        return [int(x) for x in (r.stdout or "").split() if x.strip().isdigit()]
    except Exception:
        return []


def original_running(cfg) -> str | None:
    """Why we think the original FlowPilot runs, or None."""
    port = int(getattr(cfg, "originalPort", 8001) or 8001)
    if port_open(port):
        return f"port {port} is in use (the original FlowPilot)"
    pids = original_processes(getattr(cfg, "originalAppDir", "") or "")
    if pids:
        return f"the original FlowPilot's python is running (pid {', '.join(map(str, pids[:3]))})"
    return None


def _take_lock(data_dir: Path) -> str | None:
    """Exclusive OS lock on <data>/flowpilot-writer.lock. Returns an error text, or None when we hold it."""
    global _lock_fh
    data_dir.mkdir(parents=True, exist_ok=True)
    path = data_dir / LOCK_NAME
    fh = open(path, "a+b")
    try:
        if sys.platform == "win32":
            import msvcrt
            fh.seek(0)
            msvcrt.locking(fh.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl
            fcntl.flock(fh.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        fh.close()
        who = ""
        try:
            info = json.loads((data_dir / INFO_NAME).read_text(encoding="utf-8"))
            who = f" (pid {info.get('pid')}, port {info.get('ports')}, since {info.get('since')})"
        except Exception:
            pass
        return f"another FlowPilot-Extension already writes this data folder{who}"
    _lock_fh = fh
    try:
        (data_dir / INFO_NAME).write_text(json.dumps({
            "app": "FlowPilot-Extension", "pid": os.getpid(), "ports": MODE.ports,
            "appDir": str(Path(__file__).resolve().parent.parent),
            "since": datetime.now().isoformat(timespec="seconds")}, indent=1), encoding="utf-8")
    except Exception:
        pass
    return None


# What a fresh TEST folder starts with: a snapshot of the shared folder's light files so the pages have kits and
# projects to show. Never the MCP queue (mcp/state.json, ledgers, events): a test copy must not resume production work.
_SEED_EXT = {".json", ".py", ".md", ".txt", ".csv", ".srt"}
_SEED_SKIP_DIRS = {"media", "thumbs", "deliver", "4k", "previews", "_replaced", "frames", "takes", "videos", "clips",
                   "downloads", "uploads", "asr", "reference", "screenshots", "selection", "__pycache__"}


def _seed_test_dir(shared: Path, test: Path) -> int:
    n = 0
    if not shared.is_dir():
        return 0
    # no projects/<id>/manifest.json: the archive would then try to download every missing file of every project
    for sub in ("registry", "kits"):
        root = shared / sub
        if not root.is_dir():
            continue
        for dirpath, dirnames, filenames in os.walk(root):
            dirnames[:] = [d for d in dirnames if d not in _SEED_SKIP_DIRS]
            for fn in filenames:
                src = Path(dirpath) / fn
                if src.suffix.lower() not in _SEED_EXT or src.stat().st_size > 30_000_000:
                    continue
                dst = test / src.relative_to(shared)
                dst.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(src, dst)
                n += 1
    for rel in ():          # upscale_templates.json: never used in extension mode (spent reCAPTCHA tokens, 2026-10-29)
        src = shared / rel
        if src.is_file():
            dst = test / rel
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(src, dst)
            n += 1
    if (shared / "project_thumbnails").is_dir():
        shutil.copytree(shared / "project_thumbnails", test / "project_thumbnails", dirs_exist_ok=True)
    (test / "TEST-COPY.txt").write_text(
        "This folder belongs to FlowPilot-Extension's TEST mode.\n"
        f"It started as a snapshot of {shared} on {datetime.now():%Y-%m-%d %H:%M}.\n"
        "Nothing here is copied back. Your real kits and projects stay in the folder above.\n", encoding="utf-8")
    return n


def decide(cfg, log=print) -> DataMode:
    """Pick the data folder and the ports. Sets cfg.dataDir. Raises SystemExit when this copy must not start."""
    shared = Path(getattr(cfg, "sharedDataDir", None) or cfg.dataDir)
    test = Path(getattr(cfg, "testDataDir", None) or (shared.parent / "flow-pilot-extension-test-data"))
    want = (getattr(cfg, "dataMode", "auto") or "auto").lower()
    MODE.shared_dir = str(shared)
    other = original_running(cfg)
    if want == "test" or (want == "auto" and other):
        MODE.mode = "test"
        MODE.why = other or "config dataMode is 'test'"
        MODE.data_dir = str(test)
        MODE.ports = [int(cfg.port)]
        if not test.exists() or not any(test.iterdir()):
            test.mkdir(parents=True, exist_ok=True)
            n = _seed_test_dir(shared, test)
            MODE.seeded = True
            log(f"[data] TEST folder created with a snapshot of {n} small file(s) from the shared folder.")
        cfg.dataDir = str(test)
        log(f"[data] TEST mode: {MODE.why}. Using {test} - the shared data folder is not touched.")
        return MODE
    if other:          # want == "shared" while the original runs: never two writers
        raise SystemExit(f"[data] Refusing to start in SHARED mode: {other}. Close the original FlowPilot first, "
                         "or set dataMode to 'auto'.")
    MODE.mode = "shared"
    MODE.why = "the original FlowPilot is not running"
    MODE.data_dir = str(shared)
    ports = [int(cfg.port)]
    op = int(getattr(cfg, "originalPort", 8001) or 8001)
    if getattr(cfg, "takeOverOriginalPort", True) and op not in ports and not port_open(op):
        ports.append(op)
    MODE.ports = ports
    err = _take_lock(shared)
    if err:
        raise SystemExit(f"[data] Refusing to start: {err}.")
    cfg.dataDir = str(shared)
    log(f"[data] SHARED mode: this copy is the only writer of {shared} (lock taken; ports {ports}).")
    return MODE


async def watchdog(cfg) -> None:
    """SHARED mode only: if the original FlowPilot starts, stop at once so it is the only writer."""
    import asyncio
    if MODE.mode != "shared":
        return
    from app.logger import LOG
    ours = set(MODE.ports)
    op = int(getattr(cfg, "originalPort", 8001) or 8001)
    while True:
        await asyncio.sleep(10)
        why = None
        if op not in ours and port_open(op):
            why = f"port {op} answered"
        else:
            pids = await asyncio.to_thread(original_processes, getattr(cfg, "originalAppDir", "") or "")
            if pids:
                why = f"its python started (pid {pids[0]})"
        if why:
            LOG.error(f"The original FlowPilot started ({why}). FlowPilot-Extension stops now so the two never write "
                      "the same files. Close the old one and start this one again to switch back.")
            await asyncio.sleep(1.0)
            os._exit(EXIT_STAND_DOWN)
