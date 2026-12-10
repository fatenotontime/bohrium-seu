"""Assemble result.json from actual artifacts without inventing fields."""
from __future__ import annotations

from pathlib import Path
from typing import Any

from r15_common import SCHEMA_RESULT, now_utc, read_json, write_json_atomic

VALID_STATUSES = {"success", "partial", "failed", "unable_to_determine"}


def _short(text: str, limit: int = 600) -> str:
    if len(text) <= limit:
        return text
    return text[: limit - 1].rstrip() + "…"


def derive_sources(index: dict[str, Any]) -> list[dict[str, Any]]:
    by_source: dict[str, list[str]] = {}
    for rec in index.get("paragraphs", []):
        by_source.setdefault(rec["source_id"], []).append(rec["paragraph_id"])
    sources = []
    for sid in sorted(index.get("documents", {})):
        doc = index["documents"][sid]
        sources.append(
            {
                "source_id": sid,
                "doi": doc.get("doi"),
                "pmcid": doc.get("pmcid"),
                "title": doc.get("title"),
                "journal": doc.get("journal"),
                "license": doc.get("license"),
                "source_file": doc.get("material_file"),
                "source_file_sha256": doc.get("material_file_sha256"),
                "paragraph_count": doc.get("paragraph_count_actual"),
                "locator_scheme": "source_id+paragraph_id+short_quote",
                "locator_origin": sorted((doc.get("locator_origins") or {}).keys()),
                "paragraph_ids": sorted(by_source.get(sid, [])),
            }
        )
    return sources


def derive_uncertainty(
    index: dict[str, Any],
    graph: dict[str, Any] | None,
    query_results: dict[str, Any] | None,
    validation: dict[str, Any] | None,
    check: dict[str, Any] | None,
) -> list[dict[str, Any]]:
    items: list[dict[str, Any]] = []

    def add(kind: str, detail: Any, **extra: Any) -> None:
        entry = {"kind": kind, "detail": detail}
        entry.update(extra)
        items.append(entry)

    for err in index.get("errors", []):
        add("index_error", err.get("code"), error=err)
    for warn in index.get("warnings", []):
        add("index_warning", warn.get("code"), warning=warn)

    if graph is not None:
        counts = graph.get("counts", {})
        if counts.get("nodes", 0) == 0:
            add("no_formal_nodes", "Candidate graph was absent or every candidate failed validation; queries ran over an empty formal graph.")
        if counts.get("edges", 0) == 0 and counts.get("nodes", 0) > 0:
            add("no_formal_edges", "Formal graph has nodes but no admitted relations; query answers cannot assert relations.")
        quarantine = graph.get("quarantine", {})
        reason_counts: dict[str, int] = {}
        for group in ("nodes", "edges", "alignments", "conflicts"):
            for entry in quarantine.get(group, []):
                for reason in entry.get("reasons", []):
                    reason_counts[reason] = reason_counts.get(reason, 0) + 1
        for reason, count in sorted(reason_counts.items()):
            add("quarantined_candidate", reason, count=count)
        for conflict in graph.get("conflicts", []):
            if conflict.get("kind") in ("genuine_conflict", "measurement_disagreement"):
                add("conflict_retained", conflict.get("candidate_id"), kind_detail=conflict.get("kind"))
        for align in graph.get("alignments", []):
            if align.get("decision") in ("no_merge", "uncertain"):
                add(
                    "alignment_not_merged",
                    align.get("candidate_id"),
                    decision=align.get("decision"),
                    reason=align.get("reason"),
                )

    if query_results is None:
        add("queries_not_run", "No query_results.json yet; result is an early partial state.")
    else:
        if query_results.get("query_count", 0) < 3:
            add("too_few_queries", query_results.get("query_count"))
        for query in query_results.get("queries", []):
            if query.get("status") == "empty":
                add("query_empty_result", query.get("query_id"), requirement=query.get("requirement"))
            if query.get("status") == "conflict":
                add("query_conflict_state", query.get("query_id"), requirement=query.get("requirement"))
            if query.get("status") == "invalid":
                add("query_invalid", query.get("query_id"), error=query.get("error"))
            if query.get("status") == "unexpected_nonempty":
                add("query_probe_unexpected_nonempty", query.get("query_id"))

    if validation is not None:
        for issue in validation.get("issues", []):
            add(
                "candidate_validation_issue",
                issue.get("candidate_id"),
                issue_kind=issue.get("kind"),
                reasons=issue.get("reasons"),
            )

    if check is not None:
        for failure in check.get("failures", []):
            add("final_check_failure", failure.get("code"), failure=failure)

    # Keep the list bounded and deterministic while retaining every distinct
    # reason; repeated validation issues collapse into one entry per detail.
    out: list[dict[str, Any]] = []
    seen: set[str] = set()
    import json

    for item in items:
        key = json.dumps(item, ensure_ascii=False, sort_keys=True)
        if key in seen:
            continue
        seen.add(key)
        out.append(item)
    return out[:200]


