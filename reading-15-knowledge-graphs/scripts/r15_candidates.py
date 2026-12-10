"""Step 2/3: validate LLM-proposed candidates and build the formal graph.

The separation is intentional:

* ``candidate_graph`` is untrusted model output.
* Only candidates with a real ``source_id + paragraph_id + quote`` and a legal
  controlled type/relation enter ``graph``.
* ``model_inference`` edges are quarantined in v0.1.
* Alignments are decisions, not automatic merges.  A merge is rejected when it
  would conflate a concept with an instance, bridge two copies of the same
  paper, ignore differing conditions, or create a transitive many-to-one merge.
"""
from __future__ import annotations

from collections import defaultdict
from typing import Any

from r15_common import (
    SCHEMA_GRAPH,
    SCHEMA_VALIDATION,
    as_str_list,
    canonical_json,
    dedupe_preserving_order,
    match_quote,
    now_utc,
    sha256_text,
    safe_segment,
    signature,
    short_quote,
)
from r15_index import index_document_ids, index_paragraph_map
from r15_vocab import (
    ALIGNMENT_DECISIONS,
    ASSERTION_ORIGINS,
    CONDITION_RELATIONS,
    CONFLICT_KINDS,
    DIRECTIONS,
    EDGE_TYPES,
    INSTANCE_TYPES,
    MATCH_BASES,
    MERGEABLE_TYPES,
    MENTION_ROLES,
    NEVER_MERGE_TYPES,
    NODE_TYPES,
    validate_edge_type,
)


def graph_content_hash(graph: dict[str, Any]) -> str:
    payload = dict(graph)
    # ``generated_at`` is wall-clock noise and ``content_hash`` is the field
    # being computed; both must be excluded so build-time and check-time hashes
    # agree.
    payload.pop("generated_at", None)
    payload.pop("content_hash", None)
    return signature(payload)


def _as_dict(value: Any) -> dict[str, Any]:
    return value if isinstance(value, dict) else {}


def _candidate_id(raw: dict[str, Any], prefix: str) -> str:
    cid = raw.get("candidate_id")
    if not isinstance(cid, str) or not cid.strip():
        # Synthetic ids keep quarantine records addressable, but a substantive
        # object without a stable candidate_id is never admitted (see callers).
        return f"{prefix}:missing-id:{sha256_text(canonical_json(raw))[:10]}"
    return cid.strip()


def _has_candidate_id(raw: dict[str, Any]) -> bool:
    cid = raw.get("candidate_id")
    return isinstance(cid, str) and bool(cid.strip())


def _validate_locator(
    raw_locator: Any,
    paragraph_map: dict[tuple[str, str], dict[str, Any]],
    document_ids: set[str],
    *,
    require_quote: bool = True,
) -> tuple[dict[str, Any] | None, str | None]:
    if not isinstance(raw_locator, dict):
        return None, "locator_not_object"
    sid = raw_locator.get("source_id")
    pid = raw_locator.get("paragraph_id")
    if not isinstance(sid, str) or sid not in document_ids:
        return None, f"unknown_source_id:{sid!r}"
    if not isinstance(pid, str) or not pid:
        return None, "missing_paragraph_id"
    record = paragraph_map.get((sid, pid))
    if record is None:
        return None, f"unknown_paragraph:{sid}/{pid}"
    quote = raw_locator.get("quote")
    if not isinstance(quote, str) or not quote.strip():
        if require_quote:
            return None, "missing_quote"
        quote = ""
    match = match_quote(quote, record["raw_text"]) if require_quote else {"ok": True, "mode": "not_required"}
    if not match.get("ok"):
        return None, f"quote_not_in_paragraph:{sid}/{pid}"
    locator = {
        "source_id": sid,
        "paragraph_id": pid,
        "paragraph_index": record.get("paragraph_index"),
        "section_path": record.get("section_path"),
        "locator_origin": record.get("locator_origin"),
        "quote": short_quote(quote),
        "raw_quote": match.get("raw_quote", quote),
        "normalized_quote": match.get("normalized_quote", ""),
        "match_mode": match.get("mode"),
        "quote_sha256": sha256_text(quote),
        "paragraph_raw_sha256": record.get("raw_sha256"),
    }
    return locator, None


