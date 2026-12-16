"""Native span/line/block extraction with honest fallbacks.

Primary path: PyMuPDF ``page.get_text('dict')``. Fallbacks: pdfplumber line
boxes, then pdftotext page-only text. Every block keeps its original text and
the most precise locator the active tool can actually provide.
"""
from __future__ import annotations

import re
import shutil
import subprocess
from pathlib import Path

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


def _safe_source_id(name: str, used: set[str]) -> str:
    base = re.sub(r"[^A-Za-z0-9_.-]+", "-", Path(name).stem).strip("-._") or "document"
    candidate = base
    index = 2
    while candidate in used:
        candidate = f"{base}-{index}"
        index += 1
    used.add(candidate)
    return candidate


def _line_text(line: dict) -> str:
    return "".join(span.get("text", "") for span in line.get("spans", []))


def _span_font_flags(span: dict) -> list[str]:
    flags = int(span.get("flags", 0) or 0)
    names = []
    if flags & 1:
        names.append("superscript")
    if flags & 2:
        names.append("italic")
    if flags & 4:
        names.append("serifed")
    if flags & 8:
        names.append("monospaced")
    if flags & 16:
        names.append("bold")
    return names


def _fitz_block(block: dict, page_number: int, index: int) -> dict:
    block_id = f"p{page_number:03d}-b{index:03d}"
    if block.get("type") == 1:
        image = {
            "width": block.get("width"),
            "height": block.get("height"),
            "ext": block.get("ext"),
            "colorspace": block.get("colorspace"),
            "bpc": block.get("bpc"),
            "xref": block.get("xref"),
        }
        return {
            "block_id": block_id,
            "page": page_number,
            "source_order": index,
            "type": "image",
            "bbox": bbox_list(block.get("bbox", [0, 0, 0, 0])),
            "text": "",
            "char_count": 0,
            "line_count": 0,
            "span_count": 0,
            "span_ids": [],
            "lines": [],
            "image": image,
            "avg_font_size": None,
            "max_font_size": None,
            "fonts": [],
            "source_tool": "pymupdf",
            "schema_version": "pymupdf-text-dict/v1",
            "extract_status": "ok",
            "locator_quality": "native_bbox",
            "warnings": [],
        }
    lines = []
    span_ids = []
    fonts = set()
    sizes = []
    text_lines = []
    for line_index, line in enumerate(block.get("lines", [])):
        spans = []
        for span_index, span in enumerate(line.get("spans", [])):
            span_id = f"{block_id}-l{line_index:03d}-s{span_index:03d}"
            span_ids.append(span_id)
            size = float(span.get("size") or 0)
            if size:
                sizes.append((size, max(len(span.get("text", "")), 1)))
            font = span.get("font")
            if font:
                fonts.add(font)
            spans.append(
                {
                    "span_id": span_id,
                    "text": span.get("text", ""),
                    "bbox": bbox_list(span.get("bbox", line.get("bbox", [0, 0, 0, 0]))),
                    "font": font,
                    "size": round(size, 3),
                    "flags": int(span.get("flags", 0) or 0),
                    "flag_names": _span_font_flags(span),
                    "color": span.get("color"),
                    "origin": bbox_list([span.get("origin", (0, 0))[0], span.get("origin", (0, 0))[1], 0, 0])[:2]
                    if span.get("origin")
                    else None,
                }
            )
        line_text = "".join(span["text"] for span in spans)
        text_lines.append(line_text)
        lines.append(
            {
                "line_id": f"{block_id}-l{line_index:03d}",
                "bbox": bbox_list(line.get("bbox", block.get("bbox", [0, 0, 0, 0]))),
                "wmode": line.get("wmode"),
                "dir": line.get("dir"),
                "text": line_text,
                "spans": spans,
            }
        )
    text = "\n".join(text_lines)
    weighted = sum(size * length for size, length in sizes) / sum(length for _, length in sizes) if sizes else None
    return {
        "block_id": block_id,
        "page": page_number,
        "source_order": index,
        "type": "text",
        "bbox": bbox_list(block.get("bbox", [0, 0, 0, 0])),
        "text": text,
        "char_count": len(text),
        "line_count": len(lines),
        "span_count": len(span_ids),
        "span_ids": span_ids,
        "lines": lines,
        "image": None,
        "avg_font_size": round(weighted, 3) if weighted else None,
        "max_font_size": round(max((size for size, _ in sizes), default=0), 3) if sizes else None,
        "fonts": sorted(fonts),
        "source_tool": "pymupdf",
        "schema_version": "pymupdf-text-dict/v1",
        "extract_status": "ok",
        "locator_quality": "native_bbox",
        "warnings": [],
    }


