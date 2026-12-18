"""Generations that end while they are being submitted must leave Dispatcher.running (no browser: backend stubbed).

2026-10-22, project 9cbe57b2: Nano Banana images finished while submit_generation still waited for Flow's answer.
Their end was broadcast before the generation was in Dispatcher.running, so _on_session ignored it and the entry was
never removed. Each batch's max_parallel filled up with finished generations and 119 frames waited two hours."""
import asyncio
import tempfile
import unittest
from pathlib import Path

import app.main  # noqa: F401  (configures logging, builds the app)
from app.config import CFG
from app.mcp import backend
from app.mcp import dispatcher as D
from app.mcp.ledger import Ledger
from app.services import generation_tracker as G

PID = "9cbe57b2-0000-4000-8000-000000000001"


class StaleRunningTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.saved = (D.ledger, backend.session_public)
        D.ledger = Ledger(Path(self.tmp.name))
        self.sessions: dict[str, dict] = {}
        backend.session_public = lambda gid: self.sessions.get(gid)
        self.d = D.Dispatcher()

    def tearDown(self):
        D.ledger, backend.session_public = self.saved
        self.tmp.cleanup()

    def attempt(self, tag: str, gid: str, status: str) -> dict:
        a = D.ledger.add_attempt(PID, tag, {"prompt": f"frame {tag}", "mode": "image",
                                            "settings": {"mode": "image", "quantity": "x2", "modelName": "Nano Banana Pro"}})
        a.update(status=status, generationId=gid, mediaIds=[f"{gid}-m1", f"{gid}-m2"])
        self.d.running[gid] = (PID, tag)
        return a

    def session(self, gid: str, status: str) -> dict:
        s = {"generationId": gid, "status": status, "mediaIds": [f"{gid}-m1", f"{gid}-m2"], "expectedCount": 2,
             "completedCount": 2 if status == "complete" else 0, "createdAt": "2026-10-22T07:00:00.000Z",
             "completedAt": "2026-10-22T07:00:40.000Z", "tiles": [], "errors": []}
        self.sessions[gid] = s
        return s

    def test_a_finished_generation_whose_end_was_missed_is_finished_and_released(self):
        a = self.attempt("B003_F", "gen_1", "submitted")
        self.session("gen_1", "complete")

        async def go():
            self.d._prune_running()
            await asyncio.sleep(0.05)                    # let _on_terminal (a task) run
        asyncio.run(go())
        self.assertNotIn("gen_1", self.d.running)
        self.assertEqual(a["status"], "complete")

    def test_entries_already_marked_complete_are_released(self):
        self.attempt("B005_F", "gen_2", "complete")
        self.session("gen_2", "complete")
        self.attempt("B006_F", "gen_3", "complete")      # tracker already forgot this session
        asyncio.run(self._prune())
        self.assertEqual(self.d.running, {})

    def test_live_generations_stay_running(self):
        self.attempt("B008_F", "gen_4", "generating")
        self.session("gen_4", "generating")
        self.attempt("B010_F", "gen_5", "submitted")     # no tracker session yet: reconciliation decides, not the prune
        asyncio.run(self._prune())
        self.assertEqual(set(self.d.running), {"gen_4", "gen_5"})

    async def _prune(self):
        self.d._prune_running()


