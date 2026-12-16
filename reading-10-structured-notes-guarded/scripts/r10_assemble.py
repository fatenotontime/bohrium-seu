"""Reading 10 assembler: CanonicalDocument/v1 + agent semantics -> StructuredNotes/v1 + result.json.

The Skill runs this in two ways:

1. ``--stage scaffold`` (no semantics file): immediately writes an honest early-partial
   result so a slow run still leaves a valid artifact. Every section is ``pending``.
2. ``--stage final --semantics semantics.json``: merges the agent's paragraph-purpose,
   atomic-claim and synonym notes, resolves every locator against the canonical document,
   writes the artifacts and then runs the deterministic gate.

Usage:
  python r10_assemble.py --case-dir <input> --canonical <canonical-document.json> \
      --stage scaffold|final [--semantics <semantics.json>] --out <output dir>
"""
from __future__ import annotations

import argparse
import datetime
import re
import sys
from pathlib import Path

from r10_common import (
    FIELD_NAMES,
    SCHEMA,
    SCHEMA_VERSION,
    atomic_write_json,
    build_block_index,
    is_back_matter,
    load_json,
    normalize_text,
    stable_id,
)
from r10_gate import apply_report, resolve_locator, run_gate


def now() -> str:
    return datetime.datetime.now(datetime.timezone.utc).isoformat()


def default_field():
    return {"value": None, "status": "not_reported", "evidence": [], "note": ""}


def section_path(section, by_id):
    titles = []
    node = section
    guard = 0
    while node is not None and guard < 10:
        if not node.get("synthetic"):
            titles.append(node.get("title", ""))
        parent = node.get("parent_id")
        node = by_id.get(parent)
        guard += 1
    titles.reverse()
    return titles


def auto_terms(statement):
    words = [w.lower() for w in re.findall(r"[A-Za-z][A-Za-z0-9\-]{3,}", statement or "")]
    seen = []
    for word in words:
        if word not in seen:
            seen.append(word)
    return seen[:12]


