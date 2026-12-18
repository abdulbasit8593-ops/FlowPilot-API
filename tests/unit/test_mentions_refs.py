"""@ mentions in prompts, wanted references, finding the generation request
that carries a mention prompt, upscale answers and seconds normalisation."""
import base64
import json
import unittest
from urllib.parse import quote

from app.engine.batch_download import UPSCALE_FILE, _not_upscale_file
from app.engine.mentions import has_mentions, mentions_in, parse_prompt, plain_text
from app.engine.prompt import _carries_prompt, prompt_keys
from app.engine.settings import normalize_seconds, validate_settings
from app.services.flow_rpc import UpscaleAnswers, parse_record
from app.services.submit import wanted_references

PID = "0396913d-0622-4e26-877f-48157020f1b0"
A = "e2daee0d-4df3-49fa-b5b3-c5cfdedaf84f"
B = "871944ec-945e-4069-ba9e-93ada269d911"
SRC = "b3d71621-7e2f-41ec-b975-cad32d939dd2"
UP = "2d49d900-863c-4488-bd6c-a55529cd13c4"


class Mentions(unittest.TestCase):
    def test_parse_prompt_in_order(self):
        p = f"From @[Start shot.png]({A}) to @[End shot.png], soft light."
        self.assertEqual(parse_prompt(p), [
            {"text": "From "},
            {"mention": {"name": "Start shot.png", "mediaId": A}},
            {"text": " to "},
            {"mention": {"name": "End shot.png", "mediaId": None}},
            {"text": ", soft light."},
        ])

    def test_plain_text_and_helpers(self):
        p = f"@[A.png]({A}) meets @[B (2).png]"
        self.assertEqual(plain_text(p), "A.png meets B (2).png")
        self.assertTrue(has_mentions(p))
        self.assertEqual([m["name"] for m in mentions_in(p)], ["A.png", "B (2).png"])
        self.assertFalse(has_mentions("mail me at a@b.com"))
        self.assertEqual(parse_prompt("no mentions"), [{"text": "no mentions"}])

    def test_bad_ids_are_not_ids(self):
        # only a full uuid after the name is an id; anything else stays text
        p = "@[A.png](not-an-id)"
        self.assertEqual(parse_prompt(p)[0], {"mention": {"name": "A.png", "mediaId": None}})
        self.assertEqual(parse_prompt(p)[1], {"text": "(not-an-id)"})


class WantedReferences(unittest.TestCase):
    def test_from_list(self):
        w = wanted_references([{"mediaId": A, "role": "start"}, {"mediaName": B, "role": "end"},
                               {"mediaId": SRC, "role": "add"}, SRC])
        self.assertEqual(w, {"start": A, "end": B, "ingredients": [SRC, SRC]})

    def test_from_dict_and_empty(self):
        self.assertEqual(wanted_references({"start": A, "end": None, "x": 1}), {"start": A, "end": None})
        self.assertIsNone(wanted_references(None))
        self.assertIsNone(wanted_references([]))
        self.assertIsNone(wanted_references([{"role": "start"}]))


class SubmitRequestMatching(unittest.TestCase):
    # what Flow sends for a frames-mode prompt with two mentions (nprQif):
    # the words and each chip are separate segments
    INNER = json.dumps([[[[None, None, [[["Smooth camera move from "], [None, [[A, "a.png"]]], [" into "],
                                          [None, [[B, "b.png"]]], [", soft light."]]]]]], "veo_lite"])
    BODY = "f.req=" + quote(json.dumps([[["nprQif", INNER, None, "generic"]]]))

    def test_keys_from_segments_and_chips(self):
        st = {"segments": ["Smooth camera move from", "into", ", soft light."],
              "mentions": [{"mediaId": A}, {"mediaId": B}], "text": "x"}
        keys = prompt_keys(st)
        self.assertIn("smoothcameramovefrom", keys)
        self.assertIn(A.replace("-", ""), keys)
        self.assertTrue(_carries_prompt(self.BODY, keys))

    def test_whole_text_would_not_match(self):
        # the old key (the whole read-back text) misses a mention prompt
        whole = "smoothcameramovefromapngintobpngsoftlight"
        self.assertFalse(_carries_prompt(self.BODY, [whole]))

    def test_only_generation_rpcs_count_as_the_submission(self):
        # Flow's event log (WuwhI, "MEDIA_GENERATION") carries the prompt too and is
        # answered before the generation itself - it must not be taken for it.
        from app.engine.prompt import _is_submit_call
        keys = ["minimalflatillustrationofalighthouse"]
        log_req = "f.req=" + quote(json.dumps([[["WuwhI", json.dumps([[["MEDIA_GENERATION", ["Minimal flat illustration of a lighthouse"]]]]), None, "generic"]]]))
        gen_req = "f.req=" + quote(json.dumps([[["ogiZ0b", json.dumps([None, [[None, None, None, 1, 2, "NARWHAL", "Minimal flat illustration of a lighthouse"]]]), None, "generic"]]]))
        self.assertFalse(_is_submit_call({"method": "POST", "rpc": "WuwhI", "request": log_req}, keys))
        self.assertTrue(_is_submit_call({"method": "POST", "rpc": "ogiZ0b", "request": gen_req}, keys))

    def test_plain_prompt_still_matches(self):
        body = "f.req=" + quote(json.dumps([[["YhhmEf", json.dumps(["A red apple on a table"]), None, "generic"]]]))
        self.assertTrue(_carries_prompt(body, prompt_keys({"segments": ["A red apple on a table"], "mentions": []})))
        self.assertTrue(_carries_prompt(body, "aredappleonatable"))     # a single key still works
        self.assertFalse(_carries_prompt(body, []))


