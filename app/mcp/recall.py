"""What exists already - from disk, in one small digest.

Sources (no browser): registry/projects.json, projects/<pid>/manifest.json,
registry/generations/<pid>.json, projects/<pid>/last_scan.json, and the MCP
ledger. The live complement (GET media-gallery) is used by flow_recall(what=
'media') and by reconciliation.
"""
from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path

from app.config import CFG
from app.mcp.ledger import ledger


def _age_h(iso: str | None) -> float | None:
    if not iso:
        return None
    try:
        dt = datetime.fromisoformat(iso.replace("Z", "+00:00"))
        return round((datetime.now(timezone.utc) - dt).total_seconds() / 3600, 1)
    except Exception:
        return None


def short_model(text: str | None) -> str:
    t = (text or "").strip()
    t = "".join(ch for ch in t if ch.isascii()).strip()
    return (t.replace("Veo 3.1 - Lite [Lower Priority]", "Veo-Lite-LP").replace("Veo 3.1 - ", "Veo-")
             .replace("Nano Banana", "NanoBanana").replace("Omni 1.2 Flash", "Omni-1.2").replace("Omni 1.1 Flash", "Omni-Flash"))


def projects_digest(owner: str | None, limit: int = 30, query: str | None = None, worked_only: bool = False) -> dict:
    from app.services.accounts import accounts
    from app.services.registry import registry
    worked = ledger.state["projects_worked"]
    rows = []
    for r in registry.project_list(owner, include_unowned=False):
        if r.get("deleted"):
            continue
        if query and query.lower() not in (r.get("name") or "").lower() and query.lower() not in r.get("projectId", ""):
            continue
        pid = r["projectId"]
        if worked_only and pid not in worked:
            continue
        rows.append({"id8": pid[:8], "id": pid, "name": r.get("name"), "gens": r.get("generationCount"),
                     "age_h": _age_h(r.get("updatedAt") or r.get("lastSeenAt")), "archived": bool(r.get("archived")),
                     "worked_here": pid in worked, "stale": bool(r.get("stale")) or None})
    rows.sort(key=lambda x: (not x["worked_here"], x["age_h"] if x["age_h"] is not None else 9e9))
    acc = accounts.current() or {}
    return {"account": {"email": acc.get("email"), "confirmed": accounts.confirmed}, "projects": rows[:limit],
            "total": len(rows), "last_project": ledger.state.get("current_project")}


def find_project(ref: str | None, owner: str | None) -> tuple[str | None, list[dict]]:
    """Resolve id / URL / prefix / exact name -> project id (or candidates)."""
    from app.services.registry import registry
    if not ref:
        return ledger.state.get("current_project"), []
    s = ref.strip()
    if "/project/" in s:
        s = s.rstrip("/").split("/project/")[-1].split("?")[0]
    recs = [r for r in registry.project_list(None, include_unowned=True) if not r.get("deleted")]
    exact = [r for r in recs if r["projectId"].lower() == s.lower()]
    if exact:
        return exact[0]["projectId"], []
    pre = [r for r in recs if r["projectId"].lower().startswith(s.lower())] if len(s) >= 6 else []
    if len(pre) == 1:
        return pre[0]["projectId"], []
    named = [r for r in recs if (r.get("name") or "").strip().lower() == s.lower()]
    if len(named) == 1:
        return named[0]["projectId"], []
    cands = pre or named or [r for r in recs if s.lower() in (r.get("name") or "").lower()]
    return None, [{"id8": r["projectId"][:8], "name": r.get("name"), "gens": r.get("generationCount")} for r in cands[:8]]


def _manifest(pid: str) -> dict:
    p = CFG.project_manifest_path(pid)
    try:
        return json.loads(p.read_text(encoding="utf-8")) if p.exists() else {}
    except Exception:
        return {}


