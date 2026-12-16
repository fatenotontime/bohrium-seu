"""Shared helpers for the Reading 01 document-evidence Skill.

Only standard-library imports live here so every other script can run even
when optional PDF libraries are missing.
"""
from __future__ import annotations

import datetime
import hashlib
import json
import os
from pathlib import Path
import re
import unicodedata

SCHEMA_VERSION = "canonical-document/v1"
SKILL_VERSION = "reading-01-candidate/0.1.0"
INTERNAL_EVIDENCE_SCHEMA = "r01-internal-evidence/v1"
LOCATOR_COORDINATE_SYSTEM = "pdf_points_top_left_origin"

STATUS_VALUES = ("success", "partial", "failed", "unable_to_determine")
OCR_STATUS_VALUES = (
    "not_needed",
    "unconfirmed",
    "available",
    "used",
    "unavailable",
    "failed",
    "partial",
)
EXTRACT_STATUS_VALUES = ("ok", "partial", "failed", "unsupported", "unreadable")
DISPOSITION_VALUES = (
    "included",
    "excluded_boilerplate",
    "excluded_front_matter",
    "excluded_nontext",
    "unreadable",
)

_FITZ_LIGATURES = {
    "\ufb00": "ff",
    "\ufb01": "fi",
    "\ufb02": "fl",
    "\ufb03": "ffi",
    "\ufb04": "ffl",
    "\ufb05": "ft",
    "\ufb06": "st",
}


def utc_now() -> str:
    return datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds")


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def file_record(path: Path, base: Path | None = None) -> dict:
    record = {
        "path": str(path.relative_to(base)) if base else str(path),
        "bytes": path.stat().st_size,
        "sha256": sha256_file(path),
    }
    return record


def read_json(path: Path):
    return json.loads(path.read_text(encoding="utf-8"))


def atomic_write_text(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(text, encoding="utf-8", newline="\n")
    os.replace(tmp, path)


def atomic_write_json(path: Path, value, *, indent: int | None = 2, compact: bool = False) -> None:
    if compact:
        payload = json.dumps(value, ensure_ascii=False, separators=(",", ":"))
    else:
        payload = json.dumps(value, ensure_ascii=False, indent=indent)
    atomic_write_text(path, payload + "\n")


def atomic_write_jsonl(path: Path, rows) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    with tmp.open("w", encoding="utf-8", newline="\n") as handle:
        for row in rows:
            handle.write(json.dumps(row, ensure_ascii=False, separators=(",", ":")))
            handle.write("\n")
    os.replace(tmp, path)


def normalize_unicode(text: str) -> str:
    """Return a matching-only normalization while preserving original text elsewhere."""
    value = unicodedata.normalize("NFKC", text or "")
    for ligature, plain in _FITZ_LIGATURES.items():
        value = value.replace(ligature, plain)
    return value


def normalize_space(text: str) -> str:
    value = normalize_unicode(text)
    value = value.replace("\u00ad", "")
    value = re.sub(r"\s+", " ", value)
    return value.strip()


def normalize_repeat_key(text: str) -> str:
    """Normalize repeated running headers/footers without erasing their shape."""
    value = normalize_space(text).lower()
    value = re.sub(r"\d+", "#", value)
    value = re.sub(r"[^\w#]+", " ", value, flags=re.UNICODE)
    return re.sub(r"\s+", " ", value).strip()


def short_hash(value, length: int = 16) -> str:
    payload = json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()[:length]


def json_safe(value):
    """Return a JSON-safe copy and avoid non-finite floats/bytes."""
    if isinstance(value, dict):
        return {str(k): json_safe(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [json_safe(v) for v in value]
    if isinstance(value, bytes):
        return value.decode("utf-8", errors="replace")
    if isinstance(value, float):
        if value != value or value in (float("inf"), float("-inf")):
            return None
        return round(value, 4)
    if isinstance(value, Path):
        return str(value)
    return value


def clamp(value: float, low: float, high: float) -> float:
    return max(low, min(high, value))


def bbox_list(value) -> list[float]:
    return [round(float(v), 3) for v in value]


def inside_bbox(inner, outer, tolerance: float = 1.0) -> bool:
    x0, y0, x1, y1 = inner
    ox0, oy0, ox1, oy1 = outer
    return (
        x0 >= ox0 - tolerance
        and y0 >= oy0 - tolerance
        and x1 <= ox1 + tolerance
        and y1 <= oy1 + tolerance
    )


def safe_relpath(path: Path, base: Path) -> str:
    try:
        return str(path.resolve().relative_to(base.resolve())).replace("\\", "/")
    except ValueError:
        return str(path)


def iter_text_files(folder: Path):
    for path in sorted(folder.rglob("*")):
        if path.is_file():
            yield path


def resource_inventory(folder: Path) -> dict:
    files = []
    total = 0
    for path in iter_text_files(folder):
        size = path.stat().st_size
        total += size
        files.append({"path": safe_relpath(path, folder), "bytes": size, "sha256": sha256_file(path)})
    return {"file_count": len(files), "total_bytes": total, "files": files}