class Upscales(unittest.TestCase):
    RECORD = [UP, PID, "7c80c307-8c98-411e-b8e2-ad33030730ef", None, None,
              [[1791170250, 781762000], None, None, None, None, None, [None, None, None, [[[None, None, SRC]]], 1],
               None, None, 1, None, None, None, 2400], [[None, "a prompt", 29, "", None, "", None, None, 2, None, [None, 2]]]]

    def answer_body(self, data: bytes) -> str:
        payload = json.dumps([self.RECORD, base64.b64encode(data).decode()])
        env = json.dumps([["wrb.fr", "SPrCad", payload, None, None, None, "generic"]])
        return ")]}'\n\n" + str(len(env)) + "\n" + env

    def test_upscale_record(self):
        rec = parse_record(self.RECORD)
        self.assertEqual(rec["upscaleOf"], SRC)
        self.assertFalse(rec["isUpload"])

    def test_upload_record_is_not_an_upscale(self):
        up = [A, PID, B, "CAI", None, [[1791156342, 0], None, None, None, None, None, [None, None, None, None, 1]]]
        self.assertIsNone(parse_record(up)["upscaleOf"])

    def test_answer_carries_the_picture(self):
        data = b"\xff\xd8\xff" + bytes(range(256)) * 10
        store = UpscaleAnswers()
        post = "f.req=" + quote(json.dumps([[["SPrCad", json.dumps([SRC, 2, [None, 22]]), None, "generic"]]]))
        store.ingest(self.answer_body(data), post, [])
        got = store.answer(SRC, since=0)
        self.assertIsNotNone(got)
        self.assertEqual(got["data"], data)
        self.assertEqual(got["upscaledId"], UP)
        self.assertEqual(got["qualityCode"], 2)
        self.assertTrue(store.has_bytes(len(data)))
        self.assertIsNone(store.answer(SRC, since=got["at"] + 1))     # older than asked for

    def test_refusal_is_kept_for_its_image(self):
        store = UpscaleAnswers()
        post = "f.req=" + quote(json.dumps([[["SPrCad", json.dumps([SRC, 2]), None, "generic"]]]))
        store.ingest("", post, [{"message": "Flow said no", "name": "PUBLIC_ERROR_X"}])
        self.assertEqual(store.failure(SRC, since=0)["error"], "Flow said no")

    def test_browser_copy_names(self):
        self.assertTrue(UPSCALE_FILE.search("Poster_with_blue_purple_gradient_4K_20261005081750.jpg"))
        self.assertFalse(UPSCALE_FILE.search("Person_nods_at_camera_20261005052924_720p.mp4"))

        class D:
            suggested_filename = "x_2K_20261005081750.jpg"
        self.assertFalse(_not_upscale_file(D()))


class Seconds(unittest.TestCase):
    def test_normalize(self):
        self.assertEqual([normalize_seconds(v) for v in (8, "8", "8s", " 8 s ", None, "")], ["8s"] * 4 + [None, None])

    def test_ints_validate(self):
        ok = validate_settings({"mode": "video", "subMode": "ingredients",
                                "modelName": "Veo 3.1 - Lite [Lower Priority]", "seconds": 8})
        self.assertTrue(ok["valid"])
        self.assertEqual(ok["normalized"]["seconds"], "8s")
        bad = validate_settings({"mode": "video", "subMode": "ingredients",
                                 "modelName": "Veo 3.1 - Lite [Lower Priority]", "seconds": 4})
        self.assertIn("seconds", bad["errors"])


if __name__ == "__main__":
    unittest.main()
