"""Step 1: build the deterministic (source_id, paragraph_id) -> original text map.

No model output is trusted here.  The index records both the raw paragraph and
a normalized matching form, checks DOI independence and metadata
cross-contamination, and records where each paragraph id came from.
"""
from __future__ import annotations

from pathlib import Path
from typing import Any

from r15_common import (
    SCHEMA_INDEX,
    PipelineError,
    now_utc,
    normalize_text,
    read_json,
    relpath_inside,
    sha256_file,
    sha256_text,
    short_quote,
    write_json_atomic,
)


def _load_case(input_dir: Path) -> dict[str, Any]:
    case = read_json(input_dir / "case.json")
    if not isinstance(case, dict) or not case.get("case_id"):
        raise PipelineError("case.json must be an object with a non-empty case_id")
    if not isinstance(case.get("output_contract"), dict) or not case["output_contract"]:
        raise PipelineError("case.json must declare a non-empty output_contract object")
    return case


def _load_manifest(input_dir: Path) -> dict[str, Any]:
    manifest = read_json(input_dir / "corpus-manifest.json")
    docs = manifest.get("documents")
    if not isinstance(docs, list) or not docs:
        raise PipelineError("corpus-manifest.json must contain a non-empty documents array")
    return manifest


def _load_material_pointer(input_dir: Path) -> dict[str, Any]:
    material = read_json(input_dir / "material.json")
    docs = material.get("documents")
    if not isinstance(docs, list) or not docs:
        raise PipelineError("material.json must contain a non-empty documents array")
    return material


def _metadata_blob(doc: dict[str, Any]) -> str:
    fields = {
        "source_id": doc.get("source_id"),
        "doi": doc.get("doi"),
        "pmcid": doc.get("pmcid"),
        "title": doc.get("title"),
        "journal": doc.get("journal"),
        "authors": doc.get("authors"),
        "source_version": doc.get("source_version"),
        "source_format": doc.get("source_format"),
        "source_urls": doc.get("source_urls"),
    }
    import json

    return json.dumps(fields, ensure_ascii=False, sort_keys=True)


