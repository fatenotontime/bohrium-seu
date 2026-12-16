"""Document and tool-capability diagnostics.

The diagnosis is derived from the actual bytes in the case input. It records
which libraries are importable and which extractor actually opened the file;
import discovery alone is never reported as a successful parse.
"""
from __future__ import annotations

import json
from pathlib import Path
import shutil
import subprocess
import sys

from r01_common import (
    bbox_list,
    sha256_file,
    utc_now,
)

try:
    import fitz  # type: ignore
except Exception:  # pragma: no cover
    fitz = None

try:
    import pdfplumber  # type: ignore
except Exception:  # pragma: no cover
    pdfplumber = None


def import_inventory() -> dict:
    inventory = {
        "python": sys.version.split()[0],
        "python_executable": sys.executable,
        "pymupdf": {"importable": fitz is not None, "version": getattr(fitz, "VersionBind", None) if fitz else None},
        "pdfplumber": {"importable": pdfplumber is not None, "version": getattr(pdfplumber, "__version__", None) if pdfplumber else None},
        "pdftotext_binary": shutil.which("pdftotext"),
        "tesseract_binary": shutil.which("tesseract"),
        "note": (
            "Importability and binary discovery are local observations only. They are not proof that a "
            "platform OCR or rendering tool schema exists."
        ),
    }
    return inventory


def _page_from_fitz(page) -> dict:
    data = page.get_text("dict")
    blocks = data.get("blocks", [])
    text_parts = []
    image_boxes = []
    for block in blocks:
        if block.get("type") == 1:
            image_boxes.append(bbox_list(block.get("bbox", [0, 0, 0, 0])))
            continue
        for line in block.get("lines", []):
            line_text = "".join(span.get("text", "") for span in line.get("spans", []))
            if line_text:
                text_parts.append(line_text)
    text = "\n".join(text_parts)
    width = float(page.rect.width)
    height = float(page.rect.height)
    area = max(width * height, 1.0)
    image_union = 0.0
    for box in image_boxes:
        box_area = max(0.0, box[2] - box[0]) * max(0.0, box[3] - box[1])
        image_union += min(box_area, area)
    return {
        "page": page.number + 1,
        "width": round(width, 3),
        "height": round(height, 3),
        "rotation": int(page.rotation or 0),
        "text_char_count": len(text),
        "text_block_count": sum(1 for block in blocks if block.get("type") == 0),
        "image_count": len(image_boxes),
        "image_bboxes": image_boxes,
        "image_area_ratio": round(min(image_union / area, 1.0), 4),
        "has_text_layer": len(text.strip()) > 0,
        "text_sample": text[:180].replace("\n", " "),
    }


def _diagnose_with_fitz(path: Path) -> dict:
    with fitz.open(path) as document:
        if document.needs_pass:
            raise RuntimeError("PDF is password-protected; native extraction cannot proceed without authorization")
        pages = [_page_from_fitz(page) for page in document]
        metadata = {key: value for key, value in (document.metadata or {}).items() if value}
        return {
            "tool": {
                "name": "pymupdf",
                "version": getattr(fitz, "VersionBind", None),
                "method": "Document/page.get_text('dict') and get_images via blocks",
                "internal_mapping": "r01-native-extraction/v1",
                "is_platform_tool_contract": False,
            },
            "page_count": document.page_count,
            "encrypted": bool(document.needs_pass),
            "pdf_metadata": metadata,
            "pages": pages,
        }


def _diagnose_with_pdfplumber(path: Path) -> dict:
    with pdfplumber.open(path) as document:
        pages = []
        for index, page in enumerate(document.pages):
            text = page.extract_text() or ""
            width = float(page.width or 0)
            height = float(page.height or 0)
            area = max(width * height, 1.0)
            image_boxes = [bbox_list(image.get("bbox", [0, 0, 0, 0])) for image in (page.images or [])]
            image_union = sum(
                min(max(0.0, box[2] - box[0]) * max(0.0, box[3] - box[1]), area) for box in image_boxes
            )
            pages.append(
                {
                    "page": index + 1,
                    "width": round(width, 3),
                    "height": round(height, 3),
                    "rotation": 0,
                    "text_char_count": len(text),
                    "text_block_count": None,
                    "image_count": len(image_boxes),
                    "image_bboxes": image_boxes,
                    "image_area_ratio": round(min(image_union / area, 1.0), 4),
                    "has_text_layer": bool(text.strip()),
                    "text_sample": text[:180].replace("\n", " "),
                }
            )
        return {
            "tool": {
                "name": "pdfplumber",
                "version": getattr(pdfplumber, "__version__", None),
                "method": "Page.extract_text and Page.images",
                "internal_mapping": "r01-native-extraction/v1",
                "is_platform_tool_contract": False,
            },
            "page_count": len(pages),
            "encrypted": False,
            "pdf_metadata": (document.metadata or {}),
            "pages": pages,
        }


