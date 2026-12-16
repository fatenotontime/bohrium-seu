"""Reading 10 deterministic fidelity/determinism gate.

This gate checks contract shape, stable IDs, resolvable evidence, page ranges, quote
normalization, numeric facts, estimate markers, field/claim evidence and section coverage.
It is a deterministic consistency gate; it does NOT prove scientific truth.

Usage:
  python r10_gate.py --case-dir <input> --canonical <canonical-document.json> \
      --structured-notes <structured-notes.json> --result <result.json> \
      --out <gate-report.json> [--apply]
"""
from __future__ import annotations

import argparse
import datetime
import json
import sys
from pathlib import Path

from r10_common import (
    BACK_MATTER_KEYS,
    CLAIM_TYPES,
    FIELD_NAMES,
    FIELD_STATUS,
    KI_TYPES,
    NOTE_STATUS,
    SUPPORT_STATUS,
    atomic_write_json,
    build_block_index,
    has_approx_marker,
    load_json,
    normalize_text,
    numeric_tokens,
    page_bounds,
    quote_matches,
    stable_id,
)


def now() -> str:
    return datetime.datetime.now(datetime.timezone.utc).isoformat()


def check(checks, check_id, ok, severity="hard", detail=""):
    checks.append({"id": check_id, "ok": bool(ok), "severity": severity, "detail": detail})


def resolve_locator(locator, block_index, source_id):
    """Return (normalized_locator, errors). Does not mutate input."""
    errors = []
    if not isinstance(locator, dict):
        return None, ["locator is not an object"]
    out = dict(locator)
    out["source_id"] = locator.get("source_id") or source_id
    if out["source_id"] != source_id:
        errors.append(f"source_id {out['source_id']!r} != canonical source {source_id!r}")
    block_id = locator.get("block_id")
    block = block_index.get(block_id)
    if not block:
        errors.append(f"block_id {block_id!r} not found in canonical document")
        return out, errors
    block_page = block.get("page")
    locator_page = locator.get("page")
    if block_page is None:
        if locator_page not in (None, ""):
            errors.append(f"page {locator_page!r} given for pageless block {block_id}")
        out["page"] = None
    else:
        if locator_page is not None and locator_page != block_page:
            errors.append(f"page {locator_page!r} != canonical page {block_page!r} for block {block_id}")
        out["page"] = block_page
    quote = locator.get("quote", "")
    if not isinstance(quote, str) or len(normalize_text(quote)) < 8:
        errors.append("quote shorter than 8 normalized characters")
    elif len(normalize_text(quote)) > 400:
        errors.append("quote longer than 400 normalized characters")
    elif not quote_matches(quote, block.get("text", "")):
        errors.append(f"quote does not match block {block_id} under the documented normalization")
    if not out.get("section_id") and block.get("section_id"):
        out["section_id"] = block.get("section_id")
    return out, errors


def iter_evidence(notes):
    for field_name in FIELD_NAMES:
        field = (notes.get("paper_card") or {}).get(field_name) or {}
        for loc in field.get("evidence", []):
            yield f"paper_card.{field_name}", loc
    for note in notes.get("section_notes", []):
        for loc in note.get("evidence", []):
            yield f"note.{note.get('note_id')}", loc
        for claim in note.get("atomic_claims", []):
            for loc in claim.get("evidence", []):
                yield f"claim.{claim.get('claim_id')}", loc
            for fact in claim.get("numeric_facts", []):
                for loc in fact.get("evidence", []):
                    yield f"numeric.{claim.get('claim_id')}", loc
    for item in notes.get("knowledge_items", []):
        for loc in item.get("evidence", []):
            yield f"knowledge_item.{item.get('item_id')}", loc


