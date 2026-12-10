"""Step 5: execute declarative queries against the formal graph.

Queries are real Python traversals of ``graph.json``.  A query result records the
literal expression, the subgraph ids, the evidence locators, an honest
empty/conflict status and a stable signature.  The final checker re-runs every
query and compares the signature, so prose-only claims cannot pass as executed
queries.
"""
from __future__ import annotations

from collections import defaultdict, deque
from typing import Any

from r15_common import (
    SCHEMA_QUERIES,
    SCHEMA_QUERY_RESULTS,
    as_str_list,
    canonical_json,
    dedupe_preserving_order,
    now_utc,
    sha256_text,
    signature,
)
from r15_candidates import graph_content_hash
from r15_vocab import MERGEABLE_TYPES, QUERY_STATUSES

DEFAULT_QUERY_SPEC: dict[str, Any] = {
    "schema": SCHEMA_QUERIES,
    "queries": [
        {
            "query_id": "Q1",
            "requirement": "shared_concepts_with_per_paper_differences",
            "operator": "shared_concepts",
            "params": {},
        },
        {
            "query_id": "Q2",
            "requirement": "method_or_material_performance_evidence_chain",
            "operator": "evidence_chain",
            "params": {"seed_node_types": ["Method", "Material"], "max_depth": 2, "max_paths": 25},
        },
        {
            "query_id": "Q3",
            "requirement": "conflicts_and_not_reported_boundaries",
            "operator": "conflicts_boundaries",
            "params": {},
        },
        {
            "query_id": "Q4",
            "requirement": "alias_and_abbreviation_alignment_audit",
            "operator": "alias_alignment",
            "params": {},
        },
        {
            "query_id": "Q5",
            "requirement": "honest_empty_result_probe",
            "operator": "term_probe",
            "params": {"terms": ["r15-absent-term-probe"], "expected_absent": True},
        },
        {
            "query_id": "Q6",
            "requirement": "condition_isolation_and_scope",
            "operator": "condition_scope",
            "params": {},
        },
    ],
}


def default_query_spec(case_id: str | None = None) -> dict[str, Any]:
    spec = {
        "schema": SCHEMA_QUERIES,
        "case_id": case_id,
        "queries": [dict(q, params=dict(q.get("params") or {})) for q in DEFAULT_QUERY_SPEC["queries"]],
    }
    return spec


def _index_graph(graph: dict[str, Any]):
    nodes = {n["id"]: n for n in graph.get("nodes", [])}
    edges = {e["id"]: e for e in graph.get("edges", [])}
    out_edges: dict[str, list[dict[str, Any]]] = defaultdict(list)
    in_edges: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for edge in graph.get("edges", []):
        out_edges[edge["subject"]].append(edge)
        in_edges[edge["object"]].append(edge)
    for key in out_edges:
        out_edges[key].sort(key=lambda e: e["id"])
    for key in in_edges:
        in_edges[key].sort(key=lambda e: e["id"])
    return nodes, edges, out_edges, in_edges


def _node_summary(node: dict[str, Any]) -> dict[str, Any]:
    return {
        "id": node["id"],
        "type": node["type"],
        "label": node["label"],
        "source_ids": node.get("source_ids", []),
        "merged": bool(node.get("merge")),
    }


def _edge_summary(edge: dict[str, Any]) -> dict[str, Any]:
    return {
        "id": edge["id"],
        "type": edge["type"],
        "subject": edge["subject"],
        "object": edge["object"],
        "direction": edge["direction"],
        "assertion_origin": edge["assertion_origin"],
        "conditions": edge.get("conditions", []),
        "cited_work": edge.get("cited_work"),
    }


def _locators_for_nodes(nodes: list[dict[str, Any]]) -> list[dict[str, Any]]:
    chain: list[dict[str, Any]] = []
    for node in nodes:
        for mention in node.get("mentions", []):
            chain.append(
                {
                    "owner_type": "node",
                    "owner_id": node["id"],
                    "source_id": mention["source_id"],
                    "paragraph_id": mention["paragraph_id"],
                    "section_path": mention.get("section_path"),
                    "quote": mention.get("quote"),
                    "match_mode": mention.get("match_mode"),
                }
            )
    return dedupe_preserving_order(chain)


