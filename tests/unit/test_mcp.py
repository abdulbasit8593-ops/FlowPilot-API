"""Offline tests of the MCP server pieces: error catalogue/classifier, ledger,
media geometry, reference parsing, and the server's tool list/mount."""
import asyncio
import json
import tempfile
import unittest
from pathlib import Path

import app.main  # noqa: F401  (configures logging, builds the app)
from app.mcp import errors as E
from app.mcp import media as M
from app.mcp import refs as R
from app.mcp.ledger import Ledger
from app.services import flow_errors as FE


class ErrorCatalogue(unittest.TestCase):
    def test_every_flow_code_has_a_rule(self):
        self.assertEqual([c for c in FE.CODES if c not in E.FLOW_RULES], [])

    def test_next_actions_closed_set(self):
        for row in E.catalogue():
            self.assertIn(row["next"], E.NEXT_ACTIONS, row["code"])
            self.assertIn(row["kind"], E.KINDS, row["code"])

    def test_policy_code_shape(self):
        e = E.from_flow_code(12, None, None, reasons=["PROMINENT_PERSON"], source="output", not_charged=True)
        self.assertEqual((e["code"], e["kind"], e["next"], e["started"], e["charged"]), ("FLOW_12", "policy", "rephrase", True, False))
        self.assertEqual(e["flow"]["name"], "PUBLIC_ERROR_PROMINENT_PEOPLE_FILTER_FAILED")

    def test_submit_refusal_nothing_started(self):
        e = E.from_text("You've reached your usage limit. Please try again later.", context="submit")
        self.assertEqual((e["code"], e["kind"], e["next"], e["started"]), ("FLOW_2", "quota", "stop_quota", False))

    def test_api_texts(self):
        cases = {
            "Flow sent no generation request within 35 s of the Generate click, so nothing was submitted.": ("CLICK_UNCONFIRMED", "check_outputs_then_retry"),
            "Browser not active - launch it first (POST /api/launch).": ("BROWSER_CLOSED", "recover_browser"),
            "CRITICAL: The Chrome profile is currently locked. Close any other open Google Chrome instances.": ("PROFILE_LOCKED", "human_close_other_chrome"),
            "Google is asking for sign-in.": ("SIGNED_OUT", "human_signin"),
            "Settings were not applied: Google Flow did not take these settings: model: wanted X (has: a, b)": ("SETTINGS_REJECTED", "fix_input"),
            "No image called \"x.png\" in this project's @ menu (it shows: a, b)": ("MENTION_NOT_FOUND", "fix_input"),
            "Timed out waiting for a free generation slot (Flow runs at most 6 at once).": ("SLOT_TIMEOUT", "wait_retry"),
            "'4K Upscaled - 50 credits' costs credits on Google Flow. Pass allowPaid:true to spend them (offered: ...).": ("PAID_REFUSED", "set_allow_paid"),
            "Could not find project 0396913d on the Flow home (it may have been deleted, or belongs to another account).": ("PROJECT_NOT_FOUND", "fix_input"),
            "The Flow home did not render either (loading). Google Flow may be down, or the session needs a manual re-login.": ("FLOW_DOWN", "wait_retry"),
            "The Generate button is disabled - the prompt is empty, or Flow is still busy.": ("GENERATE_BLOCKED", "retry_once"),
            "Google Flow refused the request (RPC status 3).": ("FLOW_REFUSED_UNKNOWN", "retry_once"),
            "Google Flow never reported this generation's outputs.": ("LOST", "retry_once"),
        }
        for text, (code, nxt) in cases.items():
            e = E.from_text(text)
            self.assertEqual((e["code"], e["next"]), (code, nxt), text)
        self.assertTrue(E.from_text("Google is asking for sign-in.")["needs_human"])

    def test_toast(self):
        e = E.from_text("x", flow_error={"message": "Flow is experiencing high demand. Please try again later.", "source": "toast"})
        self.assertEqual((e["code"], e["kind"]), ("FLOW_3", "capacity"))

    def test_session_errors(self):
        self.assertEqual(E.from_session({"status": "failed", "errors": [{"code": 27, "name": "PUBLIC_ERROR_VIDEO_GENERATION_TIMED_OUT"}]})["kind"], "timeout")
        self.assertEqual(E.from_session({"status": "lost", "error": "Google Flow never reported this generation's outputs."})["code"], "LOST")
        self.assertIsNone(E.from_session({"status": "complete"}))

    def test_explain_and_markdown(self):
        self.assertEqual(E.explain("PUBLIC_ERROR_UNUSUAL_ACTIVITY")[0]["next"], "pause")
        self.assertEqual(E.explain(51)[0]["code"], "FLOW_51")
        md = E.catalogue_markdown()
        self.assertIn("FLOW_12", md)
        self.assertIn("SIGNED_OUT", md)


class LedgerTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.led = Ledger(Path(self.tmp.name))

    def tearDown(self):
        self.tmp.cleanup()

    def test_attempts_outputs_best(self):
        a = self.led.add_attempt("p1", "s01", {"prompt": "x", "settings": {"mode": "image"}, "mode": "image"})
        self.assertEqual(a["n"], 1)
        a["outputs"] = [{"mediaId": "aaaa1111-0000-0000-0000-000000000001", "state": "complete"},
                        {"mediaId": "bbbb2222-0000-0000-0000-000000000002", "state": "complete"}]
        a["status"] = "complete"
        self.led.save_project("p1")
        self.assertEqual(len(self.led.outputs_of("p1", "s01")), 2)
        self.led.shot("p1", "s01")["best"] = "bbbb2222-0000-0000-0000-000000000002"
        self.assertEqual(self.led.best_output("p1", "s01")["mediaId"], "bbbb2222-0000-0000-0000-000000000002")
        a2 = self.led.add_attempt("p1", "s01", {"prompt": "y", "settings": {}, "mode": "image"})
        self.assertEqual(a2["n"], 2)
        led2 = Ledger(Path(self.tmp.name))     # survives a restart
        self.assertEqual(len(led2.shot("p1", "s01")["attempts"]), 2)

    def test_refusals_assets_costs(self):
        err = E.from_flow_code(12, source="submit")
        self.led.remember_refusal("p1", "Barack Obama waving", [], "video", err, "t1")
        self.assertIsNotNone(self.led.refused("p1", "  barack obama   WAVING ", [], "video"))
        self.assertIsNone(self.led.refused("p1", "barack obama waving", ["m1"], "video"))
        self.led.reject_asset("p1", "sha", err, "x.png")
        self.assertEqual(self.led.asset_rejected("p1", "sha")["code"], "FLOW_12")
        self.led.remember_cost("p1", {"mode": "video", "modelName": "Omni 1.1 Flash"}, 20)
        self.assertEqual(self.led.cached_cost("p1", {"mode": "video", "modelName": "Omni 1.1 Flash"}), 20)
        self.assertIsNone(self.led.cached_cost("p1", {"mode": "video", "modelName": "Veo"}))
        self.led.remember_duration("p1", "k", 30)
        self.led.remember_duration("p1", "k", 50)
        self.assertEqual(self.led.eta("p1", "k"), 40)

    def test_state_and_unread(self):
        self.assertEqual(self.led.next_batch_id(), "b1")
        self.led.mark_done_unread("s01")
        self.assertEqual(self.led.take_done_unread(["s01"]), ["s01"])
        self.assertEqual(self.led.take_done_unread(), [])
        self.led.event("p1", "x", "hello")
        self.assertTrue((Path(self.tmp.name) / "events.jsonl").exists())


class MediaGeometry(unittest.TestCase):
    def test_frame_counts(self):
        self.assertEqual(M.frame_count(4.0, 6), 5)
        self.assertEqual(M.frame_count(8.0, 6), 10)
        self.assertEqual(M.frame_count(10.0, 6), 12)

    def test_grid_tiles_legible(self):
        for n, ar in ((10, 16 / 9), (10, 9 / 16), (5, 16 / 9), (12, 16 / 9)):
            g = M.plan_grid(n, ar)
            self.assertGreaterEqual(g["tile_w"] * g["cols"], 600)
            self.assertLessEqual(g["tile_w"] * g["cols"], M.MAX_SIDE + 2)
            self.assertGreaterEqual(g["cols"] * g["rows"], n)

    def test_sheet_from_real_clip(self):
        if not M.ffmpeg_available():
            self.skipTest("ffmpeg missing")
        from app.config import CFG
        clips = list(Path(CFG.projects_archive_dir).glob("*/media/*.mp4"))
        if not clips:
            self.skipTest("no archived clip")
        r = asyncio.run(M.contact_sheets(clips[0], 6))
        self.assertEqual(r["n"], M.frame_count(r["info"]["duration"], 6))
        self.assertGreaterEqual(r["tile"][0], 240)
        for s in r["sheets"]:
            self.assertLessEqual(max(s["w"], s["h"]), M.MAX_SIDE + 4)
            self.assertTrue(s["bytes"][:3] == b"\xff\xd8\xff")


