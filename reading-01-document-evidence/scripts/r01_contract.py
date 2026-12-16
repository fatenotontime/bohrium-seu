"""Read the actual case.json/task.md and preserve the declared output contract.

The official entry point is intentionally generic: a real case may declare a
JSON-Schema-like contract, a field-description map, or a list of required keys.
This module never substitutes benchmark-local v1.1 fields for declared fields.
"""
from __future__ import annotations

from pathlib import Path
import re

from r01_common import read_json, sha256_file

KNOWN_CONTRACT_FIELDS = (
    "case_id",
    "result",
    "status",
    "sources",
    "uncertainty",
    "change_records",
)

DEFAULT_CONTRACT = {
    "case_id": "string; must equal input case_id",
    "result": "object; main result explained in task.md",
    "status": "success|partial|failed|unable_to_determine",
    "sources": "array of valid input-specific source locators",
    "uncertainty": "array of explicit unresolved or unavailable items",
    "change_records": "array of actual processing and fallback records",
}

LOCAL_FIXTURE_KEYS = (
    "benchmark_role",
    "benchmark_fixture_version",
    "official_case",
    "created_at",
    "challenge",
)


def load_case(input_dir: Path) -> dict:
    case_path = input_dir / "case.json"
    task_path = input_dir / "task.md"
    if not case_path.is_file():
        raise FileNotFoundError(f"case.json not found in {input_dir}")
    case = read_json(case_path)
    task_text = task_path.read_text(encoding="utf-8", errors="replace") if task_path.is_file() else ""
    return {
        "case": case,
        "case_path": case_path,
        "task_path": task_path if task_path.is_file() else None,
        "task_text": task_text,
        "case_sha256": sha256_file(case_path),
        "task_sha256": sha256_file(task_path) if task_path.is_file() else None,
    }


def looks_like_json_schema(value) -> bool:
    if not isinstance(value, dict):
        return False
    return isinstance(value.get("properties"), dict) or value.get("type") == "object"


def parse_output_contract(case: dict) -> dict:
    raw = case.get("output_contract")
    fields = []
    required = []
    style = "absent"
    if isinstance(raw, dict) and looks_like_json_schema(raw):
        style = "json_schema"
        props = raw.get("properties") or {}
        fields = list(props)
        required = [name for name in raw.get("required", []) if isinstance(name, str)]
        if not required:
            required = list(fields)
    elif isinstance(raw, dict):
        style = "field_map"
        fields = [str(key) for key in raw]
        required = list(fields)
    elif isinstance(raw, list):
        style = "key_list"
        fields = [str(key) for key in raw if isinstance(key, str)]
        required = list(fields)
    elif isinstance(raw, str):
        style = "string_contract"
    if not fields:
        style = style if style != "absent" else "defaulted"
        fields = list(DEFAULT_CONTRACT)
        required = list(DEFAULT_CONTRACT)
    return {
        "raw": raw,
        "style": style,
        "fields": fields,
        "required": required,
        "declared": raw is not None,
    }


def local_fixture_context(case: dict) -> dict:
    present = {key: case.get(key) for key in LOCAL_FIXTURE_KEYS if key in case}
    declared_local = case.get("official_case") is False
    role = str(case.get("benchmark_role", "")).lower()
    if "local" in role or "mirror" in role or "development" in role:
        declared_local = True
    return {
        "local_development_fixture": declared_local,
        "fixture_keys_present": sorted(present),
        "note": (
            "Fixture-local fields are development metadata. They are not copied into "
            "declared official contract fields and are not claimed as official case fields."
            if declared_local
            else "No local fixture marker was observed; the caller must still verify official status."
        ),
        "observations": present,
    }


