"""Controlled vocabulary for Reading 15 candidate extraction.

The vocabulary is intentionally small and explicit.  A candidate relation that
is not declared here, or whose subject/object types do not match the declared
constraints, is quarantined rather than admitted to the formal graph.  Extend
the vocabulary by editing this file, not by letting an LLM invent edge names.
"""
from __future__ import annotations

from typing import Any

SCHEMA_VOCAB = "r15-controlled-vocabulary/v0.1"

NODE_TYPES = {
    "Concept": "An abstract scientific concept or task (e.g. CSP, polymorphism).",
    "Method": "A named computational or experimental method.",
    "Software": "A named software package or implementation.",
    "Material": "A chemical substance or crystal system (e.g. celecoxib).",
    "Polymorph": "A concrete crystal form / polymorph instance.",
    "Sample": "A physically or experimentally distinct sample or batch.",
    "ModelInstance": "A concrete trained model or parameter set instance.",
    "Dataset": "A named dataset, benchmark set or training corpus.",
    "Condition": "A paper-scoped experimental/computational condition.",
    "Property": "A measurable or computed property.",
    "Measurement": "A reported value tied to a property and conditions.",
    "Claim": "An author assertion or a cited assertion kept as a claim node.",
    "Study": "A cited or current study/work as an object of attribution.",
}

# Instance-like types must provide identity evidence before a cross-paper merge.
INSTANCE_TYPES = {"Material", "Polymorph", "Sample", "ModelInstance", "Dataset", "Measurement"}
# Concepts may align across papers, but a bare shared term is not enough.
MERGEABLE_TYPES = {"Concept", "Method", "Software", "Property"}
# Conditions are paper-scoped by design and are never auto-merged.
NEVER_MERGE_TYPES = {"Condition"}

MENTION_ROLES = {
    "author_claim": "The paper's own assertion or result.",
    "cited_work": "A paraphrase or description of another work.",
    "background": "Background/definition text without a claimed result.",
    "method_description": "Description of the method used by the paper.",
    "result_report": "A result/measurement reported by the paper.",
}

ASSERTION_ORIGINS = {
    "author_direct": "Directly asserted by the owning paper.",
    "cited_paraphrase": "Attributed by the paper to another work.",
    "model_inference": "Proposed by the extraction model; not admitted in v0.1.",
}

ALIGNMENT_DECISIONS = {"merge", "no_merge", "uncertain"}

MATCH_BASES = {
    "exact_label",
    "abbreviation",
    "synonym",
    "shared_term",
    "numeric_value",
    "shared_citation",
    "different_conditions",
    "different_scope",
    "other",
}

CONFLICT_KINDS = {
    "genuine_conflict": "Same condition, incompatible claims/values.",
    "measurement_disagreement": "Reported values disagree; condition relation may be unknown.",
    "scope_difference": "Different conditions/scope; not a contradiction.",
    "not_reported": "A searched concept/result is absent from the named sources.",
    "uncertain": "Relationship unresolved; retained without asserting conflict.",
}

CONDITION_RELATIONS = {"same", "different", "unknown"}

EDGE_TYPES: dict[str, dict[str, Any]] = {
    "uses_method": {
        "subject": {"Study", "Claim", "Measurement"},
        "object": {"Method", "Software"},
        "description": "A study/claim/measurement uses a method or software.",
    },
    "computed_with": {
        "subject": {"Measurement", "Claim", "Property"},
        "object": {"Method", "Software", "ModelInstance"},
        "description": "A value/property was computed with a method/model.",
    },
    "measured_by": {
        "subject": {"Measurement", "Claim"},
        "object": {"Method", "Software"},
        "description": "A measurement was obtained with a method/software.",
    },
    "predicts_structure": {
        "subject": {"Method", "Study", "ModelInstance"},
        "object": {"Polymorph", "Material"},
        "description": "A method/study/model predicts a crystal structure.",
    },
    "ranks": {
        "subject": {"Method", "Study"},
        "object": {"Polymorph", "Measurement"},
        "description": "A method/study ranks polymorphs or structures.",
    },
    "is_polymorph_of": {
        "subject": {"Polymorph"},
        "object": {"Material"},
        "description": "A concrete polymorph belongs to a material system.",
    },
    "has_condition": {
        "subject": {"Measurement", "Claim", "Study"},
        "object": {"Condition"},
        "description": "A claim/measurement is scoped by a condition.",
    },
    "reports_property": {
        "subject": {"Study", "Claim", "Measurement"},
        "object": {"Property"},
        "description": "A study/claim/measurement reports a property.",
    },
    "trained_on": {
        "subject": {"ModelInstance"},
        "object": {"Dataset"},
        "description": "A model instance was trained on a dataset.",
    },
    "derived_from": {
        "subject": {"ModelInstance", "Dataset", "Measurement"},
        "object": {"Study", "Dataset", "Method"},
        "description": "Derived or transferred from another artefact/work.",
    },
    "faster_than": {
        "subject": {"Method", "Software"},
        "object": {"Method", "Software"},
        "description": "A performance comparison about speed.",
    },
    "more_accurate_than": {
        "subject": {"Method", "Software", "ModelInstance"},
        "object": {"Method", "Software", "ModelInstance"},
        "description": "A performance comparison about accuracy.",
    },
    "cites_work": {
        "subject": {"Claim", "Study"},
        "object": {"Study"},
        "description": "Attribution edge from a claim/study to a cited work.",
    },
    "supports": {
        "subject": {"Measurement", "Study", "Claim"},
        "object": {"Claim"},
        "description": "Evidence supports a claim.",
    },
    "contradicts": {
        "subject": {"Claim", "Measurement"},
        "object": {"Claim", "Measurement"},
        "description": "A genuine contradiction candidate; requires conflict review.",
    },
}

DIRECTIONS = {"subject_to_object", "object_to_subject"}

QUERY_STATUSES = {"ok", "empty", "conflict", "unexpected_nonempty", "invalid"}


def describe() -> dict[str, Any]:
    return {
        "schema": SCHEMA_VOCAB,
        "node_types": NODE_TYPES,
        "instance_types": sorted(INSTANCE_TYPES),
        "mergeable_types": sorted(MERGEABLE_TYPES),
        "never_merge_types": sorted(NEVER_MERGE_TYPES),
        "mention_roles": MENTION_ROLES,
        "assertion_origins": ASSERTION_ORIGINS,
        "alignment_decisions": sorted(ALIGNMENT_DECISIONS),
        "match_bases": sorted(MATCH_BASES),
        "conflict_kinds": CONFLICT_KINDS,
        "condition_relations": sorted(CONDITION_RELATIONS),
        "edge_types": {
            name: {
                "subject": sorted(spec["subject"]),
                "object": sorted(spec["object"]),
                "description": spec["description"],
            }
            for name, spec in EDGE_TYPES.items()
        },
        "directions": sorted(DIRECTIONS),
        "query_statuses": sorted(QUERY_STATUSES),
    }


def validate_edge_type(edge_type: str, subject_type: str, object_type: str) -> tuple[bool, str]:
    spec = EDGE_TYPES.get(edge_type)
    if not spec:
        return False, f"edge_type_not_in_vocabulary:{edge_type}"
    if subject_type not in spec["subject"]:
        return False, f"subject_type_not_allowed:{subject_type}!{edge_type}"
    if object_type not in spec["object"]:
        return False, f"object_type_not_allowed:{object_type}!{edge_type}"
    return True, "ok"
