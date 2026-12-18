"""The Video tab's model (app/services/kit_video.py): every b-roll shot in script order, on the voice-over when the kit
has video/edit.json, else on the planned seconds; the kit's video/ folder is the only folder it serves."""
import json
import shutil
import tempfile
import unittest
from pathlib import Path

from app.services import kit_video as KV

PAGE = {
    "sections": [{"id": "HOOK", "name": "Hook", "read": "The man at his mirror"}, {"id": "OFFER", "name": "The offer"}],
    "shots": [
        {"id": "S001", "section": "HOOK", "seconds": 1.5, "words": "If you’re a man", "idea": "mirror",
         "frame": {"takes": ["aaaaaaaa-0000-0000-0000-000000000001"], "picked": "aaaaaaaa"},
         "video": {"takes": ["bbbbbbbb-0000-0000-0000-000000000001"], "picked": "bbbbbbbb-0000-0000-0000-000000000001", "status": "complete"}},
        {"id": "S002", "section": "HOOK", "seconds": 2.0, "words": "over 50,",
         "frame": {"takes": ["cccccccc-0000-0000-0000-000000000001"], "picked": "cccccccc"},
         "end": {"takes": ["dddddddd-0000-0000-0000-000000000001"], "picked": "dddddddd"}},
        {"id": "S003", "section": "OFFER", "seconds": 1.0, "words": "click the link", "frame": {"prompt": "a phone"}},
    ],
}


class KitVideo(unittest.TestCase):
    def setUp(self):
        self.kit = Path(tempfile.mkdtemp())
        (self.kit / "broll").mkdir()
        (self.kit / "broll" / "broll_page.json").write_text(json.dumps(PAGE), encoding="utf-8")

    def tearDown(self):
        shutil.rmtree(self.kit, ignore_errors=True)

    def test_plan_timing_and_states(self):
        sec = KV.section(self.kit)
        self.assertEqual((sec["view"], sec["count"], sec["timing"]), ("video", 3, "plan"))
        d = KV.build(self.kit, "k")
        self.assertEqual(d["timing"], "plan")
        self.assertEqual([s["state"] for s in d["shots"]], ["video", "frame", "planned"])
        self.assertEqual([(s["t0"], s["t1"]) for s in d["shots"]], [(0.0, 1.5), (1.5, 3.5), (3.5, 4.5)])
        self.assertEqual(d["duration"], 4.5)
        self.assertTrue(d["shots"][1]["change"])                     # an end frame: a change shot
        self.assertEqual(d["shots"][0]["frame"]["mid"], "aaaaaaaa-0000-0000-0000-000000000001")   # 8 characters -> full id
        self.assertEqual([x["id"] for x in d["sections"]], ["HOOK", "OFFER"])
        self.assertEqual(d["sections"][0]["shots"], ["S001", "S002"])
        self.assertEqual(d["counts"], {"shots": 3, "video": 1, "frame": 1, "planned": 1, "change": 1})
        self.assertIsNone(d["cut"])

    def test_voice_over_timing(self):
        (self.kit / "video").mkdir()
        cut = self.kit / "video" / "cut.mp4"
        cut.write_bytes(b"\x00" * 64)
        edit = {"duration": 3.9, "speed": 1.04, "voice": {"name": "Brian - Deep"},
                "words": [{"w": "If", "t0": 0.0, "t1": 0.1}, {"w": "you’re", "t0": 0.1, "t1": 0.3}],
                "lines": [{"n": 1, "text": "If you’re a man over 50,", "w0": 0, "w1": 5, "t0": 0.0, "t1": 2.0},
                          {"n": 2, "text": "click the link", "w0": 6, "w1": 8, "t0": 2.4, "t1": 3.5}],
                "shots": [{"id": "S001", "t0": 0.0, "t1": 1.2, "w0": 0, "w1": 3, "words": "If you’re a man"},
                          {"id": "S002", "t0": 1.2, "t1": 2.4, "w0": 4, "w1": 5, "words": "over 50,"},
                          {"id": "S003", "t0": 2.4, "t1": 3.9, "w0": 6, "w1": 8, "words": "click the link"}],
                "cut": {"file": "video/cut.mp4", "duration": 3.9, "clips": {"S001": {"src": "video", "mid": "bbbbbbbb"},
                                                                            "S002": {"src": "frame", "mid": "cccccccc"}}}}
        (self.kit / "video" / "edit.json").write_text(json.dumps(edit), encoding="utf-8")
        d = KV.build(self.kit, "k")
        self.assertEqual(d["timing"], "vo")
        self.assertEqual([(s["t0"], s["t1"]) for s in d["shots"]], [(0.0, 1.2), (1.2, 2.4), (2.4, 3.9)])
        self.assertEqual(d["lines"][0]["shots"], ["S001", "S002"])
        self.assertEqual(d["lines"][1]["shots"], ["S003"])
        self.assertTrue(d["cut"]["url"].startswith("/api/kits/k/video/f/video/cut.mp4?v="))
        self.assertEqual(d["cut"]["missing"], ["S002"])
        self.assertEqual(KV.section(self.kit)["timing"], "vo")

    def test_files_only_from_the_video_folder(self):
        (self.kit / "video").mkdir()
        (self.kit / "video" / "cut.mp4").write_bytes(b"\x00")
        (self.kit / "video" / "edit.json").write_text("{}", encoding="utf-8")
        (self.kit / "secret.mp4").write_bytes(b"\x00")
        self.assertIsNotNone(KV.file_path(self.kit, "video/cut.mp4"))
        self.assertIsNone(KV.file_path(self.kit, "video/edit.json"))          # not a media file
        self.assertIsNone(KV.file_path(self.kit, "secret.mp4"))               # outside video/
        self.assertIsNone(KV.file_path(self.kit, "video/../secret.mp4"))
        self.assertIsNone(KV.file_path(self.kit, "C:/Windows/win.ini"))

    def test_no_shots_shows_empty_tab(self):
        (self.kit / "broll" / "broll_page.json").write_text(json.dumps({"shots": []}), encoding="utf-8")
        sec = KV.section(self.kit)
        self.assertIsNotNone(sec)
        self.assertEqual(sec["count"], 0)
        self.assertTrue(sec["notCompletedHere"])
        shutil.rmtree(self.kit / "broll")
        self.assertFalse(KV.exists(self.kit))
        sec2 = KV.section(self.kit)
        self.assertIsNotNone(sec2)
        self.assertTrue(sec2["notCompletedHere"])
        d = KV.build(self.kit, "k")
        self.assertEqual(d["shots"], [])
        self.assertTrue(d["notCompletedHere"])