class RefParsing(unittest.TestCase):
    def test_parse(self):
        self.assertEqual(R.parse_ref("s03")["kind"], "tag")
        self.assertEqual(R.parse_ref("s03#2"), {"kind": "tag", "tag": "s03", "n": 2, "upscale": False})
        self.assertTrue(R.parse_ref("s03@4k")["upscale"])
        self.assertEqual(R.parse_ref("0154d51a")["kind"], "media")
        self.assertEqual(R.parse_ref("0154d51a-ae16-46ec-9670-d68bbfb0eb8a")["kind"], "media")
        self.assertEqual(R.parse_ref(r"C:\x\y.png")["kind"], "file")
        with self.assertRaises(R.RefError):
            R.parse_ref("")


class ServerShape(unittest.TestCase):
    def test_tools_resources_prompts(self):
        from app.mcp.server import mcp
        tools = asyncio.run(mcp.list_tools())
        names = [t.name for t in tools]
        self.assertEqual(len(names), 16)
        for n in ("flow_status", "flow_project", "flow_recall", "flow_generate", "flow_wait", "flow_view", "flow_download",
                  "flow_upload", "flow_annotate", "flow_cancel", "flow_recover", "flow_inspect", "flow_api",
                  "flow_kit", "flow_analyze", "flow_captions"):
            self.assertIn(n, names)
        self.assertEqual([t.name for t in tools if t.output_schema], [])       # structured_output=False everywhere
        total = sum(len(json.dumps(t.model_dump(exclude_none=True))) for t in tools)
        self.assertLess(total, 30000, "tool definitions must stay small (< ~7.5k tokens)")
        ro = {t.name for t in tools if t.annotations and t.annotations.read_only_hint}
        self.assertTrue({"flow_status", "flow_recall", "flow_view", "flow_wait", "flow_inspect", "flow_analyze"} <= ro)
        gen = next(t for t in tools if t.name == "flow_generate")
        self.assertNotIn("items", gen.input_schema.get("required") or [], "items is optional in kit mode")
        self.assertIn("kit", gen.input_schema["properties"])
        res = asyncio.run(mcp.list_resources())
        uris = [str(r.uri) for r in res]
        self.assertIn("flowpilot://errors", uris)
        self.assertIn("flowpilot://kits", uris)
        prompts = asyncio.run(mcp.list_prompts())
        pn = [p.name for p in prompts]
        self.assertIn("start", pn)
        self.assertIn("produce_ad", pn)
        self.assertIn("flow_wait", mcp.instructions)
        self.assertIn("flow_kit", mcp.instructions)

    def test_sessions_expire(self):
        """Abandoned MCP sessions are closed after a while, so they cannot fill every slot until a restart."""
        from app.mcp.server import mcp, MCP_SESSION_IDLE_S, MCP_MAX_SESSIONS
        sm = mcp.session_manager
        self.assertIsNotNone(sm.session_idle_timeout)
        self.assertEqual(sm.session_idle_timeout, MCP_SESSION_IDLE_S)
        self.assertGreaterEqual(sm.max_sessions, 500)

    def test_mount_route(self):
        """POST /mcp/ reaches the MCP app (not the dashboard) and /mcp without the slash does not 404."""
        from app.main import app

        async def call(path):
            scope = {"type": "http", "asgi": {"version": "3.0"}, "http_version": "1.1", "method": "POST", "scheme": "http",
                     "path": path, "raw_path": path.encode(), "query_string": b"", "root_path": "", "server": ("127.0.0.1", 8001),
                     "client": ("127.0.0.1", 0), "headers": [(b"host", b"127.0.0.1:8001"), (b"content-type", b"application/json"),
                                                           (b"accept", b"application/json, text/event-stream"), (b"content-length", b"2")]}
            status = {}
            sent = {"done": False}

            async def receive():
                if sent["done"]:
                    await asyncio.sleep(10)
                sent["done"] = True
                return {"type": "http.request", "body": b"{}", "more_body": False}

            async def send(msg):
                if msg["type"] == "http.response.start":
                    status["code"] = msg["status"]
            await app(scope, receive, send)
            return status.get("code")
        # Without the lifespan the MCP session manager is not running, so reaching
        # the MCP app raises "Task group is not initialized" - which proves the
        # route goes to the MCP app and not to the dashboard (405/404).
        def reached_mcp(path):
            try:
                code = asyncio.run(call(path))
            except RuntimeError as err:
                return "Task group" in str(err)
            return code not in (404, 405)
        self.assertTrue(reached_mcp("/mcp/"))
        self.assertFalse(reached_mcp("/"))



