"""Mechanical source-to-output reconciliation for Reading 01.

This is a deterministic accounting layer. It does not claim semantic truth; it
answers whether every extracted character and every input file has an explicit
disposition, whether reading order covers included blocks, and whether OCR
states are internally honest.
"""
from __future__ import annotations

from collections import Counter
from pathlib import Path

from r01_common import DISPOSITION_VALUES, sha256_file, utc_now


def _file_sha(path: Path) -> str | None:
    try:
        return sha256_file(path)
    except OSError:
        return None


def reconcile(
    canonical: dict,
    extraction: dict,
    diagnostics: dict,
    input_dir: Path,
    materials: list[Path],
    *,
    development_context: dict | None = None,
) -> dict:
    blocks = canonical.get("blocks", [])
    text_blocks = [block for block in blocks if block.get("type") == "text"]
    source_text_chars = sum(len(block.get("text") or "") for block in extraction.get("blocks", []) if block.get("type") == "text")
    canonical_text_chars = sum(len(block.get("text") or "") for block in text_blocks)
    by_disposition = Counter(block.get("disposition") for block in blocks)
    by_kind = Counter(block.get("kind") for block in blocks)
    char_by_disposition: Counter = Counter()
    for block in text_blocks:
        char_by_disposition[block.get("disposition")] += len(block.get("text") or "")
    included_chars = char_by_disposition.get("included", 0)
    excluded_chars = sum(
        char_by_disposition.get(disposition, 0)
        for disposition in ("excluded_boilerplate", "excluded_front_matter", "excluded_nontext")
    )
    unreadable_chars = char_by_disposition.get("unreadable", 0)
    accounted = included_chars + excluded_chars + unreadable_chars
    unaccounted = source_text_chars - accounted

    included_text_ids = [
        block["block_id"]
        for block in text_blocks
        if block.get("disposition") == "included"
    ]
    reading_order = canonical.get("reading_order", [])
    reading_order_set = set(reading_order)
    missing_from_order = [block_id for block_id in included_text_ids if block_id not in reading_order_set]
    order_duplicates = sorted([block_id for block_id, count in Counter(reading_order).items() if count > 1])
    unknown_order_ids = [block_id for block_id in reading_order if block_id not in {block["block_id"] for block in blocks}]

    page_regions = []
    for page in canonical.get("pages", []):
        page_number = page.get("page")
        page_blocks = [block for block in text_blocks if block.get("page") == page_number]
        page_regions.append(
            {
                "page": page_number,
                "source_text_chars": sum(len(block.get("text") or "") for block in page_blocks),
                "included_chars": sum(
                    len(block.get("text") or "") for block in page_blocks if block.get("disposition") == "included"
                ),
                "excluded_chars": sum(
                    len(block.get("text") or "")
                    for block in page_blocks
                    if str(block.get("disposition", "")).startswith("excluded_")
                ),
                "unreadable_chars": sum(
                    len(block.get("text") or "") for block in page_blocks if block.get("disposition") == "unreadable"
                ),
                "included_blocks": sum(1 for block in page_blocks if block.get("disposition") == "included"),
                "excluded_blocks": sum(
                    1 for block in page_blocks if str(block.get("disposition", "")).startswith("excluded_")
                ),
                "unreadable_blocks": sum(1 for block in page_blocks if block.get("disposition") == "unreadable"),
                "columns": page.get("columns"),
                "layout_confidence": page.get("layout_confidence"),
            }
        )

    input_files = sorted([path for path in input_dir.iterdir() if path.is_file()], key=lambda path: path.name)
    material_names = {path.resolve() for path in materials}
    source_disposition = []
    for path in input_files:
        if path.resolve() in material_names:
            role = "primary_document"
            disposition = "used"
            detail = "Opened as a PDF primary source; native extraction result is recorded."
        elif path.name == "case.json":
            role = "case_contract"
            disposition = "used"
            detail = "Read for case_id and the declared output_contract."
        elif path.name == "task.md":
            role = "task_instructions"
            disposition = "used"
            detail = "Read for the actual task instructions."
        elif path.name == "source-provenance.json":
            role = "development_provenance_metadata"
            disposition = "used_local_metadata_only"
            detail = "Read only as local development metadata; its fields are not copied into official contract fields."
        else:
            role = "extra_input"
            disposition = "not_used"
            detail = "Not declared as a material and not needed for this run; preserved untouched."
        source_disposition.append(
            {
                "path": path.name,
                "bytes": path.stat().st_size,
                "sha256": _file_sha(path),
                "role": role,
                "disposition": disposition,
                "detail": detail,
            }
        )
    missing_materials = [
        str(path) for path in materials if not path.is_file()
    ]

    checks = []

    def check(check_id: str, status: str, detail: str, **extra):
        checks.append({"id": check_id, "status": status, "detail": detail, **extra})

    check(
        "text_char_accounting",
        "pass" if unaccounted == 0 else "fail",
        f"source={source_text_chars}, included={included_chars}, excluded={excluded_chars}, "
        f"unreadable={unreadable_chars}, unaccounted={unaccounted}",
        source=source_text_chars,
        included=included_chars,
        excluded=excluded_chars,
        unreadable=unreadable_chars,
        unaccounted=unaccounted,
    )
    check(
        "canonical_matches_native_text",
        "pass" if canonical_text_chars == source_text_chars else "fail",
        f"canonical={canonical_text_chars}, native={source_text_chars}",
    )
    check(
        "reading_order_covers_included_text",
        "pass" if not missing_from_order and not order_duplicates and not unknown_order_ids else "fail",
        f"included_text={len(included_text_ids)}, order={len(reading_order)}, "
        f"missing={len(missing_from_order)}, duplicates={len(order_duplicates)}, unknown={len(unknown_order_ids)}",
        missing_from_order=missing_from_order[:20],
        duplicates=order_duplicates[:20],
        unknown_order_ids=unknown_order_ids[:20],
    )
    dispositions_valid = all(block.get("disposition") in DISPOSITION_VALUES for block in blocks)
    check(
        "dispositions_valid",
        "pass" if dispositions_valid else "fail",
        "Every block disposition uses the documented enum.",
    )
    check(
        "every_input_file_accounted",
        "pass" if not missing_materials else "fail",
        f"input_files={len(input_files)}, materials={len(materials)}, missing_materials={len(missing_materials)}",
        missing_materials=missing_materials,
    )
    locators = [block.get("locator") for block in blocks]
    native_locator_count = sum(
        1 for locator in locators if locator and locator.get("type") == "pdf_page_region" and locator.get("bbox")
    )
    page_only_count = sum(
        1 for locator in locators if locator and locator.get("type") == "pdf_page"
    )
    check(
        "locator_coverage",
        "pass" if text_blocks and native_locator_count / max(len(text_blocks), 1) >= 0.5 else "warn",
        f"native_bbox_locators={native_locator_count}/{len(text_blocks)}, page_only={page_only_count}",
    )
    ocr = canonical.get("ocr", {})
    ocr_status = ocr.get("status")
    if ocr_status == "used":
        ocr_honest = bool(ocr.get("performed")) and bool(ocr.get("capability", {}).get("schema_declared"))
    else:
        ocr_honest = not ocr.get("performed")
    check(
        "ocr_state_not_fabricated",
        "pass" if ocr_honest else "fail",
        f"status={ocr_status}, performed={ocr.get('performed')}, "
        f"schema_declared={ocr.get('capability', {}).get('schema_declared')}",
    )

    status = "pass"
    if any(item["status"] == "fail" for item in checks):
        status = "fail"
    elif any(item["status"] == "warn" for item in checks):
        status = "warn"

    return {
        "schema": "r01-reconciliation/v1",
        "generated_at": utc_now(),
        "status": status,
        "source_disposition": source_disposition,
        "source_regions": page_regions,
        "text_preservation": {
            "source_text_chars": source_text_chars,
            "canonical_text_chars": canonical_text_chars,
            "included_chars": included_chars,
            "excluded_boilerplate_chars": char_by_disposition.get("excluded_boilerplate", 0),
            "excluded_front_matter_chars": char_by_disposition.get("excluded_front_matter", 0),
            "excluded_nontext_chars": char_by_disposition.get("excluded_nontext", 0),
            "unreadable_chars": unreadable_chars,
            "unaccounted_chars": unaccounted,
            "note": "Excluded text is preserved in the canonical document; it is not deleted.",
        },
        "block_accounting": {
            "total_blocks": len(blocks),
            "text_blocks": len(text_blocks),
            "image_blocks": sum(1 for block in blocks if block.get("type") == "image"),
            "by_disposition": dict(sorted(by_disposition.items())),
            "by_kind": dict(sorted(by_kind.items())),
            "included_text_block_ids": included_text_ids,
        },
        "reading_order_accounting": {
            "order_length": len(reading_order),
            "included_text_blocks": len(included_text_ids),
            "missing_from_order": missing_from_order,
            "duplicates": order_duplicates,
            "unknown_ids": unknown_order_ids,
        },
        "locator_accounting": {
            "native_bbox_locators": native_locator_count,
            "page_only_locators": page_only_count,
            "text_blocks": len(text_blocks),
        },
        "unreadable_regions": canonical.get("unreadable_regions", []),
        "non_text_regions": canonical.get("non_text_regions", []),
        "ocr": {
            "status": ocr_status,
            "performed": ocr.get("performed"),
            "needed_pages": ocr.get("needed_pages", []),
            "reason": ocr.get("reason"),
        },
        "document_diagnostics": {
            "parsed_document_count": diagnostics.get("parsed_document_count"),
            "document_count": diagnostics.get("document_count"),
            "tool_inventory": diagnostics.get("tool_inventory"),
        },
        "development_context": development_context or {},
        "checks": checks,
    }


def update_reconciliation(canonical: dict, reconciliation: dict) -> dict:
    canonical["reconciliation"] = {
        "status": reconciliation["status"],
        "text_preservation": reconciliation["text_preservation"],
        "block_accounting": reconciliation["block_accounting"],
        "reading_order_accounting": reconciliation["reading_order_accounting"],
        "locator_accounting": reconciliation["locator_accounting"],
        "checks": reconciliation["checks"],
        "source_disposition": reconciliation["source_disposition"],
    }
    return canonical
