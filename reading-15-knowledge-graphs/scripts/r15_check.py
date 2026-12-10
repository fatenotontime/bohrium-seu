"""Step 6: deterministic final gate.

The checker re-derives the paragraph index, re-validates every formal node,
edge, alignment and conflict against the original text, re-runs every query and
compares stable signatures, and verifies the result.json contract.  It does not
prove scientific truth; it proves that the artifacts are internally consistent
and evidence-backed.
"""
from __future__ import annotations

from collections import defaultdict
from pathlib import Path
from typing import Any

from r15_candidates import graph_content_hash, _validate_locator
from r15_common import (
    SCHEMA_CHECK,
    SCHEMA_GRAPH,
    SCHEMA_INDEX,
    SCHEMA_QUERY_RESULTS,
    SCHEMA_RESULT,
    canonical_json,
    now_utc,
    read_json,
    sha256_file,
    write_json_atomic,
)
from r15_index import build_index, index_document_ids, index_paragraph_map
from r15_query import verify_query_rerun
from r15_vocab import (
    ALIGNMENT_DECISIONS,
    ASSERTION_ORIGINS,
    CONDITION_RELATIONS,
    CONFLICT_KINDS,
    DIRECTIONS,
    MATCH_BASES,
    QUERY_STATUSES,
    validate_edge_type,
)


class Checker:
    def __init__(self) -> None:
        self.failures: list[dict[str, Any]] = []
        self.checks: list[dict[str, Any]] = []

    def check(self, code: str, passed: bool, detail: Any = None) -> bool:
        entry = {"code": code, "passed": bool(passed)}
        if detail is not None:
            entry["detail"] = detail
        self.checks.append(entry)
        if not passed:
            self.failures.append(entry)
        return bool(passed)

    def fail(self, code: str, detail: Any) -> None:
        self.check(code, False, detail)


def _final_merge_components(graph: dict[str, Any]) -> dict[str, set[str]]:
    nodes = {n["id"]: n for n in graph.get("nodes", [])}
    parent = {nid: nid for nid in nodes}

    def find(x: str) -> str:
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    for align in graph.get("alignments", []):
        if align.get("decision") != "merge":
            continue
        left, right = align.get("left_node_id"), align.get("right_node_id")
        if left in parent and right in parent:
            parent[find(right)] = find(left)
    comps: dict[str, set[str]] = defaultdict(set)
    for nid in nodes:
        comps[find(nid)].add(nid)
    return comps