def build_notes(case_config, canonical, semantics, stage):
    source_id = canonical.get("source", {}).get("source_id")
    block_index = build_block_index(canonical)
    sections = canonical.get("sections", [])
    by_id = {s["section_id"]: s for s in sections}
    semantics = semantics or {}

    def resolve_list(items):
        out = []
        for locator in items or []:
            resolved, errors = resolve_locator(locator, block_index, source_id)
            if resolved:
                out.append(resolved)
        return out

    def resolve_numeric(fact, fallback):
        fact = dict(fact)
        fact["estimate"] = bool(fact.get("estimate"))
        fact["value"] = str(fact.get("value", ""))
        fact["unit"] = str(fact.get("unit", ""))
        fact["label"] = str(fact.get("label", ""))
        evidence = resolve_list(fact.get("evidence") or [])
        if not evidence:
            evidence = list(fallback)
        fact["evidence"] = evidence
        return fact

    # paper card
    paper_card = {}
    raw_card = semantics.get("paper_card") or {}
    for field_name in FIELD_NAMES:
        raw = raw_card.get(field_name) or {}
        field = default_field()
        field["value"] = raw.get("value")
        field["note"] = raw.get("note", "")
        status = raw.get("status")
        has_value = field["value"] not in (None, "", [], {})
        field["status"] = status or ("reported" if has_value else "not_reported")
        field["evidence"] = resolve_list(raw.get("evidence") or [])
        paper_card[field_name] = field

    # section notes
    note_status_by_section = {}
    section_notes = []
    raw_sections = semantics.get("sections") or {}
    for section in sections:
        sid = section["section_id"]
        raw = raw_sections.get(sid)
        if raw is None:
            note_status_by_section[sid] = "pending"
            continue
        note_status = raw.get("note_status") or ("excluded" if raw.get("exclusion_reason") else "noted")
        note_status_by_section[sid] = note_status
        note_id = stable_id("nte", sid)
        claims = []
        for claim in raw.get("claims") or []:
            statement = str(claim.get("statement", "")).strip()
            if not statement:
                continue
            claim_evidence = resolve_list(claim.get("evidence") or [])
            numeric = [resolve_numeric(fact, claim_evidence) for fact in (claim.get("numeric_facts") or [])]
            claims.append({
                "claim_id": stable_id("clm", note_id, statement),
                "statement": statement,
                "claim_type": claim.get("claim_type") or "author_stated",
                "support_status": claim.get("support_status") or "supported",
                "conditions": list(claim.get("conditions") or []),
                "numeric_facts": numeric,
                "evidence": claim_evidence,
            })
        section_notes.append({
            "note_id": note_id,
            "section_id": sid,
            "section_path": section_path(section, by_id),
            "purpose": str(raw.get("purpose", "")).strip(),
            "continuity": str(raw.get("continuity", "")).strip(),
            "conditions": list(raw.get("conditions") or []),
            "limitations": list(raw.get("limitations") or []),
            "atomic_claims": claims,
            "evidence": resolve_list(raw.get("evidence") or []),
            "note_status": note_status,
            "exclusion_reason": raw.get("exclusion_reason"),
        })

    # knowledge items
    knowledge_items = []
    for item in semantics.get("knowledge_items") or []:
        statement = str(item.get("statement", "")).strip()
        if not statement:
            continue
        item_type = item.get("type") or "finding"
        knowledge_items.append({
            "item_id": stable_id("ki", item_type, statement),
            "type": item_type,
            "statement": statement,
            "conditions": list(item.get("conditions") or []),
            "claim_type": item.get("claim_type") or "author_stated",
            "support_status": item.get("support_status") or "supported",
            "section_id": item.get("section_id"),
            "searchable_terms": list(item.get("searchable_terms") or auto_terms(statement)),
            "evidence": resolve_list(item.get("evidence") or []),
        })

    # reconciliation
    note_by_section = {n["section_id"]: n for n in section_notes}
    rec_sections = []
    for section in sections:
        sid = section["section_id"]
        note = note_by_section.get(sid)
        status = note_status_by_section.get(sid, "pending")
        rec_sections.append({
            "section_id": sid,
            "title": section["title"],
            "level": section["level"],
            "page_start": section.get("page_start"),
            "page_end": section.get("page_end"),
            "required": bool(section.get("note_required")),
            "note_status": status,
            "note_ids": [note["note_id"]] if note else [],
            "evidence_count": len(note.get("evidence", [])) if note else 0,
            "exclusion_reason": note.get("exclusion_reason") if note else None,
        })
    rec_fields = []
    for field_name in FIELD_NAMES:
        field = paper_card[field_name]
        rec_fields.append({
            "field": field_name,
            "status": field["status"],
            "value_present": field["value"] not in (None, "", [], {}),
            "evidence_count": len(field["evidence"]),
            "evidence_blocks": sorted({loc.get("block_id") for loc in field["evidence"]}),
        })
    evidence_locs = []
    for field in paper_card.values():
        evidence_locs += field["evidence"]
    for note in section_notes:
        evidence_locs += note["evidence"]
        for claim in note["atomic_claims"]:
            evidence_locs += claim["evidence"]
    for item in knowledge_items:
        evidence_locs += item["evidence"]
    source_pages = [loc.get("page") for loc in evidence_locs if loc.get("page") is not None]
    rec_sources = [{
        "source_id": source_id,
        "input_kind": canonical.get("source", {}).get("input_kind"),
        "path": canonical.get("source", {}).get("path"),
        "sha256": canonical.get("source", {}).get("sha256"),
        "page_range": [min(source_pages), max(source_pages)] if source_pages else None,
        "evidence_count": len(evidence_locs),
    }]
    rec_items = [{
        "item_id": item["item_id"],
        "type": item["type"],
        "section_id": item["section_id"],
        "support_status": item["support_status"],
        "evidence_count": len(item["evidence"]),
    } for item in knowledge_items]

    uncertainty = list(semantics.get("uncertainty") or [])
    for warning in canonical.get("warnings", []):
        entry = f"extraction: {warning}"
        if entry not in uncertainty:
            uncertainty.append(entry)
    if stage == "scaffold":
        uncertainty.append("early partial artifact written before the semantic note pass completed")
    else:
        marker = "deterministic gate result is not a semantic proof; human/independent semantic review remains external"
        if marker not in uncertainty:
            uncertainty.append(marker)

    change_records = list(canonical.get("change_records") or [])
    change_records += list(semantics.get("change_records") or [])
    change_records.append({"step": f"assemble_{stage}", "outcome": f"{len(section_notes)} section notes, {len(knowledge_items)} knowledge items"})

    notes = {
        "schema": SCHEMA,
        "schema_version": SCHEMA_VERSION,
        "case_id": case_config.get("case_id"),
        "document_id": canonical.get("document_id"),
        "generated_at": now(),
        "mode": semantics.get("mode") or "official",
        "source": canonical.get("source"),
        "paper_card": paper_card,
        "sections": [{
            "section_id": s["section_id"], "title": s["title"], "title_verbatim": s.get("title_verbatim", s["title"]),
            "level": s["level"], "order": s["order"], "page_start": s.get("page_start"), "page_end": s.get("page_end"),
            "block_ids": s.get("block_ids", []), "parent_id": s.get("parent_id"), "synthetic": bool(s.get("synthetic")),
            "note_required": bool(s.get("note_required")), "note_status": note_status_by_section.get(s["section_id"], "pending"),
            "note_ids": [n["note_id"] for n in section_notes if n["section_id"] == s["section_id"]],
            "exclusion_reason": (note_by_section.get(s["section_id"]) or {}).get("exclusion_reason"),
        } for s in sections],
        "section_notes": section_notes,
        "knowledge_items": knowledge_items,
        "reconciliation": {
            "sections": rec_sections,
            "fields": rec_fields,
            "sources": rec_sources,
            "knowledge_items": rec_items,
        },
        "uncertainty": uncertainty,
        "change_records": change_records,
        "deterministic_summary": {
            "sections_total": len(sections),
            "sections_required": sum(1 for s in sections if s.get("note_required")),
            "sections_noted": sum(1 for s in sections if note_status_by_section.get(s["section_id"]) == "noted"),
            "sections_excluded": sum(1 for s in sections if note_status_by_section.get(s["section_id"]) == "excluded"),
            "claims": sum(len(n["atomic_claims"]) for n in section_notes),
            "knowledge_items": len(knowledge_items),
            "evidence_locators": len(evidence_locs),
        },
    }
    return notes, paper_card, rec_sections, rec_fields, rec_sources