class LateAnswerTests(unittest.TestCase):
    """Image submissions no longer wait for Flow's answer (it comes when the images are done), so up to
    flowMaxConcurrent images run at once. The tracker reads the late answer: the outputs' ids, or Flow's refusal."""
    IMG = "4f39c159-7eb5-4bec-a8c3-520a4e50c5c1"           # the output named in fixtures/image_submit.txt

    def setUp(self):
        from app.services.flow_rpc import NET
        self.net = NET
        self.t = G.GenerationTracker()

    def sent(self, prompt: str) -> G.GenerationSession:
        return self.t.create_session(prompt, "image", {"mode": "image", "quantity": "x1"}, PID,
                                     submit={"status": "sent", "mediaIds": [], "netSeq": self.net.seq,
                                             "promptKey": [prompt.replace(" ", "").lower()],
                                             "clickedAtMs": int(__import__("time").time() * 1000)})

    def answer(self, prompt: str, body: str = "", status: int = 200, errors=None) -> None:
        self.net.add({"ts": 0, "method": "POST", "url": "https://aisandbox-pa.googleapis.com/x", "path": "/x",
                      "rpc": "ogiZ0b", "status": status, "request": "f.req=" + prompt.replace(" ", "+"),
                      "body": body, "errors": errors or []})

    def test_the_late_answer_names_the_outputs(self):
        s = self.sent("a lone red apple")
        self.assertEqual(s.mediaIds, [])
        self.t._read_late_answers()
        self.assertEqual(s.mediaIds, [])                    # no answer yet: nothing changes
        fixture = (Path(__file__).with_name("fixtures") / "image_submit.txt").read_text(encoding="utf-8")
        self.answer("a lone red apple", fixture)
        self.t._read_late_answers()
        self.assertEqual(s.mediaIds, [self.IMG])
        self.assertEqual(s.expectedCount, 1)
        self.assertNotIn(s.generationId, self.t._late)

    def test_a_late_refusal_fails_with_flows_error(self):
        s = self.sent("a refused picture")
        self.answer("a refused picture", status=400, errors=[{"code": 1, "name": "PUBLIC_ERROR_UNSAFE_GENERATION",
                                                              "message": "This generation might violate our policies."}])
        self.t._read_late_answers()
        self.assertEqual(s.status, "failed")
        self.assertEqual(s.flowError["name"], "PUBLIC_ERROR_UNSAFE_GENERATION")
        from app.mcp import errors as E
        self.assertEqual(E.from_session(G._public(s))["kind"], "policy")

    def test_prompts_with_the_same_opening_get_their_own_answers(self):
        from app.engine.prompt import prompt_keys
        head = "Photorealistic endoscope photograph inside a human intestine, in the look of this image: "
        a_text, b_text = head + "worms curled up still in a dark fold.", head + "a clean pink wall, debris drifting away."
        sessions = []
        for text in (a_text, b_text):
            sessions.append(self.t.create_session(text, "image", {"mode": "image", "quantity": "x1"}, PID,
                                                  submit={"status": "sent", "mediaIds": [], "netSeq": self.net.seq,
                                                          "promptKey": prompt_keys({"text": text})}))
        fixture = (Path(__file__).with_name("fixtures") / "image_submit.txt").read_text(encoding="utf-8")
        self.answer(b_text, fixture)                         # the SECOND prompt is answered first
        self.t._read_late_answers()
        self.assertEqual(sessions[0].mediaIds, [])
        self.assertEqual(sessions[1].mediaIds, [self.IMG])

    def test_another_prompts_answer_is_not_taken(self):
        s = self.sent("a green pear")
        fixture = (Path(__file__).with_name("fixtures") / "image_submit.txt").read_text(encoding="utf-8")
        self.answer("a yellow banana", fixture)
        self.t._read_late_answers()
        self.assertEqual(s.mediaIds, [])


