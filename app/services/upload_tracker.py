"""Upload tracking sessions.

Every /api/upload-media(-local) call creates an UploadSession. Its identity
comes from Google Flow's own answer: the upload request (FlowService.UploadImage)
answers with the new media id and a workflow entry titled with the FILE NAME,
so a session completes the moment that answer names its file - exact, even
with several uploads at once. Flow's refusal (e.g. an image its filters
reject) fails the session with Flow's message.

The project grid is still read for the upload percentage while the file
travels, and as a fallback when the answer is missed. Lifecycle:

    dispatching -> uploading (0-99%) -> processing (Flow is finalising the
    asset; its tile shows neither a percentage nor an image yet — the "black
    tile" phase) -> complete | failed | lost | timeout

- complete: the tile's <img> now carries a media URL, so the asset exists and
            is usable/downloadable (Flow may still be fading it in visually).
- failed:   Flow shows its visible "Failed" block on the tile.
- lost:     the bound tile was not at the top of the grid for several reads.
- timeout:  no terminal state within 5 minutes.

New uploads always appear at the TOP of the grid, so every poll scrolls to the
top and reads only the visible tiles there (about a second of engine time).
The grid is never swept end to end for an upload: that used to hold the
engine for minutes per poll and re-read the whole project.

Concurrent uploads are supported: each session snapshots the tile ids that
existed before its dispatch and binds to the first NEW uploading tile not
claimed by another session; identity is confirmed (and corrected) by the
filename label once the tile completes.
"""
from __future__ import annotations

import asyncio
import random
import time

from pydantic import BaseModel

from app.logger import LOG, SILENT, iso_now_z
from app.services.locks import engine_lock
from app.ws import manager

POLL_INTERVAL_S = 1.0
LOST_AFTER_SWEEPS = 8              # consecutive top-of-grid reads without the tile
TIMEOUT_MS = 300_000
TERMINAL = {"complete", "failed", "lost", "timeout"}


class UploadSession(BaseModel):
    uploadId: str
    filename: str
    filePath: str | None = None
    status: str = "dispatching"
    progress: int = 0
    tileId: str | None = None
    mediaName: str | None = None
    src: str | None = None
    editId: str | None = None
    error: str | None = None
    createdAt: str
    updatedAt: str
    completedAt: str | None = None
    # internals, stripped from API payloads
    createdAtMs: int = 0
    lastSeenAtMs: int | None = None
    preexistingTileIds: list[str] = []
    missedSweeps: int = 0
    netSeq: int = -1                   # Flow traffic log position when the file was handed over (-1: unknown)
    projectId: str | None = None
    flowError: dict | None = None
    screenshot: dict | None = None     # the generation tab when the upload failed


def _row_key(item: dict) -> int:
    """Grid row of a tile, as a sortable int. Rows are numbered newest-first, so
    a bigger number means older. A missing/NaN index sorts as the oldest (least
    preferred) rather than masquerading as the newest tile."""
    raw = item.get("rowIndex")
    if isinstance(raw, bool) or not isinstance(raw, (int, float)):
        return 10**9
    if raw != raw:  # NaN
        return 10**9
    return int(raw)


def _public(s: UploadSession) -> dict:
    d = s.model_dump()
    for k in ("createdAtMs", "lastSeenAtMs", "preexistingTileIds", "missedSweeps", "netSeq"):
        d.pop(k, None)
    return d


MAX_SESSIONS = 100