def _declared_material_values(value, sink: list[str]) -> None:
    if isinstance(value, str):
        if value.lower().endswith(".pdf"):
            sink.append(value)
    elif isinstance(value, list):
        for item in value:
            _declared_material_values(item, sink)
    elif isinstance(value, dict):
        for key in ("path", "file", "href", "url", "name"):
            if isinstance(value.get(key), str) and value[key].lower().endswith(".pdf"):
                sink.append(value[key])
        for key, item in value.items():
            if key in {"path", "file", "href", "url", "name"}:
                continue
            _declared_material_values(item, sink)


def discover_materials(input_dir: Path, case: dict) -> dict:
    """Discover only materials the case actually declares, otherwise PDFs in input.

    Extra files are recorded but are not silently promoted to official inputs.
    """
    declared: list[str] = []
    declared_keys = []
    for key in ("materials", "material", "input_files", "files", "documents", "document", "pdf", "pdfs"):
        if key in case:
            declared_keys.append(key)
            _declared_material_values(case[key], declared)
    # Deduplicate while preserving declaration order.
    declared = list(dict.fromkeys(declared))
    candidates = []
    if declared:
        for item in declared:
            name = Path(item).name
            candidate = (input_dir / name).resolve()
            if input_dir.resolve() not in candidate.parents and candidate != input_dir.resolve():
                continue
            candidates.append(candidate)
        source = "case_declared"
    else:
        candidates = sorted(
            [p.resolve() for p in input_dir.iterdir() if p.is_file() and p.suffix.lower() == ".pdf"]
        )
        source = "input_pdf_scan"
    existing = [p for p in candidates if p.is_file()]
    missing = [str(p) for p in candidates if not p.is_file()]
    all_inputs = [p.resolve() for p in input_dir.iterdir() if p.is_file()]
    used_names = {p.name for p in existing}
    extra = [p for p in all_inputs if p.name not in used_names]
    return {
        "declaration_source": source,
        "declared_keys": declared_keys,
        "materials": existing,
        "missing_declared": missing,
        "extra_input_files": extra,
    }


def skeleton_for_contract(contract: dict, case_id: str) -> dict:
    result = {"case_id": case_id}
    for field in contract["fields"]:
        if field == "case_id":
            continue
        if field == "result":
            result[field] = {}
        elif field == "status":
            result[field] = "partial"
        elif field in ("sources", "uncertainty", "change_records"):
            result[field] = []
        else:
            result[field] = None
    return result


def finalize_contract(contract: dict, case_id: str, values: dict) -> dict:
    """Build the final top-level object in declared field order."""
    result = {"case_id": case_id}
    raw_contract = contract.get("raw")
    for field in contract["fields"]:
        if field == "case_id":
            continue
        if field in values:
            result[field] = values[field]
        elif (
            isinstance(raw_contract, dict)
            and isinstance(raw_contract.get(field), str)
            and any(token in field.lower() for token in ("note", "comment", "remark"))
        ):
            # A declared note/comment field is documentation attached to the
            # contract; retain its actual declared text rather than dropping it.
            result[field] = raw_contract[field]
        else:
            result[field] = None
    # Preserve fields the caller supplied that are not in the contract only if
    # they are explicitly non-contract diagnostics. Contract keys stay first.
    for field, value in values.items():
        if field == "case_id" or field in result:
            continue
        result[field] = value
    return result


def contract_notes(contract: dict, case: dict) -> list[str]:
    notes = []
    if contract["style"] == "defaulted":
        notes.append("No usable output_contract was declared; the documented generic fallback field set was used.")
    if contract["style"] == "string_contract":
        notes.append("output_contract was a string, not a field map or JSON Schema; only case_id can be guaranteed.")
    if isinstance(case.get("output_contract"), dict) and not looks_like_json_schema(case["output_contract"]):
        notes.append("output_contract was treated as a required field-description map; every declared key is retained.")
    return notes


def looks_local_path_reference(text: str) -> list[str]:
    """Extract actual PDF references from task.md as a diagnostic, not authority."""
    return re.findall(r"[\w./\\-]+\.pdf", text or "", flags=re.IGNORECASE)
