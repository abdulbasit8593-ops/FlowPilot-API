"""The dispatcher's guards (no browser: the backend is stubbed, the ledger and the settings are a temp folder).

  * Flow's code 49 / 50 on our submission do what the USER chose in the dashboard (app/mcp/safety.py, 2026-10-29):
    wait for them (the default), pause N minutes, or refresh and go on at once. A 49 gets ONE refresh first; a 50 never
    restarts. N warnings within M minutes of work stop the queue for the user; after a resume, optionally one generation
    at a time for N minutes. Before: an automatic 10/20/40-min ladder, a fixed 15-20 min for a 50, a fixed hour of x1.
  * at most the user's "max generations at once" in flight on the account, every project lane together (Flow's 25 by
    default; a fixed 6 before), and the user's "seconds between submits".
  * a tag sent twice: queue and running list keyed by attempt, an older attempt's finish recorded, orphans cleaned.
  * one model's quota blocks only that model (Nano Banana Pro's cap switches to 2.1 instead: test_flow_safety.py).
  * a media-picker flake is retried once after Esc.
  * priority='high' batches come out first in, first out.
  * Veo 3.1 Lite [Lower Priority] is not free but stays allowed without allow_paid.
  .venv\\Scripts\\python.exe -m unittest tests.unit.test_dispatcher_guards"""
import asyncio
import json
import tempfile
import time
import unittest
from pathlib import Path

import app.main  # noqa: F401  (configures logging, builds the app)
from app.config import CFG
from app.mcp import backend, safety
from app.mcp import dispatcher as D
from app.mcp import errors as E
from app.mcp.ledger import Ledger
from app.services import generation_tracker as G

PID = "0d7f23ff-0000-4000-8000-0000000000aa"           # not a real project
NB = "Nano Banana Pro"
LITE2 = "Nano Banana 2 Lite"
LITE = "Veo 3.1 - Lite [Lower Priority]"


