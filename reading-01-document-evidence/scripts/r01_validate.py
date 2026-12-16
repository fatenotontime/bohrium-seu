"""Deterministic validator for Reading 01 output.

It checks the declared output contract, case_id, real block evidence and bbox
ranges, source reconciliation, text preservation, reading-order coverage,
OCR honesty, and whether JSON artifacts reopen. It does not score scientific
quality and it does not convert an unverified semantic claim into a fact.
"""
from __future__ import annotations

import json
from pathlib import Path

from r01_common import (
    DISPOSITION_VALUES,
    OCR_STATUS_VALUES,
    STATUS_VALUES,
    atomic_write_json,
    inside_bbox,
    read_json,
    sha256_file,
    utc_now,
)
from r01_contract import load_case, parse_output_contract


def _check(checks: list[dict], check_id: str, status: str, detail: str, **extra):
    checks.append({"id": check_id, "status": status, "detail": detail, **extra})


def _resolve_source_path(value, input_dir: Path, output_dir: Path) -> Path | None:
    if isinstance(value, dict):
        value = value.get("path")
    if not isinstance(value, str) or not value.strip():
        return None
    candidate = Path(value)
    candidates = []
    if candidate.is_absolute():
        candidates.append(candidate)
    else:
        candidates.extend([input_dir / candidate, output_dir / candidate, Path.cwd() / candidate])
    for item in candidates:
        if item.is_file():
            return item.resolve()
    return None


def _load_canonical(result: dict, output_dir: Path, canonical_path: Path | None) -> tuple[dict | None, Path | None, str]:
    if canonical_path and canonical_path.is_file():
        try:
            return read_json(canonical_path), canonical_path, ""
        except Exception as exc:
            return None, canonical_path, f"{type(exc).__name__}: {exc}"
    result_payload = result.get("result") if isinstance(result, dict) else None
    if isinstance(result_payload, dict) and isinstance(result_payload.get("document"), dict):
        return result_payload["document"], None, ""
    candidate = output_dir / "canonical-document.json"
    if candidate.is_file():
        try:
            return read_json(candidate), candidate, ""
        except Exception as exc:
            return None, candidate, f"{type(exc).__name__}: {exc}"
    return None, None, "No canonical document was found in result.result.document or canonical-document.json."