def _locators_for_edges(edges: list[dict[str, Any]]) -> list[dict[str, Any]]:
    chain: list[dict[str, Any]] = []
    for edge in edges:
        for ev in edge.get("evidence", []):
            chain.append(
                {
                    "owner_type": "edge",
                    "owner_id": edge["id"],
                    "source_id": ev["source_id"],
                    "paragraph_id": ev["paragraph_id"],
                    "section_path": ev.get("section_path"),
                    "quote": ev.get("quote"),
                    "match_mode": ev.get("match_mode"),
                }
            )
    return dedupe_preserving_order(chain)


def _label_conditions(node: dict[str, Any]) -> list[str]:
    values = as_str_list(node.get("properties", {}).get("conditions"))
    return sorted(set(values))


def _per_source_view(node: dict[str, Any]) -> dict[str, Any]:
    per: dict[str, Any] = {}
    for mention in node.get("mentions", []):
        sid = mention["source_id"]
        entry = per.setdefault(
            sid,
            {
                "source_id": sid,
                "labels": [],
                "section_paths": [],
                "mentions": [],
            },
        )
        if node.get("labels_by_source", {}).get(sid):
            entry["labels"].append(node["labels_by_source"][sid])
        elif node.get("label") and node["label"] not in entry["labels"]:
            entry["labels"].append(node["label"])
        if mention.get("section_path") and mention["section_path"] not in entry["section_paths"]:
            entry["section_paths"].append(mention["section_path"])
        entry["mentions"].append(
            {
                "paragraph_id": mention["paragraph_id"],
                "quote": mention.get("quote"),
                "match_mode": mention.get("match_mode"),
            }
        )
    for entry in per.values():
        entry["labels"] = dedupe_preserving_order(entry["labels"])
        entry["section_paths"] = dedupe_preserving_order(entry["section_paths"])
        entry["mentions"] = dedupe_preserving_order(entry["mentions"])
    return per


def _differences(left: dict[str, Any] | None, right: dict[str, Any] | None, merged: dict[str, Any] | None) -> list[str]:
    diffs: list[str] = []
    if merged:
        per = _per_source_view(merged)
        labels = {sid: v["labels"] for sid, v in per.items()}
        if len({canonical_json(v) for v in labels.values()}) > 1:
            diffs.append("labels_differ_by_paper")
        sections = {sid: v["section_paths"] for sid, v in per.items()}
        if len({canonical_json(v) for v in sections.values()}) > 1:
            diffs.append("reported_in_different_sections")
        return diffs
    if left and right:
        if left.get("label") != right.get("label"):
            diffs.append("labels_differ_by_paper")
        lc, rc = _label_conditions(left), _label_conditions(right)
        if lc != rc:
            diffs.append("conditions_differ_by_paper")
        lsec = {m.get("section_path") for m in left.get("mentions", [])}
        rsec = {m.get("section_path") for m in right.get("mentions", [])}
        if lsec != rsec:
            diffs.append("reported_in_different_sections")
        lprops = {k: left.get("properties", {}).get(k) for k in sorted(left.get("properties", {}))}
        rprops = {k: right.get("properties", {}).get(k) for k in sorted(right.get("properties", {}))}
        if lprops != rprops:
            diffs.append("properties_differ_or_not_symmetric")
    return diffs


def _operator_shared_concepts(graph, nodes, edges, params):
    wanted_types = set(as_str_list(params.get("node_types")) or MERGEABLE_TYPES)
    items = []
    seen = set()
    for align in sorted(graph.get("alignments", []), key=lambda a: a["candidate_id"]):
        left = nodes.get(align.get("left_node_id"))
        right = nodes.get(align.get("right_node_id"))
        if not left or not right:
            continue
        if left["type"] not in wanted_types or right["type"] not in wanted_types:
            continue
        if align.get("decision") == "merge":
            merged = left if left.get("merge") else right
            if len(merged.get("source_ids", [])) < 2:
                continue
            key = merged["id"]
            if key in seen:
                continue
            seen.add(key)
            items.append(
                {
                    "term": merged["label"],
                    "alignment_id": align["candidate_id"],
                    "decision": "merge",
                    "match_basis": align.get("match_basis", []),
                    "condition_relation": align.get("condition_relation", "unknown"),
                    "per_source": _per_source_view(merged),
                    "differences": _differences(None, None, merged),
                    "node_ids": [merged["id"]],
                }
            )
        else:
            key = (left["id"], right["id"], align["candidate_id"])
            if key in seen:
                continue
            seen.add(key)
            items.append(
                {
                    "term": f"{left['label']} / {right['label']}",
                    "alignment_id": align["candidate_id"],
                    "decision": align.get("decision"),
                    "match_basis": align.get("match_basis", []),
                    "condition_relation": align.get("condition_relation", "unknown"),
                    "per_source": {"left": _per_source_view(left), "right": _per_source_view(right)},
                    "differences": _differences(left, right, None),
                    "node_ids": [left["id"], right["id"]],
                }
            )
    return items, "ok" if items else "empty"