def derive_status(
    index: dict[str, Any],
    graph: dict[str, Any] | None,
    query_results: dict[str, Any] | None,
    check: dict[str, Any] | None,
) -> str:
    if index.get("status") == "fail":
        return "failed"
    if graph is None:
        return "partial"
    counts = graph.get("counts", {})
    if counts.get("nodes", 0) == 0:
        return "partial"
    if counts.get("edges", 0) == 0:
        return "partial"
    if query_results is None or query_results.get("query_count", 0) < 3:
        return "partial"
    if any(q.get("status") == "invalid" for q in query_results.get("queries", [])):
        return "partial"
    if any(not q.get("executed") for q in query_results.get("queries", [])):
        return "partial"
    if check is not None and not check.get("passed"):
        return "partial"
    return "success"


def build_result(
    input_dir: Path,
    index: dict[str, Any],
    graph: dict[str, Any] | None,
    query_results: dict[str, Any] | None,
    validation: dict[str, Any] | None,
    check: dict[str, Any] | None,
    run_manifest: dict[str, Any],
) -> dict[str, Any]:
    input_dir = Path(input_dir)
    case = read_json(input_dir / "case.json")
    contract = case.get("output_contract", {})
    task_md = input_dir / "task.md"
    task_text = task_md.read_text(encoding="utf-8", errors="replace") if task_md.is_file() else ""
    status = derive_status(index, graph, query_results, check)
    assert status in VALID_STATUSES
    change_records = run_manifest.get("change_records", [])
    result_obj: dict[str, Any] = {
        "task": _short(task_text, 4000),
        "entry_mode": run_manifest.get("mode", "official"),
        "graph": graph,
        "queries": query_results,
        "index_summary": {
            "schema": index.get("schema"),
            "status": index.get("status"),
            "case_id": index.get("case_id"),
            "documents": {
                sid: {
                    "doi": doc.get("doi"),
                    "title": doc.get("title"),
                    "paragraph_count_actual": doc.get("paragraph_count_actual"),
                    "locator_origins": doc.get("locator_origins"),
                }
                for sid, doc in (index.get("documents") or {}).items()
            },
            "checks": index.get("checks"),
            "counts": index.get("counts"),
        },
        "candidate_validation": validation,
        "counts": {
            "documents": index.get("counts", {}).get("documents"),
            "paragraphs": index.get("counts", {}).get("paragraphs"),
            "nodes": (graph or {}).get("counts", {}).get("nodes", 0),
            "edges": (graph or {}).get("counts", {}).get("edges", 0),
            "mentions": (graph or {}).get("counts", {}).get("mentions", 0),
            "alignments": (graph or {}).get("counts", {}).get("alignments", 0),
            "conflicts": (graph or {}).get("counts", {}).get("conflicts", 0),
            "queries": (query_results or {}).get("query_count", 0),
            "queries_executed": (query_results or {}).get("executed_count", 0),
        },
        "pipeline": {
            "artifacts": {
                "evidence_index": "evidence_index.json",
                "graph": "graph.json" if graph is not None else None,
                "candidate_validation": "candidate_validation.json" if validation is not None else None,
                "query_results": "query_results.json" if query_results is not None else None,
                "final_check": "final_check.json" if check is not None else None,
                "run_manifest": "run_manifest.json",
            },
            "run_manifest_summary": {
                "stages": run_manifest.get("stage_status", {}),
                "input_hashes": run_manifest.get("input_hashes", {}),
                "mode": run_manifest.get("mode"),
            },
        },
    }
    result = {
        "schema": SCHEMA_RESULT,
        "case_id": case["case_id"],
        "result": result_obj,
        "status": status,
        "sources": derive_sources(index),
        "uncertainty": derive_uncertainty(index, graph, query_results, validation, check),
        "change_records": change_records,
        "local_contract_notes": (
            str(contract.get("local_contract_notes", ""))
            + " Actual pipeline: result.graph is the formal evidence graph; result.queries holds script-executed "
            "queries with expressions, subgraphs and locators; every admitted node/edge was checked against "
            "the Step-1 index."
        ).strip(),
        "generated_at": now_utc(),
    }
    # Preserve every contract key even if a future contract adds a key we do not
    # know yet; unknown keys get an explicit unsupported marker rather than a
    # fabricated value.
    for key in contract:
        if key not in result:
            result[key] = {
                "unsupported_contract_key": key,
                "detail": "The local pipeline does not know this key; it is preserved as an explicit gap.",
            }
    return result


def write_result(output_dir: Path, result: dict[str, Any]) -> None:
    write_json_atomic(Path(output_dir) / "result.json", result)
