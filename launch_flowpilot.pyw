r"""FlowPilot as an application you launch (2026-10-29): the desktop shortcut "FlowPilot" runs this file with the venv's
pythonw.exe, so no console window opens.

  * FlowPilot-Extension already running (its port answers, or its supervisor is still starting): only its window is
    brought up - never a second server (a second supervisor would close the first one's server at its start).
  * Otherwise it starts the same supervisor start_flowpilot.bat runs (supervise.py), with no console window; everything
    the server prints goes to logs\flowpilot.log. Then it waits for the server and opens the dashboard in its own Chrome
    app window (chrome.exe --app=..., the Chrome you use every day; Edge, then the default browser, when Chrome is missing).
  * Which address: http://127.0.0.1:8001/ when the server runs on your real data (SHARED mode: it then answers on 8001
    too), else http://127.0.0.1:8002/ (TEST mode: 8001 is an older FlowPilot instance).
  * Closing the window leaves the server running (Claude sessions use it). To stop the server:
        .venv\Scripts\pythonw.exe launch_flowpilot.pyw --stop      (or stop_flowpilot.bat; Chrome is left alone)
"""
import ctypes
import json
import os
import subprocess
import sys
import time
import urllib.request
from ctypes import wintypes
from datetime import datetime
from pathlib import Path

APP_DIR = Path(__file__).resolve().parent
VENV = APP_DIR / ".venv"
PYTHON = VENV / "Scripts" / "python.exe"
LOG_DIR = APP_DIR / "logs"
LOG = LOG_DIR / "flowpilot.log"
OWN_PORT, SHARED_PORT = 8002, 8001
WINDOW_TITLE = "FlowPilot Extension"            # the dashboard's <title> (static/index.html): its app window's title
START_WAIT_S = 120
NO_WINDOW = 0x08000000                          # CREATE_NO_WINDOW: a hidden console, which run.py and its tools inherit
NEW_GROUP = 0x00000200                          # CREATE_NEW_PROCESS_GROUP
u32 = ctypes.WinDLL("user32", use_last_error=True)
k32 = ctypes.WinDLL("kernel32", use_last_error=True)
for _fn, _args in (("ShowWindow", [wintypes.HWND, ctypes.c_int]), ("SetForegroundWindow", [wintypes.HWND]),
                   ("IsIconic", [wintypes.HWND]), ("IsWindowVisible", [wintypes.HWND]),
                   ("GetWindowTextLengthW", [wintypes.HWND]), ("GetWindowTextW", [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]),
                   ("GetClassNameW", [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]),
                   ("MessageBoxW", [wintypes.HWND, wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.UINT])):
    getattr(u32, _fn).argtypes = _args
k32.CreateMutexW.argtypes = [ctypes.c_void_p, wintypes.BOOL, wintypes.LPCWSTR]
k32.CreateMutexW.restype = wintypes.HANDLE
k32.CloseHandle.argtypes = [wintypes.HANDLE]


def message(text: str, error: bool = False) -> None:
    u32.MessageBoxW(None, text, "FlowPilot", 0x10 if error else 0x40)


def whoami(port: int) -> dict | None:
    """FlowPilot-Extension's own answer on a port, or None (nothing there, or another program)."""
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/ext/whoami", timeout=1.5) as r:
            d = json.loads(r.read().decode("utf-8"))
        return d if d.get("app") == "FlowPilot-Extension" else None
    except Exception:  # noqa: BLE001 - not answering, or not FlowPilot
        return None


def port_open(port: int) -> bool:
    import socket
    try:
        with socket.create_connection(("127.0.0.1", port), timeout=0.6):
            return True
    except OSError:
        return False


def ps(command: str) -> str:
    r = subprocess.run(["powershell", "-NoProfile", "-Command", command], capture_output=True, text=True, timeout=60,
                       creationflags=NO_WINDOW)
    return (r.stdout or "").strip()


def supervisor_pids() -> list[int]:
    """The supervise.py processes of THIS folder's venv (not a separate legacy FlowPilot venv)."""
    venv = str(VENV).replace("'", "''")
    out = ps("Get-CimInstance Win32_Process -Filter \"Name='python.exe' or Name='pythonw.exe'\" | Where-Object { "
             f"$_.CommandLine -like '*supervise.py*' -and $_.ExecutablePath -like '{venv}*' }} | "
             "ForEach-Object { $_.ProcessId }")
    return [int(x) for x in out.split() if x.strip().isdigit()]


def dashboard_url() -> str:
    me = whoami(OWN_PORT)
    if me and me.get("mode") == "shared" and whoami(SHARED_PORT):
        return f"http://127.0.0.1:{SHARED_PORT}/"
    return f"http://127.0.0.1:{OWN_PORT}/"


def find_window() -> int | None:
    """The dashboard's app window (a Chrome window whose title is exactly the dashboard's title; a normal browser tab
    reads "... - Google Chrome", so it is never taken for it)."""
    found: list[int] = []
    proc = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)

    def each(hwnd, _):
        if not u32.IsWindowVisible(hwnd):
            return True
        n = u32.GetWindowTextLengthW(hwnd)
        buf = ctypes.create_unicode_buffer(n + 1)
        u32.GetWindowTextW(hwnd, buf, n + 1)
        cls = ctypes.create_unicode_buffer(64)
        u32.GetClassNameW(hwnd, cls, 64)
        if buf.value == WINDOW_TITLE and cls.value.startswith("Chrome_WidgetWin"):
            found.append(hwnd)
            return False
        return True
    u32.EnumWindows(proc(each), 0)
    return found[0] if found else None


