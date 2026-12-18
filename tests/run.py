"""FlowPilot live test runner.

    python tests\run.py --list
    python tests\run.py                     # run every test
    python tests\run.py 01                  # run test(s) whose id starts with 01
    python tests\run.py 02 --project <url>  # against a specific Flow project
    python tests\run.py 02 --opt count=6 --opt gender=women

Tests are LIVE: the FlowPilot server must be running (python run.py) and the
Chrome profile must be logged in to Google. Nothing is mocked.
"""
from __future__ import annotations

import argparse
import asyncio
import importlib
import json
import sys
from pathlib import Path

TESTS_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(TESTS_DIR))

from harness import DEFAULT_PROJECT, _resolve_default_project, server_up  # noqa: E402


def discover() -> list[tuple[str, object]]:
    found = []
    for path in sorted(TESTS_DIR.glob("test_*.py")):
        mod = importlib.import_module(path.stem)
        test_id = path.stem.replace("test_", "").split("_")[0]
        found.append((test_id, mod))
    return found


def parse_options(pairs: list[str]) -> dict:
    opts: dict = {}
    for p in pairs or []:
        if "=" not in p:
            continue
        k, v = p.split("=", 1)
        if v.isdigit():
            opts[k] = int(v)
        elif v.lower() in ("true", "false"):
            opts[k] = v.lower() == "true"
        else:
            opts[k] = v
    return opts


async def main() -> int:
    ap = argparse.ArgumentParser(description="FlowPilot live tests")
    ap.add_argument("select", nargs="*", help="test id prefix(es), e.g. 01 02")
    ap.add_argument("--project", default=DEFAULT_PROJECT, help="Flow project URL to test inside")
    ap.add_argument("--list", action="store_true", help="list tests and exit")
    ap.add_argument("--opt", action="append", default=[], help="test option, key=value")
    args = ap.parse_args()

    # 'auto' = pick a project that actually exists right now (a hard-coded id

    # rots: projects get deleted and every call then hits Flow's error page).

    if args.project == "auto":

        args.project = _resolve_default_project()

        print(f"Resolved test project: {args.project}")


    tests = discover()

    if args.list:
        print("\nAvailable tests:\n")
        for tid, mod in tests:
            print(f"  {tid}  {getattr(mod, 'NAME', mod.__name__)}")
            desc = getattr(mod, "DESCRIPTION", "")
            if desc:
                print(f"      {desc}")
        print()
        return 0

    if args.select:
        tests = [(tid, m) for tid, m in tests if any(tid.startswith(s) for s in args.select)]
        if not tests:
            print(f"No tests matched {args.select}")
            return 2

    # Offline tests (rule tables etc.) need no server; only gate the live ones.
    if any(not getattr(m, "OFFLINE", False) for _, m in tests) and not server_up():
        print("\nFlowPilot API is not responding at http://127.0.0.1:8001")
        print("Start it first:  .venv\\Scripts\\python.exe run.py\n")
        return 2

    options = parse_options(args.opt)
    print(f"\nProject: {args.project}")
    if options:
        print(f"Options: {options}")

    results = []
    for tid, mod in tests:
        print("\n" + "=" * 78)
        print(f"{tid}  {getattr(mod, 'NAME', mod.__name__)}")
        print("=" * 78)
        try:
            results.append(await mod.run(args.project, options))
        except Exception as e:
            import traceback

            traceback.print_exc()
            results.append({"name": getattr(mod, "NAME", mod.__name__), "passed": False,
                            "checks": 0, "failures": 1, "error": str(e)})

    print("\n" + "=" * 78)
    print("SUMMARY")
    print("=" * 78)
    for r in results:
        mark = "PASS" if r.get("passed") else "FAIL"
        print(f"  [{mark}] {r['name']}  ({r.get('failures', 0)} failure(s), "
              f"{r.get('durationSeconds', 0)}s)")
    all_ok = all(r.get("passed") for r in results)
    print(f"\n{'ALL TESTS PASSED' if all_ok else 'SOME TESTS FAILED'}\n")

    out = TESTS_DIR / "last_run.json"
    out.write_text(json.dumps(results, indent=2), encoding="utf-8")
    print(f"Results written to {out}\n")
    return 0 if all_ok else 1


if __name__ == "__main__":
    if sys.platform == "win32":
        asyncio.set_event_loop_policy(asyncio.WindowsProactorEventLoopPolicy())
    sys.exit(asyncio.run(main()))