def run_gate(case_dir, canonical, notes, result):
    checks = []
    case_config = load_json(Path(case_dir) / "case.json")
    contract = case_config.get("output_contract", {}) or {}
    case_id = case_config.get("case_id")
    source_id = (canonical.get("source") or {}).get("source_id")
    block_index = build_block_index(canonical)
    min_page, max_page = page_bounds(canonical)
    extraction_status = (canonical.get("extract") or {}).get("status")

    # 1. Original output contract.
    if not isinstance(result, dict):
        check(checks, "contract.result_object", False, detail="result.json is not an object")
        result = {}
    missing = [key for key in contract if key not in result]
    check(checks, "contract.keys", not missing, detail=f"missing: {missing}" if missing else f"{len(contract)} declared keys present")
    check(checks, "contract.case_id", result.get("case_id") == case_id, detail=f"result={result.get('case_id')!r} case={case_id!r}")

    # 2. StructuredNotes schema.
    check(checks, "notes.schema", notes.get("schema") == "StructuredNotes/v1", detail=str(notes.get("schema")))
    check(checks, "notes.case_id", notes.get("case_id") == case_id, detail=f"notes={notes.get('case_id')!r} case={case_id!r}")
    # The shared contract is authoritative, but a deployed Skill must not depend on the
    # repository layout: prefer the byte-identical copy shipped in references/, then schemas/,
    # and only then the in-repo shared/ location.
    schema_path = next(
        (
            candidate
            for candidate in (
                Path(__file__).resolve().parents[1] / "references" / "structured-notes.schema.json",
                Path(__file__).resolve().parents[1] / "schemas" / "structured-notes.schema.json",
                Path(__file__).resolve().parents[3] / "shared" / "structured-notes" / "structured-notes.schema.json",
            )
            if candidate.is_file()
        ),
        None,
    )
    if schema_path is not None:
        try:
            import jsonschema
            jsonschema.validate(notes, load_json(schema_path))
            check(checks, "notes.json_schema", True, detail=str(schema_path))
        except ImportError:
            # Guardrail (no silent degradation): a gate that could not run the schema
            # check has NOT passed it. Downgrade to a warning so the recommendation
            # becomes 'partial' instead of a false 'success'. "Not checked" != "passed".
            check(checks, "notes.json_schema", False, "warn",
                  "jsonschema not importable; schema NOT validated (degraded gate, not a pass); structural checks still run")
        except Exception as exc:  # noqa: BLE001
            check(checks, "notes.json_schema", False, detail=f"{type(exc).__name__}: {exc}")
    else:
        # Same rule: a missing schema is a skipped check, never a silent pass.
        check(checks, "notes.json_schema", False, "warn",
              "no StructuredNotes/v1 schema found; schema NOT validated (degraded gate, not a pass)")

    # 3. Extraction state.
    if extraction_status in ("unsupported", "failed"):
        check(checks, "extract.status", False, "blocking", f"extraction status {extraction_status!r}: {(canonical.get('extract') or {}).get('reason', '')}")
    else:
        check(checks, "extract.status", True, detail=f"extraction status {extraction_status!r}")
    if not block_index:
        check(checks, "extract.blocks", False, detail="no usable blocks")
    check(checks, "source.sha256", bool((canonical.get("source") or {}).get("sha256")), "info", "pdf/text/jats input hash recorded when available")

    # 4. Stable identifiers and uniqueness.
    section_ids = [s.get("section_id") for s in canonical.get("sections", [])]
    check(checks, "ids.sections_unique", len(section_ids) == len(set(section_ids)) and all(section_ids), detail=f"{len(section_ids)} section ids")
    note_ids = []
    duplicate_notes = []
    for note in notes.get("section_notes", []):
        note_id = note.get("note_id")
        expected = stable_id("nte", str(note.get("section_id")))
        if note_id != expected:
            check(checks, "ids.note_stable", False, detail=f"{note_id!r} != recomputed {expected!r}")
        if note_id in note_ids:
            duplicate_notes.append(note_id)
        note_ids.append(note_id)
    check(checks, "ids.notes_unique", not duplicate_notes, detail=f"{len(note_ids)} notes")

    claim_ids = []
    for note in notes.get("section_notes", []):
        for claim in note.get("atomic_claims", []):
            expected = stable_id("clm", str(note.get("note_id")), str(claim.get("statement", "")))
            if claim.get("claim_id") != expected:
                check(checks, "ids.claim_stable", False, detail=f"{claim.get('claim_id')!r} != recomputed {expected!r}")
            claim_ids.append(claim.get("claim_id"))
    check(checks, "ids.claims_unique", len(claim_ids) == len(set(claim_ids)), detail=f"{len(claim_ids)} claims")

    item_ids = []
    for item in notes.get("knowledge_items", []):
        expected = stable_id("ki", str(item.get("type")), str(item.get("statement", "")))
        if item.get("item_id") != expected:
            check(checks, "ids.item_stable", False, detail=f"{item.get('item_id')!r} != recomputed {expected!r}")
        item_ids.append(item.get("item_id"))
    check(checks, "ids.items_unique", len(item_ids) == len(set(item_ids)), detail=f"{len(item_ids)} knowledge items")

    # 5. Enumerations.
    enum_errors = []
    for field_name in FIELD_NAMES:
        field = (notes.get("paper_card") or {}).get(field_name)
        if not isinstance(field, dict):
            enum_errors.append(f"paper_card.{field_name} missing")
            continue
        if field.get("status") not in FIELD_STATUS:
            enum_errors.append(f"paper_card.{field_name}.status={field.get('status')!r}")
    for note in notes.get("section_notes", []):
        if note.get("note_status") not in NOTE_STATUS:
            enum_errors.append(f"note {note.get('note_id')} note_status")
        for claim in note.get("atomic_claims", []):
            if claim.get("claim_type") not in CLAIM_TYPES:
                enum_errors.append(f"claim {claim.get('claim_id')} claim_type")
            if claim.get("support_status") not in SUPPORT_STATUS:
                enum_errors.append(f"claim {claim.get('claim_id')} support_status")
    for item in notes.get("knowledge_items", []):
        if item.get("type") not in KI_TYPES:
            enum_errors.append(f"item {item.get('item_id')} type")
        if item.get("claim_type") not in CLAIM_TYPES:
            enum_errors.append(f"item {item.get('item_id')} claim_type")
        if item.get("support_status") not in SUPPORT_STATUS:
            enum_errors.append(f"item {item.get('item_id')} support_status")
    check(checks, "enums.valid", not enum_errors, detail="; ".join(enum_errors[:8]))

    # 6. Evidence resolution, page range and quote normalization.
    evidence_errors = []
    evidence_count = 0
    resolved_texts = {}
    for origin, locator in iter_evidence(notes):
        evidence_count += 1
        resolved, errors = resolve_locator(locator, block_index, source_id)
        if errors:
            evidence_errors.append(f"{origin}: " + "; ".join(errors))
        if resolved and resolved.get("block_id") in block_index:
            resolved_texts[resolved["block_id"]] = block_index[resolved["block_id"]]["text"]
            loc_event = resolved.get("section_id")
            block_section = block_index[resolved["block_id"]].get("section_id")
            if loc_event and block_section and loc_event != block_section:
                check(checks, "evidence.section_matches", True, "info", f"{origin}: locator section {loc_event} vs block section {block_section}")
    check(checks, "evidence.resolvable", not evidence_errors, detail="; ".join(evidence_errors[:8]))
    if min_page is not None:
        bad_pages = []
        for origin, locator in iter_evidence(notes):
            page = locator.get("page")
            if page is None:
                continue
            if not (min_page <= page <= max_page):
                bad_pages.append(f"{origin}: page {page} outside [{min_page},{max_page}]")
        check(checks, "evidence.page_range", not bad_pages, detail="; ".join(bad_pages[:8]))

    # 7. Paper-card field evidence.
    field_errors = []
    field_notes = []
    for field_name in FIELD_NAMES:
        field = (notes.get("paper_card") or {}).get(field_name) or {}
        status = field.get("status")
        value = field.get("value")
        has_value = value not in (None, "", [], {})
        evidence = field.get("evidence") or []
        if status in ("reported", "partially_reported"):
            if not has_value:
                field_errors.append(f"{field_name}: status {status} but empty value")
            if not evidence:
                field_errors.append(f"{field_name}: status {status} but no evidence")
        if has_value and status in ("unable_to_verify", "extraction_failed"):
            field_notes.append(f"{field_name}: value present while status {status}")
    check(checks, "fields.evidence", not field_errors, detail="; ".join(field_errors[:8]))
    check(checks, "fields.status_consistent", not field_notes, "warn", "; ".join(field_notes[:8]))

    # 8. Claims / knowledge items support evidence.
    claim_errors = []
    claim_warnings = []
    for note in notes.get("section_notes", []):
        for claim in note.get("atomic_claims", []):
            support = claim.get("support_status")
            evidence = claim.get("evidence") or []
            if support in ("supported", "partially_supported", "conflicted") and not evidence:
                claim_errors.append(f"claim {claim.get('claim_id')}: {support} without evidence")
            if support in ("not_reported", "unverifiable", "extraction_failed") and not evidence:
                claim_warnings.append(f"claim {claim.get('claim_id')}: {support}; surface in uncertainty")
    for item in notes.get("knowledge_items", []):
        if item.get("support_status") in ("supported", "partially_supported", "conflicted") and not (item.get("evidence") or []):
            claim_errors.append(f"knowledge item {item.get('item_id')}: support without evidence")
    check(checks, "claims.evidence", not claim_errors, detail="; ".join(claim_errors[:8]))
    check(checks, "claims.downgraded", not claim_warnings, "warn", "; ".join(claim_warnings[:8]))

    # 9. Numeric facts and estimate markers.
    numeric_errors = []
    numeric_warnings = []
    for note in notes.get("section_notes", []):
        for claim in note.get("atomic_claims", []):
            claim_locs = claim.get("evidence") or []
            for fact in claim.get("numeric_facts", []):
                locs = fact.get("evidence") or claim_locs
                texts = [block_index[l["block_id"]]["text"] for l in locs if l.get("block_id") in block_index]
                joined = " ".join(texts)
                tokens = numeric_tokens(str(fact.get("value", "")))
                missing = [token for token in tokens if token not in normalize_text(joined)]
                if not texts:
                    numeric_errors.append(f"claim {claim.get('claim_id')}: numeric fact without evidence")
                elif missing:
                    numeric_errors.append(f"claim {claim.get('claim_id')}: numeric value {fact.get('value')!r} not found in evidence ({missing})")
                quote_text = " ".join(str(l.get("quote", "")) for l in locs)
                marker = has_approx_marker(quote_text)
                if marker and not fact.get("estimate"):
                    numeric_errors.append(f"claim {claim.get('claim_id')}: approximate wording without estimate=true for {fact.get('value')!r}")
                if fact.get("estimate") and not marker:
                    numeric_warnings.append(f"claim {claim.get('claim_id')}: estimate=true but no approximate marker in quote")
                if tokens and joined:
                    fact_tokens = set(tokens)
                    for token in numeric_tokens(str(claim.get("statement", ""))):
                        if token not in fact_tokens and token not in normalize_text(joined):
                            numeric_warnings.append(f"claim {claim.get('claim_id')}: statement number {token} not in evidence or numeric_facts")
    check(checks, "numeric.match", not numeric_errors, detail="; ".join(numeric_errors[:8]))
    check(checks, "numeric.estimate_marked", not numeric_warnings, "warn", "; ".join(numeric_warnings[:8]))

    # 10. Section coverage / explicit exclusion.
    notes_by_section = {}
    for note in notes.get("section_notes", []):
        notes_by_section.setdefault(note.get("section_id"), []).append(note)
    coverage_errors = []
    coverage_info = []
    covered = 0
    excluded = 0
    for section in canonical.get("sections", []):
        sid = section.get("section_id")
        section_notes = notes_by_section.get(sid, [])
        statuses = [n.get("note_status") for n in section_notes]
        is_noted = "noted" in statuses
        is_excluded = "excluded" in statuses and all(
            n.get("exclusion_reason") for n in section_notes if n.get("note_status") == "excluded"
        )
        if is_noted:
            covered += 1
        if is_excluded:
            excluded += 1
        if section.get("note_required") and not (is_noted or is_excluded):
            coverage_errors.append(f"required section {sid} ({section.get('title')!r}) not noted or excluded")
        if not section.get("note_required") and not is_noted and not is_excluded and section.get("level") == 2:
            coverage_info.append(f"level-2 section {sid} ({section.get('title')!r}) has no note")
    check(checks, "sections.coverage", not coverage_errors, detail="; ".join(coverage_errors[:8]))
    check(checks, "sections.optional_missing", not coverage_info, "info", "; ".join(coverage_info[:8]))

    # 11. Reconciliation consistency.
    reconciliation = result.get("result", {}).get("reconciliation") if isinstance(result.get("result"), dict) else {}
    reconciliation = reconciliation or {}
    rec_sections = reconciliation.get("sections") or []
    rec_fields = reconciliation.get("fields") or []
    rec_sources = reconciliation.get("sources") or []
    rec_section_ids = {row.get("section_id") for row in rec_sections if isinstance(row, dict)}
    all_section_ids = set(section_ids)
    missing_rec_sections = all_section_ids - rec_section_ids
    check(checks, "reconciliation.sections", not missing_rec_sections, detail=f"missing section rows: {sorted(missing_rec_sections)[:8]}")
    rec_field_names = {row.get("field") for row in rec_fields if isinstance(row, dict)}
    missing_fields = set(FIELD_NAMES) - rec_field_names
    check(checks, "reconciliation.fields", not missing_fields, detail=f"missing field rows: {sorted(missing_fields)}")
    if result.get("sources"):
        check(checks, "reconciliation.sources", bool(rec_sources), detail=f"{len(rec_sources)} source rows")
    else:
        check(checks, "result.sources", False, detail="result.sources is empty")

    # 12. Module mode contract.
    check(checks, "mode.recorded", notes.get("mode") in ("official", "chained"), detail=str(notes.get("mode")))

    hard = [c for c in checks if not c["ok"] and c["severity"] == "hard"]
    blocking = [c for c in checks if not c["ok"] and c["severity"] == "blocking"]
    warnings = [c for c in checks if not c["ok"] and c["severity"] == "warn"]
    infos = [c for c in checks if not c["ok"] and c["severity"] == "info"]
    if blocking:
        recommendation = "unable_to_determine"
    elif hard or warnings:
        recommendation = "partial"
    else:
        recommendation = "success"
    report = {
        "schema": "r10-gate-report/v1",
        "generated_at": now(),
        "case_id": case_id,
        "source_id": source_id,
        "input_kind": (canonical.get("source") or {}).get("input_kind"),
        "extraction_status": extraction_status,
        "recommendation": recommendation,
        "passed": recommendation == "success",
        "counts": {
            "checks": len(checks),
            "hard_errors": len(hard),
            "blocking": len(blocking),
            "warnings": len(warnings),
            "info": len(infos),
            "evidence_locators": evidence_count,
            "sections_total": len(section_ids),
            "sections_covered": covered,
            "sections_excluded": excluded,
            "claims": len(claim_ids),
            "knowledge_items": len(item_ids),
        },
        "hard_errors": [c["id"] for c in hard],
        "blocking": [c["id"] for c in blocking],
        "warnings": [c["id"] for c in warnings],
        "info": [c["id"] for c in infos],
        "checks": checks,
        "not_checked": [
            "semantic faithfulness of wording and causal scale (requires human/independent semantic review)",
            "completeness against a hidden gold annotation",
            "table/figure/equation reconstruction",
        ],
    }
    return report


