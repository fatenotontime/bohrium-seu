"""Self check: report the interpreter, import the pipeline, optionally rerun the gate.

    python3 scripts/self_check.py            # imports + fixture guard test
    python3 scripts/self_check.py --input I --output O   # also reruns index+check on a case
"""
import argparse
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parents[1]
SCRIPTS = HERE / "scripts"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--input")
    ap.add_argument("--output")
    args = ap.parse_args()

    print(f"python: {sys.version.split()[0]} ({sys.executable})")
    sys.path.insert(0, str(SCRIPTS))
    import r10_pipeline  # noqa: F401
    print("import r10_pipeline: ok")

    r = subprocess.run([sys.executable, str(HERE / "tests" / "guard_test.py")],
                       capture_output=True, text=True)
    print(r.stdout.strip() or r.stderr.strip())
    ok = r.returncode == 0

    if args.input and args.output:
        r = subprocess.run([sys.executable, str(SCRIPTS / "r10_pipeline.py"),
                            "all", "--input", args.input, "--output", args.output],
                           capture_output=True, text=True)
        print(r.stdout.strip() or r.stderr.strip())
        ok = ok and r.returncode == 0

    print("self_check:", "PASS" if ok else "FAIL")
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
