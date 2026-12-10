"""Reading 15 deterministic pipeline CLI.

Examples
--------
python r15_pipeline.py init --input input --output output
python r15_pipeline.py build --input input --output output --candidates output/candidate_graph.json
python r15_pipeline.py query --input input --output output
python r15_pipeline.py check --input input --output output
python r15_pipeline.py all --input input --output output --candidates output/candidate_graph.json

Every command is idempotent and writes a real artifact.  ``init`` writes an
early partial result.json immediately, so a long model turn cannot leave only a
plan behind.
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path
from typing import Any

from r15_common import (
    SCHEMA_RUN,
    PipelineError,
    now_utc,
    read_json,
    relpath_inside,
    sha256_file,
    write_json_atomic,
)
from r15_index import build_index
from r15_candidates import build_graph_from_candidates
from r15_query import default_query_spec, run_queries
from r15_result import build_result, write_result
from r15_chained import write_upstream_suggestions


def _input_hashes(input_dir: Path) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for path in sorted(Path(input_dir).rglob("*")):
        if path.is_file():
            out[str(path.relative_to(input_dir)).replace("\\", "/")] = {
                "sha256": sha256_file(path),
                "bytes": path.stat().st_size,
            }
    return out


def _artifact_hashes(output_dir: Path) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for name in (
        "evidence_index.json",
        "graph.json",
        "candidate_validation.json",
        "query_results.json",
        "candidate_suggestions.json",
        "result.json",
        "final_check.json",
    ):
        path = Path(output_dir) / name
        if path.is_file():
            out[name] = {"sha256": sha256_file(path), "bytes": path.stat().st_size}
    return out


def _load_manifest(output_dir: Path) -> dict[str, Any] | None:
    path = Path(output_dir) / "run_manifest.json"
    if not path.is_file():
        return None
    try:
        return read_json(path)
    except PipelineError:
        return None


def _manifest(input_dir: Path, output_dir: Path, case_id: str, mode: str) -> dict[str, Any]:
    manifest = _load_manifest(output_dir)
    if manifest is None:
        manifest = {
            "schema": SCHEMA_RUN,
            "case_id": case_id,
            "mode": mode,
            "created_at": now_utc(),
            "input_dir": str(input_dir),
            "output_dir": str(output_dir),
            "input_hashes_initial": _input_hashes(input_dir),
            "stage_status": {},
            "stage_timestamps": {},
            "change_records": [],
            "artifacts": {},
        }
    manifest["updated_at"] = now_utc()
    manifest["mode"] = mode
    manifest["input_hashes"] = _input_hashes(input_dir)
    manifest["input_unchanged"] = manifest.get("input_hashes_initial") == manifest["input_hashes"]
    manifest["artifacts"] = _artifact_hashes(output_dir)
    return manifest


def _record(
    manifest: dict[str, Any],
    stage: str,
    action: str,
    status: str,
    detail: Any = None,
    fallback: str | None = None,
) -> None:
    record = {
        "record_id": f"{stage}-{len(manifest['change_records']) + 1:03d}",
        "timestamp": now_utc(),
        "stage": stage,
        "action": action,
        "status": status,
    }
    if detail is not None:
        record["detail"] = detail
    if fallback:
        record["fallback"] = fallback
    manifest["change_records"].append(record)
    manifest.setdefault("stage_status", {})[stage] = status
    manifest.setdefault("stage_timestamps", {})[stage] = record["timestamp"]


def _save_manifest(output_dir: Path, manifest: dict[str, Any]) -> None:
    manifest["updated_at"] = now_utc()
    manifest["artifacts"] = _artifact_hashes(output_dir)
    write_json_atomic(Path(output_dir) / "run_manifest.json", manifest)


def _read_optional(output_dir: Path, name: str) -> Any:
    path = Path(output_dir) / name
    if not path.is_file():
        return None
    return read_json(path)


def _assemble_result(input_dir: Path, output_dir: Path, manifest: dict[str, Any]) -> dict[str, Any]:
    index = read_json(Path(output_dir) / "evidence_index.json")
    graph = _read_optional(output_dir, "graph.json")
    validation = _read_optional(output_dir, "candidate_validation.json")
    query_results = _read_optional(output_dir, "query_results.json")
    check = _read_optional(output_dir, "final_check.json")
    result = build_result(input_dir, index, graph, query_results, validation, check, manifest)
    write_result(output_dir, result)
    manifest["result_status"] = result["status"]
    return result


def _ensure_index(input_dir: Path, output_dir: Path, manifest: dict[str, Any]) -> dict[str, Any]:
    path = Path(output_dir) / "evidence_index.json"
    if path.is_file():
        index = read_json(path)
        # Rebuild and require stable paragraph identity; if it changed, record
        # the fallback and use the fresh index instead of trusting stale data.
        fresh = build_index(input_dir)
        stable = [(p["source_id"], p["paragraph_id"], p["raw_sha256"]) for p in index.get("paragraphs", [])] == [
            (p["source_id"], p["paragraph_id"], p["raw_sha256"]) for p in fresh.get("paragraphs", [])
        ]
        if not stable:
            write_json_atomic(path, fresh)
            _record(manifest, "init", "rebuilt_stale_index", "warn", {"reason": "paragraph_identity_changed"})
            return fresh
        return index
    index = build_index(input_dir)
    write_json_atomic(path, index)
    return index


def cmd_init(args: argparse.Namespace) -> int:
    input_dir = Path(args.input).resolve()
    output_dir = Path(args.output).resolve()
    if not input_dir.is_dir():
        raise PipelineError(f"input directory not found: {input_dir}")
    if output_dir == input_dir:
        raise PipelineError("output directory must differ from input directory")
    output_dir.mkdir(parents=True, exist_ok=True)
    case = read_json(input_dir / "case.json")
    mode = args.mode
    manifest = _manifest(input_dir, output_dir, case["case_id"], mode)
    index = build_index(input_dir)
    write_json_atomic(output_dir / "evidence_index.json", index)
    _record(manifest, "init", "built_evidence_index", index["status"], {"counts": index["counts"], "errors": index["errors"]})
    if mode == "chained":
        if not args.upstream:
            raise PipelineError("chained mode requires --upstream")
        suggestions = write_upstream_suggestions(Path(args.upstream), index, output_dir)
        _record(
            manifest,
            "init",
            "consumed_chained_upstream_hints",
            "ok",
            {"files": suggestions.get("consumed_files"), "suggestion_count": len(suggestions.get("suggestions", []))},
        )
    elif args.upstream:
        _record(manifest, "init", "ignored_upstream_in_official_mode", "ok", {"upstream": args.upstream})
    _assemble_result(input_dir, output_dir, manifest)
    _save_manifest(output_dir, manifest)
    print(
        f"init ok: {index['counts']['documents']} documents, {index['counts']['paragraphs']} paragraphs, "
        f"index_status={index['status']}, early_partial_result_written"
    )
    return 0 if index["status"] != "fail" else 2


def cmd_build(args: argparse.Namespace) -> int:
    input_dir = Path(args.input).resolve()
    output_dir = Path(args.output).resolve()
    case = read_json(input_dir / "case.json")
    manifest = _manifest(input_dir, output_dir, case["case_id"], args.mode)
    index = _ensure_index(input_dir, output_dir, manifest)
    candidates_path = Path(args.candidates)
    if not candidates_path.is_file():
        raise PipelineError(f"candidate file not found: {candidates_path}")
    candidates = read_json(candidates_path)
    graph, validation = build_graph_from_candidates(index, candidates)
    write_json_atomic(output_dir / "graph.json", graph)
    write_json_atomic(output_dir / "candidate_validation.json", validation)
    _record(
        manifest,
        "build",
        "validated_candidates_and_built_formal_graph",
        "ok" if graph["counts"]["nodes"] else "warn",
        {
            "candidate_file": str(candidates_path),
            "candidate_file_sha256": sha256_file(candidates_path),
            "input_candidate_counts": validation["input_candidate_counts"],
            "quarantined": validation["quarantined_counts"],
            "graph_counts": graph["counts"],
            "graph_content_hash": graph["content_hash"],
        },
        fallback=None if graph["counts"]["nodes"] else "empty_formal_graph_after_validation",
    )
    _assemble_result(input_dir, output_dir, manifest)
    _save_manifest(output_dir, manifest)
    print(
        f"build ok: nodes={graph['counts']['nodes']} edges={graph['counts']['edges']} "
        f"alignments={graph['counts']['alignments']} conflicts={graph['counts']['conflicts']} "
        f"quarantined={sum(validation['quarantined_counts'].values())}"
    )
    return 0


def cmd_query(args: argparse.Namespace) -> int:
    input_dir = Path(args.input).resolve()
    output_dir = Path(args.output).resolve()
    case = read_json(input_dir / "case.json")
    manifest = _manifest(input_dir, output_dir, case["case_id"], args.mode)
    graph = _read_optional(output_dir, "graph.json")
    if graph is None:
        raise PipelineError("graph.json not found; run build first")
    spec = read_json(Path(args.spec)) if args.spec else default_query_spec(graph.get("case_id"))
    query_results = run_queries(graph, spec)
    write_json_atomic(output_dir / "query_results.json", query_results)
    _record(
        manifest,
        "query",
        "executed_queries_against_formal_graph",
        "ok",
        {
            "query_count": query_results["query_count"],
            "status_counts": query_results["status_counts"],
            "summary": query_results["summary"],
            "graph_content_hash": query_results["graph_content_hash"],
        },
    )
    _assemble_result(input_dir, output_dir, manifest)
    _save_manifest(output_dir, manifest)
    print(
        f"query ok: count={query_results['query_count']} statuses={query_results['status_counts']} "
        f"subgraph_nodes={query_results['summary']['total_subgraph_nodes']} "
        f"subgraph_edges={query_results['summary']['total_subgraph_edges']} "
        f"evidence_locators={query_results['summary']['total_evidence_locators']}"
    )
    return 0


def cmd_result(args: argparse.Namespace) -> int:
    input_dir = Path(args.input).resolve()
    output_dir = Path(args.output).resolve()
    case = read_json(input_dir / "case.json")
    manifest = _manifest(input_dir, output_dir, case["case_id"], args.mode)
    _record(manifest, "result", "reassembled_result_from_artifacts", "ok")
    result = _assemble_result(input_dir, output_dir, manifest)
    _save_manifest(output_dir, manifest)
    print(f"result ok: status={result['status']} sources={len(result['sources'])} uncertainty={len(result['uncertainty'])}")
    return 0


def cmd_check(args: argparse.Namespace) -> int:
    from r15_check import run_check

    input_dir = Path(args.input).resolve()
    output_dir = Path(args.output).resolve()
    case = read_json(input_dir / "case.json")
    manifest = _manifest(input_dir, output_dir, case["case_id"], args.mode)
    report = run_check(input_dir, output_dir)
    _record(
        manifest,
        "check",
        "ran_deterministic_final_gate",
        "ok" if report["passed"] else "fail",
        {
            "failure_count": report["failure_count"],
            "check_count": report["check_count"],
            "query_rerun_all_match": (report.get("query_rerun") or {}).get("all_match"),
            "graph_content_hash": report.get("graph_content_hash"),
        },
    )
    _assemble_result(input_dir, output_dir, manifest)
    _save_manifest(output_dir, manifest)
    print(
        f"check {'PASS' if report['passed'] else 'FAIL'}: checks={report['check_count']} "
        f"failures={report['failure_count']} query_rerun={((report.get('query_rerun') or {}).get('all_match'))}"
    )
    for failure in report["failures"][:10]:
        print(f"  - {failure.get('code')}: {str(failure.get('detail'))[:300]}")
    return 0 if report["passed"] else 1


def cmd_all(args: argparse.Namespace) -> int:
    input_dir = Path(args.input).resolve()
    output_dir = Path(args.output).resolve()
    rc = cmd_init(args)
    if rc not in (0, 2):
        return rc
    if args.candidates:
        rc = cmd_build(args)
        if rc != 0:
            return rc
    else:
        case = read_json(input_dir / "case.json")
        manifest = _manifest(input_dir, output_dir, case["case_id"], args.mode)
        _record(
            manifest,
            "build",
            "no_candidate_file_supplied",
            "warn",
            fallback="skip_build_and_keep_empty_graph_source_index_only",
        )
        _assemble_result(input_dir, output_dir, manifest)
        _save_manifest(output_dir, manifest)
    rc = cmd_query(args)
    if rc != 0:
        return rc
    return cmd_check(args)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Reading 15 evidence-constrained graph pipeline")
    sub = parser.add_subparsers(dest="command", required=True)
    for name in ("init", "build", "query", "result", "check", "all"):
        p = sub.add_parser(name)
        p.add_argument("--input", required=True, help="case input directory")
        p.add_argument("--output", required=True, help="artifact output directory")
        p.add_argument("--mode", choices=["official", "chained"], default="official")
        p.add_argument("--upstream", help="explicit chained upstream directory; rejected in official mode")
        if name in ("build", "all"):
            p.add_argument("--candidates", help="LLM candidate_graph.json")
        if name in ("query", "all"):
            p.add_argument("--spec", help="optional query spec JSON; defaults to built-in official+typical set")
    args = parser.parse_args(argv)
    if args.mode == "official" and getattr(args, "upstream", None):
        parser.error("--upstream is only allowed with --mode chained")
    try:
        handlers = {
            "init": cmd_init,
            "build": cmd_build,
            "query": cmd_query,
            "result": cmd_result,
            "check": cmd_check,
            "all": cmd_all,
        }
        return handlers[args.command](args)
    except PipelineError as exc:
        print(f"pipeline error: {exc}", file=sys.stderr)
        return 3


if __name__ == "__main__":
    raise SystemExit(main())