def _extract_with_fitz(path: Path, source_id: str) -> dict:
    with fitz.open(path) as document:
        if document.needs_pass:
            raise RuntimeError("password-protected PDF")
        pages = []
        blocks = []
        for page in document:
            page_number = page.number + 1
            data = page.get_text("dict")
            page_blocks = []
            for index, block in enumerate(data.get("blocks", [])):
                record = _fitz_block(block, page_number, index)
                page_blocks.append(record)
                blocks.append(record)
            pages.append(
                {
                    "page": page_number,
                    "width": round(float(page.rect.width), 3),
                    "height": round(float(page.rect.height), 3),
                    "rotation": int(page.rotation or 0),
                    "block_count": len(page_blocks),
                    "text_block_count": sum(1 for item in page_blocks if item["type"] == "text"),
                    "image_block_count": sum(1 for item in page_blocks if item["type"] == "image"),
                    "text_char_count": sum(item["char_count"] for item in page_blocks),
                    "locator_quality": "native_bbox",
                }
            )
        metadata = {key: value for key, value in (document.metadata or {}).items() if value}
    return {
        "tool": {
            "name": "pymupdf",
            "version": getattr(fitz, "VersionBind", None),
            "method": "page.get_text('dict')",
            "schema_version": "pymupdf-text-dict/v1",
            "is_platform_tool_contract": False,
        },
        "page_count": len(pages),
        "pages": pages,
        "blocks": blocks,
        "pdf_metadata": metadata,
        "extraction_status": "ok",
        "locator_quality": "native_bbox",
    }


def _extract_with_pdfplumber(path: Path, source_id: str) -> dict:
    pages = []
    blocks = []
    with pdfplumber.open(path) as document:
        for index, page in enumerate(document.pages):
            page_number = index + 1
            width = float(page.width or 0)
            height = float(page.height or 0)
            words = page.extract_words(use_text_flow=True, keep_blank_chars=False) or []
            by_line: dict[float, list[dict]] = {}
            for word in words:
                key = round(float(word.get("top", 0)), 1)
                by_line.setdefault(key, []).append(word)
            page_blocks = []
            for line_index, top in enumerate(sorted(by_line)):
                line_words = sorted(by_line[top], key=lambda item: float(item.get("x0", 0)))
                spans = []
                for span_index, word in enumerate(line_words):
                    spans.append(
                        {
                            "span_id": f"p{page_number:03d}-b{line_index:03d}-l000-s{span_index:03d}",
                            "text": word.get("text", ""),
                            "bbox": bbox_list([word.get("x0", 0), word.get("top", 0), word.get("x1", 0), word.get("bottom", 0)]),
                            "font": None,
                            "size": None,
                            "flags": 0,
                            "flag_names": [],
                            "color": None,
                            "origin": None,
                        }
                    )
                line_text = " ".join(span["text"] for span in spans)
                bbox = [
                    min(float(word.get("x0", 0)) for word in line_words),
                    min(float(word.get("top", 0)) for word in line_words),
                    max(float(word.get("x1", 0)) for word in line_words),
                    max(float(word.get("bottom", 0)) for word in line_words),
                ]
                block = {
                    "block_id": f"p{page_number:03d}-b{line_index:03d}",
                    "page": page_number,
                    "source_order": line_index,
                    "type": "text",
                    "bbox": bbox_list(bbox),
                    "text": line_text,
                    "char_count": len(line_text),
                    "line_count": 1,
                    "span_count": len(spans),
                    "span_ids": [span["span_id"] for span in spans],
                    "lines": [
                        {
                            "line_id": f"p{page_number:03d}-b{line_index:03d}-l000",
                            "bbox": bbox_list(bbox),
                            "wmode": 0,
                            "dir": [1.0, 0.0],
                            "text": line_text,
                            "spans": spans,
                        }
                    ],
                    "image": None,
                    "avg_font_size": None,
                    "max_font_size": None,
                    "fonts": [],
                    "source_tool": "pdfplumber",
                    "schema_version": "pdfplumber-words/v1",
                    "extract_status": "ok",
                    "locator_quality": "native_line_bbox",
                    "warnings": ["No font metrics are available from this fallback."],
                }
                page_blocks.append(block)
                blocks.append(block)
            pages.append(
                {
                    "page": page_number,
                    "width": round(width, 3),
                    "height": round(height, 3),
                    "rotation": 0,
                    "block_count": len(page_blocks),
                    "text_block_count": len(page_blocks),
                    "image_block_count": 0,
                    "text_char_count": sum(item["char_count"] for item in page_blocks),
                    "locator_quality": "native_line_bbox",
                }
            )
        metadata = dict(document.metadata or {})
    return {
        "tool": {
            "name": "pdfplumber",
            "version": getattr(pdfplumber, "__version__", None),
            "method": "page.extract_words + line grouping",
            "schema_version": "pdfplumber-words/v1",
            "is_platform_tool_contract": False,
        },
        "page_count": len(pages),
        "pages": pages,
        "blocks": blocks,
        "pdf_metadata": metadata,
        "extraction_status": "ok",
        "locator_quality": "native_line_bbox",
    }


