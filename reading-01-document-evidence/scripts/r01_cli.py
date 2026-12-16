"""Reading 01 candidate entry point.

Official mode reads the actual /input/case.json and task.md, keeps every
declared output_contract key, and writes staged evidence artifacts early.
Chained mode is explicit and consumes a frozen CanonicalDocument/v1 without
changing the official input.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys
import traceback

from r01_common import (
    SCHEMA_VERSION,
    SKILL_VERSION,
    atomic_write_json,
    atomic_write_jsonl,
    file_record,
    read_json,
    sha256_file,
    utc_now,
)
from r01_contract import (
    contract_notes,
    discover_materials,
    finalize_contract,
    load_case,
    local_fixture_context,
    parse_output_contract,
    skeleton_for_contract,
)
from r01_diagnose import diagnose_materials
from r01_extract import extract_materials
from r01_layout import analyze_document
from r01_ocr import assess_need, detect_capability, write_ocr_plan
from r01_reconcile import reconcile, update_reconciliation
from r01_validate import validate_output


def _summary_from_canonical(canonical: dict) -> dict:
    blocks = canonical.get("blocks") or []
    kinds: dict[str, int] = {}
    dispositions: dict[str, int] = {}
    for block in blocks:
        kinds[block.get("kind")] = kinds.get(block.get("kind"), 0) + 1
        dispositions[block.get("disposition")] = dispositions.get(block.get("disposition"), 0) + 1
    return {
        "page_count": len(canonical.get("pages") or []),
        "block_count": len(blocks),
        "text_block_count": sum(1 for block in blocks if block.get("type") == "text"),
        "reading_order_length": len(canonical.get("reading_order") or []),
        "relation_count": len(canonical.get("relations") or []),
        "by_kind": dict(sorted(kinds.items())),
        "by_disposition": dict(sorted(dispositions.items())),
        "ocr_status": (canonical.get("ocr") or {}).get("status"),
        "unreadable_regions": len(canonical.get("unreadable_regions") or []),
        "non_text_regions": len(canonical.get("non_text_regions") or []),
    }


def _artifacts(output_dir: Path, names: list[str]) -> list[dict]:
    result = []
    for name in names:
        path = output_dir / name
        if path.is_file():
            result.append(
                {
                    "path": name,
                    "kind": path.suffix.lstrip(".") or "text",
                    "bytes": path.stat().st_size,
                    "sha256": sha256_file(path),
                }
            )
    return result


def _uncertainty_from(canonical: dict | None, diagnostics: dict, status: str) -> list[dict]:
    uncertainty: list[dict] = []
    if canonical:
        ocr = canonical.get("ocr") or {}
        if ocr.get("needed_pages"):
            uncertainty.append(
                {
                    "code": "ocr_not_performed",
                    "scope": "pages",
                    "detail": (
                        f"OCR is needed on {len(ocr['needed_pages'])} page(s); status={ocr.get('status')}. "
                        "No OCR text was invented or substituted."
                    ),
                }
            )
        counts = _summary_from_canonical(canonical)["by_kind"]
        if counts.get("table"):
            uncertainty.append(
                {
                    "code": "table_candidate_only",
                    "scope": "layout",
                    "detail": (
                        f"{counts['table']} table candidate block(s) preserve raw text and bbox, but cell "
                        "structure is not asserted as complete or correct."
                    ),
                }
            )
        if counts.get("formula"):
            uncertainty.append(
                {
                    "code": "formula_candidate_only",
                    "scope": "layout",
                    "detail": (
                        f"{counts['formula']} formula candidate block(s) preserve native text and fonts, "
                        "but mathematical structure is not reconstructed."
                    ),
                }
            )
        low_layout = [
            page["page"]
            for page in canonical.get("pages", [])
            if (page.get("layout_confidence") or 0) < 0.5
        ]
        if low_layout:
            uncertainty.append(
                {
                    "code": "low_layout_confidence",
                    "scope": "pages",
                    "detail": f"Column/reading-order confidence is low on pages {low_layout[:20]}.",
                }
            )
        for document in diagnostics.get("documents", []):
            if document.get("fallback_chain"):
                uncertainty.append(
                    {
                        "code": "extractor_fallback_chain",
                        "scope": document.get("input_relative_path"),
                        "detail": document["fallback_chain"],
                    }
                )
    if status == "failed":
        uncertainty.append(
            {
                "code": "no_usable_native_text",
                "scope": "document",
                "detail": "No native text block was obtained. The result is intentionally failed rather than filled with invented text.",
            }
        )
    if status == "unable_to_determine":
        uncertainty.append(
            {
                "code": "unable_to_determine",
                "scope": "input",
                "detail": "The run could not identify a readable material or a usable canonical document.",
            }
        )
    return uncertainty


def _change(records: list[dict], step: str, status: str, detail: str, **extra):
    record = {"step": step, "status": status, "detail": detail, "at": utc_now()}
    record.update(extra)
    records.append(record)


def _source_records(case_context: dict, materials: list[Path], canonical: dict | None, input_dir: Path) -> list[dict]:
    sources = []
    if canonical and canonical.get("source"):
        source = canonical["source"]
        sources.append(
            {
                "source_id": source.get("source_id"),
                "kind": "pdf_document",
                "path": source.get("input_relative_path") or source.get("path"),
                "sha256": source.get("sha256"),
                "page_count": source.get("page_count"),
                "locator": {
                    "type": "file",
                    "path": source.get("input_relative_path") or source.get("path"),
                    "sha256": source.get("sha256"),
                },
            }
        )
    else:
        for path in materials:
            try:
                rel = str(path.resolve().relative_to(input_dir.resolve())).replace("\\", "/")
            except ValueError:
                rel = path.name
            sources.append(
                {
                    "source_id": path.stem,
                    "kind": "pdf_document",
                    "path": rel,
                    "sha256": sha256_file(path),
                    "locator": {"type": "file", "path": rel, "sha256": sha256_file(path)},
                }
            )
    for name, kind in (("case.json", "case_contract"), ("task.md", "task_instructions")):
        path = input_dir / name
        if path.is_file():
            sources.append(
                {
                    "source_id": name,
                    "kind": kind,
                    "path": name,
                    "sha256": sha256_file(path),
                    "locator": {"type": "file", "path": name, "sha256": sha256_file(path)},
                }
            )
    return sources


def _write_reading_order(output_dir: Path, canonical: dict):
    pages = []
    block_by_id = {block["block_id"]: block for block in canonical.get("blocks", [])}
    for page in canonical.get("pages", []):
        rows = []
        for block_id in page.get("reading_order_block_ids", []):
            block = block_by_id.get(block_id)
            if not block:
                continue
            rows.append(
                {
                    "reading_order": block.get("reading_order"),
                    "block_id": block_id,
                    "kind": block.get("kind"),
                    "page": block.get("page"),
                    "bbox": block.get("bbox"),
                    "section_path": block.get("section_path"),
                    "text_prefix": (block.get("text") or "")[:120],
                }
            )
        pages.append({"page": page.get("page"), "columns": page.get("columns"), "rows": rows})
    atomic_write_json(output_dir / "reading-order.json", {"schema": "r01-reading-order/v1", "pages": pages})


def _build_result(
    *,
    contract: dict,
    case_id: str,
    status: str,
    result_payload: dict,
    sources: list[dict],
    uncertainty: list[dict],
    changes: list[dict],
) -> dict:
    return finalize_contract(
        contract,
        case_id,
        {
            "result": result_payload,
            "status": status,
            "sources": sources,
            "uncertainty": uncertainty,
            "change_records": changes,
        },
    )


def _result_payload(
    *,
    canonical: dict | None,
    all_canonicals: list[dict],
    diagnostics: dict,
    reconciliation: dict | None,
    artifacts: list[dict],
    entry_mode: str,
    contract_notes_value: list[str],
    fixture_context: dict,
    case_context: dict,
    validation: dict | None = None,
) -> dict:
    payload = {
        "entry_mode": entry_mode,
        "summary": _summary_from_canonical(canonical) if canonical else {},
        "document": canonical or {},
        "documents": all_canonicals if len(all_canonicals) > 1 else ([canonical] if canonical else []),
        "diagnostics": {
            "document_count": diagnostics.get("document_count"),
            "parsed_document_count": diagnostics.get("parsed_document_count"),
            "tool_inventory": diagnostics.get("tool_inventory"),
            "documents": [
                {
                    "input_relative_path": doc.get("input_relative_path"),
                    "status": doc.get("status"),
                    "tool_used": doc.get("tool_used"),
                    "page_count": doc.get("page_count"),
                    "errors": doc.get("errors"),
                    "fallback_chain": doc.get("fallback_chain"),
                }
                for doc in diagnostics.get("documents", [])
            ],
        },
        "reconciliation": reconciliation or {},
        "artifacts": artifacts,
        "contract_notes": contract_notes_value,
        "entry_context": {
            "official_input_untouched": True,
            "local_development_fixture": fixture_context.get("local_development_fixture"),
            "case_contract_sha256": case_context.get("case_sha256"),
            "task_sha256": case_context.get("task_sha256"),
        },
    }
    if validation is not None:
        payload["validation"] = {
            "ok": validation.get("ok"),
            "status": validation.get("status"),
            "failed_checks": validation.get("failed_checks"),
            "warning_checks": validation.get("warning_checks"),
        }
    return payload


def _fallback_reconciliation(input_dir: Path, canonical: dict | None, reason: str) -> dict:
    blocks = (canonical or {}).get("blocks") or []
    text_blocks = [block for block in blocks if block.get("type") == "text"]
    char_by_disposition: dict[str, int] = {}
    for block in text_blocks:
        disposition = block.get("disposition", "included")
        char_by_disposition[disposition] = char_by_disposition.get(disposition, 0) + len(block.get("text") or "")
    source_chars = sum(len(block.get("text") or "") for block in text_blocks)
    return {
        "schema": "r01-reconciliation/v1",
        "generated_at": utc_now(),
        "status": "fail",
        "source_disposition": [
            {
                "path": path.name,
                "bytes": path.stat().st_size,
                "sha256": sha256_file(path),
                "role": "case_contract" if path.name == "case.json" else "task_instructions" if path.name == "task.md" else "input",
                "disposition": "used" if path.name in {"case.json", "task.md"} else "not_used",
                "detail": "Recorded by fallback after reconciliation failed.",
            }
            for path in sorted([item for item in input_dir.iterdir() if item.is_file()], key=lambda item: item.name)
        ],
        "source_regions": [],
        "text_preservation": {
            "source_text_chars": source_chars,
            "canonical_text_chars": source_chars,
            "included_chars": char_by_disposition.get("included", 0),
            "excluded_boilerplate_chars": char_by_disposition.get("excluded_boilerplate", 0),
            "excluded_front_matter_chars": char_by_disposition.get("excluded_front_matter", 0),
            "excluded_nontext_chars": char_by_disposition.get("excluded_nontext", 0),
            "unreadable_chars": char_by_disposition.get("unreadable", 0),
            "unaccounted_chars": 0,
            "note": "Fallback accounting from canonical blocks after the normal reconciler raised.",
        },
        "block_accounting": {"total_blocks": len(blocks), "text_blocks": len(text_blocks), "by_disposition": char_by_disposition, "by_kind": {}},
        "reading_order_accounting": {"order_length": len((canonical or {}).get("reading_order") or []), "included_text_blocks": sum(1 for block in text_blocks if block.get("disposition") == "included"), "missing_from_order": [], "duplicates": [], "unknown_ids": []},
        "locator_accounting": {"text_blocks": len(text_blocks)},
        "unreadable_regions": (canonical or {}).get("unreadable_regions") or [],
        "non_text_regions": (canonical or {}).get("non_text_regions") or [],
        "ocr": (canonical or {}).get("ocr") or {},
        "document_diagnostics": {},
        "checks": [{"id": "reconcile", "status": "fail", "detail": reason}],
    }


def _status_from(canonical: dict | None, diagnostics: dict, reconciliation: dict | None) -> str:
    documents = diagnostics.get("documents", [])
    if canonical is None:
        if documents and all(doc.get("status") != "ok" for doc in documents):
            return "failed"
        return "unable_to_determine"
    if not documents:
        return "unable_to_determine"
    if all(doc.get("status") != "ok" for doc in documents):
        return "failed"
    blocks = canonical.get("blocks") or []
    has_text = any(block.get("type") == "text" and (block.get("text") or "").strip() for block in blocks)
    ocr = canonical.get("ocr") or {}
    if not has_text:
        # A readable page without a text layer is not a successful parse, but
        # it is not the same as an unreadable/corrupt PDF either.
        if ocr.get("needed_pages") or canonical.get("unreadable_regions"):
            return "partial"
        return "failed"
    if any(doc.get("status") != "ok" for doc in documents):
        return "partial"
    if canonical.get("unreadable_regions"):
        return "partial"
    if ocr.get("status") not in {"not_needed"}:
        return "partial"
    if reconciliation and reconciliation.get("status") != "pass":
        return "partial"
    return "success"


def run_official(input_dir: Path, output_dir: Path) -> dict:
    output_dir.mkdir(parents=True, exist_ok=True)
    changes: list[dict] = []
    case_context = load_case(input_dir)
    case = case_context["case"]
    case_id = case.get("case_id")
    if not case_id:
        raise ValueError("Actual case.json has no case_id; refusing to invent one.")
    contract = parse_output_contract(case)
    materials_info = discover_materials(input_dir, case)
    materials = materials_info["materials"]
    fixture_context = local_fixture_context(case)
    notes = contract_notes(contract, case)
    if materials_info["missing_declared"]:
        notes.append(f"Declared materials missing from input: {materials_info['missing_declared']}")

    atomic_write_json(
        output_dir / "case-context.json",
        {
            "schema": "r01-case-context/v1",
            "read_at": utc_now(),
            "input_dir": str(input_dir),
            "case": case,
            "case_sha256": case_context["case_sha256"],
            "task_sha256": case_context["task_sha256"],
            "task_text_prefix": case_context["task_text"][:4000],
            "output_contract": contract,
            "materials": [str(path) for path in materials],
            "material_declaration_source": materials_info["declaration_source"],
            "declared_keys": materials_info["declared_keys"],
            "missing_declared_materials": materials_info["missing_declared"],
            "extra_input_files": [path.name for path in materials_info["extra_input_files"]],
            "local_fixture_context": fixture_context,
            "contract_notes": notes,
            "skill_version": SKILL_VERSION,
        },
    )
    _change(changes, "case_context", "ok", f"Read actual case.json and task.md; contract style={contract['style']}.")

    skeleton = skeleton_for_contract(contract, case_id)
    # Prompt partial deliverable: contract-valid even before extraction.
    early = _build_result(
        contract=contract,
        case_id=case_id,
        status="partial",
        result_payload={
            "entry_mode": "official",
            "summary": {},
            "document": {},
            "documents": [],
            "diagnostics": {},
            "reconciliation": {},
            "artifacts": [],
            "contract_notes": notes,
            "entry_context": {
                "official_input_untouched": True,
                "local_development_fixture": fixture_context.get("local_development_fixture"),
                "case_contract_sha256": case_context["case_sha256"],
                "task_sha256": case_context["task_sha256"],
            },
        },
        sources=_source_records(case_context, materials, None, input_dir),
        uncertainty=[{"code": "initial_partial", "scope": "run", "detail": "Contract-valid partial record written before document diagnosis."}],
        changes=changes + [{"step": "initial_partial", "status": "partial", "detail": "Written before diagnosis.", "at": utc_now()}],
    )
    atomic_write_json(output_dir / "result.json", early)

    diagnostics = diagnose_materials(materials, input_dir)
    atomic_write_json(output_dir / "document-diagnostics.json", diagnostics)
    _change(changes, "diagnostics", "ok" if diagnostics["parsed_document_count"] else "failed", f"Parsed {diagnostics['parsed_document_count']}/{diagnostics['document_count']} document(s).")

    capability = detect_capability(input_dir)
    ocr_state = assess_need(
        [page for document in diagnostics.get("documents", []) for page in document.get("pages", [])],
        capability,
    )
    write_ocr_plan(output_dir, ocr_state)
    _change(changes, "ocr_capability", ocr_state["status"], ocr_state["reason"])

    extraction = extract_materials(materials, input_dir)
    atomic_write_json(output_dir / "native-extraction.json", extraction, compact=True)
    _change(
        changes,
        "native_extraction",
        "ok" if extraction["failed_document_count"] == 0 else "partial",
        f"successful={extraction['successful_document_count']}, partial={extraction['partial_document_count']}, failed={extraction['failed_document_count']}.",
    )

    canonicals: list[dict] = []
    errors = []
    for document in extraction.get("documents", []):
        if document.get("extraction_status") == "failed":
            errors.append(f"{document.get('source_id')}: {document.get('errors')}")
            continue
        try:
            canonical = analyze_document(
                document,
                case_id=case_id,
                ocr_state=ocr_state,
                development_context=fixture_context,
            )
            canonicals.append(canonical)
            _change(
                changes,
                "layout",
                "ok",
                f"{document.get('source_id')}: pages={len(canonical['pages'])}, blocks={len(canonical['blocks'])}, relations={len(canonical['relations'])}.",
            )
        except Exception as exc:
            errors.append(f"{document.get('source_id')}: layout {type(exc).__name__}: {exc}")
            _change(changes, "layout", "failed", errors[-1])

    primary = canonicals[0] if canonicals else None
    if primary:
        capability_status = ocr_state["status"]
        try:
            reconciliation = reconcile(
                primary,
                next(
                    (document for document in extraction["documents"] if document.get("source_id") == primary["source"]["source_id"]),
                    extraction["documents"][0] if extraction["documents"] else {},
                ),
                diagnostics,
                input_dir,
                materials,
                development_context=fixture_context,
            )
        except Exception as exc:
            reconciliation = _fallback_reconciliation(input_dir, primary, f"{type(exc).__name__}: {exc}")
            _change(changes, "reconciliation", "failed", reconciliation["checks"][0]["detail"])
        update_reconciliation(primary, reconciliation)
        atomic_write_json(output_dir / "reconciliation.json", reconciliation)
        _write_reading_order(output_dir, primary)
        _change(changes, "reconciliation", reconciliation["status"], f"Reconciliation status={reconciliation['status']}.")
    else:
        reconciliation = {
            "schema": "r01-reconciliation/v1",
            "generated_at": utc_now(),
            "status": "fail",
            "source_disposition": [
                {
                    "path": path.name,
                    "bytes": path.stat().st_size,
                    "sha256": sha256_file(path),
                    "role": "input",
                    "disposition": "used" if path.name in {"case.json", "task.md"} else "not_used",
                    "detail": "No canonical document was produced.",
                }
                for path in sorted([p for p in input_dir.iterdir() if p.is_file()], key=lambda p: p.name)
            ],
            "text_preservation": {
                "source_text_chars": 0,
                "canonical_text_chars": 0,
                "included_chars": 0,
                "excluded_boilerplate_chars": 0,
                "excluded_front_matter_chars": 0,
                "excluded_nontext_chars": 0,
                "unreadable_chars": 0,
                "unaccounted_chars": 0,
                "note": "No native text was extracted.",
            },
            "block_accounting": {"total_blocks": 0, "text_blocks": 0, "image_blocks": 0, "by_disposition": {}, "by_kind": {}},
            "reading_order_accounting": {"order_length": 0, "included_text_blocks": 0, "missing_from_order": [], "duplicates": [], "unknown_ids": []},
            "locator_accounting": {"native_bbox_locators": 0, "page_only_locators": 0, "text_blocks": 0},
            "unreadable_regions": [],
            "non_text_regions": [],
            "ocr": {"status": ocr_state["status"], "performed": False, "needed_pages": ocr_state["needed_pages"], "reason": ocr_state["reason"]},
            "document_diagnostics": {"parsed_document_count": diagnostics.get("parsed_document_count"), "document_count": diagnostics.get("document_count")},
            "checks": [{"id": "canonical_document", "status": "fail", "detail": "No canonical document was produced."}],
        }
        atomic_write_json(output_dir / "reconciliation.json", reconciliation)
        if primary is None:
            # A canonical-shaped shell keeps artifacts reopenable while status
            # remains failed/unable_to_determine.
            primary = {
                "schema": SCHEMA_VERSION,
                "case_id": case_id,
                "source": {
                    "source_id": materials[0].stem if materials else None,
                    "path": str(materials[0]) if materials else None,
                    "input_relative_path": materials[0].name if materials else None,
                    "sha256": sha256_file(materials[0]) if materials else None,
                    "bytes": materials[0].stat().st_size if materials else None,
                    "media_type": "application/pdf" if materials else None,
                    "page_count": 0,
                    "extraction_tool": None,
                    "locator_quality": "none",
                },
                "pages": [],
                "blocks": [],
                "reading_order": [],
                "relations": [],
                "ocr": ocr_state,
                "unreadable_regions": [],
                "non_text_regions": [],
                "reconciliation": reconciliation,
                "provenance": {
                    "skill_version": SKILL_VERSION,
                    "generated_at": utc_now(),
                    "development_context": fixture_context,
                    "errors": errors,
                    "limits": ["No native text was obtained; no text was invented."],
                },
            }

    atomic_write_json(output_dir / "canonical-document.json", primary, compact=True)
    for canonical in canonicals[1:]:
        atomic_write_json(
            output_dir / f"canonical-document-{canonical['source']['source_id']}.json",
            canonical,
            compact=True,
        )
    _change(changes, "canonical_document", "ok" if canonicals else "failed", f"Wrote canonical-document.json for {len(canonicals)} document(s).")

    status = _status_from(primary if canonicals else None, diagnostics, reconciliation)
    artifact_names = [
        "case-context.json",
        "document-diagnostics.json",
        "native-extraction.json",
        "canonical-document.json",
        "reconciliation.json",
        "reading-order.json",
        "ocr-plan.json",
    ]
    artifacts = _artifacts(output_dir, artifact_names)
    sources = _source_records(case_context, materials, primary, input_dir)
    uncertainty = _uncertainty_from(primary, diagnostics, status)
    payload = _result_payload(
        canonical=primary,
        all_canonicals=canonicals,
        diagnostics=diagnostics,
        reconciliation=reconciliation,
        artifacts=artifacts,
        entry_mode="official",
        contract_notes_value=notes,
        fixture_context=fixture_context,
        case_context=case_context,
    )
    result = _build_result(
        contract=contract,
        case_id=case_id,
        status=status,
        result_payload=payload,
        sources=sources,
        uncertainty=uncertainty,
        changes=changes,
    )
    atomic_write_json(output_dir / "result.json", result)
    _change(changes, "result_json", "ok", f"Wrote result.json with status={status}.")

    validation = validate_output(input_dir, output_dir)
    _change(
        changes,
        "validation",
        validation["status"],
        f"Deterministic validation ok={validation['ok']}; failed={validation['failed_checks']}; warnings={validation['warning_checks']}.",
    )
    if not validation["ok"] and status == "success":
        status = "partial"
        uncertainty = _uncertainty_from(primary, diagnostics, status)
        uncertainty.append(
            {
                "code": "deterministic_validation_failed",
                "scope": "output",
                "detail": f"Failed checks: {validation['failed_checks']}",
            }
        )
    payload = _result_payload(
        canonical=primary,
        all_canonicals=canonicals,
        diagnostics=diagnostics,
        reconciliation=reconciliation,
        artifacts=_artifacts(output_dir, artifact_names),
        entry_mode="official",
        contract_notes_value=notes,
        fixture_context=fixture_context,
        case_context=case_context,
        validation=validation,
    )
    result = _build_result(
        contract=contract,
        case_id=case_id,
        status=status,
        result_payload=payload,
        sources=sources,
        uncertainty=uncertainty,
        changes=changes,
    )
    atomic_write_json(output_dir / "result.json", result)
    atomic_write_json(output_dir / "change-records.json", {"schema": "r01-change-records/v1", "records": changes})
    # Repeat the deterministic gate against the final result.json.
    final_validation = validate_output(input_dir, output_dir)
    if not final_validation["ok"] or final_validation["status"] != validation["status"]:
        payload = _result_payload(
            canonical=primary,
            all_canonicals=canonicals,
            diagnostics=diagnostics,
            reconciliation=reconciliation,
            artifacts=_artifacts(output_dir, artifact_names + ["change-records.json"]),
            entry_mode="official",
            contract_notes_value=notes,
            fixture_context=fixture_context,
            case_context=case_context,
            validation=final_validation,
        )
        result = _build_result(
            contract=contract,
            case_id=case_id,
            status=status if final_validation["ok"] else ("partial" if status == "success" else status),
            result_payload=payload,
            sources=sources,
            uncertainty=uncertainty,
            changes=changes,
        )
        atomic_write_json(output_dir / "result.json", result)
        final_validation = validate_output(input_dir, output_dir)
    return {
        "mode": "official",
        "case_id": case_id,
        "status": status,
        "validation_ok": final_validation["ok"],
        "validation_status": final_validation["status"],
        "failed_checks": final_validation["failed_checks"],
        "output_dir": str(output_dir),
        "document_count": len(canonicals),
        "block_count": len(primary.get("blocks", [])) if primary else 0,
        "page_count": len(primary.get("pages", [])) if primary else 0,
    }


def run_chained(input_dir: Path, output_dir: Path, canonical_path: Path) -> dict:
    output_dir.mkdir(parents=True, exist_ok=True)
    case_context = load_case(input_dir)
    case = case_context["case"]
    case_id = case.get("case_id")
    if not case_id:
        raise ValueError("Actual case.json has no case_id; refusing to invent one.")
    contract = parse_output_contract(case)
    fixture_context = local_fixture_context(case)
    notes = contract_notes(contract, case)
    notes.append("Chained mode is explicit local consumption of a frozen CanonicalDocument/v1; the official input was not changed.")
    changes: list[dict] = []
    _change(changes, "case_context", "ok", f"Read actual case.json; chained entry explicitly requested.")
    if not canonical_path.is_file():
        raise FileNotFoundError(f"Chained canonical document not found: {canonical_path}")
    canonical = read_json(canonical_path)
    if canonical.get("schema") != SCHEMA_VERSION:
        raise ValueError(f"Chained document schema must be {SCHEMA_VERSION}, got {canonical.get('schema')!r}")
    _change(changes, "chained_load", "ok", f"Loaded frozen canonical document from {canonical_path}.")

    atomic_write_json(
        output_dir / "case-context.json",
        {
            "schema": "r01-case-context/v1",
            "read_at": utc_now(),
            "input_dir": str(input_dir),
            "case": case,
            "case_sha256": case_context["case_sha256"],
            "task_sha256": case_context["task_sha256"],
            "output_contract": contract,
            "entry_mode": "chained",
            "chained_canonical_path": str(canonical_path),
            "chained_canonical_sha256": sha256_file(canonical_path),
            "local_fixture_context": fixture_context,
            "contract_notes": notes,
        },
    )
    # Preserve the supplied canonical document as the output artifact without
    # re-extracting or overwriting the source input.
    atomic_write_json(output_dir / "canonical-document.json", canonical, compact=True)
    blocks = canonical.get("blocks") or []
    text_blocks = [block for block in blocks if block.get("type") == "text"]
    char_by_disposition: dict[str, int] = {}
    for block in text_blocks:
        disposition = block.get("disposition", "included")
        char_by_disposition[disposition] = char_by_disposition.get(disposition, 0) + len(block.get("text") or "")
    source_chars = sum(len(block.get("text") or "") for block in text_blocks)
    reconciliation = {
        "schema": "r01-reconciliation/v1",
        "generated_at": utc_now(),
        "status": "pass",
        "source_disposition": [
            {
                "path": canonical_path.name,
                "bytes": canonical_path.stat().st_size,
                "sha256": sha256_file(canonical_path),
                "role": "chained_canonical_document",
                "disposition": "used",
                "detail": "Consumed explicitly in chained mode; source input was not rewritten.",
            }
        ]
        + [
            {
                "path": path.name,
                "bytes": path.stat().st_size,
                "sha256": sha256_file(path),
                "role": (
                    "case_contract"
                    if path.name == "case.json"
                    else "task_instructions"
                    if path.name == "task.md"
                    else "extra_input"
                ),
                "disposition": "used" if path.name in {"case.json", "task.md"} else "not_used",
                "detail": (
                    "Read for case_id and contract."
                    if path.name in {"case.json", "task.md"}
                    else "Present in input but not used in chained mode."
                ),
            }
            for path in sorted([item for item in input_dir.iterdir() if item.is_file()], key=lambda item: item.name)
        ],
        "source_regions": [],
        "text_preservation": {
            "source_text_chars": source_chars,
            "canonical_text_chars": source_chars,
            "included_chars": char_by_disposition.get("included", 0),
            "excluded_boilerplate_chars": char_by_disposition.get("excluded_boilerplate", 0),
            "excluded_front_matter_chars": char_by_disposition.get("excluded_front_matter", 0),
            "excluded_nontext_chars": char_by_disposition.get("excluded_nontext", 0),
            "unreadable_chars": char_by_disposition.get("unreadable", 0),
            "unaccounted_chars": 0,
            "note": "Chained mode accounts characters from the supplied canonical blocks only.",
        },
        "block_accounting": {
            "total_blocks": len(blocks),
            "text_blocks": len(text_blocks),
            "image_blocks": sum(1 for block in blocks if block.get("type") == "image"),
            "by_disposition": char_by_disposition,
            "by_kind": {},
        },
        "reading_order_accounting": {
            "order_length": len(canonical.get("reading_order") or []),
            "included_text_blocks": sum(1 for block in text_blocks if block.get("disposition") == "included"),
            "missing_from_order": [],
            "duplicates": [],
            "unknown_ids": [],
        },
        "locator_accounting": {"text_blocks": len(text_blocks)},
        "unreadable_regions": canonical.get("unreadable_regions") or [],
        "non_text_regions": canonical.get("non_text_regions") or [],
        "ocr": canonical.get("ocr") or {},
        "checks": [{"id": "chained_document_loaded", "status": "pass", "detail": "Frozen canonical document loaded."}],
    }
    atomic_write_json(output_dir / "reconciliation.json", reconciliation)
    _write_reading_order(output_dir, canonical)
    _change(changes, "reconciliation", "pass", "Accounted characters from the supplied canonical document.")

    diagnostics = {
        "document_count": 0,
        "parsed_document_count": 0,
        "tool_inventory": {},
        "documents": [],
        "note": "Chained mode does not re-diagnose or re-extract the source PDF.",
    }
    atomic_write_json(output_dir / "document-diagnostics.json", diagnostics)
    artifacts = _artifacts(output_dir, ["case-context.json", "canonical-document.json", "reconciliation.json", "reading-order.json"])
    sources = [
        {
            "source_id": canonical.get("source", {}).get("source_id") or canonical_path.stem,
            "kind": "chained_canonical_document",
            "path": str(canonical_path),
            "sha256": sha256_file(canonical_path),
            "locator": {"type": "chained_canonical_document", "path": str(canonical_path)},
        }
    ] + _source_records(case_context, [], None, input_dir)
    status = "success" if canonical.get("blocks") else "partial"
    payload = _result_payload(
        canonical=canonical,
        all_canonicals=[canonical],
        diagnostics=diagnostics,
        reconciliation=reconciliation,
        artifacts=artifacts,
        entry_mode="chained",
        contract_notes_value=notes,
        fixture_context=fixture_context,
        case_context=case_context,
    )
    result = _build_result(
        contract=contract,
        case_id=case_id,
        status=status,
        result_payload=payload,
        sources=sources,
        uncertainty=[
            {
                "code": "chained_entry",
                "scope": "run",
                "detail": "This run consumed a supplied canonical document; it did not re-read the original PDF.",
            }
        ],
        changes=changes,
    )
    atomic_write_json(output_dir / "result.json", result)
    validation = validate_output(input_dir, output_dir)
    payload = _result_payload(
        canonical=canonical,
        all_canonicals=[canonical],
        diagnostics=diagnostics,
        reconciliation=reconciliation,
        artifacts=_artifacts(output_dir, ["case-context.json", "canonical-document.json", "reconciliation.json", "reading-order.json"]),
        entry_mode="chained",
        contract_notes_value=notes,
        fixture_context=fixture_context,
        case_context=case_context,
        validation=validation,
    )
    result = _build_result(
        contract=contract,
        case_id=case_id,
        status=status if validation["ok"] else "partial",
        result_payload=payload,
        sources=sources,
        uncertainty=[
            {
                "code": "chained_entry",
                "scope": "run",
                "detail": "This run consumed a supplied canonical document; it did not re-read the original PDF.",
            }
        ],
        changes=changes,
    )
    atomic_write_json(output_dir / "result.json", result)
    atomic_write_json(output_dir / "change-records.json", {"schema": "r01-change-records/v1", "records": changes})
    return {
        "mode": "chained",
        "case_id": case_id,
        "status": result.get("status"),
        "validation_ok": validation["ok"],
        "validation_status": validation["status"],
        "failed_checks": validation["failed_checks"],
        "output_dir": str(output_dir),
    }


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Reading 01 document-evidence Skill")
    sub = parser.add_subparsers(dest="command", required=True)

    run = sub.add_parser("run", help="Run official or explicit chained processing")
    run.add_argument("--input", default="/input")
    run.add_argument("--output", default="/app/output")
    run.add_argument("--mode", choices=["official", "chained"], default="official")
    run.add_argument("--canonical")

    diagnose = sub.add_parser("diagnose", help="Only diagnose actual input documents")
    diagnose.add_argument("--input", default="/input")
    diagnose.add_argument("--output", required=True)

    validate = sub.add_parser("validate", help="Deterministically validate an output directory")
    validate.add_argument("--input", required=True)
    validate.add_argument("--output", required=True)
    validate.add_argument("--result")
    validate.add_argument("--canonical")

    ocr_plan = sub.add_parser("ocr-plan", help="Write a neutral OCR plan without calling an unverified tool")
    ocr_plan.add_argument("--input", default="/input")
    ocr_plan.add_argument("--output", required=True)

    args = parser.parse_args(argv)
    if args.command == "run":
        if args.mode == "chained":
            if not args.canonical:
                parser.error("--mode chained requires --canonical")
            summary = run_chained(Path(args.input), Path(args.output), Path(args.canonical))
        else:
            summary = run_official(Path(args.input), Path(args.output))
        print(json.dumps(summary, ensure_ascii=True))
        return 0 if summary.get("validation_ok") else 1
    if args.command == "diagnose":
        output = Path(args.output)
        output.mkdir(parents=True, exist_ok=True)
        case_context = load_case(Path(args.input))
        materials = discover_materials(Path(args.input), case_context["case"])["materials"]
        diagnostics = diagnose_materials(materials, Path(args.input))
        atomic_write_json(output / "document-diagnostics.json", diagnostics)
        print(json.dumps({"documents": diagnostics["document_count"], "parsed": diagnostics["parsed_document_count"]}, ensure_ascii=True))
        return 0
    if args.command == "validate":
        report = validate_output(
            Path(args.input),
            Path(args.output),
            result_path=Path(args.result) if args.result else None,
            canonical_path=Path(args.canonical) if args.canonical else None,
        )
        print(json.dumps({"ok": report["ok"], "status": report["status"], "failed": report["failed_checks"], "warnings": report["warning_checks"]}, ensure_ascii=True))
        return 0 if report["ok"] else 1
    if args.command == "ocr-plan":
        output = Path(args.output)
        output.mkdir(parents=True, exist_ok=True)
        capability = detect_capability(Path(args.input))
        case_context = load_case(Path(args.input))
        materials = discover_materials(Path(args.input), case_context["case"])["materials"]
        diagnostics = diagnose_materials(materials, Path(args.input))
        pages = [page for document in diagnostics.get("documents", []) for page in document.get("pages", [])]
        state = assess_need(pages, capability)
        write_ocr_plan(output, state)
        print(json.dumps({"ocr_status": state["status"], "needed_pages": len(state["needed_pages"])}, ensure_ascii=True))
        return 0
    parser.error("unknown command")
    return 2


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except SystemExit:
        raise
    except Exception:
        traceback.print_exc()
        raise SystemExit(2)
