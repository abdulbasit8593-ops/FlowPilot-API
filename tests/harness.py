"""Shared helpers for the FlowPilot live test collection.

These are LIVE tests: they drive the real Google Flow through the running
FlowPilot API, so they need the server up (`python run.py`) and a logged-in
Chrome profile. Nothing is mocked — a pass means it really worked.
"""
from __future__ import annotations

import asyncio
import base64
import json
import os
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

BASE = "http://127.0.0.1:8001"

# The project every test runs inside. Uploads/generations only work INSIDE a
# project — the Flow home page has no grid. Override with --project.
TEST_PROJECT_NAME = "FlowPilot API tests"


def _resolve_default_project() -> str:
    """The project the live tests work in: the signed-in account's project
    named "FlowPilot API tests", created (and named) when it does not exist yet.
    Tests never write into a project you work in."""
    try:
        res = api("/api/project-list", timeout=20)
        for p in res.get("projects", []):
            if p.get("name") == TEST_PROJECT_NAME and not p.get("deleted"):
                return f"https://flow.google.com/project/{p['projectId']}"
        made = api("/api/create-project", "POST", timeout=300)
        if made.get("success"):
            api("/api/rename-project", "POST", {"projectId": made["projectId"], "name": TEST_PROJECT_NAME}, timeout=300)
            return f"https://flow.google.com/project/{made['projectId']}"
    except Exception:
        pass
    return "https://flow.google.com"


DEFAULT_PROJECT = "auto"

AVATARS_DIR = Path(os.environ.get("FLOWPILOT_AVATARS_DIR") or (Path(__file__).resolve().parent / "fixtures" / "avatars"))

TERMINAL_UPLOAD = {"complete", "failed", "lost", "timeout"}
TERMINAL_GEN = {"complete", "partial", "failed", "lost", "timeout"}


# ---------------------------------------------------------------- API client