def _diagnose_with_pdftotext(path: Path) -> dict:
    binary = shutil.which("pdftotext")
    if not binary:
        raise RuntimeError("pdftotext binary not found")
    completed = subprocess.run(
        [binary, "-layout", str(path), "-"],
        capture_output=True,
        timeout=120,
        check=False,
    )
    if completed.returncode != 0:
        raise RuntimeError(
            f"pdftotext exited {completed.returncode}: {completed.stderr.decode('utf-8', errors='replace')[:300]}"
        )
    text = completed.stdout.decode("utf-8", errors="replace")
    raw_pages = text.split("\f")
    if raw_pages and raw_pages[-1] == "":
        raw_pages.pop()
    pages = []
    for index, page_text in enumerate(raw_pages):
        pages.append(
            {
                "page": index + 1,
                "width": None,
                "height": None,
                "rotation": 0,
                "text_char_count": len(page_text),
                "text_block_count": None,
                "image_count": 0,
                "image_bboxes": [],
                "image_area_ratio": 0.0,
                "has_text_layer": bool(page_text.strip()),
                "text_sample": page_text[:180].replace("\n", " "),
                "locator_quality": "page_only",
            }
        )
    return {
        "tool": {
            "name": "pdftotext",
            "version": "external-binary; version not parsed",
            "method": "pdftotext -layout",
            "internal_mapping": "r01-native-extraction/v1",
            "is_platform_tool_contract": False,
        },
        "page_count": len(pages),
        "encrypted": False,
        "pdf_metadata": {},
        "pages": pages,
        "warning": "No native word/line bounding boxes are available from this fallback.",
    }


def diagnose_pdf(path: Path) -> dict:
    record = {
        "schema": "r01-document-diagnostics/v1",
        "path": str(path),
        "bytes": path.stat().st_size,
        "sha256": sha256_file(path),
        "magic_ok": False,
        "status": "failed",
        "tool_used": None,
        "page_count": None,
        "encrypted": None,
        "pages": [],
        "errors": [],
        "checked_at": utc_now(),
    }
    try:
        with path.open("rb") as handle:
            magic = handle.read(5)
        record["magic"] = magic.decode("latin-1", errors="replace")
        record["magic_ok"] = magic == b"%PDF-"
    except OSError as exc:
        record["errors"].append(f"read: {type(exc).__name__}: {exc}")
        return record

    if not record["magic_ok"]:
        record["errors"].append("File does not begin with %PDF- magic bytes; refusing to label it a PDF.")
        return record

    attempts = []
    for name, function in (
        ("pymupdf", _diagnose_with_fitz),
        ("pdfplumber", _diagnose_with_pdfplumber),
        ("pdftotext", _diagnose_with_pdftotext),
    ):
        try:
            value = function(path)
            record.update(value)
            record["tool_used"] = name
            record["status"] = "ok"
            record["fallback_chain"] = attempts
            return record
        except Exception as exc:
            attempts.append({"tool": name, "error": f"{type(exc).__name__}: {exc}"})
    record["fallback_chain"] = attempts
    record["errors"].append("All native PDF extractors failed; no text was invented.")
    return record


def diagnose_materials(materials: list[Path], input_dir: Path) -> dict:
    inventory = import_inventory()
    documents = []
    for path in materials:
        try:
            rel = str(path.resolve().relative_to(input_dir.resolve())).replace("\\", "/")
        except ValueError:
            rel = path.name
        document = diagnose_pdf(path)
        document["input_relative_path"] = rel
        documents.append(document)
    return {
        "schema": "r01-environment-diagnostics/v1",
        "checked_at": utc_now(),
        "input_dir": str(input_dir),
        "tool_inventory": inventory,
        "documents": documents,
        "document_count": len(documents),
        "parsed_document_count": sum(1 for doc in documents if doc.get("status") == "ok"),
    }