class LateRefusalDispatchTests(unittest.TestCase):
    """A late refusal goes through the submit-time handling: Flow being busy is retried with backoff."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.saved = D.ledger
        D.ledger = Ledger(Path(self.tmp.name))
        self.d = D.Dispatcher()

    def tearDown(self):
        D.ledger = self.saved
        self.tmp.cleanup()

    def test_busy_answer_is_requeued(self):
        a = D.ledger.add_attempt(PID, "B200_F", {"prompt": "frame B200_F", "mode": "image",
                                                 "settings": {"mode": "image", "quantity": "x2", "modelName": "Nano Banana Pro"}})
        a.update(status="submitted", generationId="gen_9")
        pub = {"generationId": "gen_9", "status": "failed", "error": "Flow is experiencing high demand.",
               "flowError": {"code": 3, "name": "PUBLIC_ERROR_USER_REQUESTS_THROTTLED",
                             "message": "Flow is experiencing high demand."}, "errors": []}
        asyncio.run(self.d._on_terminal(PID, "B200_F", a, pub))
        self.assertEqual(a["status"], "queued")
        self.assertIn((PID, "B200_F", 1), self.d.queue)                   # queue keys are (project, tag, attempt n)


class RestartPriorityTests(unittest.TestCase):
    """After a restart the queue is rebuilt from the ledger: priority='high' items stay ahead, in their order."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.saved = D.ledger
        D.ledger = Ledger(Path(self.tmp.name))
        import app.restart as RS                         # _load() reads and removes <dataDir>/mcp/restart_request.json:
        self.rs_saved = RS.restarted_because             # never the real data folder's
        RS.restarted_because = lambda: None

    def tearDown(self):
        D.ledger = self.saved
        import app.restart as RS
        RS.restarted_because = self.rs_saved
        self.tmp.cleanup()

    def test_high_priority_survives_a_restart(self):
        for tag, prio in (("B001_F", "normal"), ("CLEAN_a", "high"), ("B002_F", "normal"), ("CLEAN_b", "high")):
            D.ledger.add_attempt(PID, tag, {"prompt": f"p {tag}", "mode": "image", "priority": prio, "status": "queued",
                                            "settings": {"mode": "image", "modelName": "Nano Banana Pro"}})
        d = D.Dispatcher()
        d._load()
        self.assertEqual([k[1] for k in d.queue], ["CLEAN_a", "CLEAN_b", "B001_F", "B002_F"])


