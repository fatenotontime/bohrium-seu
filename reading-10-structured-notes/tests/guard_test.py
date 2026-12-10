"""Guard test: a fabricated quote and a page mismatch must NOT be accepted.

Runs the index + validation on the synthetic fixture and asserts the gate
rejects ungrounded anchors. Standard library only.
"""
import json
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parents[1]
PIPE = HERE / "scripts" / "r10_pipeline.py"
FIX = HERE / "examples" / "synthetic-case"


def run(*args):
    return subprocess.run([sys.executable, str(PIPE), *args],
                          capture_output=True, text=True)


def main():
    with tempfile.TemporaryDirectory() as td:
        out = Path(td)
        run("index", "--input", str(FIX / "input"), "--output", str(out))
        good = json.loads((FIX / "output" / "structured-notes.json").read_text(encoding="utf-8"))

        # 1. fabricated quote (words not in any block) must be unmatched -> partial
        bad = json.loads(json.dumps(good))
        bad["knowledge_items"][0]["evidence"][0]["quote"] = "this sentence does not exist anywhere in the paper"
        (out / "structured-notes.json").write_text(json.dumps(bad, ensure_ascii=False), encoding="utf-8")
        r = run("check", "--input", str(FIX / "input"), "--output", str(out))
        res = json.loads((out / "result.json").read_text(encoding="utf-8"))
        assert res["status"] == "partial", f"fabricated quote not caught: {res['status']}"

        # 2. wrong page must be flagged
        bad2 = json.loads(json.dumps(good))
        bad2["section_notes"][0]["evidence"][0]["page"] = 99
        (out / "structured-notes.json").write_text(json.dumps(bad2, ensure_ascii=False), encoding="utf-8")
        r = run("check", "--input", str(FIX / "input"), "--output", str(out))
        val = json.loads((out / "notes_validation.json").read_text(encoding="utf-8"))
        assert val["stats"]["bad_page"] >= 1, "wrong page not flagged"

        # 3. the good notes still pass
        (out / "structured-notes.json").write_text(json.dumps(good, ensure_ascii=False), encoding="utf-8")
        r = run("check", "--input", str(FIX / "input"), "--output", str(out))
        res = json.loads((out / "result.json").read_text(encoding="utf-8"))
        assert res["status"] == "success", f"good notes did not pass: {res['status']}"

    print("guard_test: OK (fabricated quote -> partial, wrong page flagged, good notes -> success)")


if __name__ == "__main__":
    main()