def _extract_with_pdftotext(path: Path) -> dict:
    binary = shutil.which("pdftotext")
    if not binary:
        raise RuntimeError("pdftotext binary not found")
    completed = subprocess.run([binary, "-layout", str(path), "-"], capture_output=True, timeout=120, check=False)
    if completed.returncode != 0:
        raise RuntimeError(
            f"pdftotext exited {completed.returncode}: {completed.stderr.decode('utf-8', errors='replace')[:300]}"
        )
    raw_pages = completed.stdout.decode("utf-8", errors="replace").split("\f")
    if raw_pages and raw_pages[-1] == "":
        raw_pages.pop()
    pages = []
    blocks = []
    for index, text in enumerate(raw_pages):
        page_number = index + 1
        block_id = f"p{page_number:03d}-b000"
        block = {
            "block_id": block_id,
            "page": page_number,
            "source_order": 0,
            "type": "text",
            "bbox": None,
            "text": text,
            "char_count": len(text),
            "line_count": text.count("\n") + (1 if text else 0),
            "span_count": 1,
            "span_ids": [f"{block_id}-l000-s000"],
            "lines": [],
            "image": None,
            "avg_font_size": None,
            "max_font_size": None,
            "fonts": [],
            "source_tool": "pdftotext",
            "schema_version": "pdftotext-layout/v1",
            "extract_status": "partial",
            "locator_quality": "page_only",
            "warnings": ["No bounding boxes are available; locator is page-level only."],
        }
        blocks.append(block)
        pages.append(
            {
                "page": page_number,
                "width": None,
                "height": None,
                "rotation": 0,
                "block_count": 1,
                "text_block_count": 1,
                "image_block_count": 0,
                "text_char_count": len(text),
                "locator_quality": "page_only",
            }
        )
    return {
        "tool": {
            "name": "pdftotext",
            "version": "external-binary; version not parsed",
            "method": "pdftotext -layout",
            "schema_version": "pdftotext-layout/v1",
            "is_platform_tool_contract": False,
        },
        "page_count": len(pages),
        "pages": pages,
        "blocks": blocks,
        "pdf_metadata": {},
        "extraction_status": "partial",
        "locator_quality": "page_only",
    }


def extract_document(path: Path, input_dir: Path, source_id: str | None = None) -> dict:
    base = {
        "schema": "r01-native-extraction/v1",
        "source_id": source_id or path.stem,
        "path": str(path),
        "input_relative_path": str(path.resolve().relative_to(input_dir.resolve())).replace("\\", "/")
        if input_dir.resolve() in path.resolve().parents
        else path.name,
        "bytes": path.stat().st_size,
        "sha256": sha256_file(path),
        "extracted_at": utc_now(),
        "tool": None,
        "page_count": 0,
        "pages": [],
        "blocks": [],
        "extraction_status": "failed",
        "errors": [],
        "locator_quality": "none",
    }
    attempts = []
    for name, function in (
        ("pymupdf", lambda: _extract_with_fitz(path, base["source_id"])),
        ("pdfplumber", lambda: _extract_with_pdfplumber(path, base["source_id"])),
        ("pdftotext", lambda: _extract_with_pdftotext(path)),
    ):
        try:
            value = function()
            base.update(value)
            base["fallback_chain"] = attempts
            base["bytes"] = path.stat().st_size
            base["sha256"] = sha256_file(path)
            base["extracted_at"] = utc_now()
            base["source_text_char_count"] = sum(block.get("char_count", 0) for block in base["blocks"])
            return base
        except Exception as exc:
            attempts.append({"tool": name, "error": f"{type(exc).__name__}: {exc}"})
    base["fallback_chain"] = attempts
    base["errors"].append("Every native extraction path failed; no block text was fabricated.")
    return base


def extract_materials(materials: list[Path], input_dir: Path) -> dict:
    used: set[str] = set()
    documents = []
    for path in materials:
        source_id = _safe_source_id(path.stem, used)
        documents.append(extract_document(path, input_dir, source_id))
    return {
        "schema": "r01-native-extraction-set/v1",
        "extracted_at": utc_now(),
        "documents": documents,
        "document_count": len(documents),
        "successful_document_count": sum(1 for doc in documents if doc.get("extraction_status") == "ok"),
        "partial_document_count": sum(1 for doc in documents if doc.get("extraction_status") == "partial"),
        "failed_document_count": sum(1 for doc in documents if doc.get("extraction_status") == "failed"),
    }