class _Base(unittest.TestCase):
    """A temp ledger (with its flow_safety.json), a fake clock and a stubbed backend for every test."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.clock = [100000.0]
        self.reloads: list[dict] = []
        self.reload_ok = True
        self.slots = {"in_flight": 0, "free": 25, "max": 25, "external": 0}
        self.tracker = G.GenerationTracker()
        self.saved = (D.ledger, D._now, backend.hard_reload, backend.slots, backend.tracker, backend.session_public,
                      backend.dismiss_overlays, backend.clear_prompt)
        D.ledger = Ledger(Path(self.tmp.name))
        D._now = lambda: self.clock[0]

        async def hard_reload(project_id, wait_s=15.0, times=2):
            self.reloads.append({"project": project_id, "wait_s": wait_s, "times": times})
            return {"ok": self.reload_ok, "did": ["hard refresh"] * times}

        backend.hard_reload = hard_reload
        backend.slots = lambda: dict(self.slots)
        backend.tracker = lambda: self.tracker
        backend.session_public = lambda gid: None
        import app.restart as RS                         # _load() reads (and removes) <dataDir>/mcp/restart_request.json:
        self.RS_saved = RS.restarted_because             # never the real data folder's
        RS.restarted_because = lambda: None
        self.d = D.Dispatcher()
        self.d._loaded = True

    def tearDown(self):
        (D.ledger, D._now, backend.hard_reload, backend.slots, backend.tracker, backend.session_public,
         backend.dismiss_overlays, backend.clear_prompt) = self.saved
        import app.restart as RS
        RS.restarted_because = self.RS_saved
        self.tmp.cleanup()

    def set(self, **patch):
        """The user's settings in the dashboard (written to the temp ledger's flow_safety.json)."""
        return safety.save(patch, D.ledger.root)

    def add(self, tag, status="queued", model=NB, **extra):
        a = D.ledger.add_attempt(PID, tag, {"prompt": f"p {tag}", "mode": "image", "status": status,
                                            "settings": {"mode": "image", "quantity": "x2", "modelName": model}, **extra})
        a["status"] = status
        D.ledger.save_project(PID)
        return a

    def run_async(self, fn):
        async def go():
            r = fn()
            if asyncio.iscoroutine(r):
                r = await r
            await asyncio.sleep(0.05)                    # let the tasks it started (refresh, _on_terminal) run
            return r
        return asyncio.run(go())

    def pause_left(self) -> float:
        return (self.d.paused_until or 0) - self.clock[0]

    def expire_pause(self):
        self.clock[0] = (self.d.paused_until or self.clock[0]) + 1
        self.assertIsNone(self.d.paused())              # the timer ended it

    def recover(self, level):
        async def go():
            self.d.start_recovery(level, PID, False)
            await asyncio.sleep(0.05)
        saved = (backend.all_sessions_public, backend.project_contents)
        backend.all_sessions_public = lambda: []
        try:
            asyncio.run(go())
        finally:
            backend.all_sessions_public, backend.project_contents = saved


class Flow49Tests(_Base):
    def test_by_default_one_refresh_then_it_waits_for_the_user(self):
        self.run_async(lambda: self.d._on_flow49(PID))
        self.assertEqual(self.reloads, [{"project": PID, "wait_s": 0.0, "times": 1}])     # ONE refresh
        self.assertEqual(self.d.pause_reason, "unusual_activity")
        self.assertIsNone(self.d.paused_until)          # no timer: the user decides
        self.clock[0] += 99999
        self.assertIsNotNone(self.d.paused())
        note = [n for n in self.d.take_notices() if n["kind"] == "pause"][-1]
        self.assertTrue(note.get("needs_human"))
        self.assertIn("Press Resume", note["text"])
        v = self.d.safety_view()
        self.assertEqual((v["code"], v["event"], v["action"], v["refresh"]), (49, "unusual activity", "wait", "done"))
        self.assertTrue(v["waits_for_you"])
        self.assertNotIn("left_s", v)
        self.assertTrue(self.tracker.quiet_now())       # the tracker polls slowly while it waits
        r = self.d.safety_action("resume")               # the banner's Resume now
        self.assertTrue(r["ok"])
        self.assertIsNone(self.d.pause_reason)
        self.assertFalse(self.d.slow())                  # slow_minutes 0 = off (the default)
        self.assertFalse(self.tracker.quiet_now())

    def test_pause_n_minutes_then_it_goes_on(self):
        self.set(flow49={"action": "pause", "minutes": 7})
        self.run_async(lambda: self.d._on_flow49(PID))
        self.assertEqual(len(self.reloads), 1)
        self.assertAlmostEqual(self.pause_left(), 420, delta=1)
        v = self.d.safety_view()
        self.assertEqual((v["action"], v["minutes"]), ("pause", 7))
        self.assertAlmostEqual(v["left_s"], 420, delta=1)
        self.assertFalse(v["waits_for_you"])
        self.expire_pause()
        self.assertIsNotNone(self.d.safety["resumed_at"])
        self.clock[0] += 1000                           # the next one: the same 7 minutes, no ladder
        self.run_async(lambda: self.d._on_flow49(PID))
        self.assertAlmostEqual(self.pause_left(), 420, delta=1)

    def test_refresh_and_go_on_at_once(self):
        self.set(flow49={"action": "refresh"})
        self.run_async(lambda: self.d._on_flow49(PID))
        self.assertEqual(len(self.reloads), 1)
        self.assertIsNone(self.d.pause_reason)          # the refresh finished: the queue went on
        self.assertEqual(self.d.safety["refresh"], "done")
        self.assertTrue(self.d.safety["resumed_at"])

    def test_n_warnings_within_m_minutes_of_work_stop_the_queue_for_the_user(self):
        self.set(flow49={"action": "pause", "minutes": 10})
        for _ in range(2):
            self.run_async(lambda: self.d._on_flow49(PID))
            self.expire_pause()
            self.clock[0] += 60                         # Flow says 49 again a minute after the queue resumed
        self.run_async(lambda: self.d._on_flow49(PID))
        self.assertEqual(self.d.pause_reason, "flow49_stop")
        self.assertIsNone(self.d.paused_until)          # no timer: only the user's Resume ends it
        stop = [n for n in self.d.take_notices() if n["kind"] == "pause"][-1]
        self.assertTrue(stop.get("needs_human"))
        self.assertIn("3 times within 30 minutes", stop["text"])
        self.assertEqual(len(self.reloads), 2)          # no refresh for the stop
        from app.mcp import server as S                 # flow_status / flow_wait show it as a human blocker
        saved = S.dispatcher
        S.dispatcher = self.d
        try:
            b = next(x for x in S._blockers() if x["kind"] == "flow49_stop")
        finally:
            S.dispatcher = saved
        self.assertTrue(b["needs_human"])
        self.assertIn("press Resume in the FlowPilot app", b["msg"])
        self.assertEqual(b["flow_safety"]["action"], "stop")
        self.d.safety_action("resume")
        self.assertEqual(self.d.safety_hits, [])        # the user looked: the warnings are counted afresh

    def test_the_users_own_stop_numbers_and_off(self):
        self.set(flow49={"action": "pause", "minutes": 1}, stop_after_hits=2, stop_window_minutes=5)
        self.run_async(lambda: self.d._on_flow49(PID))
        self.expire_pause()
        self.clock[0] += 400                            # > 5 min of work: the first one no longer counts
        self.run_async(lambda: self.d._on_flow49(PID))
        self.assertEqual(self.d.pause_reason, "unusual_activity")
        self.expire_pause()
        self.clock[0] += 30
        self.run_async(lambda: self.d._on_flow49(PID))
        self.assertEqual(self.d.pause_reason, "flow49_stop")
        self.d.resume("test")
        self.set(stop_after_hits=0)                     # 0 = off
        for _ in range(5):
            self.run_async(lambda: self.d._on_flow49(PID))
            self.expire_pause()
            self.clock[0] += 5
        self.assertNotEqual(self.d.pause_reason, "flow49_stop")

    def test_only_resume_ends_the_stop(self):
        self.set(flow49={"action": "pause", "minutes": 10})
        for _ in range(3):
            self.run_async(lambda: self.d._on_flow49(PID))
            if self.d.paused_until:
                self.expire_pause()
        self.assertEqual(self.d.pause_reason, "flow49_stop")
        self.clock[0] += 99999
        self.assertIsNotNone(self.d.paused())           # no timer ends it
        self.recover("hard_refresh")
        self.assertEqual(self.d.pause_reason, "flow49_stop")
        self.recover("resume")
        self.assertIsNone(self.d.pause_reason)

    def test_a_burst_of_49s_counts_once(self):
        self.run_async(lambda: self.d._on_flow49(PID))
        self.clock[0] += 5
        self.run_async(lambda: self.d._on_flow49(PID))  # the answer to a submission sent before the pause
        self.assertEqual(len(self.d.safety_hits), 1)
        self.assertEqual(len(self.reloads), 1)

    def test_after_refresh_and_go_on_a_late_answer_to_an_older_submission_counts_once(self):
        self.set(flow49={"action": "refresh"})
        a = self.add("B1", "submitting", submittedAt="2020-01-01T00:00:00.000Z")   # sent before the warning
        self.run_async(lambda: self.d._on_flow49(PID))
        self.assertIsNone(self.d.pause_reason)          # refreshed and went on
        self.run_async(lambda: self.d._on_submit_error(PID, "B1", a, E.from_flow_code(49, source="submit")))
        self.assertEqual(len(self.d.safety_hits), 1)
        self.assertEqual(len(self.reloads), 1)
        self.assertIsNone(self.d.pause_reason)
        self.assertEqual(a["status"], "blocked")
        self.d._release_blocked()
        self.assertEqual(a["status"], "queued")

    def test_a_refresh_that_fails_waits_for_a_human(self):
        self.reload_ok = False
        self.run_async(lambda: self.d._on_flow49(PID))
        self.assertEqual(self.d.pause_reason, "human")
        self.assertEqual(self.d.safety["refresh"], "failed")
        self.assertTrue(self.d.safety_view()["waits_for_you"])
        self.assertTrue(self.d.safety_action("resume")["ok"])     # the banner's Resume ends it too
        self.assertIsNone(self.d.pause_reason)

    def test_the_users_one_at_a_time_minutes_start_when_the_queue_goes_on(self):
        self.set(slow_minutes=20)
        a = self.add("F1", "submitting")
        e = E.from_flow_code(49, source="submit")
        self.assertNotIn("needs_human", e)              # the error itself; the setting decides what happens
        self.run_async(lambda: self.d._on_submit_error(PID, "F1", a, e))
        self.assertEqual(a["status"], "blocked")
        self.assertIn((PID, "F1", 1), self.d.queue)
        self.assertFalse(self.d.slow())                 # not while it waits
        self.d.safety_action("resume")
        self.assertTrue(self.d.slow())
        self.assertEqual(self.d.max_in_flight(), 1)
        self.assertTrue(self.tracker.quiet_now())       # the tracker polls slowly meanwhile
        self.assertEqual(self.tracker.poll_interval(), G.QUIET_POLL_INTERVAL_S)
        self.assertEqual(self.tracker.records_every(), G.QUIET_RECORDS_EVERY_S)
        self.assertEqual(G.GenerationTracker().poll_interval(), G.POLL_INTERVAL_S)
        self.clock[0] += 1201
        self.assertFalse(self.d.slow())
        self.assertEqual(self.d.max_in_flight(), 25)    # back to the user's max (Flow's 25 by default)

    def test_slow_mode_keeps_30_seconds_between_submits(self):
        self.d._slow_for(1800)
        self.add("F2")
        self.d._enqueue(PID, "F2")
        self.d.last_submit_at = self.clock[0] - 10
        self.assertIsNone(self.d._next_admissible())
        self.d.last_submit_at = self.clock[0] - 31
        self.assertEqual(self.d._next_admissible(), (PID, "F2", 1))
        self.slots["in_flight"] = 1                     # x1: one generation already in flight
        self.assertIsNone(self.d._next_admissible())

    def test_a_hard_refresh_never_lifts_a_49_pause(self):
        self.run_async(lambda: self.d._on_flow49(PID))
        self.recover("hard_refresh")
        self.assertEqual(self.d.pause_reason, "unusual_activity")

    def test_the_memory_survives_a_restart(self):
        self.set(slow_minutes=30)
        self.run_async(lambda: self.d._on_flow49(PID))  # wait for me: no timer
        d2 = D.Dispatcher()
        d2._load()
        self.assertEqual(d2.pause_reason, "unusual_activity")   # a restart is not the user's Resume
        self.assertIsNone(d2.paused_until)
        self.assertEqual(len(d2.safety_hits), 1)
        self.assertEqual(d2.safety["code"], 49)
        d2.safety_action("resume")
        d3 = D.Dispatcher()
        d3._load()
        self.assertIsNone(d3.pause_reason)
        self.assertTrue(d3.slow())                       # the one-at-a-time minutes survive too
        self.set(flow49={"action": "pause", "minutes": 12})
        self.clock[0] += 99999
        d3._on_flow49(PID)
        d4 = D.Dispatcher()
        d4._load()
        self.assertEqual(d4.pause_reason, "unusual_activity")
        self.assertAlmostEqual(d4.paused_until - self.clock[0], 720, delta=2)


class BannerTests(_Base):
    def test_the_banner_buttons(self):
        self.run_async(lambda: self.d._on_flow49(PID))   # waits for the user
        r = self.d.safety_action("pause", 5)             # Pause N min
        self.assertTrue(r["ok"])
        self.assertAlmostEqual(self.pause_left(), 300, delta=1)
        self.assertEqual(r["event"]["left_s"], 300)
        self.assertIn("goes on by itself at", r["did"])
        r = self.d.safety_action("wait")                 # Wait for me
        self.assertIsNone(self.d.paused_until)
        self.assertTrue(r["event"]["waits_for_you"])
        self.assertFalse(self.d.safety_action("pause", 0)["ok"])
        self.assertFalse(self.d.safety_action("jump")["ok"])
        self.d.safety_action("resume")
        self.assertIsNone(self.d.pause_reason)
        self.assertIsNotNone(self.d.safety_view())       # still shown a while after the queue went on ...
        self.d.safety_action("dismiss")
        self.assertIsNone(self.d.safety_view())          # ... until dismissed
        self.assertIsNotNone(self.d.safety_view(full=True))

    def test_pause_on_purpose_and_other_pauses_are_left_alone(self):
        r = self.d.safety_action("pause", 3)             # no warning: the user pauses the queue on purpose
        self.assertTrue(r["ok"])
        self.assertEqual(self.d.safety["what"], "paused by you")
        self.assertAlmostEqual(self.pause_left(), 180, delta=1)
        self.d.resume("test")
        self.d.pause("signed_out", None, "sign in", needs_human=True)
        r = self.d.safety_action("resume")
        self.assertFalse(r["ok"])
        self.assertIn("signed_out", r["error"])
        self.assertEqual(self.d.pause_reason, "signed_out")

    def test_flow_status_and_flow_wait_show_the_event_and_the_time_left(self):
        from app.mcp import server as S
        self.set(flow50={"action": "pause", "minutes": 9})
        self.run_async(lambda: self.d._on_flow50(PID))
        q = self.d.queue_view()
        self.assertEqual((q["paused"], q["flow_safety"]["code"], q["flow_safety"]["action"]), ("unusual_activity", 50, "pause"))
        self.assertAlmostEqual(q["flow_safety"]["left_s"], 540, delta=1)
        saved = S.dispatcher
        S.dispatcher = self.d
        try:
            b = next(x for x in S._blockers() if x["kind"] == "unusual_activity")
        finally:
            S.dispatcher = saved
        self.assertIsNone(b.get("needs_human"))
        self.assertIn("goes on by itself in 9 min", b["do"])
        self.assertIn("too much traffic", b["msg"])


class AccountCapTests(_Base):
    def test_by_default_flows_own_limit_across_every_lane(self):
        self.assertEqual(self.d.max_in_flight(), 25)
        self.add("A1")
        self.d._enqueue(PID, "A1")
        self.slots.update(in_flight=24, free=1)
        self.assertEqual(self.d._next_admissible(), (PID, "A1", 1))
        self.d._lanes["other-project"] = ("other-project", "X", 1)    # another project's tab is submitting one
        self.assertIsNone(self.d._next_admissible())

    def test_the_users_max_generations_at_once(self):
        self.set(max_in_flight=3)
        self.add("A2")
        self.d._enqueue(PID, "A2")
        self.slots["in_flight"] = 3
        self.assertIsNone(self.d._next_admissible())
        self.slots["in_flight"] = 2
        self.assertEqual(self.d._next_admissible(), (PID, "A2", 1))
        with self.assertRaises(ValueError):
            self.set(max_in_flight=26)                   # never past Flow's own limit

    def test_the_users_seconds_between_submits(self):
        self.add("A3")
        self.d._enqueue(PID, "A3")
        self.d.last_submit_at = self.clock[0] - 3
        self.assertIsNone(self.d._next_admissible())     # 8 s by default (config mcpPacingSeconds)
        self.set(pacing_seconds=2)
        self.assertEqual(self.d._next_admissible(), (PID, "A3", 1))

    def test_a_reconcile_is_not_held_back_by_the_cap(self):
        self.set(max_in_flight=6)
        self.add("R1", "reconciling")
        self.d._enqueue(PID, "R1", front=True)
        self.slots["in_flight"] = 6
        self.assertEqual(self.d._next_admissible(), (PID, "R1", 1))

    def test_flow_generate_no_longer_caps_a_batch_at_six(self):
        from app.mcp import server as S
        saved = (S.ledger, S.dispatcher, S._project_or_fail)
        S.ledger, S.dispatcher = D.ledger, self.d
        S._project_or_fail = lambda project, need=True: PID
        try:
            out = json.loads(asyncio.run(S.flow_generate(items=[{"prompt": f"an apple {i}", "model": LITE2} for i in range(8)],
                                                          project=PID)))
        finally:
            S.ledger, S.dispatcher, S._project_or_fail = saved
        self.assertEqual(out["queued"], 8)
        self.assertEqual(D.ledger.state["batches"][out["batch"]]["params"]["max_parallel"], 25)


class Flow50Tests(_Base):
    def setUp(self):
        super().setUp()
        import app.restart as RS
        self.RS = RS
        self.restarts = []
        self.saved_rr = RS.request_restart
        RS.request_restart = lambda reason, delay_s=2.0: self.restarts.append(reason) or True

    def tearDown(self):
        self.RS.request_restart = self.saved_rr
        super().tearDown()

    def test_code_50_waits_for_the_user_by_default_no_refresh_never_a_restart(self):
        a = self.add("V1", "submitting", model=LITE)
        e = E.from_flow_code(50, source="submit")
        self.run_async(lambda: self.d._on_submit_error(PID, "V1", a, e))
        self.assertEqual(self.restarts, [])
        self.assertEqual(self.d.pause_reason, "unusual_activity")
        self.assertIsNone(self.d.paused_until)
        self.assertEqual(self.reloads, [])              # no refresh either
        self.assertEqual(self.d.safety_view()["event"], "too much traffic")

    def test_code_50_pause_or_refresh_as_the_user_chose(self):
        self.set(flow50={"action": "pause", "minutes": 4})
        self.run_async(lambda: self.d._on_flow50(PID))
        self.assertAlmostEqual(self.pause_left(), 240, delta=1)
        self.assertEqual(self.reloads, [])
        self.expire_pause()
        self.set(flow50={"action": "refresh"})
        self.clock[0] += 60
        self.run_async(lambda: self.d._on_flow50(PID))
        self.assertEqual(len(self.reloads), 1)          # 'refresh and go on' refreshes a 50 too
        self.assertIsNone(self.d.pause_reason)
        self.assertEqual(self.restarts, [])

    def test_flows_own_page_requests_with_code_50_do_nothing(self):
        from app.services.flow_rpc import NET
        NET.add({"ts": 0, "method": "POST", "url": "https://labs.google/x", "path": "/x", "rpc": "UpteDb", "status": 429,
                 "request": "", "body": "", "errors": [{"code": 50, "name": "PUBLIC_ERROR_TOO_MUCH_TRAFFIC", "message": "x"}]})
        self.RS.on_flow_error(50)
        self.assertEqual(self.restarts, [])
        self.assertIsNone(self.d.pause_reason)

    def test_the_debug_simulator_pauses_instead_of_restarting(self):
        self.run_async(lambda: self.d.simulate_flow_code(50, PID))
        self.assertEqual((self.d.pause_reason, self.restarts), ("unusual_activity", []))


class AttemptKeyTests(_Base):
    def test_an_older_attempts_finish_is_recorded(self):
        a1 = self.add("T1", "generating")
        a1["generationId"] = "gen_old"
        self.d.running["gen_old"] = (PID, "T1", 1)
        a2 = self.add("T1", "complete")                 # a newer take of the same tag (an adopted media, an upload...)
        pub = {"generationId": "gen_old", "status": "complete", "mediaIds": ["m1", "m2"], "expectedCount": 2,
               "completedCount": 2, "createdAt": "2026-10-29T07:00:00.000Z", "completedAt": "2026-10-29T07:00:40.000Z",
               "tiles": [{"mediaId": "m1", "state": "complete"}, {"mediaId": "m2", "state": "complete"}], "errors": []}
        self.run_async(lambda: self.d._on_session(pub))
        self.assertEqual(a1["status"], "complete")      # used to be dropped: only the newest attempt was looked at
        self.assertEqual([o["mediaId"] for o in a1["outputs"]], ["m1", "m2"])
        self.assertEqual(a2["status"], "complete")
        self.assertNotIn("gen_old", self.d.running)

    def test_a_legacy_running_entry_finds_its_attempt_by_generation(self):
        a1 = self.add("T2", "generating")
        a1["generationId"] = "gen_x"
        self.add("T2", "complete")
        self.d.running["gen_x"] = (PID, "T2")            # the old (project, tag) shape
        pub = {"generationId": "gen_x", "status": "complete", "mediaIds": ["m3"], "expectedCount": 1, "completedCount": 1,
               "tiles": [{"mediaId": "m3", "state": "complete"}], "errors": []}
        self.run_async(lambda: self.d._on_session(pub))
        self.assertEqual(a1["status"], "complete")

    def test_two_attempts_of_one_tag_are_two_queue_entries(self):
        self.add("T3", "queued")
        self.add("T3", "queued")
        self.d._enqueue(PID, "T3", n=1)
        self.d._enqueue(PID, "T3", n=2)
        self.d._enqueue(PID, "T3", n=1)                 # once only
        self.assertEqual(self.d.queue, [(PID, "T3", 1), (PID, "T3", 2)])
        self.assertEqual(self.d.cancel(PID, ["T3"])["canceled_queued"], 2)
        self.assertEqual(self.d.queue, [])

    def test_orphans_are_failed_at_startup_and_the_dry_run_writes_nothing(self):
        o1 = self.add("O1", "queued")
        self.add("O1", "complete")
        o2 = self.add("O2", "reconciling")
        o2["generationId"] = "gen_179319"
        self.add("O2", "complete")
        live = self.add("L1", "queued")                 # the newest take of its tag: a real job, kept
        D.ledger.save_project(PID)
        before = (Path(self.tmp.name) / "projects" / f"{PID}.json").read_text(encoding="utf-8")
        rows = D.ledger.fail_orphans(dry_run=True)
        self.assertEqual(sorted((r["tag"], r["n"], r["status"]) for r in rows), [("O1", 1, "queued"), ("O2", 1, "reconciling")])
        self.assertEqual((Path(self.tmp.name) / "projects" / f"{PID}.json").read_text(encoding="utf-8"), before)
        d = D.Dispatcher()
        d._load()
        self.assertEqual((o1["status"], o1["error"]["code"]), ("failed", "ORPHANED"))
        self.assertEqual(o2["status"], "failed")
        self.assertIn("orphaned after restart", o2["server_did"][-1])
        self.assertEqual(d.queue, [(PID, "L1", 1)])
        self.assertEqual(live["status"], "queued")
        self.assertEqual(D.ledger.fail_orphans(dry_run=True), [])

    def test_an_older_take_still_generating_is_reconciled_not_orphaned(self):
        g = self.add("G1", "generating")
        g["generationId"] = "gen_live"
        self.add("G1", "complete")                      # media adopted into the tag while it generated
        d = D.Dispatcher()
        d._load()
        self.assertEqual(g["status"], "reconciling")
        self.assertEqual(d.queue, [(PID, "G1", 1)])

    def test_flow_generate_refuses_a_tag_in_flight_and_a_tag_twice(self):
        from app.mcp import server as S
        saved = (S.ledger, S.dispatcher, S._project_or_fail)
        S.ledger, S.dispatcher = D.ledger, self.d
        S._project_or_fail = lambda project, need=True: PID
        try:
            self.add("BUSY", "generating")
            out = json.loads(asyncio.run(S.flow_generate(items=[
                {"prompt": "a red apple", "tag": "BUSY", "model": NB},
                {"prompt": "a green pear", "tag": "TWICE", "model": NB},
                {"prompt": "a yellow pear", "tag": "TWICE", "model": NB},
                {"prompt": "a lite clip", "tag": "LITE1", "model": LITE}], project=PID)))
        finally:
            S.ledger, S.dispatcher, S._project_or_fail = saved
        codes = {r.get("tag"): r["error"]["code"] for r in out["rejected"]}
        self.assertEqual(codes, {"BUSY": "TAG_IN_FLIGHT", "TWICE": "DUPLICATE_TAG"})
        busy = next(r for r in out["rejected"] if r.get("tag") == "BUSY")["error"]
        self.assertIn("BUSY.r2", busy["do"])
        self.assertEqual(out["queued"], 2)              # TWICE once, and Veo Lite LP without allow_paid
        self.assertEqual(len(D.ledger.shot(PID, "BUSY")["attempts"]), 1)
        lite = D.ledger.find_attempt(PID, "LITE1")
        self.assertEqual(lite["cost"], "credits")       # not free any more, still allowed
        self.assertIn((PID, "LITE1", 1), self.d.queue)


class ModelQuotaTests(_Base):
    """Other models' quota errors keep the per-model block (Nano Banana Pro switches to 2.1: test_flow_safety.py)."""

    def test_a_daily_cap_blocks_only_that_model(self):
        a = self.add("Q1", "submitting", model=LITE2)
        self.add("Q2", "queued", model=LITE2)
        self.add("Q3", "queued", model=LITE)
        self.d._enqueue(PID, "Q2")
        self.d._enqueue(PID, "Q3")
        e = E.from_flow_code(32, source="submit")
        self.assertEqual(e["kind"], "quota")
        self.run_async(lambda: self.d._on_submit_error(PID, "Q1", a, e))
        self.assertIsNone(self.d.pause_reason)          # the queue keeps running
        self.assertEqual(a["status"], "blocked")
        self.assertEqual(D.ledger.find_attempt(PID, "Q2")["status"], "blocked")
        self.assertEqual(self.d._next_admissible(), (PID, "Q3", 1))   # another model goes ahead
        view = self.d.queue_view()
        self.assertEqual([b["model"] for b in view["blocked_models"]], ["NanoBanana 2 Lite"])
        notice = [n for n in self.d.take_notices() if n["kind"] == "model_blocked"]
        self.assertEqual(len(notice), 1)
        self.assertIn("other models keep running", notice[0]["text"])

    def test_pro_is_blocked_like_the_others_when_the_switch_is_off(self):
        self.set(pro_fallback=False)
        a = self.add("Q0", "submitting", model=NB)
        self.run_async(lambda: self.d._on_submit_error(PID, "Q0", a, E.from_flow_code(32, source="submit")))
        self.assertEqual(a["status"], "blocked")
        self.assertTrue(self.d.model_blocked(NB))
        self.assertIsNone(self.d.pro_fallback)

    def test_the_block_ends_by_itself_and_on_resume(self):
        a = self.add("Q4", "submitting", model=LITE2)
        self.run_async(lambda: self.d._on_submit_error(PID, "Q4", a, E.from_flow_code(32, source="submit")))
        self.d.model_blocks[LITE2]["until"] = time.time() - 1
        self.d._expire_model_blocks()
        self.assertEqual(a["status"], "queued")
        self.assertIn((PID, "Q4", 1), self.d.queue)
        b = self.add("Q5", "submitting", model=LITE2)
        self.run_async(lambda: self.d._on_submit_error(PID, "Q5", b, E.from_flow_code(32, source="submit")))
        self.assertEqual(self.d.clear_model_blocks(), [LITE2])
        self.assertEqual(b["status"], "queued")

    def test_a_general_resume_keeps_the_model_blocked(self):
        a = self.add("Q6", "submitting", model=LITE2)
        self.run_async(lambda: self.d._on_submit_error(PID, "Q6", a, E.from_flow_code(32, source="submit")))
        self.d.pause("browser", 60, "x")
        self.d.resume("browser cleared")
        self.assertEqual(a["status"], "blocked")


