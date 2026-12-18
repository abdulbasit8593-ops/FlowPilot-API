"""TEST 09 - Local archive integrity.

Proves the archive notices a file deleted from disk (as if the app had been
closed) and restores it on the next refresh. Uses the default project; downloads
ONE existing clip if the project has nothing on disk yet. No generation.

    python tests\\run.py 09
"""
from __future__ import annotations

from pathlib import Path

from harness import Reporter, aapi, ensure_browser_and_project

NAME = "Test 09 - Local archive integrity (missing files are flagged and restored)"
DESCRIPTION = "Delete an archived file -> MISSING -> refresh restores it."


async def run(project_url: str, options: dict) -> dict:
    rep = Reporter(NAME)
    if not ensure_browser_and_project(rep, project_url):
        return rep.summary()
    pid = project_url.rstrip("/").split("/project/")[-1]

    st = await aapi(f"/api/project-local-status?projectId={pid}", timeout=60)
    if not st.get("archived"):
        rep.info("Project not archived yet - scanning it first (manifest only).")
        r = await aapi("/api/project-scan", "POST", {"projectId": pid}, timeout=900)
        if not rep.check(r.get("success") is True, "Scan project to create manifest", r.get("error", "")):
            return rep.summary()
        st = await aapi(f"/api/project-local-status?projectId={pid}", timeout=60)
    rep.check(st.get("archived") is True, "Project has a manifest on disk", st.get("manifestPath", ""))

    # Make sure at least one clip is on disk.
    if not st.get("mediaOnDisk"):
        m = await aapi(f"/api/archive-manifest?projectId={pid}", timeout=60)
        media = next((t["mediaName"] for g in (m.get("manifest") or {}).get("generations", [])
                      for t in g.get("tiles", []) if t.get("mediaName") and t.get("state") == "complete"), None)
        rep.check(bool(media), "Found a completed clip to download", str(media))
        if media:
            r = await aapi("/api/download-clip", "POST", {"mediaName": media, "projectId": pid}, timeout=300)
            rep.check(r.get("success") is True, "Downloaded one clip into the archive", r.get("error", ""))
            await aapi("/api/project-scan", "POST", {"projectId": pid}, timeout=900)  # rebuild manifest with the file
        st = await aapi(f"/api/project-local-status?projectId={pid}&verify=true", timeout=60)
    rep.check((st.get("mediaOnDisk") or 0) >= 1, "At least one media file on disk", str(st.get("mediaOnDisk")))

    # Delete one file behind the app's back.
    media_dir = Path(st["directory"]) / "media"
    victim = next(iter(sorted(media_dir.glob("*.*"))), None)
    if not rep.check(victim is not None, "Pick a media file to delete", str(victim)):
        return rep.summary()
    size_before = victim.stat().st_size
    victim.unlink()

    st = await aapi(f"/api/project-local-status?projectId={pid}&verify=true", timeout=60)
    rep.check((st.get("missingCount") or 0) >= 1, "Deleted file detected as MISSING", f"missingCount={st.get('missingCount')}")
    m = await aapi(f"/api/archive-manifest?projectId={pid}", timeout=60)
    flagged = [t for g in m["manifest"]["generations"] for t in g["tiles"] if t.get("missing")]
    rep.check(len(flagged) >= 1 and all(t.get("missingSince") for t in flagged), "Manifest tiles carry missing/missingSince")

    r = await aapi("/api/restore-missing", "POST", {"projectId": pid}, timeout=600)
    rep.check(r.get("success") is True and (r.get("restored") or 0) >= 1, "restore-missing re-downloaded it",
              f"restored={r.get('restored')} failed={r.get('failed')} errors={r.get('errors')}")
    rep.check(victim.exists() and victim.stat().st_size > 0, "File is back on disk",
              f"{victim.name} {victim.stat().st_size if victim.exists() else 0} bytes (was {size_before})")
    st = await aapi(f"/api/project-local-status?projectId={pid}&verify=true", timeout=60)
    rep.check((st.get("missingCount") or 0) == 0, "No missing files after restore", str(st.get("missingCount")))
    return rep.summary()