def build_result(case_config, canonical, notes, stage):
    contract = case_config.get("output_contract", {}) or {}
    result = {
        "case_id": case_config.get("case_id"),
        "result": {
            "paper_card": {name: field for name, field in notes["paper_card"].items()},
            "notes": {
                "section_notes": notes["section_notes"],
                "paper_card": notes["paper_card"],
                "knowledge_items": notes["knowledge_items"],
            },
            "reconciliation": notes["reconciliation"],
            "structured_notes": "structured-notes.json",
            "deterministic_summary": notes["deterministic_summary"],
            "gate": {"message": "deterministic gate not yet applied"},
        },
        "status": "partial",
        "sources": [{
            "source_id": notes["source"].get("source_id"),
            "type": notes["source"].get("input_kind"),
            "path": notes["source"].get("path"),
            "sha256": notes["source"].get("sha256"),
            "pages": notes["source"].get("pages"),
        }],
        "uncertainty": list(notes["uncertainty"]),
        "change_records": list(notes["change_records"]) + [{"step": "early_partial", "outcome": "valid partial result written before final gate"}],
        "local_contract_notes": contract.get("local_contract_notes", ""),
    }
    for key in contract:
        if key not in result:
            result[key] = None
    return result


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Reading 10 assembler")
    parser.add_argument("--case-dir", required=True)
    parser.add_argument("--canonical", required=True)
    parser.add_argument("--semantics")
    parser.add_argument("--stage", choices=["scaffold", "final"], default="scaffold")
    parser.add_argument("--out", required=True)
    parser.add_argument("--no-gate", action="store_true")
    args = parser.parse_args(argv)

    case_dir = Path(args.case_dir)
    out_dir = Path(args.out)
    out_dir.mkdir(parents=True, exist_ok=True)
    case_config = load_json(case_dir / "case.json")
    canonical = load_json(Path(args.canonical))
    semantics = load_json(Path(args.semantics)) if args.semantics and Path(args.semantics).is_file() else {}
    if args.stage == "final" and not semantics:
        print("error: --stage final requires an existing --semantics file", file=sys.stderr)
        return 2

    notes, _, _, _, _ = build_notes(case_config, canonical, semantics, args.stage)
    result = build_result(case_config, canonical, notes, args.stage)

    # Write the honest early partial first so a later failure still leaves valid artifacts.
    atomic_write_json(out_dir / "structured-notes.json", notes)
    atomic_write_json(out_dir / "result.json", result)

    if args.no_gate:
        print(f"wrote scaffold artifacts to {out_dir} (gate skipped)")
        return 0

    report = run_gate(case_dir, canonical, notes, result)
    atomic_write_json(out_dir / "gate-report.json", report)
    apply_report(out_dir / "result.json", out_dir / "structured-notes.json", report)
    print(json_summary(report, out_dir))
    return 0


def json_summary(report, out_dir) -> str:
    import json
    return json.dumps({
        "recommendation": report["recommendation"],
        "passed": report["passed"],
        "counts": report["counts"],
        "hard_errors": report["hard_errors"],
        "blocking": report["blocking"],
        "warnings": report["warnings"],
        "out": str(out_dir),
        "outputs": ["structured-notes.json", "result.json", "gate-report.json"],
    }, ensure_ascii=True)


if __name__ == "__main__":
    raise SystemExit(main())