def bring_up(hwnd: int) -> None:
    u32.ShowWindow(hwnd, 9 if u32.IsIconic(hwnd) else 5)            # SW_RESTORE / SW_SHOW
    if not u32.SetForegroundWindow(hwnd):
        u32.keybd_event(0x12, 0, 0, 0)                                # Alt: Windows then lets this process raise a window
        u32.SetForegroundWindow(hwnd)
        u32.keybd_event(0x12, 0, 2, 0)


def open_window(url: str) -> None:
    for base in (os.environ.get("ProgramFiles"), os.environ.get("ProgramFiles(x86)"), os.environ.get("LocalAppData")):
        chrome = Path(base or "") / "Google" / "Chrome" / "Application" / "chrome.exe"
        if base and chrome.is_file():
            subprocess.Popen([str(chrome), f"--app={url}", "--window-size=1680,1020"], close_fds=True)
            return
    edge = Path(os.environ.get("ProgramFiles(x86)") or "") / "Microsoft" / "Edge" / "Application" / "msedge.exe"
    if edge.is_file():
        subprocess.Popen([str(edge), f"--app={url}", "--window-size=1680,1020"], close_fds=True)
        return
    os.startfile(url)


def show() -> None:
    hwnd = find_window()
    if hwnd:
        bring_up(hwnd)
        return
    open_window(dashboard_url())
    for _ in range(40):                                               # bring the new window to the front
        time.sleep(0.25)
        hwnd = find_window()
        if hwnd:
            bring_up(hwnd)
            return


def log_tail(lines: int = 14) -> str:
    try:
        text = LOG.read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return ""
    import re
    return "\n".join(re.sub(r"\x1b\[[0-9;]*m", "", ln) for ln in text[-lines:])


def start_server() -> subprocess.Popen:
    LOG_DIR.mkdir(exist_ok=True)
    if LOG.exists() and LOG.stat().st_size > 20 * 1024 * 1024:     # keep every log: the big one gets a dated name
        LOG.rename(LOG_DIR / f"flowpilot-{datetime.now():%Y%m%d-%H%M%S}.log")
    out = open(LOG, "ab")
    out.write(f"\n===== FlowPilot started from the desktop app {datetime.now():%Y-%m-%d %H:%M:%S} =====\n".encode())
    out.flush()
    env = dict(os.environ, PYTHONUNBUFFERED="1", PYTHONIOENCODING="utf-8")
    return subprocess.Popen([str(PYTHON), "-u", "supervise.py"], cwd=str(APP_DIR), stdin=subprocess.DEVNULL, stdout=out,
                            stderr=subprocess.STDOUT, env=env, creationflags=NO_WINDOW | NEW_GROUP, close_fds=True)


def stop() -> None:
    pids = supervisor_pids()
    for pid in pids:
        subprocess.run(["taskkill", "/PID", str(pid), "/T", "/F"], capture_output=True, creationflags=NO_WINDOW)
    venv = str(VENV).replace("'", "''")
    ps("Get-CimInstance Win32_Process -Filter \"Name='python.exe'\" | Where-Object { "
       f"$_.CommandLine -like '*run.py*' -and $_.ExecutablePath -like '{venv}*' }} | "
       "ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }")
    time.sleep(2)
    message("FlowPilot is stopped." if not whoami(OWN_PORT) else
            f"FlowPilot still answers on port {OWN_PORT}. If it runs in a console window (start_flowpilot.bat), close that window.")


def main() -> None:
    if "--stop" in sys.argv:
        stop()
        return
    mutex = k32.CreateMutexW(None, False, "Local\\FlowPilotExtensionLauncher")
    if ctypes.get_last_error() == 183:                                # ERROR_ALREADY_EXISTS: a click is already starting it
        return
    try:
        if whoami(OWN_PORT) or supervisor_pids():
            for _ in range(START_WAIT_S * 2):                         # running, or its supervisor is still starting it
                if whoami(OWN_PORT):
                    break
                time.sleep(0.5)
            show()
            return
        if port_open(OWN_PORT):
            message(f"Port {OWN_PORT} is used by another program, so FlowPilot cannot start. OnCue used to take it: "
                    f"close that program, then click FlowPilot again.", error=True)
            return
        child = start_server()
        t0 = time.time()
        while time.time() - t0 < START_WAIT_S:
            if whoami(OWN_PORT):
                show()
                return
            if child.poll() is not None:
                message("FlowPilot did not start:\n\n" + log_tail() + f"\n\nThe whole log: {LOG}", error=True)
                return
            time.sleep(0.5)
        message(f"FlowPilot did not answer within {START_WAIT_S} s. It may still be starting; the log is {LOG}.\n\n"
                + log_tail(), error=True)
    finally:
        k32.CloseHandle(mutex)


if __name__ == "__main__":
    main()
