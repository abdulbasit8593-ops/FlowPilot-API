"""FlowPilot-Extension entrypoint (a copy of FlowPilot that drives Google Flow in the user's own Chrome through the
FlowPilot extension, 2026-10-28).

Before anything else it decides which data folder it may write (app/datalock.py): the shared folder only when the
original FlowPilot is not running (then it also listens on the original's port 8001), otherwise its own TEST folder.

Playwright still talks to the browser - through the extension's relay instead of a Chrome it launched - and its
subprocesses need the Proactor event loop on Windows, so we own the loop and await Server.serve().

Always start the service with:  python run.py   (or start_flowpilot_extension.bat; never `uvicorn --reload`)
"""
import asyncio
import socket
import sys

for stream in (sys.stdout, sys.stderr):
    try:
        stream.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass

import uvicorn

from app import datalock
from app.config import CFG


def _listen(port: int) -> socket.socket:
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    if sys.platform == "win32":
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
    sock.bind(("127.0.0.1", port))
    sock.listen(2048)
    sock.set_inheritable(True)
    return sock


async def main() -> None:
    mode = datalock.decide(CFG)
    sockets = []
    for port in list(mode.ports):
        try:
            sockets.append(_listen(port))
        except OSError as err:
            if port == CFG.port:
                raise SystemExit(f"Port {port} is in use - is FlowPilot-Extension already running? ({err})")
            print(f"[data] Port {port} could not be taken ({err}); listening on {CFG.port} only.")
            mode.ports = [p for p in mode.ports if p != port]
    config = uvicorn.Config("app.main:app", host="127.0.0.1", port=CFG.port, log_level="info", ws="websockets",
                            ws_max_size=512 * 1024 * 1024, ws_ping_interval=None)
    await uvicorn.Server(config).serve(sockets=sockets)


if __name__ == "__main__":
    if sys.platform == "win32":
        from app.winfix import disable_quick_edit, keep_accepting
        disable_quick_edit()     # a click in this window no longer freezes the server
        keep_accepting()         # a client leaving early no longer closes the port
        asyncio.set_event_loop_policy(asyncio.WindowsProactorEventLoopPolicy())
    asyncio.run(main())