def build_index(input_dir: Path) -> dict[str, Any]:
    input_dir = Path(input_dir).resolve()
    case = _load_case(input_dir)
    manifest = _load_manifest(input_dir)
    pointer = _load_material_pointer(input_dir)

    errors: list[dict[str, Any]] = []
    warnings: list[dict[str, Any]] = []
    documents: dict[str, dict[str, Any]] = {}
    paragraphs: list[dict[str, Any]] = []
    lookup: dict[tuple[str, str], dict[str, Any]] = {}

    manifest_by_id: dict[str, dict[str, Any]] = {}
    for entry in manifest["documents"]:
        sid = entry.get("source_id")
        if not sid:
            errors.append({"code": "manifest_missing_source_id", "entry": entry})
            continue
        if sid in manifest_by_id:
            errors.append({"code": "manifest_duplicate_source_id", "source_id": sid})
        manifest_by_id[sid] = entry

    pointer_by_id: dict[str, dict[str, Any]] = {}
    for entry in pointer["documents"]:
        sid = entry.get("source_id")
        if not sid:
            errors.append({"code": "material_missing_source_id", "entry": entry})
            continue
        pointer_by_id[sid] = entry

    if set(manifest_by_id) != set(pointer_by_id):
        errors.append(
            {
                "code": "manifest_material_source_mismatch",
                "manifest": sorted(manifest_by_id),
                "material": sorted(pointer_by_id),
            }
        )

    for sid in sorted(manifest_by_id):
        mentry = manifest_by_id[sid]
        pentry = pointer_by_id.get(sid, {})
        filename = pentry.get("material_file") or mentry.get("source_file")
        if not filename:
            errors.append({"code": "missing_material_file_pointer", "source_id": sid})
            continue
        material_path = (input_dir / filename).resolve()
        if not relpath_inside(input_dir, material_path):
            errors.append({"code": "material_file_outside_input", "source_id": sid, "file": filename})
            continue
        if not material_path.is_file():
            errors.append({"code": "material_file_missing", "source_id": sid, "file": filename})
            continue
        try:
            material = read_json(material_path)
        except PipelineError as exc:
            errors.append({"code": "material_file_invalid", "source_id": sid, "detail": str(exc)})
            continue

        if material.get("source_id") != sid:
            errors.append(
                {
                    "code": "material_source_id_mismatch",
                    "source_id": sid,
                    "material_source_id": material.get("source_id"),
                    "file": filename,
                }
            )
        if mentry.get("source_file") and mentry.get("source_file") != filename:
            errors.append(
                {
                    "code": "manifest_material_filename_mismatch",
                    "source_id": sid,
                    "manifest_file": mentry.get("source_file"),
                    "material_file": filename,
                }
            )

        doc_errors_before = len(errors)
        doc_warnings_before = len(warnings)

        declared_hash = mentry.get("source_hash")
        material_hash = material.get("jats_sha256") or material.get("source_hash")
        hash_match = None
        if declared_hash and material_hash:
            hash_match = declared_hash == material_hash
            if not hash_match:
                errors.append(
                    {
                        "code": "source_hash_mismatch",
                        "source_id": sid,
                        "manifest": declared_hash,
                        "material": material_hash,
                    }
                )
        elif not declared_hash:
            warnings.append({"code": "manifest_source_hash_missing", "source_id": sid})
        elif not material_hash:
            warnings.append({"code": "material_source_hash_missing", "source_id": sid})

        paras = material.get("paragraphs")
        if not isinstance(paras, list) or not paras:
            errors.append({"code": "material_no_paragraphs", "source_id": sid, "file": filename})
            paras = []

        declared_count = mentry.get("paragraph_count")
        pointer_count = pentry.get("paragraph_count")
        if declared_count is not None and int(declared_count) != len(paras):
            errors.append(
                {
                    "code": "manifest_paragraph_count_mismatch",
                    "source_id": sid,
                    "declared": declared_count,
                    "actual": len(paras),
                }
            )
        if pointer_count is not None and int(pointer_count) != len(paras):
            errors.append(
                {
                    "code": "material_pointer_paragraph_count_mismatch",
                    "source_id": sid,
                    "declared": pointer_count,
                    "actual": len(paras),
                }
            )

        seen_ids: set[str] = set()
        duplicate_ids: list[str] = []
        missing_ids: list[int] = []
        empty_texts: list[str] = []
        origins: dict[str, int] = {}
        for i, para in enumerate(paras):
            pid = para.get("paragraph_id") if isinstance(para, dict) else None
            text = para.get("text") if isinstance(para, dict) else None
            if not isinstance(pid, str) or not pid.strip():
                missing_ids.append(i)
                continue
            if pid in seen_ids:
                duplicate_ids.append(pid)
                continue
            seen_ids.add(pid)
            if not isinstance(text, str):
                empty_texts.append(pid)
                text = ""
            origin = para.get("paragraph_id_origin") or "unknown"
            origins[origin] = origins.get(origin, 0) + 1
            norm = normalize_text(text)
            record = {
                "source_id": sid,
                "paragraph_id": pid,
                "paragraph_index": para.get("paragraph_index", i + 1),
                "section_path": para.get("section_path"),
                "locator_origin": origin,
                "raw_text": text,
                "normalized_text": norm,
                "raw_sha256": sha256_text(text),
                "normalized_sha256": sha256_text(norm),
                "char_len": len(text),
                "normalized_char_len": len(norm),
                "source_xml_file": para.get("source_xml_file"),
            }
            paragraphs.append(record)
            lookup[(sid, pid)] = record

        if duplicate_ids:
            errors.append({"code": "duplicate_paragraph_ids", "source_id": sid, "ids": duplicate_ids})
        if missing_ids:
            errors.append({"code": "missing_paragraph_ids", "source_id": sid, "positions": missing_ids})
        if empty_texts:
            warnings.append({"code": "paragraph_text_not_string", "source_id": sid, "ids": empty_texts})

        doc = {
            "source_id": sid,
            "doi": material.get("doi") or mentry.get("doi"),
            "pmcid": material.get("pmcid") or mentry.get("pmcid"),
            "title": material.get("title") or mentry.get("title"),
            "authors": material.get("authors") or mentry.get("authors") or [],
            "journal": material.get("journal") or mentry.get("journal"),
            "license": material.get("license_urls_verified") or mentry.get("license") or [],
            "source_format": material.get("source_format"),
            "source_version": material.get("source_version") or mentry.get("source_version"),
            "source_urls": material.get("source_urls"),
            "material_file": filename,
            "material_file_sha256": sha256_file(material_path),
            "declared_source_hash": declared_hash,
            "material_source_hash": material_hash,
            "source_hash_match": hash_match,
            "paragraph_count_declared": declared_count,
            "paragraph_count_actual": len(paras),
            "paragraph_ids_unique": len(seen_ids),
            "locator_origins": origins,
            "generated_locator_origins": sorted(k for k in origins if k != "unknown"),
            "checks_ok": len(errors) == doc_errors_before,
            "warnings": len(warnings) - doc_warnings_before,
        }
        documents[sid] = doc

    # Cross-document identity and metadata separation checks.
    ids = sorted(documents)
    for i, a in enumerate(ids):
        for b in ids[i + 1 :]:
            da, db = documents[a], documents[b]
            if da.get("doi") and db.get("doi"):
                if da["doi"].strip().casefold() == db["doi"].strip().casefold():
                    errors.append(
                        {
                            "code": "doi_not_independent",
                            "source_ids": [a, b],
                            "doi": da["doi"],
                        }
                    )
            if da.get("pmcid") and db.get("pmcid") and da["pmcid"] == db["pmcid"]:
                errors.append({"code": "pmcid_not_independent", "source_ids": [a, b]})
            if da.get("title") and db.get("title") and da["title"].strip().casefold() == db["title"].strip().casefold():
                errors.append({"code": "title_not_independent", "source_ids": [a, b]})

    for sid in ids:
        blob = _metadata_blob(documents[sid])
        for other in ids:
            if other == sid:
                continue
            other_doc = documents[other]
            for field in ("doi", "pmcid", "title"):
                value = other_doc.get(field)
                if isinstance(value, str) and len(value) >= 8 and value in blob:
                    errors.append(
                        {
                            "code": "metadata_cross_contamination",
                            "source_id": sid,
                            "foreign_source_id": other,
                            "field": field,
                            "value": value,
                        }
                    )

    # A foreign DOI quoted in body text may be a legitimate citation; keep it a
    # warning, not a hard cross-contamination failure.
    for sid in ids:
        for other in ids:
            if other == sid:
                continue
            foreign_doi = documents[other].get("doi")
            if not isinstance(foreign_doi, str) or len(foreign_doi) < 8:
                continue
            for rec in paragraphs:
                if rec["source_id"] != sid:
                    continue
                if foreign_doi.casefold() in rec["raw_text"].casefold():
                    warnings.append(
                        {
                            "code": "possible_cross_paper_reference_in_text",
                            "source_id": sid,
                            "foreign_source_id": other,
                            "paragraph_id": rec["paragraph_id"],
                        }
                    )

    # Author-set duplication is a warning: shared authors can be legitimate.
    author_sets: dict[str, set[str]] = {}
    for sid in ids:
        names = {
            str(a.get("name", "")).strip().casefold()
            for a in documents[sid].get("authors") or []
            if isinstance(a, dict) and a.get("name")
        }
        if names:
            author_sets[sid] = names
    for i, a in enumerate(ids):
        for b in ids[i + 1 :]:
            if a in author_sets and b in author_sets and author_sets[a] == author_sets[b]:
                warnings.append({"code": "identical_author_set", "source_ids": [a, b]})

    status = "fail" if errors else ("warn" if warnings else "pass")
    index = {
        "schema": SCHEMA_INDEX,
        "case_id": case["case_id"],
        "generated_at": now_utc(),
        "input_dir": str(input_dir),
        "case_output_contract": case["output_contract"],
        "documents": documents,
        "paragraphs": paragraphs,
        "checks": {
            "independent_dois": not any(e["code"] == "doi_not_independent" for e in errors),
            "independent_titles": not any(e["code"] == "title_not_independent" for e in errors),
            "independent_pmcids": not any(e["code"] == "pmcid_not_independent" for e in errors),
            "duplicate_paragraph_ids": [
                e for e in errors if e["code"] == "duplicate_paragraph_ids"
            ],
            "missing_paragraph_ids": [e for e in errors if e["code"] == "missing_paragraph_ids"],
            "metadata_cross_contamination": [
                e for e in errors if e["code"] == "metadata_cross_contamination"
            ],
            "paragraph_counts": {
                sid: {
                    "manifest": documents[sid].get("paragraph_count_declared"),
                    "actual": documents[sid].get("paragraph_count_actual"),
                }
                for sid in ids
            },
            "locator_origins": {sid: documents[sid]["locator_origins"] for sid in ids},
        },
        "status": status,
        "errors": errors,
        "warnings": warnings,
        "counts": {
            "documents": len(documents),
            "paragraphs": len(paragraphs),
            "errors": len(errors),
            "warnings": len(warnings),
        },
    }
    return index


def index_paragraph_map(index: dict[str, Any]) -> dict[tuple[str, str], dict[str, Any]]:
    return {
        (rec["source_id"], rec["paragraph_id"]): rec for rec in index.get("paragraphs", [])
    }


def index_document_ids(index: dict[str, Any]) -> list[str]:
    return sorted(index.get("documents", {}).keys())


def build_and_write(input_dir: Path, output_dir: Path) -> dict[str, Any]:
    index = build_index(input_dir)
    output_dir = Path(output_dir)
    write_json_atomic(output_dir / "evidence_index.json", index)
    return index


def locator_examples(index: dict[str, Any], limit: int = 3) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for rec in index.get("paragraphs", []):
        if len([x for x in out if x["source_id"] == rec["source_id"]]) >= limit:
            continue
        out.append(
            {
                "source_id": rec["source_id"],
                "paragraph_id": rec["paragraph_id"],
                "locator_origin": rec["locator_origin"],
                "short_quote": short_quote(rec["normalized_text"], 120),
            }
        )
    return out