class KitVideoReuseAndPieces(unittest.TestCase):
    """DCT 1631 (2026-12-14): a reuse slot shows the clip of the shot it reuses; Claude's cut can show a clip in pieces
    (the action, then its end; an earlier shot reused for the same words) and the live player plays those pieces."""
    V1, V2 = "bbbbbbbb-0000-0000-0000-000000000001", "eeeeeeee-0000-0000-0000-000000000002"

    def setUp(self):
        self.kit = Path(tempfile.mkdtemp())
        (self.kit / "broll").mkdir()
        page = {"sections": [{"id": "B9", "name": "Body"}], "shots": [
            {"id": "B3-10", "section": "B9", "words": "the 3 a.m. wake-ups",
             "frame": {"takes": ["aaaaaaaa-0000-0000-0000-000000000001"], "picked": "aaaaaaaa"},
             "video": {"takes": [self.V1], "picked": self.V1, "status": "complete"}},
            {"id": "B4-6", "section": "B9", "words": "or IBS", "video": {"takes": [self.V2], "picked": self.V2}},
            {"id": "B9-6", "section": "B9", "words": "the 3 a.m. wake-ups,", "kind": "reuse", "reuse": "B3-10", "idea": "Reuses B3-10."},
            {"id": "B9-8", "section": "B9", "words": "or IBS.", "video": {"takes": [self.V2], "picked": self.V2}},
        ]}
        (self.kit / "broll" / "broll_page.json").write_text(json.dumps(page), encoding="utf-8")

    def tearDown(self):
        shutil.rmtree(self.kit, ignore_errors=True)

    def test_reuse_slot_shows_the_reused_clip(self):
        d = KV.build(self.kit, "k")
        s = {x["id"]: x for x in d["shots"]}["B9-6"]
        self.assertEqual((s["state"], s["reuse"], s["video"]["mid"]), ("video", "B3-10", self.V1))
        self.assertEqual(s["words"], "the 3 a.m. wake-ups,")                 # its own words stay
        self.assertEqual(d["counts"]["planned"], 0)
        self.assertNotIn("reuse", {x["id"]: x for x in d["shots"]}["B3-10"])

    def test_pieces_from_the_cut(self):
        (self.kit / "video").mkdir()
        edit = {"duration": 10.0, "speed": 1.0, "durations": {"bbbbbbbb": 4.032, "eeeeeeee": 4.032},
                "shots": [
                    {"id": "B3-10", "t0": 0.0, "t1": 2.0, "w0": 0, "w1": 0},
                    {"id": "B4-6", "t0": 2.0, "t1": 4.0, "w0": 1, "w1": 1},
                    {"id": "B9-6", "t0": 4.0, "t1": 7.0, "w0": 2, "w1": 2,
                     "parts": [{"t0": 5.5, "t1": 7.0, "src_in": 1.03, "speed": 1.0, "scale": 1.15, "shot": "B3-10"},
                               {"t0": 4.0, "t1": 5.5, "src_in": 0.3, "speed": 1.0, "shot": "B9-6"}]},
                    {"id": "B9-8", "t0": 7.0, "t1": 10.0, "w0": 3, "w1": 3,
                     "parts": [{"t0": 7.0, "t1": 8.5, "src_in": 0.16, "mid": self.V2, "shot": "B9-8"},
                               {"t0": 8.5, "t1": 10.0, "src_in": 0.16, "speed": 0.5, "shot": "B4-6"},
                               {"t0": 9.0, "t1": 9.0, "src_in": 0, "shot": "B4-6"},          # no length: dropped
                               {"t0": 9.5, "t1": 9.9, "shot": "NOPE"}]}]}                     # no video: dropped
        (self.kit / "video" / "edit.json").write_text(json.dumps(edit), encoding="utf-8")
        d = KV.build(self.kit, "k")
        by = {x["id"]: x for x in d["shots"]}
        self.assertNotIn("parts", by["B3-10"])
        p6 = by["B9-6"]["parts"]
        self.assertEqual([(p["t0"], p["srcIn"], p["scale"], p["mid"]) for p in p6],
                         [(4.0, 0.3, 1.0, self.V1), (5.5, 1.03, 1.15, self.V1)])     # sorted; a reuse slot -> B3-10's video
        self.assertEqual(p6[0]["src"], f"/api/kits/k/media/{self.V1}")
        self.assertEqual((p6[0]["len"], p6[1]["from"]), (4.032, "B3-10"))
        p8 = by["B9-8"]["parts"]
        self.assertEqual([(p["mid"], p["from"], p["speed"]) for p in p8],
                         [(self.V2, None, None), (self.V2, "B4-6", 0.94)])          # the 0.94x floor holds here too


