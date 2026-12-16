"""OCR capability gate.

This module never invents OCR parameters or OCR text. It records what the
runtime actually exposes, and it exits natively when a declared platform tool
schema is not available. A locally discoverable ``tesseract`` binary is only a
local observation, not a platform tool contract.
"""
from __future__ import annotations

import os
from pathlib import Path
import re
import shutil

try:  # optional locally; never required
    import yaml  # type: ignore
except Exception:  # pragma: no cover - absence is a supported state
    yaml = None

from r01_common import OCR_STATUS_VALUES, atomic_write_json, utc_now


RESOURCE_CANDIDATES = (
    "environment/resources.yaml",
    "resources.yaml",
    "input/resources.yaml",
)


def find_resource_files(input_dir: Path) -> list[Path]:
    candidates: list[Path] = []
    env_path = os.environ.get("R01_RESOURCES_YAML")
    if env_path:
        candidates.append(Path(env_path))
    candidates.extend(
        [
            Path("/app/environment/resources.yaml"),
            Path("/app/resources.yaml"),
            Path("/input/environment/resources.yaml"),
            input_dir.parent / "environment" / "resources.yaml",
            input_dir / "environment" / "resources.yaml",
            input_dir / "resources.yaml",
            Path.cwd() / "environment" / "resources.yaml",
            Path.cwd() / "resources.yaml",
        ]
    )
    found = []
    seen = set()
    for path in candidates:
        try:
            resolved = path.resolve()
        except OSError:
            continue
        if resolved in seen:
            continue
        seen.add(resolved)
        if resolved.is_file():
            found.append(resolved)
    return found


def _load_resource_payload(path: Path):
    try:
        text = path.read_text(encoding="utf-8", errors="replace")
    except OSError as exc:
        return {"parse_error": f"{type(exc).__name__}: {exc}", "text": ""}
    payload = None
    if yaml is not None:
        try:
            payload = yaml.safe_load(text)
        except Exception as exc:
            payload = {"parse_error": f"{type(exc).__name__}: {exc}"}
    if payload is None:
        payload = {"text": text}
    return payload


def _walk_for_ocr(value, path="$"):
    hits = []
    if isinstance(value, dict):
        for key, item in value.items():
            key_text = str(key)
            if "ocr" in key_text.lower():
                hits.append({"path": f"{path}.{key_text}", "value": item})
            hits.extend(_walk_for_ocr(item, f"{path}.{key_text}"))
    elif isinstance(value, list):
        for index, item in enumerate(value):
            hits.extend(_walk_for_ocr(item, f"{path}[{index}]"))
    return hits


def _schema_like(hit) -> bool:
    value = hit.get("value")
    if not isinstance(value, dict):
        return False
    keys = {str(key).lower() for key in value}
    has_identity = bool(keys & {"name", "tool", "id", "type", "provider"})
    has_io = bool(keys & {"input", "inputs", "parameters", "params", "request", "arguments"})
    return has_identity and has_io


