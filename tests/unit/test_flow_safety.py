"""The user's Flow-safety and speed settings (app/mcp/safety.py, <dataDir>/mcp/flow_safety.json), their HTTP API
(app/api/flow_safety.py) and Nano Banana Pro's daily cap -> its fallback model (app/mcp/dispatcher.py), 2026-10-29.

The user: "for unusual activity, I want the time for pause to be selected by me in my application"; "whenever there is
a daily limit on the image model, it only occurs on nano banana pro if that occurs, we shift to nano banana 2.1".
Since 2026-12-10 the fallback is Nano Banana 3 (the user: "we will be nano banana 3 from now on").
Temp folders only: the ledger, the settings file and the data folder are redirected for every test.
  .venv\\Scripts\\python.exe -m unittest tests.unit.test_flow_safety"""
import asyncio
import json
import tempfile
import time
import unittest
from datetime import datetime
from pathlib import Path

import app.main  # noqa: F401  (configures logging, builds the app)
from app.config import CFG
from app.mcp import backend, safety
from app.mcp import dispatcher as D
from app.mcp import errors as E
from app.mcp.ledger import Ledger
from app.services import generation_tracker as G

PID = "0d7f23ff-0000-4000-8000-0000000000bb"           # not a real project
PRO, FALLBACK = "Nano Banana Pro", "Nano Banana 3"   # the cap's fallback: 2.1 until 2026-12-10, Nano Banana 3 since


class SettingsTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def test_defaults_without_a_file(self):
        s = safety.load(self.root)
        self.assertEqual((s["flow49"]["action"], s["flow50"]["action"]), ("wait", "wait"))   # "wait for me" by default
        self.assertEqual(s["max_in_flight"], CFG.flowMaxConcurrent)                         # Flow's own limit, not 6
        self.assertEqual(s["pacing_seconds"], float(CFG.mcpPacingSeconds))
        self.assertTrue(s["pro_fallback"])
        self.assertEqual((s["slow_minutes"], s["stop_after_hits"], s["stop_window_minutes"]), (0, 3, 30))
        self.assertFalse((self.root / "flow_safety.json").exists())   # reading writes nothing

    def test_save_merges_a_subset_and_refuses_bad_values_plainly(self):
        s = safety.save({"flow49": {"action": "pause", "minutes": 25}, "uploads_at_once": 8}, self.root)
        self.assertEqual(s["flow49"], {"action": "pause", "minutes": 25})
        self.assertEqual(s["flow50"]["action"], "wait")
        self.assertEqual(s["uploads_at_once"], 8)
        s = safety.save({"flow49": {"minutes": 40}}, self.root)          # the action stays
        self.assertEqual(s["flow49"], {"action": "pause", "minutes": 40})
        for bad in ({"flow49": {"action": "nap"}}, {"flow50": {"minutes": 0}}, {"max_in_flight": 0},
                    {"max_in_flight": CFG.flowMaxConcurrent + 1}, {"pacing_seconds": "fast"}, {"uploads_at_once": 11},
                    {"pro_fallback": "yes"}, {"colour": "red"}):
            with self.assertRaises(ValueError, msg=str(bad)) as cm:
                safety.save(bad, self.root)
            self.assertTrue(str(cm.exception))
        self.assertEqual(safety.load(self.root)["flow49"]["minutes"], 40)   # nothing was written by the refusals
        self.assertTrue(json.loads((self.root / "flow_safety.json").read_text(encoding="utf-8"))["updatedAt"])

    def test_a_broken_hand_edit_falls_back_to_the_defaults(self):
        (self.root / "flow_safety.json").write_text(json.dumps({"flow49": {"action": "nap", "minutes": 5},
                                                                 "max_in_flight": 999, "pacing_seconds": 3}), encoding="utf-8")
        s = safety.load(self.root)
        self.assertEqual(s["flow49"], {"action": "wait", "minutes": 5})
        self.assertEqual(s["max_in_flight"], CFG.flowMaxConcurrent)
        self.assertEqual(s["pacing_seconds"], 3.0)
        (self.root / "flow_safety.json").write_text("{not json", encoding="utf-8")
        self.assertEqual(safety.load(self.root)["flow49"]["action"], "wait")

    def test_plain_words(self):
        self.assertEqual(safety.action_text({"action": "wait"}, 49), "refresh once, then wait for you (Resume)")
        self.assertEqual(safety.action_text({"action": "pause", "minutes": 12}, 50), "pause 12 min, then go on")
        self.assertEqual(safety.action_text({"action": "refresh"}, 49), "refresh and go on at once")