class KitVideoBlanks(unittest.TestCase):
    """DCT 1631 rev1 (2026-12-14, the user: "If just in case our clip is not as long as it should be just keep it blank"):
    a piece marked blank stays in the model; a slot that is all blank shows nothing of a reused shot."""
    V1 = "bbbbbbbb-0000-0000-0000-000000000001"

    def setUp(self):
        self.kit = Path(tempfile.mkdtemp())
        (self.kit / "broll").mkdir()
        page = {"shots": [
            {"id": "B1", "words": "one", "video": {"takes": [self.V1], "picked": self.V1, "status": "complete"}},
            {"id": "B2", "words": "two", "kind": "reuse", "reuse": "B1"}]}
        (self.kit / "broll" / "broll_page.json").write_text(json.dumps(page), encoding="utf-8")
        (self.kit / "video").mkdir()
        edit = {"duration": 8.0, "speed": 1.0, "shots": [
            {"id": "B1", "t0": 0.0, "t1": 5.0, "parts": [{"t0": 0.0, "t1": 4.0, "src_in": 0.0, "mid": self.V1},
                                                      {"t0": 4.0, "t1": 5.0, "blank": True}]},
            {"id": "B2", "t0": 5.0, "t1": 8.0, "parts": [{"t0": 5.0, "t1": 8.0, "blank": True}]}]}
        (self.kit / "video" / "edit.json").write_text(json.dumps(edit), encoding="utf-8")

    def tearDown(self):
        shutil.rmtree(self.kit, ignore_errors=True)

    def test_blank_pieces(self):
        d = KV.build(self.kit, "k")
        by = {x["id"]: x for x in d["shots"]}
        self.assertEqual([(p["t0"], p.get("blank", False), p["mid"]) for p in by["B1"]["parts"]],
                         [(0.0, False, self.V1), (4.0, True, None)])
        self.assertEqual(by["B1"]["state"], "video")
        b2 = by["B2"]
        self.assertEqual((b2["state"], b2.get("blank"), "reuse" in b2, "video" in b2), ("planned", True, False, False))
        self.assertEqual(d["counts"]["planned"], 1)