def apply_report(result_path, notes_path, report):
    result_path = Path(result_path)
    result = load_json(result_path)
    result["status"] = report["recommendation"]
    result.setdefault("result", {})["gate"] = {
        "schema": report["schema"],
        "recommendation": report["recommendation"],
        "passed": report["passed"],
        "counts": report["counts"],
        "hard_errors": report["hard_errors"],
        "blocking": report["blocking"],
        "warnings": report["warnings"],
        "report": "gate-report.json",
    }
    uncertainty = list(result.get("uncertainty") or [])
    for item in report["hard_errors"] + report["blocking"]:
        entry = f"deterministic gate failed: {item}"
        if entry not in uncertainty:
            uncertainty.append(entry)
    for item in report["warnings"]:
        entry = f"deterministic gate warning: {item}"
        if entry not in uncertainty:
            uncertainty.append(entry)
    result["uncertainty"] = uncertainty
    records = list(result.get("change_records") or [])
    records.append({
        "step": "deterministic_gate",
        "outcome": f"recommendation={report['recommendation']} hard={report['counts']['hard_errors']} warnings={report['counts']['warnings']}",
    })
    result["change_records"] = records
    atomic_write_json(result_path, result)

    notes_path = Path(notes_path)
    if notes_path.is_file():
        notes = load_json(notes_path)
        notes["gate"] = {"recommendation": report["recommendation"], "passed": report["passed"], "counts": report["counts"]}
        atomic_write_json(notes_path, notes)
    return result


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Reading 10 deterministic gate")
    parser.add_argument("--case-dir", required=True)
    parser.add_argument("--canonical", required=True)
    parser.add_argument("--structured-notes", required=True)
    parser.add_argument("--result", required=True)
    parser.add_argument("--out", required=True)
    parser.add_argument("--apply", action="store_true", help="write recommendation back into result.json")
    args = parser.parse_args(argv)
    canonical = load_json(Path(args.canonical))
    notes = load_json(Path(args.structured_notes))
    result = load_json(Path(args.result))
    report = run_gate(args.case_dir, canonical, notes, result)
    atomic_write_json(Path(args.out), report)
    if args.apply:
        apply_report(args.result, args.structured_notes, report)
    print(json.dumps({
        "recommendation": report["recommendation"],
        "passed": report["passed"],
        "counts": report["counts"],
        "hard_errors": report["hard_errors"],
        "blocking": report["blocking"],
    }, ensure_ascii=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
