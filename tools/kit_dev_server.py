"""A preview of the kit page with the code on disk, beside the running FlowPilot (2026-12-12, the Video tab).

FlowPilot loads its Python only at a (re)start, and a restart is refused while any session has generations in flight.
This serves the page (static/kit) and the routes being worked on - the page model and the Video tab - from the code on
disk, read-only, and passes every other /api/ request (thumbnails, media, analysis, document ...) to the running
FlowPilot. It never writes a kit file and never calls Flow.

  .venv\\Scripts\\python.exe tools\\kit_dev_server.py [port]      -> http://127.0.0.1:<port>/kits/<slug>   (default 8091)
"""
import json
import mimetypes
import re
import sys
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import unquote, urlparse, parse_qs

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from app.services import kit_model as KM  # noqa: E402
from app.services import kit_video as KV  # noqa: E402

UPSTREAM = "http://127.0.0.1:8001"
STATIC = ROOT / "static" / "kit"


class H(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, fmt, *args):
        pass

    def _send(self, code, body, ctype="application/json", extra=None):
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        for k, v in (extra or {}).items():
            self.send_header(k, v)
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def _json(self, obj, code=200):
        self._send(code, json.dumps({"success": code < 400, **obj}).encode())

    def _file(self, path: Path, ctype=None):
        size = path.stat().st_size
        ctype = ctype or mimetypes.guess_type(str(path))[0] or "application/octet-stream"
        rng = self.headers.get("Range")
        if rng and (m := re.match(r"bytes=(\d*)-(\d*)", rng)):
            a = int(m.group(1)) if m.group(1) else max(0, size - int(m.group(2) or 0))
            b = int(m.group(2)) if m.group(1) and m.group(2) else size - 1
            b = min(b, size - 1)
            with open(path, "rb") as f:
                f.seek(a)
                body = f.read(b - a + 1)
            return self._send(206, body, ctype, {"Content-Range": f"bytes {a}-{b}/{size}", "Accept-Ranges": "bytes"})
        return self._send(200, path.read_bytes(), ctype, {"Accept-Ranges": "bytes"})

    def _proxy(self):
        req = urllib.request.Request(UPSTREAM + self.path, method=self.command)
        for k in ("Range", "Accept", "If-None-Match"):
            if self.headers.get(k):
                req.add_header(k, self.headers[k])
        try:
            with urllib.request.urlopen(req, timeout=60) as r:
                body = r.read()
                extra = {k: r.headers[k] for k in ("Content-Range", "Accept-Ranges", "ETag") if r.headers.get(k)}
                return self._send(r.status, body, r.headers.get("Content-Type", "application/octet-stream"), extra)
        except urllib.error.HTTPError as e:
            return self._send(e.code, e.read(), e.headers.get("Content-Type", "text/plain"))
        except Exception as e:  # noqa: BLE001
            return self._send(502, str(e).encode(), "text/plain")

    def do_HEAD(self):
        self.do_GET()

    def do_GET(self):
        u = urlparse(self.path)
        p = unquote(u.path)
        q = parse_qs(u.query)
        if p == "/kits" or p == "/kits/" or re.fullmatch(r"/kits/[^/]+", p):
            return self._file(STATIC / "index.html", "text/html; charset=utf-8")
        if p.startswith("/kit/"):
            f = (STATIC / p[len("/kit/"):]).resolve()
            if STATIC.resolve() in f.parents and f.is_file():
                ctype = "text/javascript" if f.suffix == ".js" else None
                return self._file(f, ctype)
            return self._send(404, b"not found", "text/plain")
        m = re.fullmatch(r"/api/kits/([^/]+)/model", p)
        if m:
            since = q.get("since", [None])[0]
            try:
                return self._json(KM.model(m.group(1), int(since) if since and since.isdigit() else None))
            except LookupError as e:
                return self._json({"error": str(e)}, 404)
        m = re.fullmatch(r"/api/kits/([^/]+)/video", p)
        if m:
            kit = KM.kit_folder(m.group(1))
            if kit is None or not KV.exists(kit):
                return self._json({"error": "no b-roll shots"}, 404)
            since = q.get("since", [None])[0]
            if since and since == KV.rev(kit):
                return self._json({"same": True, "rev": since})
            return self._json(KV.build(kit, m.group(1)))
        m = re.fullmatch(r"/api/kits/([^/]+)/video/f/(.+)", p)
        if m:
            kit = KM.kit_folder(m.group(1))
            f = KV.file_path(kit, m.group(2)) if kit else None
            return self._file(f, KV.VIDEO_TYPES[f.suffix.lower()]) if f else self._send(404, b"not found", "text/plain")
        if p.startswith("/api/"):
            return self._proxy()
        return self._send(404, b"not found", "text/plain")

    def do_POST(self):
        self._send(403, b"the preview is read-only: use FlowPilot itself to change anything", "text/plain")


if __name__ == "__main__":
    port = int(sys.argv[1]) if len(sys.argv) > 1 else 8091
    print(f"kit preview on http://127.0.0.1:{port}/kits/  (page + model + Video tab from disk, the rest from {UPSTREAM})", flush=True)
    ThreadingHTTPServer(("127.0.0.1", port), H).serve_forever()