def _operator_evidence_chain(graph, nodes, edges, params):
    edge_types = set(as_str_list(params.get("edge_types")))
    max_depth = max(1, min(int(params.get("max_depth", 2)), 4))
    max_paths = max(1, min(int(params.get("max_paths", 25)), 100))
    direction = params.get("direction", "out")
    _, _, out_edges, in_edges = _index_graph(graph)
    seeds: list[str] = []
    for nid in as_str_list(params.get("seed_node_ids")):
        if nid in nodes:
            seeds.append(nid)
    seed_labels = [s.casefold() for s in as_str_list(params.get("seed_labels_contains"))]
    seed_types = set(as_str_list(params.get("seed_node_types")))
    for nid, node in sorted(nodes.items()):
        if seed_labels and any(s in node["label"].casefold() for s in seed_labels):
            seeds.append(nid)
        elif seed_types and node["type"] in seed_types:
            seeds.append(nid)
    seeds = dedupe_preserving_order(seeds)
    paths = []
    for seed in seeds:
        queue = deque([(seed, [seed], [])])
        visited = {seed}
        while queue and len(paths) < max_paths:
            current, path_nodes, path_edges = queue.popleft()
            if path_edges:
                paths.append((list(path_nodes), list(path_edges)))
                if len(paths) >= max_paths:
                    break
            if len(path_edges) >= max_depth:
                continue
            candidates = []
            if direction in ("out", "both"):
                candidates.extend(out_edges.get(current, []))
            if direction in ("in", "both"):
                candidates.extend(in_edges.get(current, []))
            for edge in sorted(candidates, key=lambda e: e["id"]):
                if edge_types and edge["type"] not in edge_types:
                    continue
                nxt = edge["object"] if edge["subject"] == current else edge["subject"]
                if nxt in visited or nxt not in nodes:
                    continue
                visited.add(nxt)
                queue.append((nxt, path_nodes + [nxt], path_edges + [edge["id"]]))
    items = []
    for i, (path_nodes, path_edge_ids) in enumerate(paths):
        path_edge_objs = [edges[eid] for eid in path_edge_ids]
        items.append(
            {
                "path_id": f"path-{i + 1}",
                "nodes": [ _node_summary(nodes[nid]) for nid in path_nodes],
                "edges": [_edge_summary(e) for e in path_edge_objs],
                "evidence_chain": _locators_for_nodes([nodes[nid] for nid in path_nodes])
                + _locators_for_edges(path_edge_objs),
            }
        )
    return items, "ok" if items else "empty"


def _operator_conflicts_boundaries(graph, nodes, edges, params):
    groups: dict[str, list[dict[str, Any]]] = {
        "genuine_conflicts": [],
        "measurement_disagreements": [],
        "scope_differences": [],
        "not_reported": [],
        "uncertain": [],
    }
    mapping = {
        "genuine_conflict": "genuine_conflicts",
        "measurement_disagreement": "measurement_disagreements",
        "scope_difference": "scope_differences",
        "not_reported": "not_reported",
        "uncertain": "uncertain",
    }
    for conflict in sorted(graph.get("conflicts", []), key=lambda c: c["candidate_id"]):
        item = {
            "conflict_id": conflict["candidate_id"],
            "kind": conflict["kind"],
            "condition_relation": conflict.get("condition_relation"),
            "left": _node_summary(nodes[conflict["left"]]) if conflict.get("left") in nodes else None,
            "right": _node_summary(nodes[conflict["right"]]) if conflict.get("right") in nodes else None,
            "description": conflict.get("description"),
            "evidence_chain": _locators_for_edges([{"id": conflict["candidate_id"], "evidence": conflict.get("evidence", [])}]),
            "absence_evidence": conflict.get("absence_evidence", []),
        }
        groups[mapping.get(conflict["kind"], "uncertain")].append(item)
    no_merge_scope = []
    for align in sorted(graph.get("alignments", []), key=lambda a: a["candidate_id"]):
        if align.get("decision") != "no_merge":
            continue
        reason = (align.get("reason") or "").casefold()
        if align.get("condition_relation") == "different" or "condition" in reason or "scope" in reason:
            no_merge_scope.append(
                {
                    "alignment_id": align["candidate_id"],
                    "decision": align["decision"],
                    "reason": align.get("reason"),
                    "condition_relation": align.get("condition_relation"),
                    "match_basis": align.get("match_basis", []),
                    "left_node_id": align.get("left_node_id"),
                    "right_node_id": align.get("right_node_id"),
                }
            )
    total = sum(len(v) for v in groups.values()) + len(no_merge_scope)
    has_conflict = bool(groups["genuine_conflicts"] or groups["measurement_disagreements"])
    status = "conflict" if has_conflict else ("ok" if total else "empty")
    items = {"groups": groups, "no_merge_scope_differences": no_merge_scope, "has_conflict": has_conflict}
    return items, status