def _normalize_conditions(raw: Any, accepted_nodes: dict[str, dict[str, Any]]) -> tuple[list[str], list[str], list[str]]:
    labels: list[str] = []
    node_ids: list[str] = []
    problems: list[str] = []
    items = raw if isinstance(raw, list) else ([] if raw is None else [raw])
    for item in items:
        if isinstance(item, str):
            if item.strip():
                labels.append(item.strip())
            continue
        if isinstance(item, dict):
            ref = item.get("node") or item.get("condition_node")
            if ref:
                node = accepted_nodes.get(str(ref))
                if node is None:
                    problems.append(f"condition_node_not_accepted:{ref}")
                elif node["node_type"] != "Condition":
                    problems.append(f"condition_node_wrong_type:{ref}:{node['node_type']}")
                else:
                    node_ids.append(str(ref))
                    labels.append(node.get("label") or str(ref))
            elif item.get("label"):
                labels.append(str(item["label"]).strip())
            else:
                problems.append("condition_item_without_label_or_node")
            continue
        problems.append("condition_item_not_string_or_object")
    return dedupe_preserving_order(labels), dedupe_preserving_order(node_ids), problems


def _evidence_sources(evidence: list[dict[str, Any]]) -> set[str]:
    return {e["source_id"] for e in evidence}


def _node_sources(node: dict[str, Any]) -> set[str]:
    return {m["source_id"] for m in node.get("mentions", [])}


