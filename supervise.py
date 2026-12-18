"""Start FlowPilot-Extension through this supervisor:   .venv\\Scripts\\python.exe supervise.py

A copy of the original supervisor (written for the 2026-10-24 rule "on Flow's code 50 restart from scratch"; since
2026-10-29 code 50 only pauses the queue, and a restart is asked for by the debug simulator or happens after a crash).
run.py runs as a child with FLOWPILOT_SUPERVISED=1; when it exits with code 75 (app/restart.py asked for a restart) or
dies, the supervisor kills the server's process tree and any other run.py of THIS folder, waits, and starts it again.

Differences from the original (FlowPilot-Extension, 2026-10-28):
  * no Chrome is ever killed: the browser is the user's own Chrome, reached through the FlowPilot extension, which
    reconnects to the new server by itself;
  * exit code 76 (app/datalock.py: the original FlowPilot started, so this copy stood down) and a refusal to start
    (code 1 within 20 s of a start, e.g. the data folder is locked by another copy) end the supervisor too.
Restarts that come close together wait longer (1 min after 3 in 15 min, 5 min after 5)."""
import os
import subprocess
import time
from datetime import datetime
from pathlib import Path

APP_DIR = Path(__file__).resolve().parent
PYTHON = APP_DIR / ".venv" / "Scripts" / "python.exe"
EXIT_RESTART = 75
EXIT_STAND_DOWN = 76


def say(text: str) -> None:
    print(f"[supervisor {datetime.now():%H:%M:%S}] {text}", flush=True)


def ps(command: str) -> str:
    r = subprocess.run(["powershell", "-NoProfile", "-Command", command], capture_output=True, text=True, timeout=90)
    return (r.stdout or "").strip()


def kill_server(child: subprocess.Popen | None) -> None:
    if child is not None and child.poll() is None:
        subprocess.run(["taskkill", "/PID", str(child.pid), "/T", "/F"], capture_output=True)
    venv = str(APP_DIR / ".venv").replace("'", "''")
    me = os.getpid()
    out = ps(
        "$n = 0; "
        f"Get-CimInstance Win32_Process -Filter \"Name='python.exe'\" | Where-Object {{ $_.ProcessId -ne {me} -and "
        f"$_.CommandLine -like '*run.py*' -and $_.ExecutablePath -like '{venv}*' }} | "
        "ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue; $n++ }; $n")
    say(f"closed FlowPilot-Extension's python ({out or 0} leftover process(es) stopped; Chrome is left alone)")


def start() -> subprocess.Popen:
    env = dict(os.environ, FLOWPILOT_SUPERVISED="1")
    return subprocess.Popen([str(PYTHON), "run.py"], cwd=str(APP_DIR), env=env)


def main() -> None:
    restarts: list[float] = []
    kill_server(None)                         # a copy left over from before never runs twice
    child = start()
    started = time.time()
    say(f"FlowPilot-Extension started (pid {child.pid})")
    while True:
        try:
            code = child.wait()
        except KeyboardInterrupt:
            say("stopping FlowPilot-Extension (Ctrl+C)")
            kill_server(child)
            return
        if code == 0:
            say("FlowPilot-Extension stopped normally; supervisor exits")
            kill_server(None)
            return
        if code == EXIT_STAND_DOWN:
            say("FlowPilot-Extension stood down because the original FlowPilot started. Supervisor exits.")
            return
        if code == 1 and time.time() - started < 20:
            say("FlowPilot-Extension refused to start (see the message above). Supervisor exits.")
            return
        why = "asked for a restart" if code == EXIT_RESTART else f"exited with code {code}"
        say(f"FlowPilot-Extension {why}")
        kill_server(child)
        now = time.time()
        restarts = [t for t in restarts if now - t < 900] + [now]
        wait = 300 if len(restarts) >= 5 else 60 if len(restarts) >= 3 else 5
        say(f"starting it again from scratch in {wait} s ({len(restarts)} restart(s) in the last 15 min)")
        try:
            time.sleep(wait)
        except KeyboardInterrupt:
            say("stopped during the wait")
            return
        child = start()
        started = time.time()
        say(f"FlowPilot-Extension started (pid {child.pid})")


if __name__ == "__main__":
    main()