def api(path: str, method: str = "GET", body: dict | None = None, timeout: int = 180) -> dict:
    """Call the FlowPilot API. Never raises on a normal {success:false} reply —
    tests assert on the envelope instead."""
    req = urllib.request.Request(
        BASE + path,
        data=json.dumps(body).encode() if body is not None else None,
        headers={"Content-Type": "application/json"},
        method=method,
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return json.loads(r.read().decode())
    except urllib.error.HTTPError as e:
        try:
            return json.loads(e.read().decode())
        except Exception:
            return {"success": False, "error": f"HTTP {e.code}"}
    except Exception as e:
        return {"success": False, "error": str(e)}


async def aapi(path: str, method: str = "GET", body: dict | None = None, timeout: int = 180) -> dict:
    """Async wrapper — keeps the event loop free while a call is in flight."""
    return await asyncio.to_thread(api, path, method, body, timeout)


def server_up() -> bool:
    return api("/api/status", timeout=10).get("success") is True


# ---------------------------------------------------------------- reporting


class Reporter:
    """Minimal test reporter: readable output + a pass/fail tally."""

    def __init__(self, name: str) -> None:
        self.name = name
        self.checks: list[tuple[bool, str, str]] = []
        self.started = time.time()

    def check(self, ok: bool, label: str, detail: str = "") -> bool:
        self.checks.append((bool(ok), label, detail))
        mark = "PASS" if ok else "FAIL"
        line = f"  [{mark}] {label}"
        if detail:
            line += f"  ->  {detail}"
        print(line, flush=True)
        return bool(ok)

    def info(self, msg: str) -> None:
        print(f"  ... {msg}", flush=True)

    @property
    def passed(self) -> bool:
        return all(c[0] for c in self.checks) and bool(self.checks)

    def summary(self) -> dict:
        n_pass = sum(1 for c in self.checks if c[0])
        n_fail = len(self.checks) - n_pass
        dur = time.time() - self.started
        print(
            f"\n  {self.name}: {n_pass} passed, {n_fail} failed  ({dur:.0f}s)",
            flush=True,
        )
        for ok, label, detail in self.checks:
            if not ok:
                print(f"    FAILED: {label} {detail}", flush=True)
        return {
            "name": self.name,
            "passed": self.passed,
            "checks": len(self.checks),
            "failures": n_fail,
            "durationSeconds": round(dur, 1),
        }


# ---------------------------------------------------------------- setup


def ensure_browser_and_project(rep: Reporter, project_url: str) -> bool:
    """Launch the browser if needed and make sure we are inside the project."""
    status = api("/api/status", timeout=30)
    if not status.get("browserRunning"):
        rep.info("Browser not running — launching...")
        res = api("/api/launch", "POST", timeout=120)
        if not res.get("success"):
            rep.check(False, "Launch browser", res.get("error", ""))
            return False
        time.sleep(5)

    res = api("/api/open-project", "POST", {"projectUrl": project_url}, timeout=120)
    if not rep.check(res.get("success") is True, "Open Flow project", res.get("url") or res.get("error", "")):
        return False
    time.sleep(2)
    return True


def data_url_for(path: Path) -> str:
    ext = path.suffix.lower()
    mime = {
        ".png": "image/png",
        ".jpg": "image/jpeg",
        ".jpeg": "image/jpeg",
        ".webp": "image/webp",
        ".gif": "image/gif",
    }.get(ext, "application/octet-stream")
    return f"data:{mime};base64," + base64.b64encode(path.read_bytes()).decode()


def fetch_media_size(media_name: str) -> int:
    """Bytes returned by the media proxy for a media id (0 = not fetchable)."""
    try:
        with urllib.request.urlopen(
            f"{BASE}/api/media-image?name={urllib.parse.quote(media_name)}", timeout=90
        ) as resp:
            return len(resp.read())
    except Exception:
        return 0


def avatar_prefix(gender: str) -> str:
    """'men' -> 'avatar men'. Matching MUST be anchored: a naive substring test
    is wrong because 'men' is inside 'wo-men', which would hand a man's prompt a
    woman's photo."""
    return f"avatar {gender.lower().strip()}"


def is_avatar_named(name: str, gender: str) -> bool:
    return name.lower().startswith(avatar_prefix(gender))


GENERATED_AVATARS_DIR = Path(__file__).resolve().parent / "fixtures" / "avatars"


def _png(w: int, h: int, seed: int) -> bytes:
    """A small portrait-shaped gradient PNG (standard library only)."""
    import random
    import struct
    import zlib
    rnd = random.Random(seed)
    c1 = [rnd.randint(0, 255) for _ in range(3)]
    c2 = [rnd.randint(0, 255) for _ in range(3)]
    raw = b"".join(b"\x00" + bytes(v for x in range(w) for v in
                                     (int(c1[k] + (c2[k] - c1[k]) * (x + y) / (w + h)) for k in range(3)))
                   for y in range(h))

    def chunk(t: bytes, d: bytes) -> bytes:
        return struct.pack(">I", len(d)) + t + d + struct.pack(">I", zlib.crc32(t + d) & 0xFFFFFFFF)
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(raw, 9)) + chunk(b"IEND", b""))


def _generated_avatars() -> list[Path]:
    """Stand-in reference images when the avatar folder is not on this PC:
    'Avatar Men (n).png' / 'Avatar Women (n).png', created once in tests/fixtures/avatars."""
    GENERATED_AVATARS_DIR.mkdir(parents=True, exist_ok=True)
    out = []
    for gender in ("Men", "Women"):
        for n in (1, 2, 3):
            path = GENERATED_AVATARS_DIR / f"Avatar {gender} ({n}).png"
            if not path.exists():
                path.write_bytes(_png(288, 512, hash((gender, n)) & 0xFFFF))
            out.append(path)
    return out


def avatar_files(gender: str | None = None, ext: str = ".jpeg") -> list[Path]:
    """Avatar test images. gender: 'men' | 'women' | None (both).
    Uses the avatar folder when it exists, else generated stand-ins."""
    files: list[Path] = []
    if AVATARS_DIR.is_dir():
        files = sorted(p for p in AVATARS_DIR.iterdir() if p.suffix.lower() == ext)
    if not files:
        files = _generated_avatars()
    if gender:
        files = [p for p in files if is_avatar_named(p.name, gender)]
    return files


# ---------------------------------------------------------------- waiting


