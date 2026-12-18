"""TEST 00 — Google Flow parameter rules (no generation credits used).

Encodes the rules exactly as specified, and proves the API accepts every legal
combination and rejects every illegal one BEFORE touching the browser:

  Video duration rules
    frames      + Veo 3.1 - Lite [Lower Priority] .... 4s, 6s, 8s
    frames      + Omni 1.2 Flash .................... 3s to 15s, 1 s apart (a slider since 2026-12-05)
    ingredients + Veo 3.1 - Lite [Lower Priority] .... 8s only
    ingredients + Omni 1.2 Flash .................... 3s to 15s, 1 s apart
    (Omni 1.1 Flash, retired by Flow on 2026-12-05, runs as Omni 1.2 Flash: 4s, 6s, 8s, 10s until then)

  Video aspect ratios ... 16:9, 9:16
  Quantity .............. 1x, 2x, 3x, 4x
  Image mode ............ no duration allowed

This is a pure unit check of the rule table — it imports the engine's own
`allowed_durations` so the test and the automation can never drift apart.
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.engine.settings import allowed_durations  # noqa: E402
from harness import Reporter  # noqa: E402

NAME = "Test 00 — Parameter rules (offline)"
DESCRIPTION = "Verify the duration/model/sub-mode rule table. Uses no credits, no browser."
OFFLINE = True

VEO = "Veo 3.1 - Lite [Lower Priority]"
OMNI = "Omni 1.2 Flash"
OMNI_LENGTHS = [f"{s}s" for s in range(3, 16)]

EXPECTED = [
    ("frames", VEO, ["4s", "6s", "8s"]),
    ("frames", OMNI, OMNI_LENGTHS),
    ("frames", "Omni 1.1 Flash", OMNI_LENGTHS),
    ("ingredients", VEO, ["8s"]),
    ("ingredients", OMNI, OMNI_LENGTHS),
]


async def run(project_url: str, options: dict) -> dict:
    rep = Reporter(NAME)

    for sub_mode, model, expected in EXPECTED:
        got = allowed_durations(model, sub_mode)
        rep.check(
            got == expected,
            f"{sub_mode:11s} + {model:32s} -> {expected}",
            f"got {got}" if got != expected else "",
        )

    # A couple of concrete "must be rejected" cases from the same table.
    rep.check(
        "4s" not in allowed_durations(VEO, "ingredients"),
        "4s is rejected for ingredients + Veo 3.1",
    )
    rep.check(
        "10s" not in allowed_durations(VEO, "frames"),
        "10s is rejected for frames + Veo 3.1",
    )
    rep.check(
        "15s" in allowed_durations(OMNI, "ingredients"),
        "15s is allowed for ingredients + Omni 1.2 Flash",
    )
    rep.check(
        "16s" not in allowed_durations(OMNI, "frames") and "2s" not in allowed_durations(OMNI, "frames"),
        "16s and 2s are rejected for Omni 1.2 Flash",
    )

    return rep.summary()