class ReleaseBlockedTests(unittest.TestCase):
    """2026-10-22: a browser pause blocked B063 and cleared itself; nothing requeued B063, so it waited forever."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.saved = D.ledger
        D.ledger = Ledger(Path(self.tmp.name))

    def tearDown(self):
        D.ledger = self.saved
        self.tmp.cleanup()

    def add(self, tag, status, phase=None):
        a = D.ledger.add_attempt(PID, tag, {"prompt": f"p {tag}", "mode": "image", "status": status,
                                            "settings": {"mode": "image", "modelName": "Nano Banana Pro"}})
        a["status"], a["phase"] = status, phase
        return a

    def test_resume_puts_blocked_items_back_in_front(self):
        d = D.Dispatcher()
        d._loaded = True
        d._enqueue(PID, "B001_F")
        orphan = self.add("B063_F", "blocked", "waiting: browser")           # not in the queue any more
        policy = self.add("B070_F", "blocked", "blocked: a policy refusal stopped the batch")
        d.pause("browser", 600, "browser down")
        d.resume("browser cleared")
        self.assertEqual(orphan["status"], "queued")
        self.assertEqual(d.queue[0], (PID, "B063_F", 1))
        self.assertEqual(policy["status"], "blocked")                      # a policy stop is the agent's call

    def test_a_blocked_item_stays_in_the_queue_while_paused(self):
        d = D.Dispatcher()
        d._loaded = True
        self.add("B064_F", "blocked", "waiting: browser")
        d._enqueue(PID, "B064_F")
        d._next_admissible()
        self.assertIn((PID, "B064_F", 1), d.queue)


class WrongPictureTests(unittest.TestCase):
    """2026-10-22: B088's video started from B085's frame (the picker matched a shared title). A frame or ingredient
    the prompt box reports with another media id is refused; a thumbnail token proves nothing."""

    def test_another_media_id_is_wrong(self):
        from app.engine.media import _wrong_media
        a, b = "a33ffd63-73ff-4359-9fed-15d5956ec1f3", "3231f6ca-b334-41f3-99ba-5845f4ae5567"
        self.assertTrue(_wrong_media(b, a))
        self.assertFalse(_wrong_media(a, a))
        self.assertFalse(_wrong_media(a.upper(), a))
        self.assertFalse(_wrong_media("CAUSnZtoken_not_known_yet_1234567890", a))
        self.assertFalse(_wrong_media(None, a))

    def test_the_picker_gets_the_thumbnail_tokens_of_the_media_id(self):
        from app.engine.media import picker_identities
        from app.services.flow_rpc import STORE
        mid = "a33ffd63-73ff-4359-9fed-15d5956ec1f3"
        saved = dict(STORE.tokens_by_media)
        try:
            STORE.tokens_by_media[mid] = ["CAUStokenA", "CAUStokenB"]
            got = picker_identities("Worms inside human intestine", mid)
        finally:
            STORE.tokens_by_media.clear(); STORE.tokens_by_media.update(saved)
        self.assertEqual(got, [mid, "CAUStokenA", "CAUStokenB"])

    def test_picker_script_still_parses(self):
        import shutil, subprocess
        from pathlib import Path
        node = shutil.which("node")
        if not node:
            self.skipTest("node not installed")
        src = (Path(__file__).resolve().parents[2] / "app/engine/js/select_in_picker.js").read_text(encoding="utf-8")
        r = subprocess.run([node, "-e", "new Function('return (' + require('fs').readFileSync(0, 'utf8') + ')')"],
                           input=src, capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stderr)


class LimitTests(unittest.TestCase):
    def test_flow_limit_comes_from_config(self):
        self.assertEqual(G.MAX_CONCURRENT_GENERATIONS, CFG.flowMaxConcurrent)
        self.assertGreaterEqual(G.MAX_CONCURRENT_GENERATIONS, 25)
        self.assertEqual(backend.slots()["max"], CFG.flowMaxConcurrent)


class LaunchLockTests(unittest.TestCase):
    """Two launch_browser calls at once (startup auto-launch + the MCP queue's relaunch) must not both launch Chrome."""

    def test_concurrent_launches_run_one_at_a_time(self):
        from app.engine import browser as B
        saved = B._launch_browser
        state = {"now": 0, "max": 0, "calls": 0}

        async def fake(cfg, log):
            state["calls"] += 1
            state["now"] += 1
            state["max"] = max(state["max"], state["now"])
            await asyncio.sleep(0.05)
            state["now"] -= 1
            return {"ok": True}
        B._launch_browser = fake
        B._LAUNCH_LOCK = None
        try:
            async def go():
                await asyncio.gather(B.launch_browser(None, None), B.launch_browser(None, None))
            asyncio.run(go())
        finally:
            B._launch_browser = saved
            B._LAUNCH_LOCK = None
        self.assertEqual(state["calls"], 2)
        self.assertEqual(state["max"], 1)


class AcceptLoopTests(unittest.TestCase):
    """app.winfix.keep_accepting: a client that leaves before accept() completes must not close the listener."""

    def test_server_keeps_answering_after_a_client_left_early(self):
        import sys
        if sys.platform != "win32":
            self.skipTest("Windows proactor only")
        from asyncio import proactor_events
        from app import winfix
        original = proactor_events.BaseProactorEventLoop._start_serving
        winfix.keep_accepting()
        try:
            loop = asyncio.ProactorEventLoop()
            calls = {"n": 0}
            real_accept = loop._proactor.accept

            def flaky_accept(sock):
                calls["n"] += 1
                if calls["n"] == 1:                      # the first accept fails the way WinError 64 does
                    f = loop.create_future()
                    err = OSError(22, "The specified network name is no longer available")
                    err.winerror = 64
                    f.set_exception(err)
                    return f
                return real_accept(sock)
            loop._proactor.accept = flaky_accept

            async def go():
                server = await asyncio.start_server(lambda r, w: w.close(), "127.0.0.1", 0)
                port = server.sockets[0].getsockname()[1]
                await asyncio.sleep(0.05)
                reader, writer = await asyncio.wait_for(asyncio.open_connection("127.0.0.1", port), 3)
                writer.close()
                server.close()
                await server.wait_closed()
                return calls["n"]
            n = loop.run_until_complete(go())
            loop.close()
            self.assertGreaterEqual(n, 2)                # it accepted again after the failure
        finally:
            proactor_events.BaseProactorEventLoop._start_serving = original


if __name__ == "__main__":
    unittest.main()