class KitVideoNotesAndEdits(unittest.TestCase):
    def setUp(self):
        self.kit = Path(tempfile.mkdtemp())
        (self.kit / "broll").mkdir()
        (self.kit / "broll" / "broll_page.json").write_text(json.dumps(PAGE), encoding="utf-8")

    def tearDown(self):
        shutil.rmtree(self.kit, ignore_errors=True)

    def test_notes_round_trip(self):
        items = KV.note_action(self.kit, {"action": "add", "clip": "S002", "text": "start on the bottle", "t": 1.9, "tc": 0.4})
        self.assertEqual((len(items), items[0]["clip"], items[0]["status"], items[0]["t"]), (1, "S002", "new", 1.9))
        nid = items[0]["id"]
        self.assertEqual(KV.note_action(self.kit, {"action": "done", "id": nid})[0]["status"], "done")
        self.assertEqual(KV.note_action(self.kit, {"action": "edit", "id": nid, "text": "start later"})[0]["status"], "new")
        self.assertEqual(KV.build(self.kit, "k")["notes"][0]["text"], "start later")
        self.assertEqual(KV.note_action(self.kit, {"action": "remove", "id": nid}), [])
        with self.assertRaises(ValueError):
            KV.note_action(self.kit, {"action": "add", "clip": "S002", "text": "  "})
        with self.assertRaises(ValueError):
            KV.note_action(self.kit, {"action": "add", "clip": "../x", "text": "a"})
        with self.assertRaises(LookupError):
            KV.note_action(self.kit, {"action": "done", "id": "nope"})

    def test_edits_are_checked(self):
        out = KV.save_edits(self.kit, {"clips": {"S001": {"src_in": -2, "speed": 0.5}, "S002": {"speed": 9}, "../x": {"speed": 1}},
                                       "starts": {"S002": 1.8}, "removed": ["S003", "S003", "bad id!"]})
        self.assertEqual(out["clips"], {"S001": {"src_in": 0.0, "speed": 0.94}, "S002": {"speed": 3.0}})   # the 0.94x floor
        self.assertEqual(out["starts"], {"S002": 1.8})
        self.assertEqual(out["removed"], ["S003"])
        self.assertEqual(KV.build(self.kit, "k")["edits"]["removed"], ["S003"])
        self.assertEqual(KV.section(self.kit)["label"], "Final edit")
        with self.assertRaises(ValueError):
            KV.save_edits(self.kit, None)

    def test_take_lists_and_lengths(self):
        (self.kit / "video").mkdir()
        (self.kit / "video" / "edit.json").write_text(json.dumps({"durations": {"bbbbbbbb": 4.04}}), encoding="utf-8")
        d = KV.build(self.kit, "k")
        s1 = d["shots"][0]
        self.assertEqual(s1["srcLen"], 4.04)
        self.assertEqual([t["picked"] for t in s1["video"]["all"]], [True])
        self.assertEqual(len(s1["frame"]["all"]), 1)


if __name__ == "__main__":
    unittest.main()