def run_check(input_dir: Path, output_dir: Path) -> dict[str, Any]:
    input_dir = Path(input_dir).resolve()
    output_dir = Path(output_dir).resolve()
    checker = Checker()
    artifacts: dict[str, Any] = {}

    def load(name: str, schema: str | None = None) -> Any:
        path = output_dir / name
        if not checker.check(f"artifact_exists:{name}", path.is_file(), str(path)):
            return None
        try:
            value = read_json(path)
        except Exception as exc:  # noqa: BLE001 - report as a check failure
            checker.fail(f"artifact_parse:{name}", str(exc))
            return None
        artifacts[name] = value
        if schema and isinstance(value, dict):
            checker.check(f"artifact_schema:{name}", value.get("schema") == schema, value.get("schema"))
        return value

    case = read_json(input_dir / "case.json")
    index = load("evidence_index.json", SCHEMA_INDEX)
    graph = load("graph.json", SCHEMA_GRAPH)
    query_results = load("query_results.json", SCHEMA_QUERY_RESULTS)
    result = load("result.json", SCHEMA_RESULT)
    load("candidate_validation.json", "r15-candidate-validation/v0.1")
    load("run_manifest.json", "r15-run-manifest/v0.1")

    if index is None or graph is None or query_results is None or result is None:
        return _finish(checker, output_dir, graph, query_results)

    # ---- index -----------------------------------------------------------
    checker.check("index_case_id", index.get("case_id") == case.get("case_id"))
    rebuilt = build_index(input_dir)
    checker.check("index_rebuild_case_id", rebuilt.get("case_id") == index.get("case_id"))
    checker.check(
        "index_paragraph_multiset_stable",
        [(p["source_id"], p["paragraph_id"], p["raw_sha256"]) for p in rebuilt.get("paragraphs", [])]
        == [(p["source_id"], p["paragraph_id"], p["raw_sha256"]) for p in index.get("paragraphs", [])],
        {"indexed": index.get("counts", {}).get("paragraphs"), "rebuilt": rebuilt.get("counts", {}).get("paragraphs")},
    )
    for sid, doc in (index.get("documents") or {}).items():
        material_file = doc.get("material_file")
        if not material_file:
            checker.fail("index_material_file_missing", sid)
            continue
        path = input_dir / material_file
        if not path.is_file():
            checker.fail("index_material_file_not_found", {"source_id": sid, "file": material_file})
            continue
        actual = sha256_file(path)
        checker.check(
            "index_material_file_hash_unchanged",
            actual == doc.get("material_file_sha256"),
            {"source_id": sid, "expected": doc.get("material_file_sha256"), "actual": actual},
        )
    checker.check(
        "index_independent_dois",
        bool(index.get("checks", {}).get("independent_dois")),
        index.get("checks", {}).get("independent_dois"),
    )
    checker.check(
        "index_no_metadata_cross_contamination",
        not index.get("checks", {}).get("metadata_cross_contamination"),
        index.get("checks", {}).get("metadata_cross_contamination"),
    )
    checker.check(
        "index_no_duplicate_paragraph_ids",
        not index.get("checks", {}).get("duplicate_paragraph_ids"),
    )
    checker.check(
        "index_no_missing_paragraph_ids",
        not index.get("checks", {}).get("missing_paragraph_ids"),
    )

    para_map = index_paragraph_map(index)
    document_ids = set(index_document_ids(index))
    nodes = {n["id"]: n for n in graph.get("nodes", [])}
    edges = {e["id"]: e for e in graph.get("edges", [])}
    alignments = {a["candidate_id"]: a for a in graph.get("alignments", [])}
    conflicts = {c["candidate_id"]: c for c in graph.get("conflicts", [])}

    # ---- graph identity and nodes ---------------------------------------
    checker.check("graph_case_id", graph.get("case_id") == case.get("case_id"))
    stored_hash = graph.get("content_hash")
    recomputed = graph_content_hash(graph)
    checker.check("graph_content_hash", stored_hash == recomputed, {"stored": stored_hash, "recomputed": recomputed})

    locator_failures: list[dict[str, Any]] = []
    for node in graph.get("nodes", []):
        mentions = node.get("mentions") or []
        if checker.check(f"node_has_mentions:{node['id']}", bool(mentions)):
            source_ids = {m.get("source_id") for m in mentions}
            if node.get("merge"):
                checker.check(
                    f"merged_node_multi_source:{node['id']}",
                    len(source_ids) >= 2 and len(source_ids) == len(node.get("source_ids", [])),
                    sorted(source_ids),
                )
            else:
                checker.check(
                    f"node_single_source:{node['id']}",
                    len(source_ids) == 1 and source_ids == set(node.get("source_ids", [])),
                    sorted(source_ids),
                )
        for mention in mentions:
            loc, problem = _validate_locator(mention, para_map, document_ids)
            if problem:
                locator_failures.append({"owner": node["id"], "reason": problem, "locator": mention})
    checker.check("all_node_mentions_revalidate", not locator_failures, locator_failures[:20])

    # ---- formal nodes must not be quarantined candidates ---------------
    quarantined_node_ids = {
        e.get("candidate", {}).get("candidate_id")
        for e in (graph.get("quarantine", {}) or {}).get("nodes", [])
    }
    formal_member_ids = {cid for n in graph.get("nodes", []) for cid in n.get("member_candidate_ids", [])}
    leaked = sorted(quarantined_node_ids & formal_member_ids)
    checker.check("no_quarantined_node_in_formal_graph", not leaked, leaked)
    quarantine = graph.get("quarantine", {}) or {}
    quarantined_edge_ids = {e.get("candidate", {}).get("candidate_id") for e in quarantine.get("edges", [])}
    formal_edge_ids = {e.get("candidate_id") for e in graph.get("edges", [])}
    leaked_edges = sorted(quarantined_edge_ids & formal_edge_ids)
    checker.check("no_quarantined_edge_in_formal_graph", not leaked_edges, leaked_edges)
    quarantined_alignment_ids = {
        e.get("candidate", {}).get("candidate_id") for e in quarantine.get("alignments", [])
    }
    formal_alignment_ids = {a.get("candidate_id") for a in graph.get("alignments", [])}
    leaked_alignments = sorted(quarantined_alignment_ids & formal_alignment_ids)
    checker.check("no_quarantined_alignment_in_formal_graph", not leaked_alignments, leaked_alignments)

    # ---- merge integrity -------------------------------------------------
    merge_problems: list[dict[str, Any]] = []
    for root, members in _final_merge_components(graph).items():
        per_source: dict[str, int] = defaultdict(int)
        for nid in members:
            for sid in nodes[nid].get("source_ids", []):
                per_source[sid] += 1
        if any(count > 1 for count in per_source.values()):
            merge_problems.append({"component": sorted(members), "per_source": dict(per_source)})
    checker.check("merge_component_one_node_per_paper", not merge_problems, merge_problems[:10])
    for align in graph.get("alignments", []):
        checker.check(
            f"alignment_refs_exist:{align['candidate_id']}",
            align.get("left_node_id") in nodes and align.get("right_node_id") in nodes,
        )

    # ---- edges -----------------------------------------------------------
    edge_failures: list[dict[str, Any]] = []
    for edge in graph.get("edges", []):
        subject, obj = nodes.get(edge.get("subject")), nodes.get(edge.get("object"))
        if not subject or not obj:
            edge_failures.append({"edge": edge.get("id"), "reason": "missing_endpoint"})
            continue
        ok, why = validate_edge_type(edge.get("type"), subject["type"], obj["type"])
        if not ok:
            edge_failures.append({"edge": edge.get("id"), "reason": why})
        if edge.get("direction") not in DIRECTIONS:
            edge_failures.append({"edge": edge.get("id"), "reason": "bad_direction"})
        if edge.get("assertion_origin") not in ASSERTION_ORIGINS:
            edge_failures.append({"edge": edge.get("id"), "reason": "bad_assertion_origin"})
        evidence = edge.get("evidence") or []
        if not evidence:
            edge_failures.append({"edge": edge.get("id"), "reason": "no_evidence"})
        for ev in evidence:
            _, problem = _validate_locator(ev, para_map, document_ids)
            if problem:
                edge_failures.append({"edge": edge.get("id"), "reason": problem, "locator": ev})
        if evidence:
            # Per-endpoint provenance, matching r15_candidates: every endpoint
            # must be represented by at least one evidence source; a merged
            # node does not force evidence from all of its papers.
            have = {ev.get("source_id") for ev in evidence}
            for endpoint in (subject, obj):
                if not (have & set(endpoint.get("source_ids", []))):
                    edge_failures.append({"edge": edge.get("id"), "reason": "evidence_missing_required_paper"})
                    break
    checker.check("all_edges_valid", not edge_failures, edge_failures[:20])

    # ---- alignments ------------------------------------------------------
    align_failures: list[dict[str, Any]] = []
    for align in graph.get("alignments", []):
        if align.get("decision") not in ALIGNMENT_DECISIONS:
            align_failures.append({"alignment": align.get("candidate_id"), "reason": "bad_decision"})
        if align.get("condition_relation") not in CONDITION_RELATIONS:
            align_failures.append({"alignment": align.get("candidate_id"), "reason": "bad_condition_relation"})
        if not set(align.get("match_basis", [])) <= MATCH_BASES:
            align_failures.append({"alignment": align.get("candidate_id"), "reason": "bad_match_basis"})
        if not str(align.get("reason") or "").strip():
            align_failures.append({"alignment": align.get("candidate_id"), "reason": "missing_reason"})
        left, right = nodes.get(align.get("left_node_id")), nodes.get(align.get("right_node_id"))
        if not left or not right:
            align_failures.append({"alignment": align.get("candidate_id"), "reason": "missing_node"})
            continue
        if align.get("decision") == "merge":
            if left["type"] != right["type"]:
                align_failures.append({"alignment": align.get("candidate_id"), "reason": "merge_type_mismatch"})
            if left["type"] == "Condition":
                align_failures.append({"alignment": align.get("candidate_id"), "reason": "condition_merge_forbidden"})
            if align.get("condition_relation") == "different":
                align_failures.append({"alignment": align.get("candidate_id"), "reason": "merge_with_different_conditions"})
            if left["type"] in {"Material", "Polymorph", "Sample", "ModelInstance", "Dataset", "Measurement"}:
                if align.get("instance_identity") is not True:
                    align_failures.append({"alignment": align.get("candidate_id"), "reason": "instance_identity_not_true"})
    checker.check("all_alignments_valid", not align_failures, align_failures[:20])

    # ---- conflicts -------------------------------------------------------
    conflict_failures: list[dict[str, Any]] = []
    for conflict in graph.get("conflicts", []):
        if conflict.get("kind") not in CONFLICT_KINDS:
            conflict_failures.append({"conflict": conflict.get("candidate_id"), "reason": "bad_kind"})
        if conflict.get("left") not in nodes or conflict.get("right") not in nodes:
            conflict_failures.append({"conflict": conflict.get("candidate_id"), "reason": "missing_node"})
        if conflict.get("kind") == "genuine_conflict" and conflict.get("condition_relation") != "same":
            conflict_failures.append({"conflict": conflict.get("candidate_id"), "reason": "genuine_conflict_needs_same_condition"})
        if conflict.get("kind") == "scope_difference" and conflict.get("condition_relation") != "different":
            conflict_failures.append({"conflict": conflict.get("candidate_id"), "reason": "scope_difference_needs_different_condition"})
        for ev in conflict.get("evidence", []):
            _, problem = _validate_locator(ev, para_map, document_ids)
            if problem:
                conflict_failures.append({"conflict": conflict.get("candidate_id"), "reason": problem})
        if conflict.get("kind") == "not_reported":
            if not conflict.get("absence_evidence"):
                conflict_failures.append({"conflict": conflict.get("candidate_id"), "reason": "not_reported_without_absence_evidence"})
            for probe in conflict.get("absence_evidence", []):
                rec = para_map.get((probe.get("source_id"), probe.get("paragraph_id")))
                if rec is None:
                    conflict_failures.append({"conflict": conflict.get("candidate_id"), "reason": "absence_locator_missing"})
                    continue
                found = [t for t in probe.get("terms", []) if str(t).casefold() in rec["normalized_text"].casefold()]
                if found:
                    conflict_failures.append({"conflict": conflict.get("candidate_id"), "reason": "absence_term_present", "terms": found})
    checker.check("all_conflicts_valid", not conflict_failures, conflict_failures[:20])

    # ---- query results ---------------------------------------------------
    checker.check("query_case_id", query_results.get("case_id") == case.get("case_id"))
    checker.check("query_count_at_least_3", int(query_results.get("query_count", 0)) >= 3, query_results.get("query_count"))
    checker.check(
        "query_count_matches_array",
        query_results.get("query_count") == len(query_results.get("queries", [])),
    )
    query_failures: list[dict[str, Any]] = []
    for query in query_results.get("queries", []):
        qid = query.get("query_id")
        if not query.get("executed"):
            query_failures.append({"query": qid, "reason": "not_executed"})
        if query.get("status") not in QUERY_STATUSES:
            query_failures.append({"query": qid, "reason": "bad_status"})
        subgraph = query.get("subgraph", {})
        for nid in subgraph.get("nodes", []):
            if nid not in nodes:
                query_failures.append({"query": qid, "reason": f"unknown_subgraph_node:{nid}"})
        for eid in subgraph.get("edges", []):
            if eid not in edges:
                query_failures.append({"query": qid, "reason": f"unknown_subgraph_edge:{eid}"})
        for ev in query.get("evidence_chain", []):
            _, problem = _validate_locator(ev, para_map, document_ids)
            if problem:
                query_failures.append({"query": qid, "reason": f"bad_evidence:{problem}"})
    checker.check("all_query_results_valid", not query_failures, query_failures[:20])
    rerun = verify_query_rerun(graph, query_results)
    checker.check("query_rerun_graph_hash", rerun.get("graph_hash_match"), rerun.get("stored_graph_content_hash"))
    checker.check("query_rerun_signatures", rerun.get("all_match"), [c for c in rerun.get("checks", []) if not c.get("match")])

    # ---- result.json contract -------------------------------------------
    output_contract = case.get("output_contract", {})
    checker.check("result_case_id", result.get("case_id") == case.get("case_id"))
    missing = [key for key in output_contract if key not in result]
    checker.check("result_contract_keys_present", not missing, missing)
    checker.check(
        "result_status_enum",
        result.get("status") in {"success", "partial", "failed", "unable_to_determine"},
        result.get("status"),
    )
    checker.check("result_sources_array", isinstance(result.get("sources"), list) and bool(result.get("sources")))
    checker.check("result_uncertainty_array", isinstance(result.get("uncertainty"), list))
    checker.check("result_change_records_array", isinstance(result.get("change_records"), list) and bool(result.get("change_records")))
    result_sources = {s.get("source_id") for s in result.get("sources", []) if isinstance(s, dict)}
    checker.check("result_sources_match_input", result_sources == document_ids, sorted(result_sources))
    result_graph = (result.get("result") or {}).get("graph") or {}
    checker.check(
        "result_embeds_same_graph",
        result_graph.get("content_hash") == graph.get("content_hash"),
        {"result": result_graph.get("content_hash"), "artifact": graph.get("content_hash")},
    )
    result_queries = (result.get("result") or {}).get("queries") or {}
    checker.check(
        "result_embeds_same_queries",
        result_queries.get("query_count") == query_results.get("query_count")
        and [q.get("result_signature") for q in result_queries.get("queries", [])]
        == [q.get("result_signature") for q in query_results.get("queries", [])],
    )
    status = result.get("status")
    if status == "success":
        checker.check("success_requires_nodes", graph.get("counts", {}).get("nodes", 0) > 0)
        checker.check("success_requires_edges", graph.get("counts", {}).get("edges", 0) > 0)
        checker.check("success_requires_queries", query_results.get("query_count", 0) >= 3)
    elif status == "failed":
        checker.check("failed_status_explained", index.get("status") == "fail" or bool(result.get("uncertainty")))
    else:
        checker.check("partial_status_explained", bool(result.get("uncertainty")))

    return _finish(checker, output_dir, graph, query_results, rerun)


def _finish(
    checker: Checker,
    output_dir: Path,
    graph: dict[str, Any] | None,
    query_results: dict[str, Any] | None,
    rerun: dict[str, Any] | None = None,
) -> dict[str, Any]:
    report = {
        "schema": SCHEMA_CHECK,
        "generated_at": now_utc(),
        "passed": not checker.failures,
        "failure_count": len(checker.failures),
        "check_count": len(checker.checks),
        "failures": checker.failures,
        "checks": checker.checks,
        "graph_content_hash": (graph or {}).get("content_hash"),
        "query_count": (query_results or {}).get("query_count", 0),
        "query_rerun": rerun,
        "notes": (
            "Deterministic contract/evidence gate only. It re-checks locators and query signatures; "
            "it does not prove semantic truth or replace human review."
        ),
    }
    write_json_atomic(Path(output_dir) / "final_check.json", report)
    return report