class UploadTracker:
    def __init__(self) -> None:
        self.sessions: dict[str, UploadSession] = {}
        self._task: asyncio.Task | None = None
        # Every tile id ever observed by a poll. Sessions snapshot this at
        # creation so a *historical* tile (e.g. an older upload of the same
        # filename scrolling back into view) can never satisfy a match.
        self.seen_tile_ids: set[str] = set()

    # ---------- public API ----------

    def create_session(self, filename: str, file_path, preexisting_tile_ids: list[str],
                       net_seq: int | None = None, project_id: str | None = None) -> UploadSession:
        """`net_seq`: the Flow traffic log position taken just BEFORE the file
        was handed to Flow, so Flow's answer to this upload is found exactly."""
        now_ms = int(time.time() * 1000)
        sid = f"up_{now_ms}_{random.randint(0, 999)}"
        s = UploadSession(
            uploadId=sid,
            filename=filename,
            filePath=str(file_path) if file_path else None,
            createdAt=iso_now_z(),
            updatedAt=iso_now_z(),
            createdAtMs=now_ms,
            preexistingTileIds=list(set(preexisting_tile_ids or []) | self.seen_tile_ids),
            netSeq=net_seq if net_seq is not None else -1,
            projectId=project_id,
        )
        self.sessions[sid] = s
        self._prune_sessions()
        LOG.info(f"Upload tracking session {sid} started for '{filename}'.")
        self._broadcast(s)
        self._ensure_loop()
        return s

    def get(self, upload_id: str) -> UploadSession | None:
        return self.sessions.get(upload_id)

    def all_public(self) -> list[dict]:
        return [_public(s) for s in reversed(list(self.sessions.values()))]

    def public(self, s: UploadSession) -> dict:
        return _public(s)

    # ---------- internals ----------

    def _bound_tile_ids(self) -> set[str]:
        return {s.tileId for s in self.sessions.values() if s.tileId}

    def _broadcast(self, s: UploadSession) -> None:
        try:
            asyncio.get_running_loop().create_task(
                manager.send_all({"type": "upload", "data": _public(s)})
            )
        except RuntimeError:
            pass

    def _transition(self, s: UploadSession, status: str, error: str | None = None) -> None:
        s.status = status
        s.error = error
        s.updatedAt = iso_now_z()
        if status in TERMINAL:
            s.completedAt = iso_now_z()
        self._broadcast(s)
        if status in ("failed", "lost", "timeout"):
            try:
                asyncio.get_running_loop().create_task(self._failure_shot(s))
            except RuntimeError:
                pass

    async def _failure_shot(self, s: UploadSession) -> None:
        from app.engine.human import capture_failure
        from app.engine.state import STATE
        if STATE.active_page is None:
            return
        shot = await capture_failure(STATE.active_page, f"upload_{s.uploadId}", SILENT)
        if shot:
            s.screenshot = shot
            self._broadcast(s)

    def _ensure_loop(self) -> None:
        if self._task is None or self._task.done():
            try:
                self._task = asyncio.get_running_loop().create_task(self._loop())
            except RuntimeError:
                return   # no event loop (unit tests): the caller drives the session
            self._task.add_done_callback(self._on_loop_done)

    @staticmethod
    def _on_loop_done(task: asyncio.Task) -> None:
        if task.cancelled():
            return
        exc = task.exception()
        if exc:
            LOG.error(f"Upload tracker loop died unexpectedly: {exc}")

    def _has_watchable(self, now_ms: int) -> bool:
        """Keep polling while any session is active, or lost-but-still-within
        its timeout window (so a tile scrolling back into view can revive it)."""
        for s in self.sessions.values():
            if s.status not in TERMINAL:
                return True
            if s.status == "lost" and now_ms - s.createdAtMs <= TIMEOUT_MS:
                return True
        return False

    async def _loop(self) -> None:
        from app.engine.media_tracker import scan_top_tiles

        blocked_ms = 0  # time the engine was busy — does not count toward timeouts

        while self._has_watchable(int(time.time() * 1000)):
            await asyncio.sleep(POLL_INTERVAL_S)
            now_ms = int(time.time() * 1000)

            # A long automation step (e.g. a video generation) can hold the
            # engine for minutes; that must not time out healthy uploads we
            # simply were not allowed to look at.
            if engine_lock.locked():
                blocked_ms += int(POLL_INTERVAL_S * 1000)

            for s in list(self.sessions.values()):
                if s.status not in TERMINAL and now_ms - s.createdAtMs - blocked_ms > TIMEOUT_MS:
                    LOG.warn(f"Upload {s.uploadId} ('{s.filename}') timed out after 5 minutes.")
                    self._transition(s, "timeout", "Upload tracking timed out after 5 minutes.")

            # Flow's own answer first: exact identity, no grid needed.
            try:
                self._feed_complete([s for s in self.sessions.values() if s.status not in TERMINAL])
            except Exception as err:
                LOG.warn(f"Upload tracker could not read Flow's upload answers: {err}")

            active = [s for s in self.sessions.values() if s.status not in TERMINAL]
            revivable = [
                s for s in self.sessions.values()
                if s.status == "lost" and now_ms - s.createdAtMs <= TIMEOUT_MS
            ]
            if not active and not revivable:
                break
            if engine_lock.locked():
                continue

            try:
                # New uploads land at the TOP of the grid, so that is the only
                # place we look: scroll to the top (if needed) and read the
                # viewport. The old full-grid sweep on every poll held the
                # engine for minutes and re-read hundreds of rows to find one
                # tile; a top read is authoritative for anything just uploaded.
                async with engine_lock:
                    scan = await scan_top_tiles(SILENT)
                    items = self._clean_items(scan)
                    swept = bool(scan.get("ok"))

                by_id = {i["tileId"]: i for i in items}

                # 1. Unbound sessions: a finished tile carrying our filename is
                #    definitive (fast uploads can finish before we ever see them).
                for s in sorted(
                    [s for s in active if s.tileId is None], key=lambda x: x.createdAtMs
                ):
                    match = self._find_completed_by_filename(s, items)
                    if match:
                        s.tileId = match["tileId"]
                        self._complete_from_tile(s, match)

                # 2. Attach the rest to their tiles.
                self._bind_sessions(
                    [s for s in active if s.tileId is None and s.status not in TERMINAL],
                    items,
                )

                # 3. Read state for every bound session.
                for s in active:
                    if s.status in TERMINAL or s.tileId is None:
                        continue
                    try:
                        self._update_session(s, by_id, items, now_ms, swept)
                    except Exception as err:
                        LOG.warn(f"Upload tracker update error for {s.uploadId}: {err}")

                # Revival: a lost upload whose finished tile is found again
                for s in revivable:
                    match = self._find_completed_by_filename(s, items)
                    if match:
                        LOG.success(
                            f"Upload '{s.filename}' recovered — found completed tile {match['tileId']}."
                        )
                        s.tileId = match["tileId"]
                        self._complete_from_tile(s, match)

                self.seen_tile_ids.update(k for k in by_id.keys() if not str(k).startswith("pos:"))
            except Exception as err:
                LOG.warn(f"Upload tracker poll error: {err}")
                continue

    def _feed_complete(self, active: list[UploadSession]) -> None:
        """Complete (or fail) sessions from Flow's answers to its upload request:
        [[mediaId, projectId, workflowId, ...], [workflowId, null, null,
        [<file name>, [sec, nanos], null, null, mediaId], projectId]]."""
        from app.services.flow_rpc import NET, _envelope_items, _walk_workflows, batch_errors
        waiting = [s for s in active if s.netSeq >= 0]
        if not waiting:
            return
        since = min(s.netSeq for s in waiting)
        claimed = {s.mediaName for s in self.sessions.values() if s.mediaName}
        for entry in NET.since(since, "batchexecute:maseQ"):
            body = entry.get("body") or ""
            names: list[tuple[str, str, str]] = []   # (title, mediaId, projectId)
            for item in _envelope_items(body):
                if len(item) > 2 and isinstance(item[2], str):
                    try:
                        import json as _json
                        obj = _json.loads(item[2])
                    except Exception:
                        continue
                    wfs: list = []
                    _walk_workflows(obj, wfs)
                    for w in wfs:
                        names.append((str(w[3][0] or ""), w[3][4].lower(), w[4].lower()))
            if names:
                for title, mid, pid in names:
                    if mid in claimed:
                        continue
                    s = next((x for x in sorted(waiting, key=lambda x: x.createdAtMs)
                              if x.status not in TERMINAL and x.netSeq < entry["seq"] and x.filename == title), None)
                    if s is None:
                        continue
                    claimed.add(mid)
                    self._complete_from_feed(s, mid, pid)
                continue
            errs = entry.get("errors") or batch_errors(body, entry.get("status") or 200)
            if errs:
                # A refused upload names no file: it belongs to the oldest
                # waiting upload that was handed over before it.
                s = next((x for x in sorted(waiting, key=lambda x: x.createdAtMs)
                          if x.status not in TERMINAL and x.netSeq < entry["seq"] and not x.flowError), None)
                if s is not None:
                    e = errs[0]
                    s.flowError = {k: e.get(k) for k in ("code", "name", "message", "category", "rawMessage")}
                    LOG.error(f"Google Flow refused the upload of '{s.filename}': {e.get('message')}"
                              + (f" ({e.get('name')})" if e.get("name") else ""))
                    self._transition(s, "failed", e.get("message") or "Google Flow refused the upload.")

    def _complete_from_feed(self, s: UploadSession, media_id: str, project_id: str | None) -> None:
        from app.services.flow_rpc import STORE
        s.progress = 100
        s.mediaName = media_id
        s.tileId = media_id
        s.projectId = project_id or s.projectId
        signed = STORE.signed_url(media_id)
        s.src = signed["url"] if signed else s.src
        self._transition(s, "complete")
        LOG.success(f"Upload '{s.filename}' complete: Google Flow named it media {media_id}.")
        self._after_complete(s)

    @staticmethod
    def _clean_items(scan: dict) -> list[dict]:
        if not scan.get("ok"):
            return []
        return [
            i for i in scan.get("items", [])
            if isinstance(i, dict) and i.get("tileId")
        ]

    def _prune_sessions(self) -> None:
        while len(self.sessions) > MAX_SESSIONS:
            for sid, s in self.sessions.items():
                if s.status in TERMINAL:
                    del self.sessions[sid]
                    break
            else:
                break  # nothing terminal to prune

    def _bind_sessions(self, unbound: list[UploadSession], items: list[dict]) -> None:
        """Attach still-unbound sessions to their tiles.

        An in-flight upload tile carries NO filename (Flow only renders the
        label once the asset is finalised), so identity has to come from order:
        Flow inserts new uploads at the TOP of the grid, i.e. the newest upload
        has the LOWEST rowIndex. Pairing oldest session with oldest candidate
        tile therefore matches dispatch order. Any mistake here is corrected
        later by the filename check when the tile completes — this only affects
        which bar shows which percentage while uploading.

        Tiles in the "unknown" (black, finalising) state are valid targets too;
        requiring a visible percentage used to leave fast/large uploads stuck at
        "dispatching".
        """
        if not unbound:
            return
        claimed = self._bound_tile_ids()
        candidates = [
            i for i in items
            if i.get("state") in ("uploading", "unknown")
            and i["tileId"] not in claimed
            # A generation row always carries a prompt; an upload row never
            # does. This is the only reliable in-flight discriminator (row
            # metadata renders too late), so it keeps an upload session from
            # ever attaching to a generation that is running at the same time.
            and not i.get("isGenerationRow")
        ]
        # Oldest tile first. Rows are newest-first, and within one row the tiles
        # are also newest-first in DOM order, so reversing both orders yields
        # dispatch order. A row without a usable index sorts as oldest.
        dom_order = {i["tileId"]: n for n, i in enumerate(items)}
        candidates.sort(
            key=lambda i: (_row_key(i), dom_order.get(i["tileId"], 0)),
            reverse=True,
        )

        for s in sorted(unbound, key=lambda x: x.createdAtMs):
            for idx, cand in enumerate(candidates):
                if cand["tileId"] in s.preexistingTileIds:
                    continue
                s.tileId = cand["tileId"]
                claimed.add(cand["tileId"])
                candidates.pop(idx)
                LOG.info(f"Upload {s.uploadId} ('{s.filename}') bound to tile {cand['tileId']}.")
                break

    def _find_completed_by_filename(self, s: UploadSession, items: list[dict]) -> dict | None:
        """A finished uploaded tile that belongs to THIS session.

        Google Flow used to print the file's name on the tile, which was
        positive proof. It no longer does — an uploaded tile now shows only
        "Uploaded image", the date and the dimensions — so a filename match
        alone would never complete an upload again.

        Identity therefore comes from NOVELTY: every tile visible immediately
        before we dispatched the file is recorded in `preexistingTileIds`, so an
        uploaded+complete tile that is NOT in that set (and not already claimed
        by another session) can only be work that appeared after our dispatch.
        A filename match is still preferred whenever Flow does render a label.

        With several uploads in flight the newest tile pairs with the newest
        session (Flow inserts new uploads at the TOP, i.e. lowest rowIndex).
        """
        bound = self._bound_tile_ids() - ({s.tileId} if s.tileId else set())

        def _fresh(i: dict) -> bool:
            return (
                i.get("state") == "complete"
                and i.get("rowType") == "uploaded"
                and i["tileId"] not in bound
                and i["tileId"] not in s.preexistingTileIds
            )

        # 1. Positive proof, when Flow still renders the name.
        named = [i for i in items if _fresh(i) and i.get("label") == s.filename]
        if named:
            named.sort(key=_row_key)
            return named[0]

        # 2. Otherwise: a NEW uploaded tile. Only tiles that carry no label at
        #    all are eligible — a tile labelled with a DIFFERENT filename
        #    belongs to another upload and must never be stolen.
        fresh = [i for i in items if _fresh(i) and not i.get("label")]
        if not fresh:
            return None
        fresh.sort(key=_row_key)          # newest (top of the grid) first
        return fresh[0]

    def _complete_from_tile(self, s: UploadSession, tile: dict) -> None:
        s.progress = 100
        s.mediaName = tile.get("mediaName")
        s.src = tile.get("src")
        s.editId = tile.get("editId")
        self._transition(s, "complete")
        LOG.success(
            f"Upload '{s.filename}' complete and available to use (media {s.mediaName}, tile {s.tileId})."
        )
        self._after_complete(s)

    @staticmethod
    def _after_complete(s: UploadSession) -> None:
        # Register it right away (scan tab, top rows only) so the manifest and
        # the dashboard's reference gallery show it without a manual refresh.
        try:
            from app.engine.location import classify_location
            from app.engine.state import STATE
            from app.services.project_refresh import refresh_after_upload
            pid = s.projectId
            if not pid:
                page = STATE.active_page
                pid = classify_location(page.url if page else None).get("projectId")
            if pid:
                refresh_after_upload(pid, LOG)
        except Exception as e:
            LOG.warn(f"Could not schedule the refresh after upload: {e}")

    def _update_session(
        self, s: UploadSession, by_id: dict, items: list[dict], now_ms: int, swept: bool
    ) -> None:
        """Read the current state of an already-bound session's tile."""
        tile = by_id.get(s.tileId) if s.tileId else None

        if tile is None and s.tileId and str(s.tileId).startswith("pos:"):
            # An in-flight tile's positional id becomes its media id when the
            # upload completes, so look for OUR finished tile before treating
            # the change of id as a vanished row.
            cand = self._find_completed_by_filename(s, items)
            if cand is not None:
                s.tileId = cand["tileId"]
                self._complete_from_tile(s, cand)
                return

        if tile is None:
            # Bound tile not in this reading. Only a full sweep proves absence:
            # a plain viewport scan just means the row is scrolled off-screen.
            if not swept:
                return
            s.missedSweeps += 1
            if s.missedSweeps >= LOST_AFTER_SWEEPS:
                LOG.warn(
                    f"Upload {s.uploadId} ('{s.filename}') lost — tile {s.tileId} was not found "
                    f"in {s.missedSweeps} full-grid sweeps. Last progress: {s.progress}%."
                )
                self._transition(
                    s, "lost", "Tracked tile was not found in the project grid (removed or replaced)."
                )
            return

        s.lastSeenAtMs = now_ms
        s.missedSweeps = 0
        state = tile.get("state")

        if state == "complete":
            # Completion demands POSITIVE proof that this finished tile is our
            # file: an uploaded row whose label is our filename. Anything else
            # (a generation that happened to be in flight, a tile whose label
            # belongs to another concurrent upload, a still-unlabelled row) is
            # not ours — go find the right tile instead of reporting the wrong
            # media id.
            is_ours = tile.get("rowType") == "uploaded" and (
                tile.get("label") == s.filename          # Flow rendered the name
                or (not tile.get("label")                 # …or it renders none any
                    and tile["tileId"] not in s.preexistingTileIds)  # more: novelty
            )
            if is_ours:
                self._complete_from_tile(s, tile)
                return

            correct = self._find_completed_by_filename(s, items)
            if correct:
                LOG.info(
                    f"Upload {s.uploadId}: rebinding from tile {s.tileId} to {correct['tileId']} "
                    f"by filename match ('{s.filename}')."
                )
                s.tileId = correct["tileId"]
                self._complete_from_tile(s, correct)
                return

            # Not ours (or the label has not rendered yet) — unbind and retry.
            s.tileId = None
            return
        elif state == "failed":
            label = tile.get("label")
            if label and label != s.filename:
                # Concurrent-upload swap: this failing tile belongs to another
                # file — unbind and keep looking rather than misreporting.
                s.tileId = None
                return
            LOG.error(f"Upload '{s.filename}' failed in Google Flow (tile {s.tileId}).")
            self._transition(s, "failed", "Google Flow reported the upload as Failed.")
        elif state == "uploading":
            p = tile.get("progress") or 0
            new_status = "processing" if p >= 100 else "uploading"
            if p != s.progress or s.status != new_status:
                s.progress = p
                s.status = new_status
                s.updatedAt = iso_now_z()
                self._broadcast(s)
        else:
            # "unknown": the tile exists but shows neither a percentage nor an
            # image — Flow is finalising the asset (the black-tile phase).
            if s.status != "processing":
                s.status = "processing"
                s.updatedAt = iso_now_z()
                self._broadcast(s)


upload_tracker = UploadTracker()
