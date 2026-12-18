"""Put a study's style-test results on its page: <study>/style/tests.json ({"test_summary": "...", "tests": [{image, kind,
ok, verdict, prompt?}]}) is merged into study.json's art_style, and build_study.py gets a few lines that merge it again
whenever the study is rebuilt (so a rebuild never drops the tests).

  python study_tests.py <study dir>"""
import json
import sys
from pathlib import Path

SNIPPET = '''
# style tests (added by study_tests.py): merged on every rebuild
_t = HERE / "style" / "tests.json"
if _t.exists():
    S["art_style"].update(json.loads(_t.read_text(encoding="utf-8")))
    (HERE / "study.json").write_text(json.dumps(S, indent=1, ensure_ascii=False), encoding="utf-8")
'''


def main(study):
    study = Path(study)
    tests = json.loads((study / "style" / "tests.json").read_text(encoding="utf-8"))
    s = json.loads((study / "study.json").read_text(encoding="utf-8"))
    s["art_style"].update(tests)
    (study / "study.json").write_text(json.dumps(s, indent=1, ensure_ascii=False), encoding="utf-8")
    b = study / "build_study.py"
    if b.exists() and "study_tests.py" not in b.read_text(encoding="utf-8"):
        b.write_text(b.read_text(encoding="utf-8").rstrip() + "\n" + SNIPPET, encoding="utf-8")
    print(study.name, len(tests.get("tests", [])), "tests")


if __name__ == "__main__":
    main(sys.argv[1])
