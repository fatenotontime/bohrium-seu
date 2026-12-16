"""Compile one trusted LaTeX project in a new output directory and retain evidence."""
import argparse
import json
import os
import re
import shutil
import subprocess
from pathlib import Path


DIAGNOSTICS = {
    "engine_error": re.compile(r"^(?:! |error:)|^.+:\d+:\s*(?:LaTeX Error|Undefined control sequence)", re.I),
    "references": re.compile(r"(?:undefined (?:references|citations)|(?:Reference|Citation).+undefined|rerun to get|Please \(re\)run (?:Biber|BibTeX)|multiply defined)", re.I),
    "missing_glyph": re.compile(r"Missing character:", re.I),
    "layout": re.compile(r"Overfull \\[hv]box", re.I),
}
TECTONIC_CACHE_MISSING = "this bundle isn't cached"


def invoke(command, cwd, environment, timeout):
    try:
        process = subprocess.run(
            command, cwd=cwd, env=environment, capture_output=True,
            encoding="utf-8", errors="replace", timeout=timeout, check=False,
        )
        return process.returncode, process.stdout + process.stderr
    except subprocess.TimeoutExpired as error:
        captured = error.stdout or b""
        if isinstance(captured, bytes):
            captured = captured.decode("utf-8", "replace")
        return 124, captured + "\nerror: build step timed out\n"
    except OSError as error:
        return 127, f"error: {error}\n"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("--out", required=True, type=Path, help="A new directory")
    parser.add_argument("--engine", required=True, choices=("pdflatex", "xelatex", "lualatex", "tectonic"))
    parser.add_argument("--bibliography", choices=("bibtex", "biber"))
    parser.add_argument("--require-file", action="append", default=[], type=Path,
                        help="Required nonempty file relative to the main source directory; repeat as needed")
    parser.add_argument("--max-pages", type=int, help="Maximum permitted pages; verified with pdfinfo")
    parser.add_argument("--max-runs", type=int, choices=range(2, 9), default=4)
    parser.add_argument("--timeout", type=int, choices=range(1, 301), default=60, metavar="SECONDS")
    args = parser.parse_args()

    source = args.source.resolve()
    out = args.out.resolve()
    if not source.is_file() or source.suffix.lower() != ".tex":
        parser.error("source must be an existing .tex file")
    if args.engine == "tectonic" and args.bibliography:
        parser.error("Tectonic owns its bibliography subprocesses")
    if args.max_pages is not None and args.max_pages < 1:
        parser.error("--max-pages must be positive")
    required_files = {}
    for relative in args.require_file:
        candidate = (source.parent / relative).resolve()
        if relative.anchor or not candidate.is_relative_to(source.parent):
            parser.error("--require-file must stay inside the main source directory")
        required_files[relative.as_posix()] = candidate
    out.mkdir(parents=True, exist_ok=False)
    env = dict(os.environ, openin_any="p", openout_any="p", max_print_line="1000")
    report = {"source": source.name, "engine": args.engine, "steps": [], "status": "failed"}
    engine = shutil.which(args.engine)
    bibliography = shutil.which(args.bibliography) if args.bibliography else None
    missing_files = [name for name, file in required_files.items() if not file.is_file() or not file.stat().st_size]
    if required_files:
        report["required_files"] = list(required_files)
    if missing_files:
        report["missing_required_files"] = missing_files
    elif not engine or (args.bibliography and not bibliography):
        report.update(status="environment_missing", missing=[name for name, path in (
            (args.engine, engine), (args.bibliography, bibliography)
        ) if name and not path])
    else:
        _, version = invoke([engine, "--version"], source.parent, env, args.timeout)
        report["engine_version"] = version.splitlines()[0] if version.strip() else None
        if args.engine == "tectonic":
            command = [engine, "--untrusted", "--only-cached", "--keep-logs", "--outdir", str(out), "--", source.name]
            max_runs = 1
        else:
            command = [engine, "-no-shell-escape", "-file-line-error", "-interaction=nonstopmode",
                       "-halt-on-error", "-recorder", "-output-directory=" + str(out), "./" + source.name]
            max_runs = args.max_runs

        def step(kind, argv, cwd=source.parent):
            code, log = invoke(argv, cwd, env, args.timeout)
            filename = f"{len(report['steps']) + 1:02d}-{kind}.log"
            (out / filename).write_text(log, encoding="utf-8")
            report["steps"].append({"command": argv, "cwd": str(cwd), "exit_code": code, "log": filename})
            return code, log

        previous_state = None
        code = 0
        final_log = ""
        for index in range(max_runs):
            code, final_log = step("engine", command)
            engine_log = out / f"{source.stem}.log"
            if engine_log.is_file():
                final_log += "\n" + engine_log.read_text(encoding="utf-8", errors="replace")
            if code:
                break
            if index == 0 and bibliography:
                bib_env_path = str(source.parent) + os.pathsep
                env.update(BIBINPUTS=bib_env_path + env.get("BIBINPUTS", ""),
                           BSTINPUTS=bib_env_path + env.get("BSTINPUTS", ""))
                code, bibliography_log = step("bibliography", [bibliography, source.stem], out)
                if code:
                    final_log += "\n" + bibliography_log
                    break
                continue
            state = tuple(
                (str(p.relative_to(out)), p.read_bytes())
                for p in sorted(out.rglob("*"))
                if p.is_file() and p.suffix in {".aux", ".toc", ".out", ".lof", ".lot", ".bbl"}
            )
            if state == previous_state and not re.search(r"Rerun to get", final_log, re.I):
                break
            previous_state = state

        diagnostics = {}
        for kind, pattern in DIAGNOSTICS.items():
            matches = dict.fromkeys(line.strip() for line in final_log.splitlines() if pattern.search(line))
            if matches:
                diagnostics[kind] = list(matches)
        report["final_diagnostics"] = diagnostics
        pdf = out / f"{source.stem}.pdf"
        if not code and pdf.is_file():
            report["pdf"] = pdf.name
            if args.max_pages is not None:
                report["max_pages"] = args.max_pages
                pdfinfo = shutil.which("pdfinfo")
                if pdfinfo:
                    env["LC_ALL"] = "C"
                    page_code, page_log = step("pdfinfo", [pdfinfo, str(pdf)])
                    match = re.search(r"^Pages:\s+([0-9]+)\s*$", page_log, re.MULTILINE)
                    if page_code or not match:
                        diagnostics["page_count"] = ["pdfinfo could not confirm the page count"]
                    else:
                        report["pages"] = int(match[1])
                        if report["pages"] > args.max_pages:
                            diagnostics["page_count"] = [f"{report['pages']} pages exceeds limit {args.max_pages}"]
                else:
                    diagnostics["page_count"] = ["pdfinfo is unavailable; page limit could not be checked"]
            report["status"] = "needs_review" if diagnostics else "compiled"
        elif args.engine == "tectonic" and TECTONIC_CACHE_MISSING in final_log:
            report.update(status="environment_missing", missing=["Tectonic TeX resource bundle"])
    (out / "build.json").write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(report["status"])
    return {"compiled": 0, "needs_review": 2, "failed": 1, "environment_missing": 3}[report["status"]]


if __name__ == "__main__":
    raise SystemExit(main())