class _DispatcherBase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.clock = [500000.0]
        self.tracker = G.GenerationTracker()
        self.slots = {"in_flight": 0, "free": 25, "max": 25, "external": 0}
        import app.mcp.ledger as LM
        self.LM = LM
        self.saved = (D.ledger, D._now, D.dispatcher, LM.ledger, backend.slots, backend.tracker, backend.session_public,
                      backend.hard_reload, CFG.dataDir)
        CFG.dataDir = self.tmp.name
        D.ledger = LM.ledger = Ledger(Path(self.tmp.name) / "mcp")
        D._now = lambda: self.clock[0]
        backend.slots = lambda: dict(self.slots)
        backend.tracker = lambda: self.tracker
        backend.session_public = lambda gid: None

        async def hard_reload(project_id, wait_s=15.0, times=2):
            return {"ok": True, "did": ["hard refresh"]}
        backend.hard_reload = hard_reload
        self.d = D.Dispatcher()
        self.d._loaded = True
        D.dispatcher = self.d

    def tearDown(self):
        (D.ledger, D._now, D.dispatcher, self.LM.ledger, backend.slots, backend.tracker, backend.session_public,
         backend.hard_reload, CFG.dataDir) = self.saved
        self.tmp.cleanup()

    def add(self, tag, status="queued", model=PRO, **extra):
        a = D.ledger.add_attempt(PID, tag, {"prompt": f"a picture of {tag}", "mode": "image", "status": status, "batch": "b1",
                                            "settings": {"mode": "image", "quantity": "x2", "aspectRatio": "9:16",
                                                         "modelName": model}, "refs": {"ingredients": ["abc123de"]}, **extra})
        a["status"] = status
        D.ledger.save_project(PID)
        return a

    def run_async(self, fn):
        async def go():
            r = fn()
            if asyncio.iscoroutine(r):
                r = await r
            await asyncio.sleep(0.05)
            return r
        return asyncio.run(go())


class ApiTests(_DispatcherBase):
    """GET / PUT /api/flow-safety and POST /api/flow-safety/action (the routes are called directly)."""

    def call(self, coro):
        r = asyncio.run(coro)
        return r.status_code, json.loads(r.body)

    def test_get_put_and_the_banner_actions(self):
        from app.api import flow_safety as F
        code, body = self.call(F.get_flow_safety())
        self.assertEqual(code, 200)
        self.assertEqual(body["settings"]["flow49"]["action"], "wait")
        self.assertEqual(body["limits"]["max_in_flight"], CFG.flowMaxConcurrent)
        self.assertIsNone(body["event"])
        code, body = self.call(F.put_flow_safety({"flow50": {"action": "pause", "minutes": 6}, "max_in_flight": 9}))
        self.assertEqual(code, 200)
        self.assertEqual((body["settings"]["flow50"]["minutes"], body["settings"]["max_in_flight"]), (6, 9))
        self.assertEqual(body["actions"]["flow50"], "pause 6 min, then go on")
        self.assertTrue((Path(self.tmp.name) / "mcp" / "flow_safety.json").exists())
        code, body = self.call(F.put_flow_safety({"settings": {"pacing_seconds": 0}}))
        self.assertEqual(code, 400)
        self.assertIn("pacing_seconds", body["error"])
        self.run_async(lambda: self.d._on_flow50(PID))
        code, body = self.call(F.get_flow_safety())
        self.assertEqual((body["event"]["code"], body["event"]["action"]), (50, "pause"))
        self.assertAlmostEqual(body["event"]["left_s"], 360, delta=2)
        code, body = self.call(F.flow_safety_action({"action": "wait"}))
        self.assertEqual(code, 200)
        self.assertTrue(body["event"]["waits_for_you"])
        code, body = self.call(F.flow_safety_action({"action": "resume"}))
        self.assertEqual((code, body["queue"]["paused"]), (200, None))
        code, body = self.call(F.flow_safety_action({"action": "sleep"}))
        self.assertEqual(code, 400)