def _operator_alias_alignment(graph, nodes, edges, params):
    items = []
    for align in sorted(graph.get("alignments", []), key=lambda a: a["candidate_id"]):
        basis = set(align.get("match_basis", []))
        if not (basis & {"abbreviation", "synonym"}):
            continue
        left = nodes.get(align.get("left_node_id"))
        right = nodes.get(align.get("right_node_id"))
        items.append(
            {
                "alignment_id": align["candidate_id"],
                "decision": align.get("decision"),
                "match_basis": align.get("match_basis", []),
                "reason": align.get("reason"),
                "left": _node_summary(left) if left else None,
                "right": _node_summary(right) if right else None,
                "node_ids": [x["id"] for x in (left, right) if x],
            }
        )
    return items, "ok" if items else "empty"


def _operator_directional_relation(graph, nodes, edges, params):
    edge_types = set(as_str_list(params.get("edge_types")))
    wanted_direction = params.get("direction")
    wanted_origins = set(as_str_list(params.get("assertion_origins")))
    items = []
    for edge in sorted(graph.get("edges", []), key=lambda e: e["id"]):
        if edge_types and edge["type"] not in edge_types:
            continue
        if wanted_direction and edge.get("direction") != wanted_direction:
            continue
        if wanted_origins and edge.get("assertion_origin") not in wanted_origins:
            continue
        subject = nodes.get(edge["subject"])
        obj = nodes.get(edge["object"])
        if not subject or not obj:
            continue
        item = _edge_summary(edge)
        item["subject_node"] = _node_summary(subject)
        item["object_node"] = _node_summary(obj)
        item["evidence_chain"] = _locators_for_edges([edge])
        items.append(item)
    return items, "ok" if items else "empty"


def _operator_condition_scope(graph, nodes, edges, params):
    items = []
    for node in sorted(nodes.values(), key=lambda n: n["id"]):
        if node["type"] != "Condition":
            continue
        related = []
        for edge in graph.get("edges", []):
            if edge.get("object") == node["id"] or node["id"] in edge.get("condition_node_ids", []):
                related.append(_edge_summary(edge))
        items.append(
            {
                "condition_id": node["id"],
                "label": node["label"],
                "source_ids": node.get("source_ids", []),
                "evidence_chain": _locators_for_nodes([node]),
                "related_edges": sorted(related, key=lambda e: e["id"]),
            }
        )
    return items, "ok" if items else "empty"


def _operator_term_probe(graph, nodes, edges, params):
    terms = as_str_list(params.get("terms"))
    expected_absent = params.get("expected_absent") is True
    matches = []
    for node in sorted(nodes.values(), key=lambda n: n["id"]):
        haystacks = [node["label"]] + [
            m.get("normalized_quote") or m.get("quote", "") for m in node.get("mentions", [])
        ]
        hit_terms = [t for t in terms if any(t.casefold() in (h or "").casefold() for h in haystacks)]
        if hit_terms:
            matches.append(
                {
                    "node_id": node["id"],
                    "label": node["label"],
                    "type": node["type"],
                    "source_ids": node.get("source_ids", []),
                    "matched_terms": hit_terms,
                    "evidence_chain": _locators_for_nodes([node]),
                    "node_ids": [node["id"]],
                }
            )
    if expected_absent:
        status = "unexpected_nonempty" if matches else "empty"
    else:
        status = "ok" if matches else "empty"
    return matches, status