class PickerRetryTests(_Base):
    TEXT = "References were not attached: Could not set the start frame: Clicked the 'start' trigger but Flow's media picker did not open."

    def setUp(self):
        super().setUp()
        self.esc = []

        async def dismiss():
            self.esc.append(1)
            return {"ok": True}

        async def clear():
            return {"ok": True}
        backend.dismiss_overlays = dismiss
        backend.clear_prompt = clear

    def test_picker_flakes_are_retried_once_after_esc(self):
        e = E.from_text(self.TEXT, context="submit")
        self.assertEqual((e["code"], e["next"]), ("PICKER_FAILED", "retry_once"))
        self.assertEqual(E.from_text("No picker entry matched 'x.png' in project 'P'.")["code"], "PICKER_FAILED")
        a = self.add("P1", "submitting")
        self.run_async(lambda: self.d._on_submit_error(PID, "P1", a, e))
        self.assertEqual((a["status"], a["retries"], len(self.esc)), ("queued", 1, 1))
        self.assertIn("pressed Esc", a["server_did"][-1])
        self.run_async(lambda: self.d._on_submit_error(PID, "P1", a, E.from_text(self.TEXT, context="submit")))
        self.assertEqual(a["status"], "failed")         # twice: fail with the true message
        self.assertIn("media picker did not open", a["error"]["msg"])
        self.assertIn("the picker failed again", a["error"]["server_did"][-1])

    def test_a_mode_mismatch_is_not_retried(self):
        e = E.from_text("References were not attached: Start / end frames need video frames mode - Flow's prompt box shows ingredients.")
        self.assertEqual((e["code"], e["next"]), ("REFERENCES_REJECTED", "fix_input"))
        self.assertNotIn("retried", e["do"])            # the hint no longer claims a retry
        a = self.add("P2", "submitting")
        self.run_async(lambda: self.d._on_submit_error(PID, "P2", a, e))
        self.assertEqual(a["status"], "failed")
        self.assertEqual(self.esc, [])


