"""Restart FlowPilot from scratch through the supervisor - for the debug simulator and manual use, NEVER on Flow's
code 50 any more.

History: from 2026-10-24 every code 50 ("too much traffic") restarted the whole app, Flow's own page requests
included. Since 2026-10-29 a code 50 on one of OUR submissions pauses the queue 15-20 min and then runs one
generation at a time (app/mcp/dispatcher.py); Flow's own page requests are not counted; nothing restarts.

FlowPilot cannot restart itself, so it runs under supervise.py, which starts run.py with FLOWPILOT_SUPERVISED=1. A
restart request saves why, then exits with code 75; the supervisor kills the server's process tree (never the user's
Chrome) and starts run.py again; it also restarts a server that crashed. The queue lives in the ledger, so the new
server picks it up where this one stopped. Started without the supervisor, a restart request only logs a warning."""
from __future__ import annotations

import asyncio
import json
import os
import time

from app.config import CFG
from app.logger import LOG

EXIT_RESTART = 75
_requested: list[float] = []


def supervised() -> bool:
    return os.environ.get("FLOWPILOT_SUPERVISED") == "1"


def request_file():
    from pathlib import Path
    return Path(CFG.dataDir) / "mcp" / "restart_request.json"


def request_restart(reason: str, delay_s: float = 2.0) -> bool:
    """Ask the supervisor for a clean restart. True when one is on its way (now or already)."""
    if not supervised():
        LOG.warn(f"{reason}: FlowPilot should restart from scratch, but it was not started through supervise.py "
                 "- start it with `.venv\\Scripts\\python.exe supervise.py` to get the automatic restart.")
        return False
    if _requested:
        return True
    _requested.append(time.time())
    try:
        request_file().write_text(json.dumps({"reason": reason, "at": time.time()}), encoding="utf-8")
    except Exception:
        pass
    LOG.warn(f"{reason}: closing FlowPilot so the supervisor restarts it from scratch.")
    try:
        loop = asyncio.get_running_loop()
        loop.call_later(delay_s, os._exit, EXIT_RESTART)
    except RuntimeError:
        os._exit(EXIT_RESTART)
    return True


def restarted_because() -> dict | None:
    """Why the previous server asked for this restart (read once at startup)."""
    f = request_file()
    if not f.exists():
        return None
    try:
        d = json.loads(f.read_text(encoding="utf-8"))
    except Exception:
        d = None
    try:
        f.unlink()
    except Exception:
        pass
    return d


def on_flow_error(code) -> None:
    """Every Flow error in the network log passes here (flow_rpc NET.add / call_rpc). Nothing automatic since
    2026-10-29: most of that traffic is Flow's own page requests, and a code 50 on our own submission reaches the
    dispatcher through the submission's error (a pause, not a restart)."""
    try:
        if int(code) == 50 and time.time() - _seen50[0] > 60:      # a note at most once a minute, never a restart
            _seen50[0] = time.time()
            LOG.info("Flow answered a request with code 50 (too much traffic); counted only when it answers our own submission.")
    except (TypeError, ValueError):
        pass


_seen50 = [0.0]