class ProFallbackTests(_DispatcherBase):
    def test_the_cap_sends_it_and_every_waiting_pro_item_as_2_1(self):
        old = self.add("OLD", "failed", completedAt=D.iso_now_z(), error=E.from_flow_code(32, source="output"))
        self.add("W1")
        self.d._enqueue(PID, "W1")
        a = self.add("P1", "submitting")
        e = E.from_flow_code(32, source="submit")
        self.run_async(lambda: self.d._on_submit_error(PID, "P1", a, e))
        self.assertIsNone(self.d.pause_reason)
        self.assertFalse(self.d.model_blocked(PRO))       # no block: the switch replaces it
        # the attempt that hit the cap: kept as it was sent, with why
        self.assertEqual((a["status"], a["model_requested"], a["model_used"]), ("retried", PRO, PRO))
        self.assertEqual(a["settings"]["modelName"], PRO)
        self.assertIn("daily cap", a["server_did"][-1])
        # its new attempt: same prompt, settings and references, the fallback model
        b = D.ledger.find_attempt(PID, "P1")
        self.assertEqual(b["n"], 2)
        self.assertEqual(b["settings"], {**a["settings"], "modelName": FALLBACK})
        self.assertEqual((b["prompt"], b["refs"], b["batch"]), (a["prompt"], a["refs"], a["batch"]))
        self.assertEqual(b["model_requested"], PRO)
        self.assertIn(FALLBACK, b["model_switch"])
        self.assertIn((PID, "P1", 2), self.d.queue)
        # a Pro item waiting, and a Pro take the cap failed a moment ago
        w1 = D.ledger.find_attempt(PID, "W1")
        self.assertEqual((w1["settings"]["modelName"], w1["model_requested"]), (FALLBACK, PRO))
        self.assertEqual(old["status"], "retried")
        self.assertEqual(D.ledger.find_attempt(PID, "OLD")["settings"]["modelName"], FALLBACK)
        notice = [n for n in self.d.take_notices() if n["kind"] == "model_switched"]
        self.assertEqual(len(notice), 1)
        self.assertIn("go as " + FALLBACK, notice[0]["text"])
        q = self.d.queue_view()
        self.assertEqual(q["pro_fallback"]["goes_as"], FALLBACK)
        self.assertGreater(q["pro_fallback"]["probe_in_s"], 0)
        v = self.d.item_view(PID, "P1", b)
        self.assertEqual((v["model"], v["model_requested"]), ("NanoBanana 3", "NanoBanana Pro"))

    def test_new_pro_items_go_as_2_1_until_the_probe_and_pro_comes_back(self):
        a = self.add("P2", "submitting")
        self.run_async(lambda: self.d._on_submit_error(PID, "P2", a, E.from_flow_code(32, source="submit")))
        self.d.queue.clear()
        n1 = self.add("N1")
        self.d._enqueue(PID, "N1")
        self.assertEqual(self.d._next_admissible(), (PID, "N1", 1))
        self.assertEqual(n1["settings"]["modelName"], FALLBACK)        # switched on its way to Flow
        self.d.queue.clear()
        self.d.pro_fallback["probe_at"] = time.time() - 1         # time to try Pro again
        n2 = self.add("N2")
        n3 = self.add("N3")
        self.d._enqueue(PID, "N2")
        self.d._enqueue(PID, "N3")
        self.assertEqual(self.d._next_admissible(), (PID, "N2", 1))
        self.assertEqual(n2["settings"]["modelName"], PRO)         # the probe goes as Pro
        self.assertEqual(self.d.pro_fallback["probe"], [PID, "N2", 1])
        self.d._dequeue((PID, "N2", 1))
        self.assertEqual(self.d._next_admissible(), (PID, "N3", 1))
        self.assertEqual(n3["settings"]["modelName"], FALLBACK)        # one probe at a time; the rest stays on the fallback
        pub = {"generationId": "g_probe", "status": "complete", "mediaIds": ["m1"], "expectedCount": 1, "completedCount": 1,
               "tiles": [{"mediaId": "m1", "state": "complete"}], "errors": []}
        n2["status"] = "generating"
        self.run_async(lambda: self.d._on_terminal(PID, "N2", n2, pub))
        self.assertIsNone(self.d.pro_fallback)                     # Pro works again
        self.assertEqual(n3["settings"]["modelName"], PRO)         # a waiting switched item goes back to Pro
        self.assertNotIn("model_switch", n3)
        self.assertTrue([n for n in self.d.take_notices() if n["kind"] == "model_restored"])

    def test_a_probe_that_hits_the_cap_again_waits_for_the_next_try(self):
        a = self.add("P3", "submitting")
        self.run_async(lambda: self.d._on_submit_error(PID, "P3", a, E.from_flow_code(32, source="submit")))
        self.d.queue.clear()
        self.d.pro_fallback["probe_at"] = time.time() - 1
        p = self.add("P4")
        self.d._enqueue(PID, "P4")
        self.assertEqual(self.d._next_admissible(), (PID, "P4", 1))
        p["status"] = "submitting"
        self.run_async(lambda: self.d._on_submit_error(PID, "P4", p, E.from_flow_code(32, source="submit")))
        self.assertIsNone(self.d.pro_fallback["probe"])
        self.assertGreater(self.d.pro_fallback["probe_at"], time.time() + 3600)
        self.assertEqual(D.ledger.find_attempt(PID, "P4")["settings"]["modelName"], FALLBACK)
        texts = [n["text"] for n in self.d.take_notices() if n["kind"] == "model_switched"]
        self.assertIn("still capped", texts[-1])

    def test_a_cap_on_2_1_after_the_switch_is_said_plainly(self):
        a = self.add("P5", "submitting")
        self.run_async(lambda: self.d._on_submit_error(PID, "P5", a, E.from_flow_code(32, source="submit")))
        b = D.ledger.find_attempt(PID, "P5")
        b["status"] = "submitting"
        self.run_async(lambda: self.d._on_submit_error(PID, "P5", b, E.from_flow_code(32, source="submit")))
        self.assertTrue(self.d.model_blocked(FALLBACK))
        self.assertEqual(b["status"], "blocked")
        text = [n["text"] for n in self.d.take_notices() if n["kind"] == "model_blocked"][-1]
        self.assertIn(FALLBACK + " also reached its daily cap", text)
        self.assertIn(FALLBACK + " is capped too", self.d.pro_view()["text"])
        self.d.queue.clear()
        c = self.add("P6")
        self.d._enqueue(PID, "P6")
        self.assertIsNone(self.d._next_admissible())               # switched to the fallback, which waits for its block
        self.assertEqual((c["status"], c["settings"]["modelName"]), ("blocked", FALLBACK))

    def test_a_cap_on_an_output_switches_too(self):
        a = self.add("P7", "generating")
        pub = {"generationId": "g7", "status": "failed", "mediaIds": ["m7"], "tiles": [{"mediaId": "m7", "state": "failed"}],
               "errors": [{"code": 32, "name": "PUBLIC_ERROR_PER_MODEL_DAILY_QUOTA_REACHED", "message": "limit"}],
               "error": "You've reached your usage limit."}
        saved = E.from_session
        E.from_session = lambda pub, **kw: E.from_flow_code(32, source="output")
        try:
            self.run_async(lambda: self.d._on_terminal(PID, "P7", a, pub))
        finally:
            E.from_session = saved
        self.assertEqual(a["status"], "retried")
        self.assertEqual(D.ledger.find_attempt(PID, "P7")["settings"]["modelName"], FALLBACK)

    def test_resume_tries_pro_again_with_the_next_item(self):
        a = self.add("P8", "submitting")
        self.run_async(lambda: self.d._on_submit_error(PID, "P8", a, E.from_flow_code(32, source="submit")))
        self.d.clear_model_blocks()                                 # flow_recover(level='resume')
        self.assertTrue(self.d._pro_probe_due())

    def test_the_switch_survives_a_restart(self):
        a = self.add("P9", "submitting")
        self.run_async(lambda: self.d._on_submit_error(PID, "P9", a, E.from_flow_code(32, source="submit")))
        d2 = D.Dispatcher()
        d2._load()
        self.assertEqual(d2.pro_fallback["code"], self.d.pro_fallback["code"])

    def test_pro_is_tried_again_after_6_hours_or_at_local_midnight_whichever_is_sooner(self):
        evening = datetime(2026, 10, 29, 21, 30).timestamp()
        self.assertEqual(datetime.fromtimestamp(D._pro_probe_at(evening)).strftime("%d %H:%M"), "30 00:00")
        morning = datetime(2026, 10, 29, 2, 15).timestamp()
        self.assertEqual(D._pro_probe_at(morning), morning + 6 * 3600)


if __name__ == "__main__":
    unittest.main()