OPERATORS = {
    "shared_concepts": _operator_shared_concepts,
    "evidence_chain": _operator_evidence_chain,
    "conflicts_boundaries": _operator_conflicts_boundaries,
    "alias_alignment": _operator_alias_alignment,
    "directional_relation": _operator_directional_relation,
    "condition_scope": _operator_condition_scope,
    "term_probe": _operator_term_probe,
}


def execute_query(graph: dict[str, Any], query: dict[str, Any], *, graph_hash: str | None = None) -> dict[str, Any]:
    query_id = str(query.get("query_id") or "Q?")
    operator = query.get("operator")
    params = query.get("params") if isinstance(query.get("params"), dict) else {}
    requirement = query.get("requirement") or operator
    nodes, edges, _, _ = _index_graph(graph)
    expression = {
        "operator": operator,
        "params": params,
        "graph_schema": graph.get("schema"),
        "graph_content_hash": graph_hash or graph_content_hash(graph),
        "description": requirement,
    }
    executed_at = now_utc()
    if operator not in OPERATORS:
        payload = {
            "query_id": query_id,
            "requirement": requirement,
            "expression": expression,
            "status": "invalid",
            "result_count": 0,
            "subgraph": {"nodes": [], "edges": [], "alignments": [], "conflicts": []},
            "results": [],
            "evidence_chain": [],
            "error": f"unknown_operator:{operator}",
        }
    else:
        results, status = OPERATORS[operator](graph, nodes, edges, params)
        subgraph_nodes: list[str] = []
        subgraph_edges: list[str] = []

        def add_node(nid: Any) -> None:
            if isinstance(nid, str) and nid in nodes and nid not in subgraph_nodes:
                subgraph_nodes.append(nid)

        def add_edge(eid: Any) -> None:
            if isinstance(eid, str) and eid in edges and eid not in subgraph_edges:
                subgraph_edges.append(eid)

        alignments = set()
        conflicts = set()
        evidence_chain: list[dict[str, Any]] = []
        if operator == "shared_concepts":
            for item in results:
                for nid in item.get("node_ids", []):
                    add_node(nid)
                if item.get("alignment_id"):
                    alignments.add(item["alignment_id"])
                per = item.get("per_source", {}) or {}
                entries = []
                for value in per.values():
                    if isinstance(value, dict) and "source_id" in value:
                        entries.append(value)
                    elif isinstance(value, dict):
                        entries.extend(v for v in value.values() if isinstance(v, dict) and "source_id" in v)
                for entry in entries:
                    for m in entry.get("mentions", []):
                        evidence_chain.append(
                            {
                                "owner_type": "alignment",
                                "owner_id": item.get("alignment_id"),
                                "source_id": entry.get("source_id"),
                                "paragraph_id": m.get("paragraph_id"),
                                "quote": m.get("quote"),
                                "match_mode": m.get("match_mode"),
                            }
                        )
        elif operator == "evidence_chain":
            for item in results:
                for n in item.get("nodes", []):
                    add_node(n.get("id"))
                for e in item.get("edges", []):
                    add_edge(e.get("id"))
                evidence_chain.extend(item.get("evidence_chain", []))
        elif operator == "conflicts_boundaries":
            for group in results.get("groups", {}).values():
                for item in group:
                    for side in ("left", "right"):
                        if item.get(side):
                            add_node(item[side].get("id"))
                    conflicts.add(item.get("conflict_id"))
                    evidence_chain.extend(item.get("evidence_chain", []))
            for item in results.get("no_merge_scope_differences", []):
                add_node(item.get("left_node_id"))
                add_node(item.get("right_node_id"))
                alignments.add(item.get("alignment_id"))
        elif operator == "alias_alignment":
            for item in results:
                for nid in item.get("node_ids", []):
                    add_node(nid)
                alignments.add(item.get("alignment_id"))
        elif operator == "directional_relation":
            for item in results:
                add_node(item["subject"])
                add_node(item["object"])
                add_edge(item["id"])
                evidence_chain.extend(item.get("evidence_chain", []))
        elif operator == "condition_scope":
            for item in results:
                add_node(item.get("condition_id"))
                evidence_chain.extend(item.get("evidence_chain", []))
                for e in item.get("related_edges", []):
                    add_edge(e.get("id"))
        elif operator == "term_probe":
            for item in results:
                for nid in item.get("node_ids", []):
                    add_node(nid)
                evidence_chain.extend(item.get("evidence_chain", []))

        for edge_id in subgraph_edges:
            edge = edges[edge_id]
            add_node(edge["subject"])
            add_node(edge["object"])
            evidence_chain.extend(_locators_for_edges([edge]))

        evidence_chain = dedupe_preserving_order(evidence_chain)
        payload = {
            "query_id": query_id,
            "requirement": requirement,
            "expression": expression,
            "status": status if status in QUERY_STATUSES else "invalid",
            "result_count": len(results),
            "subgraph": {
                "nodes": sorted(subgraph_nodes),
                "edges": sorted(subgraph_edges),
                "alignments": sorted(a for a in alignments if a),
                "conflicts": sorted(c for c in conflicts if c),
            },
            "results": results,
            "evidence_chain": evidence_chain,
        }
    payload["executed"] = True
    payload["engine"] = "python r15_query.py traversal over formal graph.json"
    payload["executed_at"] = executed_at
    signature_payload = {
        k: payload[k]
        for k in (
            "query_id",
            "requirement",
            "expression",
            "status",
            "result_count",
            "subgraph",
            "results",
            "evidence_chain",
            "executed",
            "engine",
        )
    }
    payload["result_signature"] = signature(signature_payload)
    return payload