def history_digest(pid: str, limit: int = 20, query: str | None = None, type_filter: str | None = None,
                   include: list[str] | None = None) -> dict:
    from app.services.registry import registry
    include = include or []
    man = _manifest(pid)
    gens = man.get("generations") or registry.project_generations(pid, ordered=True)
    counts = {"gens": len(gens), "images": 0, "videos": 0, "failed": 0, "uploads": 0, "files": 0}
    models: dict[str, int] = {}
    recent = []
    for g in gens:
        mode = g.get("mode") or ("video" if any(t.get("isVideo") for t in g.get("tiles") or []) else "image")
        if mode == "upload":
            counts["uploads"] += 1
        elif mode == "video":
            counts["videos"] += 1
        else:
            counts["images"] += 1
        tiles = g.get("tiles") or []
        failed = sum(1 for t in tiles if t.get("state") == "failed")
        counts["failed"] += failed
        files = sum(1 for t in tiles if t.get("mediaFile") and not t.get("missing"))
        counts["files"] += files
        ms = short_model(g.get("model"))
        if ms:
            models[ms] = models.get(ms, 0) + 1
        if query and query.lower() not in (g.get("prompt") or "").lower():
            continue
        if type_filter and mode != type_filter:
            continue
        done = sum(1 for t in tiles if t.get("state") == "complete")
        outcome = f"{done}/{len(tiles)}" + (f" +{failed} failed" if failed else "")
        row = {"uid": g.get("uid"), "mode": mode, "model": ms or None, "ratio": g.get("aspectRatio"),
               "secs": g.get("duration"), "prompt60": (g.get("prompt") or "")[:60], "outcome": outcome,
               "media": [t.get("mediaName", "")[:8] for t in tiles if t.get("mediaName")], "files": files or None}
        err = next((t.get("errorMessage") for t in tiles if t.get("errorMessage")), None)
        if err:
            row["flow_msg60"] = err[:60]
        if "ids" in include:
            row["media_ids"] = [t.get("mediaName") for t in tiles if t.get("mediaName")]
        if "prompts" in include:
            row["prompt"] = g.get("prompt")
        recent.append(row)
    lp = ledger.project(pid)
    shots = []
    for tag, s in lp["shots"].items():
        a = s["attempts"][-1] if s["attempts"] else {}
        shots.append({"tag": tag, "kind": s.get("kind"), "status": a.get("status"), "attempts": len(s["attempts"]),
                      "outputs": len(ledger.outputs_of(pid, tag)), "approved": len(s.get("approved") or []) or None,
                      "best": (s.get("best") or "")[:8] or None, "labels": s.get("labels") or None,
                      "note": s.get("note"), "last_error": (a.get("error") or {}).get("code") if a.get("error") else None})
    out = {"project": pid[:8], "name": (man.get("name") or (registry.project_record(pid) or {}).get("name")),
           "counts": counts, "models": models, "recent": recent[:limit],
           "shots": shots[-50:], "brief": lp.get("brief"), "defaults": lp.get("defaults") or None,
           "refused_prompts": [{"prompt60": v.get("prompt60"), "code": v.get("code"), "reasons": v.get("reasons") or None,
                                "age_h": _age_h(v.get("at")), "tag": v.get("tag")} for v in list(lp["refused_prompts"].values())[-20:]],
           "archived": bool(man)}
    if "events" in include:
        out["events"] = lp["events"][-20:]
    if "errors" in include:
        out["errors"] = [{"tag": t, "n": a.get("n"), "error": a.get("error")} for t, s in lp["shots"].items()
                         for a in s["attempts"] if a.get("error")][-20:]
    return out


def recall_line(pid: str) -> str:
    """One line for flow_project / flow_status."""
    try:
        d = history_digest(pid, limit=1)
    except Exception:
        return ""
    c = d["counts"]
    active = [s for s in d["shots"] if s.get("status") in ("queued", "preparing", "submitting", "submitted", "generating")]
    parts = [f"{c['gens']} generations ({c['images']} img, {c['videos']} vid, {c['failed']} failed tiles)"]
    if d["recent"]:
        parts.append(f"last: {d['recent'][0]['prompt60']!r}")
    if d["refused_prompts"]:
        parts.append(f"{len(d['refused_prompts'])} refused prompt(s)")
    if active:
        parts.append(f"{len(active)} unfinished MCP item(s)")
    if d.get("brief"):
        parts.append(f"brief: {d['brief'][:80]}")
    return " · ".join(parts)


def resume_hints(pid: str) -> list[str]:
    hints = []
    d = history_digest(pid, limit=3)
    active = [s["tag"] for s in d["shots"] if s.get("status") in ("queued", "preparing", "submitting", "submitted", "generating")]
    if active:
        hints.append(f"{len(active)} item(s) still running or queued - flow_wait(all=true)")
    failed = [s["tag"] for s in d["shots"] if s.get("last_error")]
    if failed:
        hints.append(f"{len(failed)} shot(s) ended with an error - flow_recall(what='history', include=['errors'])")
    unreviewed = [s["tag"] for s in d["shots"] if s.get("outputs") and not s.get("approved") and not s.get("best")]
    if unreviewed:
        hints.append(f"{len(unreviewed)} finished shot(s) not reviewed - flow_view(targets=[...]) then flow_annotate")
    if d["refused_prompts"]:
        hints.append("do not repeat the refused prompts listed in flow_recall(history)")
    return hints
