"""The Timeline tab's data (app/services/kit_timeline.py): Claude's revisions.json + the page's revisions_user.json."""
import json
import time

import pytest

from app.services import kit_timeline as KT


def _kit(tmp_path, revisions):
    (tmp_path / KT.FILE).write_text(json.dumps({"title": "T", "revisions": revisions}), encoding="utf-8")
    return tmp_path


def test_no_file_no_tab(tmp_path):
    assert KT.section(tmp_path) is None
    assert not KT.exists(tmp_path)


def test_counts_and_order(tmp_path):
    k = _kit(tmp_path, [{"id": "b", "t": 9, "status": "done"}, {"id": "a", "t": 2}, {"id": "c", "t": 5, "status": "wont"}])
    d = KT.build(k, "x")
    assert [r["id"] for r in d["revisions"]] == ["a", "c", "b"]
    assert d["counts"]["todo"] == 1 and d["counts"]["done"] == 1 and d["counts"]["wont"] == 1 and d["counts"]["open"] == 1
    assert KT.section(k)["open"] == 1


def test_later_status_wins(tmp_path):
    k = _kit(tmp_path, [{"id": "a", "t": 1, "status": "done", "status_at": time.time() + 100}])
    KT.set_status(k, "a", "todo")                    # older than Claude's "done": Claude's stays
    assert KT.build(k, "x")["revisions"][0]["status"] == "done"
    k = _kit(tmp_path, [{"id": "a", "t": 1, "status": "done", "status_at": 1}])
    KT.set_status(k, "a", "doing")                   # newer: the user's wins
    r = KT.build(k, "x")["revisions"][0]
    assert r["status"] == "doing" and r["status_by"] == "you"


def test_bad_status_and_unknown_id(tmp_path):
    k = _kit(tmp_path, [{"id": "a", "t": 1}])
    with pytest.raises(ValueError):
        KT.set_status(k, "a", "maybe")
    with pytest.raises(LookupError):
        KT.set_status(k, "zz", "done")
    with pytest.raises(ValueError):
        KT.add_note(k, "a", "   ")


def test_notes_merge_in_time_order_and_remove(tmp_path):
    k = _kit(tmp_path, [{"id": "a", "t": 1, "notes": [{"text": "Claude says", "at": 1}]}])
    n = KT.add_note(k, "a", "my note")
    notes = KT.build(k, "x")["revisions"][0]["notes"]
    assert [x["by"] for x in notes] == ["claude", "you"] and notes[1]["text"] == "my note"
    KT.remove_note(k, "a", n["id"])
    assert len(KT.build(k, "x")["revisions"][0]["notes"]) == 1


def test_user_adds_and_withdraws_a_revision(tmp_path):
    k = _kit(tmp_path, [{"id": "a", "t": 10}])
    r = KT.add_revision(k, 3.456, "change this shot", end=5)
    d = KT.build(k, "x")
    assert d["revisions"][0]["id"] == r["id"] and d["revisions"][0]["by"] == "you" and d["revisions"][0]["t"] == 3.46
    assert d["revisions"][0]["status"] == "todo" and d["revisions"][0]["end"] == 5
    KT.add_note(k, r["id"], "and this")              # notes work on the user's own revisions too
    KT.withdraw(k, r["id"])
    assert [x["id"] for x in KT.build(k, "x")["revisions"]] == ["a"]
    with pytest.raises(LookupError):
        KT.withdraw(k, "a")                          # Claude's revisions are never withdrawn from the page


def test_claude_file_is_never_written(tmp_path):
    k = _kit(tmp_path, [{"id": "a", "t": 1}])
    before = (k / KT.FILE).read_text(encoding="utf-8")
    KT.set_status(k, "a", "done"); KT.add_note(k, "a", "x"); KT.add_revision(k, 1, "y")
    assert (k / KT.FILE).read_text(encoding="utf-8") == before
    assert (k / KT.USER).exists()


def test_compare_file_merges_reviewed_version_and_anchors(tmp_path):
    """timeline_compare.json (tools/timeline_compare.py): the side-by-side review's reviewed version, times_on, anchors"""
    (tmp_path / KT.FILE).write_text(json.dumps({"title": "T", "revisions": [{"id": "a", "t": 1}],
                                                "versions": [{"id": "v2", "video": "b.mp4", "duration": 9.0}]}), encoding="utf-8")
    r0 = KT.rev(tmp_path)
    (tmp_path / KT.COMPARE).write_text(json.dumps({
        "reviewed": {"id": "reviewed", "label": "What the client reviewed", "video": "a.mp4", "duration": 10.0},
        "times_on": "v2", "sync": {"v2": {"to": "reviewed", "anchors": [[1.0, 0.9], [5.0, 4.5]]}}}), encoding="utf-8")
    d = KT.build(tmp_path, "x")
    assert [v["id"] for v in d["versions"]] == ["reviewed", "v2"]
    assert d["versions"][0]["role"] == "reviewed" and d["times_on"] == "v2"
    assert d["versions"][1]["sync"]["anchors"][1] == [5.0, 4.5]
    assert KT.rev(tmp_path) != r0                     # the page sees the change


def test_compare_file_can_mark_an_existing_version(tmp_path):
    (tmp_path / KT.FILE).write_text(json.dumps({"title": "T", "revisions": [],
                                                "versions": [{"id": "v3"}, {"id": "v4"}]}), encoding="utf-8")
    (tmp_path / KT.COMPARE).write_text(json.dumps({"reviewed_version": "v3"}), encoding="utf-8")
    vs = KT.build(tmp_path, "x")["versions"]
    assert [v.get("role") for v in vs] == ["reviewed", None]
