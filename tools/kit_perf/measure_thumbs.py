"""Time the kit page's thumbnail requests the way a browser makes them (6 connections per host).
  python measure_thumbs.py SLUG URL_TEMPLATE [LIMIT] [CONCURRENCY]
URL_TEMPLATE has {slug} and {mid}, e.g. /api/kits/{slug}/media/{mid}?thumb=1"""
import json
import os
import statistics
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from urllib.request import urlopen

BASE = "http://127.0.0.1:8001"
slug, tmpl = sys.argv[1], sys.argv[2]
limit = int(sys.argv[3]) if len(sys.argv) > 3 else 0
conc = int(sys.argv[4]) if len(sys.argv) > 4 else 6
kit = Path(os.environ.get("FLOWPILOT_KITS_DIR", "<DATA_DIR>/kits")) / slug
ids = []
bp = kit / "broll" / "broll_page.json"
if bp.is_file():
    d = json.loads(bp.read_text(encoding="utf-8"))
    for s in d["shots"]:
        for part in ("frame", "end", "video"):
            ids += (s.get(part) or {}).get("takes") or []
ids = list(dict.fromkeys(ids))
if limit:
    ids = ids[:limit]


def one(mid):
    t = time.perf_counter()
    try:
        with urlopen(BASE + tmpl.format(slug=slug, mid=mid), timeout=300) as r:
            n = len(r.read())
            code = r.status
    except Exception as e:  # noqa: BLE001
        n, code = 0, getattr(e, "code", str(e)[:40])
    return time.perf_counter() - t, n, code


t0 = time.perf_counter()
with ThreadPoolExecutor(conc) as ex:
    res = list(ex.map(one, ids))
wall = time.perf_counter() - t0
ts = sorted(r[0] for r in res)
codes = {}
for r in res:
    codes[r[2]] = codes.get(r[2], 0) + 1
print(f"{len(ids)} thumbs, concurrency {conc}: wall {wall:.2f} s; per request p50 {statistics.median(ts)*1000:.0f} ms, "
      f"p95 {ts[int(len(ts)*0.95)-1]*1000:.0f} ms, max {ts[-1]*1000:.0f} ms; avg size {sum(r[1] for r in res)/max(1,len(res))/1024:.1f} KB; codes {codes}")
