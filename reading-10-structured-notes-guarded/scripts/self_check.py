"""Environment and artifact self-check. No model calls, no network.

Prints the interpreter, the dependency set, the behaviour to expect from what is installed, and
(with --input/--output) reruns the Skill's own deterministic gate.
Exit codes: 0 ok, 2 environment problem, 1 requested gate failed.
"""
from __future__ import annotations

import argparse
import hashlib
import importlib
import importlib.metadata as md
import subprocess
import sys
import tempfile
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parent
SKILL_DIR = SCRIPTS.parent

DEPENDENCIES = {"fitz": "PyMuPDF", "lxml": "lxml", "jsonschema": "jsonschema"}


def version_of(label: str) -> str:
    try:
        return md.version(label)
    except Exception:
        return "version unknown"


def report_dependencies() -> list[str]:
    gaps: list[str] = []
    for module, label in DEPENDENCIES.items():
        try:
            importlib.import_module(module)
            print(f"  {label:<24} ok ({version_of(label)})")
        except Exception:
            gaps.append(module)
            print(f"  {label:<24} MISSING")
    return gaps


def imports_ok() -> bool:
    ok = True
    sys.path.insert(0, str(SCRIPTS))
    for path in sorted(SCRIPTS.glob("*.py")):
        if path.name == "self_check.py":
            continue
        try:
            importlib.import_module(path.stem)
        except Exception as exc:  # noqa: BLE001
            ok = False
            print(f"  import {path.name}: FAILED ({type(exc).__name__}: {exc})")
    return ok


def _safe(text: str) -> str:
    """Make text printable on any console encoding without raising."""
    stream = getattr(sys.stdout, "encoding", None) or "utf-8"
    try:
        text.encode(stream)
        return text
    except (UnicodeEncodeError, LookupError):
        return text.encode(stream, "replace").decode(stream, "replace")


def run_gate(command: list[str]) -> int:
    print("  $", " ".join(command))
    proc = subprocess.run(command, capture_output=True, text=True, encoding="utf-8", errors="replace")
    for line in (proc.stdout or "").strip().splitlines()[-6:]:
        print("   ", _safe(line))
    if proc.returncode != 0 and (proc.stderr or "").strip():
        # Guardrail (Windows GBK console): child output uses errors="replace" and may
        # contain U+FFFD, which a GBK console cannot encode. Printing it raw crashed
        # self_check exactly on the gate-FAILURE path, masking the real gate result.
        print("    stderr:", [_safe(line) for line in (proc.stderr or "").strip().splitlines()[-3:]])
    return proc.returncode


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Skill self-check")
    parser.add_argument("--input", help="case input directory")
    parser.add_argument("--output", help="output directory to validate")
    parser.add_argument("--canonical", help="canonical-document.json (default: <output>/canonical-document.json)")
    args = parser.parse_args(argv)

    print(f"python           {sys.version.split()[0]} ({sys.executable})")
    print(f"platform         {sys.platform}")
    print(f"skill dir        {SKILL_DIR}")
    skill_md = SKILL_DIR / "SKILL.md"
    if not skill_md.is_file():
        print("SKILL.md         MISSING")
        return 2
    print(f"SKILL.md sha256  {hashlib.sha256(skill_md.read_bytes()).hexdigest()}")

    print("dependencies")
    gaps = report_dependencies()
    print("imports")
    if not imports_ok():
        print("one or more scripts failed to import")
        return 2
    print("  all scripts imported")
    print(f"behaviour        {behaviour(gaps)}")

    if args.input or args.output:
        if not (args.input and args.output):
            print("pass both --input and --output to rerun the gate")
            return 2
        inp, out = Path(args.input).resolve(), Path(args.output).resolve()
        if not inp.is_dir() or not out.is_dir():
            print("input or output directory not found")
            return 2
        print("deterministic gate")
        return 0 if run_gate(gate_command(sys.executable, inp, out, args.canonical)) == 0 else 1

    print("gate             skipped (pass --input and --output to rerun it)")
    return 0


def behaviour(gaps):
    notes: list[str] = []
    if "fitz" in gaps:
        notes.append("PDF input unavailable (no PyMuPDF)")
    if "lxml" in gaps:
        notes.append("JATS input unavailable (no lxml)")
    if "jsonschema" in gaps:
        notes.append("schema validation will be recorded as skipped")
    return "; ".join(notes) if notes else "PDF and JATS adapters ready";


def gate_command(py: str, inp: Path, out: Path, canonical: str | None) -> list[str]:
    return [
        py, str(SCRIPTS / "r10_gate.py"), "--case-dir", str(inp),
        "--canonical", canonical or str(out / "canonical-document.json"),
        "--structured-notes", str(out / "structured-notes.json"),
        "--result", str(out / "result.json"),
        "--out", str(Path(tempfile.mkdtemp(prefix="r10-gate-")) / "gate-report.json"),
    ]


if __name__ == "__main__":
    raise SystemExit(main())