async def wait_for_uploads(upload_ids: list[str], timeout_s: int = 600, poll_s: float = 4.0) -> dict[str, dict]:
    """Poll until every upload session reaches a terminal state."""
    deadline = time.monotonic() + timeout_s
    last: dict[str, dict] = {}
    while time.monotonic() < deadline:
        res = await aapi("/api/uploads", timeout=30)
        rows = {u["uploadId"]: u for u in res.get("uploads", []) if u["uploadId"] in upload_ids}
        last = rows
        pending = [u for u in rows.values() if u["status"] not in TERMINAL_UPLOAD]
        if rows and not pending:
            return rows
        await asyncio.sleep(poll_s)
    return last


async def wait_for_generations(gen_ids: list[str], timeout_s: int = 1800, poll_s: float = 5.0,
                               on_poll=None) -> dict[str, dict]:
    """Poll until every generation session reaches a terminal state."""
    deadline = time.monotonic() + timeout_s
    last: dict[str, dict] = {}
    while time.monotonic() < deadline:
        res = await aapi("/api/generations", timeout=30)
        rows = {g["generationId"]: g for g in res.get("generations", []) if g["generationId"] in gen_ids}
        last = rows
        pending = [g for g in rows.values() if g["status"] not in TERMINAL_GEN]
        if on_poll:
            on_poll(rows, pending)
        if rows and not pending and len(rows) == len(gen_ids):
            return rows
        await asyncio.sleep(poll_s)
    return last


async def ws_collect(kinds: tuple[str, ...], stop_event: asyncio.Event) -> dict[str, list]:
    """Collect WebSocket frames of the given types until stopped."""
    import websockets

    out: dict[str, list] = {k: [] for k in kinds}
    try:
        async with websockets.connect("ws://127.0.0.1:8001/", max_size=None) as ws:
            while not stop_event.is_set():
                try:
                    raw = await asyncio.wait_for(ws.recv(), timeout=1.0)
                except asyncio.TimeoutError:
                    continue
                msg = json.loads(raw)
                if msg.get("type") in out:
                    out[msg["type"]].append(msg["data"])
    except Exception:
        pass
    return out


# ---------------------------------------------------------------- prompt box helpers

VEO_LITE = "Veo 3.1 - Lite [Lower Priority]"
MODES = {
    "image": {"mode": "image", "modelName": "Nano Banana 2.1"},
    "ingredients": {"mode": "video", "subMode": "ingredients", "modelName": VEO_LITE},
    "frames": {"mode": "video", "subMode": "frames", "modelName": VEO_LITE},
}


def project_id_of(project_url: str) -> str | None:
    import re
    m = re.search(r"/project/([0-9a-fA-F-]{36})", project_url or "")
    return m.group(1) if m else None


def gradient_png(w: int = 320, h: int = 568, seed: int | None = None) -> bytes:
    return _png(w, h, seed if seed is not None else time.time_ns() & 0xFFFFFF)


def png_data_url(data: bytes) -> str:
    return "data:image/png;base64," + base64.b64encode(data).decode()


async def upload_png(name: str, project_id: str | None = None, w: int = 320, h: int = 568,
                     timeout_s: int = 240) -> tuple[dict, dict | None]:
    """Upload a fresh gradient PNG and wait for Flow's answer.
    Returns (dispatch answer, final upload session or None)."""
    body = {"filename": name, "fileData": png_data_url(gradient_png(w, h))}
    if project_id:
        body["projectId"] = project_id
    res = await aapi("/api/upload-media", "POST", body, timeout=300)
    if not res.get("success"):
        return res, None
    rows = await wait_for_uploads([res["uploadId"]], timeout_s=timeout_s, poll_s=2.0)
    return res, rows.get(res["uploadId"])


def fetch_status(url: str) -> tuple[int, str, int]:
    """(HTTP status, content type, bytes) of a dashboard URL such as a screenshot."""
    try:
        with urllib.request.urlopen(BASE + url, timeout=30) as r:
            body = r.read()
            return r.status, r.headers.get("Content-Type", ""), len(body)
    except urllib.error.HTTPError as e:
        return e.code, "", 0
    except Exception:
        return 0, "", 0


def project_images(project_id: str, source: str | None = None) -> list[dict]:
    """Finished images of a project as Flow lists them (newest first)."""
    g = api(f"/api/media-gallery?projectId={project_id}", timeout=120)
    return [m for m in g.get("media", []) if m["type"] == "image" and m.get("state") == "complete"
            and (source is None or m["source"] == source) and m["source"] != "upscale"]