class UpscaleReference(unittest.TestCase):
    """`tag@4k` must resolve to an UPLOADED 4K file, never to Flow's own upscale copy: the media picker does not list
    those copies (live 2026-10-10: REFERENCES_REJECTED 'No picker entry matched <upscaledMediaId>')."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.led = Ledger(Path(self.tmp.name))
        self.file = Path(self.tmp.name) / "boat_4K.jpg"
        self.file.write_bytes(b"not really a jpeg")
        self.saved = (R.ledger, R.backend.start_download_jobs, R.backend.download_batch, R.backend.find_download_item, R.upload_once)
        R.ledger = self.led
        self.started: list[list[str]] = []
        self.uploads: list[str] = []
        self.batch = {"items": [{"mediaId": "e08e3635-0000-0000-0000-000000000001", "status": "done", "path": str(self.file),
                                 "upscaledMediaId": "efc3f8e0-1e10-4e8b-bfff-222a19b44820", "filename": "boat_4K.jpg"}]}

        class _B:
            batchId = "dlb_test"

        def start(project_id, media_ids, quality, concurrency, allow_paid):
            self.started.append(list(media_ids))
            return _B()

        async def upload(project_id, path, **kw):
            self.uploads.append(str(path))
            return {"ok": True, "mediaId": "ab8da24e-0000-0000-0000-00000000000a", "deduped": len(self.uploads) > 1, "sha256": "sha"}

        R.backend.start_download_jobs = start
        R.backend.download_batch = lambda batch_id: self.batch
        R.backend.find_download_item = lambda project_id, media_id, quality: None
        R.upload_once = upload

    def tearDown(self):
        R.ledger, R.backend.start_download_jobs, R.backend.download_batch, R.backend.find_download_item, R.upload_once = self.saved
        self.tmp.cleanup()

    def test_fresh_upscale_is_uploaded_not_the_copy_id(self):
        r = asyncio.run(R.upscale_as_media("p1", "E08E3635-0000-0000-0000-000000000001", timeout_s=5))
        self.assertTrue(r["ok"], r)
        self.assertEqual(r["mediaId"], "ab8da24e-0000-0000-0000-00000000000a")   # the upload, not efc3f8e0...
        self.assertEqual(r["via"], "fresh upscale + upload")
        self.assertEqual(r["upscaled_media8"], "efc3f8e0")
        self.assertEqual(self.started, [["e08e3635-0000-0000-0000-000000000001"]])
        self.assertEqual(self.uploads, [str(self.file)])
        # the 4K file is remembered, so the next reference uploads (dedups) without a second upscale
        r2 = asyncio.run(R.upscale_as_media("p1", "e08e3635-0000-0000-0000-000000000001", timeout_s=5))
        self.assertEqual((r2["via"], r2["mediaId"]), ("recorded 4K file", "ab8da24e-0000-0000-0000-00000000000a"))
        self.assertEqual(len(self.started), 1)

    def test_a_running_4k_job_is_awaited_not_duplicated(self):
        R.backend.find_download_item = lambda project_id, media_id, quality: ("dlb_running", self.batch["items"][0])
        r = asyncio.run(R.upscale_as_media("p1", "e08e3635-0000-0000-0000-000000000001", timeout_s=5))
        self.assertTrue(r["ok"], r)
        self.assertEqual(r["via"], "4K job already running + upload")
        self.assertEqual(self.started, [])
        self.assertEqual(self.uploads, [str(self.file)])

    def test_failed_job_is_an_error_object(self):
        self.batch["items"][0].update(status="failed", path=None, error="4K Upscaled is not offered")
        r = asyncio.run(R.upscale_as_media("p1", "e08e3635-0000-0000-0000-000000000001", timeout_s=5))
        self.assertFalse(r["ok"])
        self.assertIn(r["error"]["next"], E.NEXT_ACTIONS)
        self.assertEqual(self.uploads, [])

if __name__ == "__main__":
    unittest.main()