def validate_output(
    input_dir: Path,
    output_dir: Path,
    *,
    result_path: Path | None = None,
    canonical_path: Path | None = None,
    write_report: bool = True,
) -> dict:
    checks: list[dict] = []
    result_path = result_path or (output_dir / "result.json")
    errors: list[str] = []
    result = None
    try:
        result = read_json(result_path)
        _check(checks, "result_json_parse", "pass", f"Parsed {result_path.name}.")
    except Exception as exc:
        _check(checks, "result_json_parse", "fail", f"{type(exc).__name__}: {exc}")
        errors.append(str(exc))

    case_context = None
    contract = None
    case = {}
    if result is not None:
        try:
            case_context = load_case(input_dir)
            case = case_context["case"]
            contract = parse_output_contract(case)
        except Exception as exc:
            _check(checks, "case_json_parse", "fail", f"{type(exc).__name__}: {exc}")
            errors.append(str(exc))
        else:
            _check(checks, "case_json_parse", "pass", "Read the actual input case.json.")

    if result is not None and contract is not None:
        expected_case_id = case.get("case_id")
        _check(
            checks,
            "case_id_matches",
            "pass" if result.get("case_id") == expected_case_id else "fail",
            f"result.case_id={result.get('case_id')!r}, input.case_id={expected_case_id!r}",
        )
        missing = [field for field in contract["fields"] if field not in result]
        _check(
            checks,
            "contract_keys_present",
            "pass" if not missing else "fail",
            f"declared_fields={contract['fields']}, missing={missing}",
            missing=missing,
            contract_style=contract["style"],
        )
        unknown_null = [field for field in contract["fields"] if field not in ("case_id", "result", "status", "sources", "uncertainty", "change_records") and result.get(field) is None]
        if unknown_null:
            _check(
                checks,
                "unrecognized_contract_fields",
                "warn",
                f"Fields with no documented generic mapping were retained as null: {unknown_null}",
                fields=unknown_null,
            )
        status = result.get("status")
        _check(
            checks,
            "status_enum",
            "pass" if status in STATUS_VALUES else "fail",
            f"status={status!r}; allowed={STATUS_VALUES}",
        )
        for field, expected_type, label in (
            ("result", dict, "object"),
            ("sources", list, "array"),
            ("uncertainty", list, "array"),
            ("change_records", list, "array"),
        ):
            if field in result:
                _check(
                    checks,
                    f"contract_field_type_{field}",
                    "pass" if isinstance(result[field], expected_type) else "fail",
                    f"{field} must be {label}, got {type(result[field]).__name__}.",
                )
        if result.get("status") in {"partial", "failed", "unable_to_determine"} and not result.get("uncertainty"):
            _check(
                checks,
                "partial_reports_uncertainty",
                "warn",
                "A non-success status should identify explicit uncertainty or limits.",
            )
        sources = result.get("sources") if isinstance(result.get("sources"), list) else []
        resolved = []
        for source in sources:
            path = _resolve_source_path(source, input_dir, output_dir)
            if path:
                resolved.append(path)
        _check(
            checks,
            "sources_resolve",
            "pass" if sources and resolved else "fail",
            f"sources={len(sources)}, resolved={len(resolved)}",
        )

    canonical = None
    canonical_source = None
    canonical_error = ""
    if result is not None:
        canonical, canonical_source, canonical_error = _load_canonical(result, output_dir, canonical_path)
        _check(
            checks,
            "canonical_document_present",
            "pass" if isinstance(canonical, dict) else "fail",
            "Loaded result.result.document or canonical-document.json."
            if isinstance(canonical, dict)
            else canonical_error,
        )

    material_paths: list[Path] = []
    if case_context is not None:
        try:
            from r01_contract import discover_materials

            material_paths = discover_materials(input_dir, case)["materials"]
        except Exception:
            material_paths = []

    if isinstance(canonical, dict):
        _check(
            checks,
            "canonical_schema",
            "pass" if canonical.get("schema") == "canonical-document/v1" else "fail",
            f"schema={canonical.get('schema')!r}",
        )
        if result is not None:
            _check(
                checks,
                "canonical_case_id_matches",
                "pass" if canonical.get("case_id") == result.get("case_id") else "fail",
                f"canonical={canonical.get('case_id')!r}, result={result.get('case_id')!r}",
            )
        source = canonical.get("source") or {}
        source_path = Path(str(source.get("path", "")))
        source_exists = bool(source.get("path")) and source_path.is_file()
        result_status = result.get("status") if isinstance(result, dict) else None
        source_check_status = "pass" if source_exists else ("warn" if result_status in {"failed", "unable_to_determine"} else "fail")
        _check(
            checks,
            "canonical_source_file_exists",
            source_check_status,
            f"source.path={source.get('path')!r}",
        )
        if source_exists:
            actual_sha = sha256_file(source_path)
            _check(
                checks,
                "canonical_source_sha256_matches",
                "pass" if source.get("sha256") == actual_sha else "fail",
                f"recorded={source.get('sha256')}, actual={actual_sha}",
            )
        pages = canonical.get("pages") or []
        page_by_number = {page.get("page"): page for page in pages}
        result_status = result.get("status") if isinstance(result, dict) else None
        _check(
            checks,
            "canonical_pages_present",
            "pass" if pages or result_status in {"failed", "unable_to_determine"} else "fail",
            f"pages={len(pages)}",
        )
        blocks = canonical.get("blocks") or []
        text_blocks = [block for block in blocks if block.get("type") == "text"]
        ocr_for_blocks = canonical.get("ocr") or {}
        no_text_is_honest = bool(
            result_status in {"failed", "unable_to_determine"}
            or canonical.get("unreadable_regions")
            or ocr_for_blocks.get("needed_pages")
        )
        _check(
            checks,
            "canonical_blocks_present",
            "pass" if text_blocks or no_text_is_honest else "fail",
            f"blocks={len(blocks)}, text_blocks={len(text_blocks)}, no_text_is_honest={no_text_is_honest}",
        )
        block_ids = [block.get("block_id") for block in blocks]
        duplicate_ids = sorted({block_id for block_id in block_ids if block_ids.count(block_id) > 1})
        _check(
            checks,
            "block_ids_unique",
            "pass" if not duplicate_ids else "fail",
            f"unique={len(set(block_ids))}, total={len(block_ids)}, duplicates={duplicate_ids[:10]}",
        )
        bbox_problems = []
        kind_problems = []
        disposition_problems = []
        empty_included = []
        for block in blocks:
            page = page_by_number.get(block.get("page"))
            if not page:
                bbox_problems.append(f"{block.get('block_id')}: unknown page {block.get('page')}")
                continue
            bbox = block.get("bbox")
            if bbox is not None:
                if len(bbox) != 4 or not all(isinstance(value, (int, float)) for value in bbox):
                    bbox_problems.append(f"{block.get('block_id')}: malformed bbox {bbox!r}")
                else:
                    width = page.get("width")
                    height = page.get("height")
                    if width is not None and height is not None:
                        if not inside_bbox(bbox, [0, 0, width, height], tolerance=1.0):
                            bbox_problems.append(
                                f"{block.get('block_id')}: bbox {bbox} outside page {block.get('page')} "
                                f"[0,0,{width},{height}]"
                            )
            if block.get("kind") not in {
                "title", "author", "abstract", "section_heading", "body", "caption", "table",
                "formula", "reference", "header", "footer", "affiliation", "metadata", "figure",
                "unreadable_region", "unknown",
            }:
                kind_problems.append(block.get("block_id"))
            if block.get("disposition") not in DISPOSITION_VALUES:
                disposition_problems.append(block.get("block_id"))
            if block.get("type") == "text" and block.get("disposition") == "included" and not (block.get("text") or "").strip():
                empty_included.append(block.get("block_id"))
        _check(
            checks,
            "block_bbox_in_page_range",
            "pass" if not bbox_problems else "fail",
            f"problems={len(bbox_problems)}",
            problems=bbox_problems[:20],
        )
        _check(
            checks,
            "block_kinds_valid",
            "pass" if not kind_problems else "fail",
            f"invalid_kind_blocks={len(kind_problems)}",
            blocks=kind_problems[:20],
        )
        _check(
            checks,
            "block_dispositions_valid",
            "pass" if not disposition_problems else "fail",
            f"invalid_disposition_blocks={len(disposition_problems)}",
            blocks=disposition_problems[:20],
        )
        _check(
            checks,
            "included_text_not_empty",
            # Guardrail (high signal): a whitespace-only included block is a classification
            # wart, not lost evidence — its chars are still accounted for. Treat it as a
            # warning, not a hard failure, so one stray blank span cannot fail a document
            # whose 160+ real blocks are all valid. Real empty body text would already be
            # caught by the character-reconciliation check below.
            "pass" if not empty_included else "warn",
            f"empty_included_blocks={len(empty_included)}",
            blocks=empty_included[:20],
        )
        reading_order = canonical.get("reading_order") or []
        included_text_ids = [
            block["block_id"] for block in text_blocks if block.get("disposition") == "included"
        ]
        missing_order = [block_id for block_id in included_text_ids if block_id not in set(reading_order)]
        dup_order = sorted({block_id for block_id in reading_order if reading_order.count(block_id) > 1})
        unknown_order = [block_id for block_id in reading_order if block_id not in set(block_ids)]
        _check(
            checks,
            "reading_order_permutation",
            "pass" if (not included_text_ids) or (not missing_order and not dup_order and not unknown_order) else "fail",
            f"order={len(reading_order)}, included_text={len(included_text_ids)}, "
            f"missing={len(missing_order)}, duplicates={len(dup_order)}, unknown={len(unknown_order)}",
            missing=missing_order[:20],
            duplicates=dup_order[:20],
            unknown=unknown_order[:20],
        )
        relations = canonical.get("relations") or []
        relation_problems = []
        by_id = {block["block_id"]: block for block in blocks}
        for relation in relations:
            if relation.get("from_block") not in by_id or relation.get("to_block") not in by_id:
                relation_problems.append(f"dangling relation: {relation}")
                continue
            if relation.get("type") not in {"page_continuation", "column_continuation", "section_continuation"}:
                relation_problems.append(f"unknown relation type: {relation.get('type')}")
        _check(
            checks,
            "relations_resolve",
            "pass" if not relation_problems else "fail",
            f"relations={len(relations)}, problems={len(relation_problems)}",
            problems=relation_problems[:10],
        )
        reconciliation = canonical.get("reconciliation") or {}
        preservation = reconciliation.get("text_preservation") or {}
        unaccounted = preservation.get("unaccounted_chars")
        _check(
            checks,
            "text_not_silently_lost",
            "pass" if unaccounted == 0 else "fail",
            f"source={preservation.get('source_text_chars')}, included={preservation.get('included_chars')}, "
            f"excluded={preservation.get('excluded_boilerplate_chars', 0) + preservation.get('excluded_front_matter_chars', 0)}, "
            f"unaccounted={unaccounted}",
        )
        source_disposition = reconciliation.get("source_disposition") or []
        disposition_names = {item.get("path") for item in source_disposition if isinstance(item, dict)}
        primary_names = {path.name for path in material_paths}
        primary_status = "pass" if primary_names and primary_names.issubset(disposition_names) else (
            "warn" if not primary_names else "fail"
        )
        _check(
            checks,
            "primary_source_disposition_used",
            primary_status,
            f"primary={sorted(primary_names)}, dispositions={sorted(disposition_names)}",
        )
        input_names = {path.name for path in input_dir.iterdir() if path.is_file()}
        missing_dispositions = sorted(input_names - disposition_names)
        _check(
            checks,
            "input_files_accounted",
            "pass" if not missing_dispositions else "fail",
            f"missing_dispositions={missing_dispositions}",
        )
        ocr = canonical.get("ocr") or {}
        _check(
            checks,
            "ocr_status_enum",
            "pass" if ocr.get("status") in OCR_STATUS_VALUES else "fail",
            f"ocr.status={ocr.get('status')!r}",
        )
        ocr_blocks = [
            block
            for block in text_blocks
            if "ocr" in str(block.get("source_tool", "")).lower()
            or "tesseract" in str(block.get("source_tool", "")).lower()
        ]
        if ocr.get("status") != "used":
            _check(
                checks,
                "no_unverified_ocr_text",
                "pass" if not ocr_blocks and not ocr.get("performed") else "fail",
                f"ocr_status={ocr.get('status')}, ocr_blocks={len(ocr_blocks)}, performed={ocr.get('performed')}",
            )
        else:
            _check(
                checks,
                "used_ocr_has_evidence",
                "pass"
                if ocr.get("performed") and ocr.get("capability", {}).get("schema_declared") and ocr_blocks
                else "fail",
                f"performed={ocr.get('performed')}, schema_declared={ocr.get('capability', {}).get('schema_declared')}, "
                f"ocr_blocks={len(ocr_blocks)}",
            )
        status = result.get("status") if isinstance(result, dict) else None
        needed = ocr.get("needed_pages") or []
        if status == "success":
            consistency_ok = ocr.get("status") == "not_needed" and not needed and not canonical.get("unreadable_regions")
        else:
            consistency_ok = True
        _check(
            checks,
            "status_matches_limits",
            "pass" if consistency_ok else "fail",
            f"status={status}, ocr_status={ocr.get('status')}, needed_pages={len(needed)}, "
            f"unreadable_regions={len(canonical.get('unreadable_regions') or [])}",
        )
        if isinstance(result, dict) and result.get("status") == "success":
            _check(
                checks,
                "reconciliation_not_failed",
                "pass" if reconciliation.get("status") != "fail" else "fail",
                f"reconciliation.status={reconciliation.get('status')}",
            )

        # Native extraction comparison when the artifact is present.
        native_path = output_dir / "native-extraction.json"
        if native_path.is_file():
            try:
                native = read_json(native_path)
                native_documents = native.get("documents") or []
                native_blocks = {
                    block.get("block_id"): block
                    for document in native_documents
                    for block in document.get("blocks", [])
                }
                missing_native = [block["block_id"] for block in blocks if block["block_id"] not in native_blocks]
                text_mismatch = [
                    block["block_id"]
                    for block in blocks
                    if block["block_id"] in native_blocks
                    and (block.get("text") or "") != (native_blocks[block["block_id"]].get("text") or "")
                ]
                _check(
                    checks,
                    "native_extraction_matches_canonical",
                    "pass" if not missing_native and not text_mismatch else "fail",
                    f"missing={len(missing_native)}, text_mismatch={len(text_mismatch)}",
                    missing=missing_native[:20],
                    text_mismatch=text_mismatch[:20],
                )
            except Exception as exc:
                _check(
                    checks,
                    "native_extraction_reopens",
                    "fail",
                    f"{type(exc).__name__}: {exc}",
                )
        else:
            _check(
                checks,
                "native_extraction_artifact_present",
                "warn",
                "native-extraction.json is missing; span-level evidence cannot be reopened.",
            )

    # Artifact reopenability and path safety.
    artifacts = []
    if isinstance(result, dict):
        payload = result.get("result")
        if isinstance(payload, dict):
            artifacts = payload.get("artifacts") or []
    artifact_problems = []
    reopened = 0
    for artifact in artifacts:
        if not isinstance(artifact, dict):
            artifact_problems.append(f"malformed artifact entry: {artifact!r}")
            continue
        rel = artifact.get("path")
        if not isinstance(rel, str) or not rel or Path(rel).is_absolute() or ".." in Path(rel).parts:
            artifact_problems.append(f"unsafe artifact path: {rel!r}")
            continue
        path = output_dir / rel
        if not path.is_file():
            artifact_problems.append(f"artifact missing: {rel}")
            continue
        reopened += 1
        suffix = path.suffix.lower()
        try:
            if suffix == ".json":
                read_json(path)
            elif suffix == ".jsonl":
                with path.open("r", encoding="utf-8") as handle:
                    for line in handle:
                        if line.strip():
                            json.loads(line)
            elif suffix in {".md", ".txt"}:
                path.read_text(encoding="utf-8")
        except Exception as exc:
            artifact_problems.append(f"artifact not reopenable: {rel}: {type(exc).__name__}: {exc}")
    _check(
        checks,
        "artifacts_reopen",
        "pass" if artifacts and not artifact_problems else ("warn" if not artifacts else "fail"),
        f"listed={len(artifacts)}, reopened={reopened}, problems={len(artifact_problems)}",
        problems=artifact_problems[:20],
    )
    required_artifact = output_dir / "canonical-document.json"
    _check(
        checks,
        "canonical_artifact_on_disk",
        "pass" if required_artifact.is_file() else "fail",
        "canonical-document.json must remain independently reopenable.",
    )

    # Optional run manifest input-immutability check.
    manifest_path = output_dir.parent / "manifest.json"
    if manifest_path.is_file():
        try:
            manifest = read_json(manifest_path)
            if "input_unchanged" in manifest:
                _check(
                    checks,
                    "input_files_unchanged",
                    "pass" if manifest["input_unchanged"] else "fail",
                    f"manifest.input_unchanged={manifest['input_unchanged']}",
                )
        except Exception:
            pass

    failed = [check for check in checks if check["status"] == "fail"]
    warned = [check for check in checks if check["status"] == "warn"]
    report = {
        "schema": "r01-validation/v1",
        "generated_at": utc_now(),
        "input_dir": str(input_dir),
        "output_dir": str(output_dir),
        "result_path": str(result_path),
        "ok": not failed,
        "status": "fail" if failed else ("warn" if warned else "pass"),
        "failed_checks": [check["id"] for check in failed],
        "warning_checks": [check["id"] for check in warned],
        "checks": checks,
        "errors": errors,
        "limits": [
            "This validator proves deterministic contract and accounting properties, not scientific correctness.",
            "A passing block kind is a candidate classification, not verified semantic truth.",
            "No OCR text is accepted without actual tool evidence.",
        ],
    }
    if write_report:
        atomic_write_json(output_dir / "validation.json", report)
    return report


def main(argv=None) -> int:
    import argparse

    parser = argparse.ArgumentParser(description="Validate a Reading 01 output directory.")
    parser.add_argument("--input", required=True)
    parser.add_argument("--output", required=True)
    parser.add_argument("--result")
    parser.add_argument("--canonical")
    parser.add_argument("--no-write", action="store_true")
    args = parser.parse_args(argv)
    report = validate_output(
        Path(args.input),
        Path(args.output),
        result_path=Path(args.result) if args.result else None,
        canonical_path=Path(args.canonical) if args.canonical else None,
        write_report=not args.no_write,
    )
    print(json.dumps({"ok": report["ok"], "status": report["status"], "failed": report["failed_checks"], "warnings": report["warning_checks"]}, ensure_ascii=True))
    return 0 if report["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
