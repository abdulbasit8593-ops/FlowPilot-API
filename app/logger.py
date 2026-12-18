"""The engine log: callable AND attribute-styled (`log("info", msg)` and
`log.success(msg)`), synchronous fire-and-forget so sync callbacks can log
without awaiting. Every line goes to the console and to the dashboard over the
WebSocket (`log` frames).
"""
import asyncio
from datetime import datetime, timezone


def iso_now_z() -> str:
    return (
        datetime.now(timezone.utc)
        .isoformat(timespec="milliseconds")
        .replace("+00:00", "Z")
    )


ANSI = {"info": "\x1b[36m", "success": "\x1b[32m", "warn": "\x1b[33m", "error": "\x1b[31m"}
RESET = "\x1b[0m"


def plain_error(message) -> str:
    """A Playwright error without its multi-line "Call log:" (retry noise that
    buries the one line that matters)."""
    text = str(message if message is not None else "")
    cut = text.find("Call log:")
    return (text[:cut] if cut > 0 else text).strip()


class Logger:
    def __call__(self, level: str, message: str) -> None:
        from app.ws import manager

        entry = {"timestamp": iso_now_z(), "level": level, "message": plain_error(message)}
        message = entry["message"]
        line = f"{ANSI.get(level, '')}[{level.upper()}][{entry['timestamp']}] {message}{RESET}"
        try:
            print(line)
        except UnicodeEncodeError:
            print(line.encode("ascii", errors="replace").decode("ascii"))
        manager.log_history.append(entry)
        try:
            asyncio.get_running_loop().create_task(
                manager.send_all({"type": "log", "data": entry})
            )
        except RuntimeError:
            pass  # no running loop during early startup

    def info(self, message: str) -> None:
        self("info", message)

    def success(self, message: str) -> None:
        self("success", message)

    def warn(self, message: str) -> None:
        self("warn", message)

    def error(self, message: str) -> None:
        self("error", message)


class _SilentLogger(Logger):
    """Same interface, no output - the silent logger used
    by the 4s status poll so refreshActivePage doesn't spam the log stream."""

    def __call__(self, level: str, message: str) -> None:
        pass


LOG = Logger()
SILENT = _SilentLogger()