class HighPriorityOrderTests(_Base):
    def test_a_high_batch_keeps_its_order_behind_retries_and_ahead_of_the_rest(self):
        for t in ("N1", "H1", "H2", "H3", "R1"):
            self.add(t)
        self.d._enqueue(PID, "N1")
        for t in ("H1", "H2", "H3"):
            self.d.enqueue(PID, t, "high")
        self.d._enqueue(PID, "R1", front=True)          # a retry goes first
        self.assertEqual([k[1] for k in self.d.queue], ["R1", "H1", "H2", "H3", "N1"])
        self.add("H4")
        self.d.enqueue(PID, "H4", "high")               # a later high batch queues behind the earlier one
        self.assertEqual([k[1] for k in self.d.queue], ["R1", "H1", "H2", "H3", "H4", "N1"])


class RoutineModelTests(unittest.TestCase):
    def test_veo_lite_lp_is_not_free_but_routine(self):
        from app.engine.settings import FREE_MODELS, is_free, is_routine
        self.assertNotIn(LITE, FREE_MODELS)
        self.assertFalse(is_free(LITE))
        self.assertTrue(is_routine(LITE))
        self.assertTrue(is_routine("Veo 3.1 Lite Lower Priority"))   # loose names too
        self.assertTrue(is_free(NB) and is_routine(NB))
        self.assertFalse(is_routine("Omni 1.1 Flash"))
        self.assertFalse(is_routine("Veo 3.1 - Lite"))                 # the normal-priority Lite stays paid

    def test_routine_models_get_the_free_models_resubmit(self):
        tmp = tempfile.TemporaryDirectory()
        saved = (D.ledger, backend.all_sessions_public, backend.project_contents)
        D.ledger = Ledger(Path(tmp.name))
        backend.all_sessions_public = lambda: []

        async def contents(project_id):
            return {"ok": True, "media": [], "error": None}
        backend.project_contents = contents
        try:
            d = D.Dispatcher()
            a = D.ledger.add_attempt(PID, "LV", {"prompt": "p", "mode": "video", "auto_retry": True,
                                                 "settings": {"mode": "video", "modelName": LITE}})
            a.update(status="generating", generationId="gen_lv", submittedAt="2026-10-29T07:00:00.000Z")
            pub = {"generationId": "gen_lv", "status": "lost", "mediaIds": [], "tiles": [],
                   "error": "Google Flow never reported this generation's outputs."}
            asyncio.run(d._on_terminal(PID, "LV", a, pub))
            self.assertEqual(a["status"], "retried")
            self.assertEqual(len(D.ledger.shot(PID, "LV")["attempts"]), 2)
        finally:
            D.ledger, backend.all_sessions_public, backend.project_contents = saved
            tmp.cleanup()


if __name__ == "__main__":
    unittest.main()
