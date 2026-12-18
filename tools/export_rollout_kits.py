"""Export FlowPilot kits to lightweight `rollout_kit.json` manifests (and `rollout_index.json`).

Usage:
  .venv\\Scripts\\python.exe tools\\export_rollout_kits.py
  .venv\\Scripts\\python.exe tools\\export_rollout_kits.py my-kit-a my-kit-b
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.dont_write_bytecode = True
ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.services import kit_export as KE  # noqa: E402


def main(argv: list[str]) -> int:
    slugs = [a for a in argv if not a.startswith("-")] or None
    res = KE.export_all(slugs=slugs, write_index=(slugs is None))
    print(f"Exported {res['count']} kit(s) to {res['kitsDir']}")
    for k in res["kits"]:
        fe = "cut" if k["hasFinalEdit"] else "not-here"
        print(
            f"  {k['slug']:<16} cat={k['category']:<15} items={k['itemCount']:<4} "
            f"media={k['resolvedMedia']}/{k['resolvedMedia'] + k['missingMedia']:<8} "
            f"spans={k['spanCount']:<4} fe={fe:<8} rev={k['revisionCount']:<3} sc={k['sceneVideos']}"
        )
    if res["errors"]:
        print("ERRORS:")
        for e in res["errors"]:
            print(f"  {e['slug']}: {e['error']}")
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