def detect_capability(input_dir: Path) -> dict:
    resource_files = find_resource_files(input_dir)
    local_binary = shutil.which("tesseract")
    observations = []
    ocr_hits = []
    parse_errors = []
    for path in resource_files:
        payload = _load_resource_payload(path)
        if isinstance(payload, dict) and "parse_error" in payload:
            parse_errors.append({"path": str(path), "error": payload["parse_error"]})
        hits = _walk_for_ocr(payload)
        ocr_hits.extend({"resource_file": str(path), **hit} for hit in hits)
        observations.append(
            {
                "path": str(path),
                "bytes": path.stat().st_size,
                "ocr_mentions": len(hits),
                "parsed_with": "pyyaml" if yaml is not None else "raw_text_fallback",
            }
        )
    schema_hits = [hit for hit in ocr_hits if _schema_like(hit)]
    text_mentions = []
    for path in resource_files:
        text = path.read_text(encoding="utf-8", errors="replace")
        for match in re.finditer(r".{0,80}ocr.{0,120}", text, flags=re.IGNORECASE | re.DOTALL):
            text_mentions.append({"resource_file": str(path), "snippet": re.sub(r"\s+", " ", match.group(0))[:220]})
            if len(text_mentions) >= 12:
                break

    if not resource_files:
        status = "unconfirmed"
        reason = (
            "No environment/resources.yaml or other declared capability manifest was found. "
            "External OCR parameters and response fields are therefore unconfirmed."
        )
    elif schema_hits:
        status = "unconfirmed"
        reason = (
            "An OCR-like declaration was found, but this Skill has no verified adapter and will not "
            "guess invocation parameters or response fields. The runtime agent must inspect the actual "
            "tool_calling schema before any call."
        )
    elif ocr_hits or text_mentions:
        status = "unconfirmed"
        reason = (
            "OCR is mentioned in a resource manifest without a complete machine-readable tool schema; "
            "parameters cannot be constructed safely."
        )
    else:
        status = "unavailable"
        reason = (
            "A resource manifest exists and does not expose an OCR capability. No OCR call is attempted."
        )

    return {
        "schema": "r01-ocr-capability/v1",
        "status": status if status in OCR_STATUS_VALUES else "unconfirmed",
        "performed": False,
        "reason": reason,
        "resource_manifest_found": bool(resource_files),
        "resource_observations": observations,
        "parse_errors": parse_errors,
        "ocr_mentions": len(ocr_hits),
        "schema_like_declarations": len(schema_hits),
        "schema_declared": bool(schema_hits),
        "adapter_implemented": False,
        "local_binary_observation": {
            "name": "tesseract",
            "discovered_on_path": bool(local_binary),
            "path": local_binary,
            "is_platform_tool_contract": False,
            "note": "Local binary discovery is not evidence of a platform OCR tool, schema, or result.",
        },
        "policy": (
            "OCR is on-demand only. Without a verified platform tool_calling schema, record capability "
            "unconfirmed, preserve the unreadable region, and exit natively. Never synthesize OCR text."
        ),
        "checked_at": utc_now(),
    }


def assess_need(page_diagnostics: list[dict], capability: dict, min_chars: int = 40) -> dict:
    needed = []
    for page in page_diagnostics:
        chars = int(page.get("text_char_count") or 0)
        image_ratio = float(page.get("image_area_ratio") or 0.0)
        if chars < min_chars and (image_ratio >= 0.15 or chars == 0):
            needed.append(
                {
                    "page": page.get("page"),
                    "text_char_count": chars,
                    "image_area_ratio": round(image_ratio, 4),
                    "reason": "page has little or no native text and a substantial image region",
                }
            )
    if not needed:
        status = "not_needed"
        reason = "Every page exposes a usable native text layer for the diagnostic threshold."
    elif capability.get("status") in {"available", "used"}:
        status = "available"
        reason = "OCR capability appears available, but this run did not invoke an unverified adapter."
    elif capability.get("status") == "unavailable":
        status = "unavailable"
        reason = "OCR is needed on at least one page but the environment manifest exposes no OCR capability."
    else:
        status = "unconfirmed"
        reason = "OCR is needed on at least one page but the platform tool schema is unconfirmed; no call was made."
    return {
        "status": status,
        "performed": False,
        "needed_pages": needed,
        "reason": reason,
        "min_chars_threshold": min_chars,
        "capability": capability,
    }


def write_ocr_plan(output_dir: Path, ocr_state: dict) -> Path:
    """Write a neutral internal request. This is deliberately not a platform schema."""
    path = output_dir / "ocr-plan.json"
    atomic_write_json(
        path,
        {
            "schema": "r01-internal-ocr-plan/v1",
            "not_a_platform_tool_schema": True,
            "instruction": (
                "If and only if the runtime publishes an OCR tool_calling schema, inspect that schema, "
                "invoke it with its declared parameters, and attach the actual response provenance. "
                "This file is not a request payload for any external tool."
            ),
            "ocr": ocr_state,
            "written_at": utc_now(),
        },
    )
    return path