def validate_candidates(
    index: dict[str, Any],
    candidates: dict[str, Any],
) -> dict[str, Any]:
    paragraph_map = index_paragraph_map(index)
    document_ids = set(index_document_ids(index))
    issues: list[dict[str, Any]] = []
    quarantined: dict[str, list[dict[str, Any]]] = {
        "nodes": [],
        "edges": [],
        "alignments": [],
        "conflicts": [],
        "invalid_mentions": [],
    }

    def quarantine(kind: str, raw: dict[str, Any], reasons: list[str], **extra: Any) -> None:
        entry = {"kind": kind, "candidate": raw, "reasons": dedupe_preserving_order(reasons)}
        entry.update(extra)
        quarantined[kind].append(entry)
        issues.append({"kind": kind, "candidate_id": raw.get("candidate_id"), "reasons": entry["reasons"]})

    # ---- nodes -----------------------------------------------------------
    accepted_nodes: dict[str, dict[str, Any]] = {}
    for raw in candidates.get("nodes") or []:
        if not isinstance(raw, dict):
            quarantine("nodes", {"candidate_id": None}, ["node_not_object"])
            continue
        cid = _candidate_id(raw, "node")
        reasons: list[str] = []
        if not _has_candidate_id(raw):
            reasons.append("missing_candidate_id")
        elif cid in accepted_nodes:
            reasons.append("duplicate_node_candidate_id")
        node_type = raw.get("node_type")
        if node_type not in NODE_TYPES:
            reasons.append(f"node_type_not_in_vocabulary:{node_type!r}")
        label = raw.get("label")
        if not isinstance(label, str) or not label.strip():
            reasons.append("missing_label")
        role = raw.get("mention_role", "author_claim")
        if role not in MENTION_ROLES:
            reasons.append(f"mention_role_not_in_vocabulary:{role!r}")
        # Locator problems are propagated to the owning candidate so that a
        # reader of graph.quarantine.nodes sees *why* a mention was dropped
        # (e.g. quote_not_in_paragraph), not only "no_valid_mention".
        mention_problems: list[str] = []
        mentions: list[dict[str, Any]] = []
        for m in raw.get("mentions") or []:
            loc, problem = _validate_locator(m, paragraph_map, document_ids)
            if problem:
                if problem not in mention_problems:
                    mention_problems.append(problem)
                quarantined["invalid_mentions"].append(
                    {"candidate_id": cid, "reason": problem, "locator": m}
                )
                issues.append({"kind": "invalid_mentions", "candidate_id": cid, "reasons": [problem]})
                continue
            loc["mention_role"] = m.get("mention_role", role)
            if loc["mention_role"] not in MENTION_ROLES:
                issues.append(
                    {
                        "kind": "invalid_mentions",
                        "candidate_id": cid,
                        "reasons": [f"mention_role_not_in_vocabulary:{loc['mention_role']!r}"],
                    }
                )
                continue
            loc["assertion_origin"] = m.get("assertion_origin", "author_direct")
            mentions.append(loc)
        mentions = dedupe_preserving_order(mentions)
        source_ids = sorted({m["source_id"] for m in mentions})
        reasons.extend(mention_problems)
        if not mentions:
            reasons.append("no_valid_mention")
        if len(source_ids) > 1:
            reasons.append("node_mentions_span_multiple_sources_use_alignment")
        if reasons:
            quarantine("nodes", raw, reasons)
            continue
        accepted_nodes[cid] = {
            "candidate_id": cid,
            "node_type": node_type,
            "label": label.strip(),
            "source_id": source_ids[0],
            "mentions": mentions,
            "properties": _as_dict(raw.get("properties")),
            "mention_role": role,
        }

    # ---- edges -----------------------------------------------------------
    accepted_edges: list[dict[str, Any]] = []
    seen_edge_ids: set[str] = set()
    for raw in candidates.get("edges") or []:
        if not isinstance(raw, dict):
            quarantine("edges", {"candidate_id": None}, ["edge_not_object"])
            continue
        cid = _candidate_id(raw, "edge")
        reasons: list[str] = []
        if cid in seen_edge_ids:
            reasons.append("duplicate_edge_candidate_id")
        seen_edge_ids.add(cid)
        subject_ref = str(raw.get("subject") or "")
        object_ref = str(raw.get("object") or "")
        subject = accepted_nodes.get(subject_ref)
        obj = accepted_nodes.get(object_ref)
        if subject is None:
            reasons.append(f"subject_not_accepted:{subject_ref}")
        if obj is None:
            reasons.append(f"object_not_accepted:{object_ref}")
        edge_type = raw.get("edge_type")
        direction = raw.get("direction", "subject_to_object")
        if direction not in DIRECTIONS:
            reasons.append(f"direction_not_in_vocabulary:{direction!r}")
        if subject and obj:
            ok, why = validate_edge_type(str(edge_type), subject["node_type"], obj["node_type"])
            if not ok:
                reasons.append(why)
        origin = raw.get("assertion_origin", "author_direct")
        if origin not in ASSERTION_ORIGINS:
            reasons.append(f"assertion_origin_not_in_vocabulary:{origin!r}")
        if origin == "model_inference":
            reasons.append("model_inference_not_admitted_v0_1")
        if origin == "cited_paraphrase":
            if not isinstance(raw.get("cited_work"), str) or not raw["cited_work"].strip():
                reasons.append("cited_paraphrase_missing_cited_work")
        evidence: list[dict[str, Any]] = []
        for ev in raw.get("evidence") or []:
            loc, problem = _validate_locator(ev, paragraph_map, document_ids)
            if problem:
                reasons.append(problem)
                quarantined["invalid_mentions"].append(
                    {"candidate_id": cid, "reason": problem, "locator": ev, "context": "edge_evidence"}
                )
                issues.append({"kind": "invalid_mentions", "candidate_id": cid, "reasons": [problem]})
                continue
            evidence.append(loc)
        evidence = dedupe_preserving_order(evidence)
        if not evidence:
            reasons.append("no_valid_evidence")
        if subject and obj and evidence:
            # Per-endpoint provenance: each endpoint must be represented by at
            # least one evidence source.  This keeps single-source edges valid
            # when an endpoint is a merged node with several papers, instead
            # of wrongly demanding evidence from every paper of the merge.
            have = _evidence_sources(evidence)
            for endpoint in (subject, obj):
                if not (have & _node_sources(endpoint)):
                    reasons.append("edge_evidence_missing_required_paper")
                    break
        conditions, condition_nodes, cond_problems = _normalize_conditions(
            raw.get("conditions"), accepted_nodes
        )
        reasons.extend(cond_problems)
        if reasons:
            quarantine("edges", raw, reasons)
            continue
        accepted_edges.append(
            {
                "candidate_id": cid,
                "edge_type": edge_type,
                "subject_candidate_id": subject_ref,
                "object_candidate_id": object_ref,
                "direction": direction,
                "assertion_origin": origin,
                "cited_work": raw.get("cited_work"),
                "conditions": conditions,
                "condition_node_ids": condition_nodes,
                "evidence": evidence,
                "properties": _as_dict(raw.get("properties")),
                "semantic_review_required": True,
            }
        )

    # ---- alignments ------------------------------------------------------
    ready_alignments: list[dict[str, Any]] = []
    for raw in candidates.get("alignments") or []:
        if not isinstance(raw, dict):
            quarantine("alignments", {"candidate_id": None}, ["alignment_not_object"])
            continue
        cid = _candidate_id(raw, "align")
        reasons: list[str] = []
        if not _has_candidate_id(raw):
            reasons.append("missing_candidate_id")
        left_ref = str(raw.get("left") or "")
        right_ref = str(raw.get("right") or "")
        left = accepted_nodes.get(left_ref)
        right = accepted_nodes.get(right_ref)
        if left is None:
            reasons.append(f"left_not_accepted:{left_ref}")
        if right is None:
            reasons.append(f"right_not_accepted:{right_ref}")
        decision = raw.get("decision")
        if decision not in ALIGNMENT_DECISIONS:
            reasons.append(f"alignment_decision_not_in_vocabulary:{decision!r}")
        reason_text = raw.get("reason")
        if not isinstance(reason_text, str) or not reason_text.strip():
            reasons.append("missing_alignment_reason")
        match_basis = [b for b in as_str_list(raw.get("match_basis")) if b in MATCH_BASES]
        if not match_basis:
            reasons.append("match_basis_empty_or_invalid")
        condition_relation = raw.get("condition_relation", "unknown")
        if condition_relation not in CONDITION_RELATIONS:
            reasons.append(f"condition_relation_not_in_vocabulary:{condition_relation!r}")
        identity_evidence: list[dict[str, Any]] = []
        for ev in raw.get("identity_evidence") or []:
            loc, problem = _validate_locator(ev, paragraph_map, document_ids)
            if problem:
                reasons.append(problem)
                quarantined["invalid_mentions"].append(
                    {"candidate_id": cid, "reason": problem, "locator": ev, "context": "identity_evidence"}
                )
                issues.append({"kind": "invalid_mentions", "candidate_id": cid, "reasons": [problem]})
                continue
            identity_evidence.append(loc)
        identity_evidence = dedupe_preserving_order(identity_evidence)
        if left and right and decision == "merge":
            if left["node_type"] != right["node_type"]:
                reasons.append("merge_type_mismatch")
            if left["source_id"] == right["source_id"]:
                reasons.append("merge_requires_cross_paper_pair")
            if left["node_type"] in NEVER_MERGE_TYPES:
                reasons.append(f"merge_forbidden_for_type:{left['node_type']}")
            if left["node_type"] in INSTANCE_TYPES:
                if raw.get("instance_identity") is not True:
                    reasons.append("instance_merge_requires_instance_identity_true")
                if {e["source_id"] for e in identity_evidence} < {left["source_id"], right["source_id"]}:
                    reasons.append("instance_merge_requires_identity_evidence_from_both_papers")
            elif left["node_type"] in MERGEABLE_TYPES:
                if not (set(match_basis) & {"exact_label", "abbreviation", "synonym"}):
                    reasons.append("concept_merge_requires_exact_or_alias_basis_not_shared_term")
            else:
                reasons.append(f"merge_not_allowed_for_type:{left['node_type']}")
            left_conditions = set(as_str_list(raw.get("conditions_left"))) | {
                c for c in as_str_list(left.get("properties", {}).get("conditions"))
            }
            right_conditions = set(as_str_list(raw.get("conditions_right"))) | {
                c for c in as_str_list(right.get("properties", {}).get("conditions"))
            }
            if left_conditions and right_conditions and left_conditions != right_conditions:
                reasons.append("merge_rejected_different_conditions_keep_no_merge")
            if condition_relation == "different" and decision == "merge":
                reasons.append("merge_rejected_condition_relation_different")
        if reasons:
            quarantine("alignments", raw, reasons)
            continue
        ready_alignments.append(
            {
                "candidate_id": cid,
                "left_candidate_id": left_ref,
                "right_candidate_id": right_ref,
                "decision": decision,
                "reason": reason_text.strip(),
                "match_basis": match_basis,
                "condition_relation": condition_relation,
                "conditions_left": as_str_list(raw.get("conditions_left")),
                "conditions_right": as_str_list(raw.get("conditions_right")),
                "identity_evidence": identity_evidence,
                "instance_identity": raw.get("instance_identity") is True,
            }
        )

    # ---- deterministic merge assembly with transitive hard gate ----------
    parent: dict[str, str] = {cid: cid for cid in accepted_nodes}

    def find(x: str) -> str:
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    def component_sources(root: str) -> list[str]:
        # Return one entry per member node, *not* one entry per source id:
        # collapsing by source hid a second node from the same paper and let a
        # transitive many-to-one merge through.
        return [
            accepted_nodes[cid]["source_id"]
            for cid in accepted_nodes
            if find(cid) == root
        ]

    admitted_alignments: list[dict[str, Any]] = []
    for align in sorted(ready_alignments, key=lambda a: a["candidate_id"]):
        if align["decision"] != "merge":
            admitted_alignments.append(align)
            continue
        left = accepted_nodes[align["left_candidate_id"]]
        right = accepted_nodes[align["right_candidate_id"]]
        lroot, rroot = find(left["candidate_id"]), find(right["candidate_id"])
        merged_sources = component_sources(lroot) + component_sources(rroot)
        counts: dict[str, int] = defaultdict(int)
        for sid in merged_sources:
            counts[sid] += 1
        if any(v > 1 for v in counts.values()):
            quarantine(
                "alignments",
                {"candidate_id": align["candidate_id"], "left": align["left_candidate_id"], "right": align["right_candidate_id"], "decision": "merge"},
                ["transitive_merge_blocked_two_nodes_from_same_paper"],
            )
            continue
        parent[rroot] = lroot
        admitted_alignments.append(align)

    # ---- final nodes -----------------------------------------------------
    components: dict[str, list[str]] = defaultdict(list)
    for cid in accepted_nodes:
        components[find(cid)].append(cid)
    final_node_by_candidate: dict[str, str] = {}
    final_nodes: list[dict[str, Any]] = []
    merge_alignment_by_pair: dict[frozenset[str], list[dict[str, Any]]] = defaultdict(list)
    for align in admitted_alignments:
        if align["decision"] == "merge":
            merge_alignment_by_pair[
                frozenset({align["left_candidate_id"], align["right_candidate_id"]})
            ].append(align)

    for root, members in sorted(components.items(), key=lambda kv: sorted(kv[1])):
        members = sorted(members)
        member_nodes = [accepted_nodes[m] for m in members]
        node_type = member_nodes[0]["node_type"]
        source_ids = sorted({n["source_id"] for n in member_nodes})
        mentions = dedupe_preserving_order([m for n in member_nodes for m in n["mentions"]])
        labels_by_source = {n["source_id"]: n["label"] for n in member_nodes}
        if len(members) == 1:
            cid = members[0]
            node_id = f"node:{source_ids[0]}:{safe_segment(cid)}"
            merge_info = None
        else:
            digest = sha256_text("|".join(members))[:12]
            node_id = f"node:merged:{digest}"
            all_merge_alignments = []
            for pair, aligns in merge_alignment_by_pair.items():
                if pair <= set(members):
                    all_merge_alignments.extend(aligns)
            merge_info = {
                "decision": "merged",
                "member_candidate_ids": members,
                "alignment_ids": sorted(a["candidate_id"] for a in all_merge_alignments),
                "match_basis": sorted({b for a in all_merge_alignments for b in a["match_basis"]}),
                "identity_evidence": dedupe_preserving_order(
                    [e for a in all_merge_alignments for e in a["identity_evidence"]]
                ),
                "reason": " ; ".join(sorted({a["reason"] for a in all_merge_alignments})),
            }
        node = {
            "id": node_id,
            "type": node_type,
            "label": labels_by_source[source_ids[0]],
            "labels_by_source": labels_by_source,
            "source_ids": source_ids,
            "mentions": mentions,
            "mention_count": len(mentions),
            "member_candidate_ids": members if len(members) > 1 else [members[0]],
            "merge": merge_info,
            "properties": member_nodes[0].get("properties", {}),
        }
        final_nodes.append(node)
        for cid in members:
            final_node_by_candidate[cid] = node_id

    final_node_by_id = {n["id"]: n for n in final_nodes}

    # ---- final edges -----------------------------------------------------
    final_edges: list[dict[str, Any]] = []
    for edge in accepted_edges:
        subject_id = final_node_by_candidate.get(edge["subject_candidate_id"])
        object_id = final_node_by_candidate.get(edge["object_candidate_id"])
        if not subject_id or not object_id:
            quarantine(
                "edges",
                {"candidate_id": edge["candidate_id"]},
                ["edge_lost_after_merge_assembly"],
            )
            continue
        digest = sha256_text(canonical_json([edge["edge_type"], subject_id, object_id, edge["candidate_id"]]))[:12]
        final_edges.append(
            {
                "id": f"edge:{safe_segment(edge['edge_type'])}:{digest}",
                "candidate_id": edge["candidate_id"],
                "type": edge["edge_type"],
                "subject": subject_id,
                "object": object_id,
                "direction": edge["direction"],
                "assertion_origin": edge["assertion_origin"],
                "cited_work": edge["cited_work"],
                "conditions": edge["conditions"],
                "condition_node_ids": [
                    final_node_by_candidate.get(c, c) for c in edge["condition_node_ids"]
                ],
                "evidence": edge["evidence"],
                "semantic_review_required": True,
                "properties": edge["properties"],
            }
        )

    # ---- final alignments ------------------------------------------------
    final_alignments: list[dict[str, Any]] = []
    admitted_ids = {a["candidate_id"] for a in admitted_alignments}
    for align in admitted_alignments:
        left_id = final_node_by_candidate[align["left_candidate_id"]]
        right_id = final_node_by_candidate[align["right_candidate_id"]]
        item = dict(align)
        item["left_node_id"] = left_id
        item["right_node_id"] = right_id
        item["result"] = "merged" if align["decision"] == "merge" else "kept_separate"
        item.pop("left_candidate_id")
        item.pop("right_candidate_id")
        final_alignments.append(item)
    # Keep a count of merge proposals blocked by the transitive gate.
    blocked_merge_ids = {
        q.get("candidate", {}).get("candidate_id")
        for q in quarantined["alignments"]
        if "transitive_merge_blocked_two_nodes_from_same_paper" in q.get("reasons", [])
    }

    # ---- conflicts -------------------------------------------------------
    final_conflicts: list[dict[str, Any]] = []
    for raw in candidates.get("conflicts") or []:
        if not isinstance(raw, dict):
            quarantine("conflicts", {"candidate_id": None}, ["conflict_not_object"])
            continue
        cid = _candidate_id(raw, "conflict")
        reasons: list[str] = []
        if not _has_candidate_id(raw):
            reasons.append("missing_candidate_id")
        left_ref = str(raw.get("left") or "")
        right_ref = str(raw.get("right") or "")
        if left_ref not in final_node_by_candidate:
            reasons.append(f"conflict_left_not_in_formal_graph:{left_ref}")
        if right_ref not in final_node_by_candidate:
            reasons.append(f"conflict_right_not_in_formal_graph:{right_ref}")
        kind = raw.get("kind")
        if kind not in CONFLICT_KINDS:
            reasons.append(f"conflict_kind_not_in_vocabulary:{kind!r}")
        condition_relation = raw.get("condition_relation", "unknown")
        if condition_relation not in CONDITION_RELATIONS:
            reasons.append(f"condition_relation_not_in_vocabulary:{condition_relation!r}")
        if kind == "genuine_conflict" and condition_relation != "same":
            reasons.append("genuine_conflict_requires_same_conditions")
        if kind == "scope_difference" and condition_relation != "different":
            reasons.append("scope_difference_requires_different_conditions")
        evidence: list[dict[str, Any]] = []
        for ev in raw.get("evidence") or []:
            loc, problem = _validate_locator(ev, paragraph_map, document_ids)
            if problem:
                quarantined["invalid_mentions"].append(
                    {"candidate_id": cid, "reason": problem, "locator": ev, "context": "conflict_evidence"}
                )
                issues.append({"kind": "invalid_mentions", "candidate_id": cid, "reasons": [problem]})
                continue
            evidence.append(loc)
        evidence = dedupe_preserving_order(evidence)
        if not evidence and kind != "not_reported":
            reasons.append("no_valid_conflict_evidence")
        absence_evidence: list[dict[str, Any]] = []
        if kind == "not_reported":
            searched = raw.get("absence_evidence") or []
            if not isinstance(searched, list) or not searched:
                reasons.append("not_reported_requires_absence_evidence")
            for probe in searched if isinstance(searched, list) else []:
                if not isinstance(probe, dict):
                    reasons.append("absence_evidence_not_object")
                    continue
                loc, problem = _validate_locator(
                    {**probe, "quote": probe.get("quote", "")},
                    paragraph_map,
                    document_ids,
                    require_quote=False,
                )
                if problem:
                    reasons.append(f"absence_locator_invalid:{problem}")
                    continue
                terms = as_str_list(probe.get("terms"))
                if not terms:
                    reasons.append("absence_probe_requires_terms")
                    continue
                rec = paragraph_map[(loc["source_id"], loc["paragraph_id"])]
                found = [t for t in terms if t.casefold() in rec["normalized_text"].casefold()]
                if found:
                    reasons.append(f"absence_term_actually_present:{loc['source_id']}/{loc['paragraph_id']}:{found}")
                    continue
                absence_evidence.append(
                    {
                        "source_id": loc["source_id"],
                        "paragraph_id": loc["paragraph_id"],
                        "terms": terms,
                        "observed": "absent",
                    }
                )
        if reasons:
            quarantine("conflicts", raw, reasons)
            continue
        final_conflicts.append(
            {
                "candidate_id": cid,
                "kind": kind,
                "left": final_node_by_candidate[left_ref],
                "right": final_node_by_candidate[right_ref],
                "condition_relation": condition_relation,
                "description": str(raw.get("description") or ""),
                "evidence": evidence,
                "absence_evidence": absence_evidence,
                "semantic_review_required": True,
            }
        )

    # Alignments that reference nodes but were not admitted must be visible in
    # quarantine (already) and never appear in the formal graph.
    for align in admitted_alignments:
        if align["candidate_id"] not in admitted_ids:  # defensive
            quarantine("alignments", {"candidate_id": align["candidate_id"]}, ["not_admitted"])

    graph = {
        "schema": SCHEMA_GRAPH,
        "case_id": index["case_id"],
        "generated_at": now_utc(),
        "documents": {
            sid: {
                k: index["documents"][sid].get(k)
                for k in (
                    "source_id",
                    "doi",
                    "pmcid",
                    "title",
                    "authors",
                    "journal",
                    "license",
                    "material_file",
                    "material_file_sha256",
                    "paragraph_count_actual",
                    "locator_origins",
                )
            }
            for sid in sorted(index["documents"])
        },
        "nodes": sorted(final_nodes, key=lambda n: n["id"]),
        "edges": sorted(final_edges, key=lambda e: e["id"]),
        "alignments": sorted(final_alignments, key=lambda a: a["candidate_id"]),
        "conflicts": sorted(final_conflicts, key=lambda c: c["candidate_id"]),
        "quarantine": quarantined,
        "counts": {
            "nodes": len(final_nodes),
            "edges": len(final_edges),
            "mentions": sum(len(n["mentions"]) for n in final_nodes),
            "merged_nodes": sum(1 for n in final_nodes if n.get("merge")),
            "alignments": len(final_alignments),
            "merge_alignments": sum(1 for a in final_alignments if a["decision"] == "merge"),
            "no_merge_alignments": sum(1 for a in final_alignments if a["decision"] == "no_merge"),
            "uncertain_alignments": sum(1 for a in final_alignments if a["decision"] == "uncertain"),
            "conflicts": len(final_conflicts),
            "not_reported": sum(1 for c in final_conflicts if c["kind"] == "not_reported"),
            "quarantined_nodes": len(quarantined["nodes"]),
            "quarantined_edges": len(quarantined["edges"]),
            "quarantined_alignments": len(quarantined["alignments"]),
            "quarantined_conflicts": len(quarantined["conflicts"]),
            "quarantined_invalid_mentions": len(quarantined["invalid_mentions"]),
            "blocked_transitive_merges": len(blocked_merge_ids),
        },
        "content_hash": None,
    }
    graph["content_hash"] = graph_content_hash(graph)

    validation = {
        "schema": SCHEMA_VALIDATION,
        "case_id": index["case_id"],
        "generated_at": now_utc(),
        "input_candidate_counts": {
            "nodes": len(candidates.get("nodes") or []),
            "edges": len(candidates.get("edges") or []),
            "alignments": len(candidates.get("alignments") or []),
            "conflicts": len(candidates.get("conflicts") or []),
        },
        "accepted": {
            "nodes": len(accepted_nodes),
            "edges": len(accepted_edges),
            "alignments": len(admitted_alignments),
            "conflicts": len(final_conflicts),
        },
        "quarantined_counts": {k: len(v) for k, v in quarantined.items()},
        "issues": issues,
        "graph_content_hash": graph["content_hash"],
    }
    return {"graph": graph, "validation": validation}


def build_graph_from_candidates(
    index: dict[str, Any], candidates: dict[str, Any]
) -> tuple[dict[str, Any], dict[str, Any]]:
    result = validate_candidates(index, candidates)
    return result["graph"], result["validation"]