def run_queries(graph: dict[str, Any], spec: dict[str, Any] | None = None) -> dict[str, Any]:
    spec = spec or default_query_spec(graph.get("case_id"))
    queries = spec.get("queries")
    if not isinstance(queries, list) or not queries:
        raise ValueError("query spec must contain a non-empty queries array")
    graph_hash = graph.get("content_hash") or graph_content_hash(graph)
    results = [execute_query(graph, q, graph_hash=graph_hash) for q in queries]
    counts = {status: sum(1 for r in results if r["status"] == status) for status in sorted(QUERY_STATUSES)}
    return {
        "schema": SCHEMA_QUERY_RESULTS,
        "case_id": graph.get("case_id"),
        "generated_at": now_utc(),
        "graph_schema": graph.get("schema"),
        "graph_content_hash": graph_hash,
        "query_spec": spec,
        "query_count": len(results),
        "executed_count": sum(1 for r in results if r.get("executed")),
        "status_counts": counts,
        "queries": results,
        "summary": {
            "operators": sorted({r["expression"]["operator"] for r in results}),
            "empty_queries": [r["query_id"] for r in results if r["status"] == "empty"],
            "conflict_queries": [r["query_id"] for r in results if r["status"] == "conflict"],
            "invalid_queries": [r["query_id"] for r in results if r["status"] == "invalid"],
            "total_subgraph_nodes": sum(len(r["subgraph"]["nodes"]) for r in results),
            "total_subgraph_edges": sum(len(r["subgraph"]["edges"]) for r in results),
            "total_evidence_locators": sum(len(r["evidence_chain"]) for r in results),
        },
    }


def verify_query_rerun(graph: dict[str, Any], query_results: dict[str, Any]) -> dict[str, Any]:
    """Re-execute every query and compare stable signatures."""
    graph_hash = graph.get("content_hash") or graph_content_hash(graph)
    checks = []
    for result in query_results.get("queries", []):
        query = {
            "query_id": result.get("query_id"),
            "requirement": result.get("requirement"),
            "operator": result.get("expression", {}).get("operator"),
            "params": result.get("expression", {}).get("params", {}),
        }
        rerun = execute_query(graph, query, graph_hash=graph_hash)
        same = rerun.get("result_signature") == result.get("result_signature")
        checks.append(
            {
                "query_id": result.get("query_id"),
                "signature_original": result.get("result_signature"),
                "signature_rerun": rerun.get("result_signature"),
                "match": same,
                "status_original": result.get("status"),
                "status_rerun": rerun.get("status"),
                "result_count_original": result.get("result_count"),
                "result_count_rerun": rerun.get("result_count"),
            }
        )
    return {
        "all_match": all(c["match"] for c in checks) if checks else False,
        "graph_content_hash": graph_hash,
        "stored_graph_content_hash": query_results.get("graph_content_hash"),
        "graph_hash_match": graph_hash == query_results.get("graph_content_hash"),
        "checks": checks,
    }


def stable_query_payload(query_results: dict[str, Any]) -> dict[str, Any]:
    return {
        "graph_content_hash": query_results.get("graph_content_hash"),
        "query_count": query_results.get("query_count"),
        "queries": [
            {
                k: q.get(k)
                for k in ("query_id", "status", "result_count", "subgraph", "result_signature")
            }
            for q in query_results.get("queries", [])
        ],
    }