class KitVideoFiles(unittest.TestCase):
    """B2255 (2026-12-14): clips that are not Flow media (Revana clips, the reference ad's own parts) are files of the
    kit's video/ folder; shots only Claude's cut has (no broll_page entry) still show, in time order."""

    def setUp(self):
        self.kit = Path(tempfile.mkdtemp())
        (self.kit / "broll").mkdir()
        page = {"sections": [{"id": "A", "name": "A · Opening"}], "shots": [
            {"id": "S33-1", "section": "A", "words": "And the way it does this", "idea": "a cell door opens",
             "frame": {"takes": ["aaaaaaaa-0000-0000-0000-000000000001"], "picked": "aaaaaaaa"}},
            {"id": "S99", "section": "A", "words": "not in the cut", "frame": {"prompt": "x"}}]}
        (self.kit / "broll" / "broll_page.json").write_text(json.dumps(page), encoding="utf-8")
        (self.kit / "video" / "clips").mkdir(parents=True)
        for n in ("reference.mp4", "L09.mp4", "S33-1.mp4"):
            (self.kit / "video" / "clips" / n).write_bytes(b"\x00" * 16)
        edit = {"duration": 9.0, "speed": 1.04, "words": [{"w": "I", "t0": 0.1, "t1": 0.3}],
                "shots": [{"id": "L09", "t0": 4.0, "t1": 6.0, "w0": 1, "w1": 3, "words": "And the way", "section": "A",
                           "idea": "the wolf talks", "file": "video/clips/L09.mp4", "poster": "video/posters/L09.jpg",
                           "src_in": 1.995, "speed": 1.04, "len": 12.25},
                          {"id": "R01", "t0": 0.0, "t1": 4.0, "w0": 0, "w1": 0, "words": "I", "section": "A",
                           "file": "video/clips/reference.mp4", "src_in": 0.0, "speed": 1.0, "len": 327.8},
                          {"id": "S33-1", "t0": 6.0, "t1": 9.0, "w0": 4, "w1": 6, "file": "video/clips/S33-1.mp4",
                           "src_in": 0.0, "speed": 0.94, "len": 4.0, "track": "broll"}],
                "cut": {"file": "video/cut.mp4", "clips": {"L09": {"src": "file"}, "R01": {"src": "file"}, "S33-1": {"src": "file"}}}}
        (self.kit / "video" / "cut.mp4").write_bytes(b"\x00" * 64)
        (self.kit / "video" / "edit.json").write_text(json.dumps(edit), encoding="utf-8")

    def tearDown(self):
        shutil.rmtree(self.kit, ignore_errors=True)

    def test_file_clips_and_cut_only_shots(self):
        d = KV.build(self.kit, "k")
        self.assertEqual([s["id"] for s in d["shots"]], ["R01", "L09", "S33-1"])        # time order, S99 not in the cut
        self.assertEqual([s["n"] for s in d["shots"]], [1, 2, 3])
        by = {s["id"]: s for s in d["shots"]}
        self.assertEqual({s["state"] for s in d["shots"]}, {"video"})
        self.assertEqual(by["L09"]["video"]["src"], "/api/kits/k/video/f/video/clips/L09.mp4")
        self.assertEqual(by["L09"]["video"]["thumb"], "/api/kits/k/video/f/video/posters/L09.jpg")
        self.assertEqual((by["L09"]["srcIn"], by["L09"]["srcLen"]), (1.995, 12.25))
        self.assertEqual([(p["t0"], p["t1"], p["srcIn"], p["speed"]) for p in by["L09"]["parts"]], [(4.0, 6.0, 1.995, 1.04)])
        self.assertEqual(by["R01"]["parts"][0]["speed"], 1.0)
        self.assertEqual(by["S33-1"]["idea"], "a cell door opens")                           # the page's own data stays
        self.assertEqual(by["S33-1"]["frame"]["mid"], "aaaaaaaa-0000-0000-0000-000000000001")
        self.assertEqual(by["S33-1"]["parts"][0]["speed"], 0.94)
        self.assertEqual(d["cut"]["missing"], [])
        self.assertEqual(d["counts"]["video"], 3)
        self.assertEqual(d["sections"][0]["shots"], ["R01", "L09", "S33-1"])
        self.assertIsNotNone(KV.file_path(self.kit, "video/clips/L09.mp4"))              # served from video/ only
        self.assertEqual([by[i]["track"] for i in ("R01", "L09", "S33-1")], ["main", "main", "broll"])   # the b-roll track
