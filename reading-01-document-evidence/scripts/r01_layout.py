"""Deterministic layout analysis and reading-order construction.

The heuristics are deliberately conservative. Every decision leaves a signal
so a later review can see why a block was treated as a running header, a
caption, a table candidate, a formula candidate, or body text.
"""
from __future__ import annotations

import math
import re
from statistics import median

from r01_common import (
    DISPOSITION_VALUES,
    LOCATOR_COORDINATE_SYSTEM,
    SCHEMA_VERSION,
    SKILL_VERSION,
    bbox_list,
    clamp,
    normalize_repeat_key,
    normalize_space,
    utc_now,
)

HEADING_WORDS = {
    "abstract",
    "introduction",
    "background",
    "methods",
    "method",
    "materials and methods",
    "computational methods",
    "experimental",
    "experimental section",
    "results",
    "results and discussion",
    "discussion",
    "conclusion",
    "conclusions",
    "summary",
    "references",
    "bibliography",
    "works cited",
    "acknowledgements",
    "acknowledgments",
    "author contributions",
    "funding",
    "conflicts of interest",
    "competing interests",
    "data availability",
    "supplementary information",
    "supporting information",
    "appendix",
}

REFERENCE_SECTION_RE = re.compile(r"^(references|bibliography|works cited|literature cited)$", re.IGNORECASE)
CAPTION_RE = re.compile(
    r"\s*(Extended\s+Data\s+)?(Fig(?:ure)?|Scheme|Table|Chart|Supporting\s+Information\s+Fig(?:ure)?)"
    r"\s*\.?\s*(\d+[A-Za-z]?)(?:\s*[.:–—-]\s*|\s*\n\s*)",
    re.IGNORECASE,
)
EQUATION_NUMBER_RE = re.compile(r"^\s*\(\s*\d+[A-Za-z]?\s*\)\s*$")
PAGE_NUMBER_RE = re.compile(r"^\s*(page\s*)?\d+\s*(of\s*\d+)?\s*$", re.IGNORECASE)
NUMBERED_HEADING_RE = re.compile(r"^\s*(\d+(?:\.\d+)*)\.?\s+([A-Z][^\n]{1,110})\s*$")
REFERENCE_START_RE = re.compile(r"^\s*(\[\d+\]|\d+\.)\s+\S")
PAREN_REFERENCE_RE = re.compile(r"^\s*\(\d+\)\s+[A-Z]")
DOI_RE = re.compile(r"\b(doi\s*:?\s*10\.\d{4,9}/\S+|10\.\d{4,9}/[^\s,;]+)", re.IGNORECASE)
URL_RE = re.compile(r"https?://|www\.", re.IGNORECASE)
EMAIL_RE = re.compile(r"[\w.+-]+@[\w.-]+\.[A-Za-z]{2,}")
MATH_CHARS = set("=+-−±×÷∑∫√≈≠≤≥∞∂∇αβγδεζηθικλμνξοπρστυφχψωΓΔΘΛΞΠΣΦΨΩ→←↔⇌↦∝∈∉⊂⊃∪∩∂∇")
MATH_FONT_HINTS = ("math", "symbol", "cmsy", "cmex", "msam", "msbm", "mtmi", "mt sy")
DOMAIN_RE = re.compile(
    r"\b[a-z0-9][a-z0-9.-]*\.(?:com|org|net|edu|io|li|gov|ac\.[a-z]{2})(?:/\S*)?\b",
    re.IGNORECASE,
)
META_STRONG_RE = re.compile(
    r"(doi\s*:?|received\s|accepted\s|published\s+on|licensed\s+under|creative\s+commons|"
    r"cite\s+this|publication\s+charges|all\s+publication\s+charges|e-?mail|©|copyright|"
    r"open\s+access|corresponding\s+author|https?://|www\.|"
    r"access\s+metrics|article\s+recommendations|supporting\s+information|read\s+online|"
    r"pubs\.[a-z0-9.-]+)",
    re.IGNORECASE,
)
AFFILIATION_RE = re.compile(
    r"(department|university|institute|school\s+of|faculty|college|laborator|centre\s+for|"
    r"center\s+for|academy\s+of|hospital|research\s+group)",
    re.IGNORECASE,
)


def _weighted_body_size(blocks: list[dict], page_heights: dict[int, float], page_count: int) -> float | None:
    counts: dict[float, int] = {}
    for block in blocks:
        if block.get("type") != "text" or block.get("char_count", 0) < 20:
            continue
        height = page_heights.get(block.get("page"), 0) or 0
        if height:
            y0 = block["bbox"][1]
            y1 = block["bbox"][3]
            if y1 < height * 0.08 or y0 > height * 0.92:
                continue
        size = block.get("avg_font_size")
        if not size:
            continue
        rounded = round(float(size) * 2) / 2
        counts[rounded] = counts.get(rounded, 0) + int(block.get("char_count", 0))
    if not counts:
        return None
    return max(counts.items(), key=lambda item: item[1])[0]


def _page_band(block: dict, page_height: float) -> str | None:
    if not page_height or not block.get("bbox"):
        return None
    x0, y0, x1, y1 = block["bbox"]
    if y1 <= page_height * 0.09:
        return "top"
    if y0 >= page_height * 0.91:
        return "bottom"
    return None


def _is_probable_header_footer(block: dict, page_height: float, repeated_pages: int, page_count: int) -> tuple[bool, str]:
    if block.get("type") != "text" or not page_height:
        return False, ""
    band = _page_band(block, page_height)
    if not band:
        return False, ""
    text = normalize_space(block.get("text", ""))
    key = normalize_repeat_key(text)
    threshold = max(2, math.ceil(page_count * 0.35))
    if repeated_pages >= threshold and len(key) >= 4:
        return True, f"repeated_{band}_on_{repeated_pages}_pages"
    if PAGE_NUMBER_RE.match(text):
        return True, f"page_number_{band}"
    if band == "top" and re.search(r"(journal|article|research|review|chem|science|nature|acs|wiley|elsevier)", text, re.I) and len(text) < 150:
        return True, f"running_masthead_{band}"
    return False, ""


def _is_metadata_block(block: dict, page_number: int, page_width: float, page_height: float, body_size: float | None) -> tuple[bool, str]:
    if page_number != 1 or block.get("type") != "text":
        return False, ""
    text = normalize_space(block.get("text", ""))
    if not text:
        return False, ""
    size = block.get("avg_font_size") or body_size or 9.0
    bbox = block.get("bbox")
    if not bbox:
        return False, ""
    x0, y0, x1, y1 = bbox
    strong = bool(META_STRONG_RE.search(text) or DOMAIN_RE.search(text))
    affiliation = bool(AFFILIATION_RE.search(text))
    small = body_size is not None and size < body_size * 0.92
    large_front_label = body_size is not None and size >= body_size * 1.3
    if (
        page_number == 1
        and len(text) < 60
        and y1 < page_height * 0.16
        and x1 < page_width * 0.45
        and large_front_label
    ):
        return True, "masthead_or_article_label_top_left"
    if strong and (len(text) < 420 or small):
        return True, "explicit_publication_metadata"
    if affiliation and small and len(text) < 500:
        return True, "affiliation_with_small_font"
    if small and y0 > page_height * 0.82 and len(text) < 300:
        return True, "bottom_small_print_front_matter"
    return False, ""


def _is_bold_font(fonts: list[str]) -> bool:
    for font in fonts or []:
        name = str(font).lower()
        if any(token in name for token in ("bold", "semibold", "subhead")):
            return True
        if ".b" in name and ".b+" not in name:
            return True
        if ".b+" in name and name.split("+", 1)[1].startswith(("b", "fb", "bd")):
            return True
    return False


def _is_math_font(fonts: list[str]) -> bool:
    joined = " ".join(fonts or []).lower()
    return any(hint in joined for hint in MATH_FONT_HINTS)


def _math_ratio(text: str) -> float:
    stripped = [char for char in text if not char.isspace()]
    if not stripped:
        return 0.0
    math_count = sum(1 for char in stripped if char in MATH_CHARS)
    return math_count / len(stripped)


def _looks_formula(block: dict) -> tuple[bool, float, list[str]]:
    if block.get("type") != "text":
        return False, 0.0, []
    text = block.get("text", "")
    signals = []
    confidence = 0.0
    if _is_math_font(block.get("fonts", [])):
        signals.append("math_font")
        confidence = max(confidence, 0.85)
    ratio = _math_ratio(text)
    if ratio >= 0.12 and len(text) < 600:
        signals.append(f"math_char_ratio={ratio:.2f}")
        confidence = max(confidence, 0.72)
    if EQUATION_NUMBER_RE.match(normalize_space(text)):
        signals.append("equation_number")
        confidence = max(confidence, 0.8)
    lines = [line for line in text.splitlines() if line.strip()]
    if 2 <= len(lines) <= 12 and all(len(line.strip()) <= 22 for line in lines) and ratio > 0.04:
        signals.append("short_symbolic_lines")
        confidence = max(confidence, 0.65)
    if len(text) <= 90 and len(lines) >= 1 and any(char in text for char in "=+−±"):
        signals.append("compact_symbolic_expression")
        confidence = max(confidence, 0.6)
    return confidence >= 0.58, confidence, signals


def _looks_table(block: dict) -> tuple[bool, float, list[str]]:
    if block.get("type") != "text":
        return False, 0.0, []
    text = block.get("text", "")
    lines = [line for line in text.splitlines() if line.strip()]
    if len(lines) < 3:
        return False, 0.0, []
    signals = []
    confidence = 0.0
    if "\t" in text:
        signals.append("tab_separated")
        confidence = max(confidence, 0.65)
    if text.count("|") >= 4:
        signals.append("pipe_separated")
        confidence = max(confidence, 0.6)
    # Many lines with the same number (>=3) of large horizontal gaps.
    multi_gap_lines = 0
    for line in lines[:40]:
        gaps = len(re.findall(r"\s{3,}", line))
        if gaps >= 2:
            multi_gap_lines += 1
    if multi_gap_lines >= max(3, len(lines) // 3):
        signals.append(f"multi_gap_lines={multi_gap_lines}")
        confidence = max(confidence, 0.62)
    if re.search(r"\d", text) and re.search(r"[A-Za-z]", text) and len(lines) >= 5 and multi_gap_lines >= 2:
        signals.append("numeric_and_text_rows")
        confidence = max(confidence, 0.6)
    return confidence >= 0.58, confidence, signals


def _section_title(block: dict, body_size: float | None, known_heading: bool) -> str | None:
    text = normalize_space(block.get("text", ""))
    if not text or len(text) > 140:
        return None
    if CAPTION_RE.match(text) or EQUATION_NUMBER_RE.match(text):
        return None
    numbered = NUMBERED_HEADING_RE.match(text)
    size = block.get("avg_font_size") or body_size or 0
    larger = body_size is not None and size >= body_size * 1.1
    all_caps = text.isupper() and 2 <= len(text.split()) <= 12
    short_unpunctuated = len(text) <= 90 and not text.rstrip().endswith((".", "?", "!", ";", ":"))
    if known_heading:
        return text
    if numbered and (larger or len(text) <= 90):
        return text
    if larger and short_unpunctuated:
        return text
    if all_caps and short_unpunctuated and len(text.split()) >= 2:
        return text
    if (
        _is_bold_font(block.get("fonts", []))
        and block.get("char_count", 0) <= 140
        and block.get("line_count", 99) <= 2
        and short_unpunctuated
        and len(text.split()) >= 2
    ):
        return text
    return None


def _caption_info(text: str) -> dict | None:
    match = CAPTION_RE.match((text or "").strip())
    if not match:
        return None
    label = (match.group(2) or "").strip()
    number = (match.group(3) or "").strip()
    lowered = label.lower()
    if lowered.startswith("table"):
        target = "table"
    elif "scheme" in lowered or "chart" in lowered:
        target = "scheme"
    else:
        target = "figure"
    return {"label": f"{label} {number}".strip(), "target": target}


def _page_content_bbox(blocks: list[dict]) -> list[float] | None:
    boxes = [block["bbox"] for block in blocks if block.get("type") == "text" and block.get("bbox")]
    if not boxes:
        return None
    return bbox_list(
        [
            min(box[0] for box in boxes),
            min(box[1] for box in boxes),
            max(box[2] for box in boxes),
            max(box[3] for box in boxes),
        ]
    )


def _detect_columns(included: list[dict], page_width: float, content_bbox: list[float] | None) -> dict:
    text_blocks = [block for block in included if block.get("type") == "text" and block.get("bbox")]
    if not text_blocks or not content_bbox:
        return {"columns": 1, "gutter_x": None, "confidence": 0.2, "signals": ["no_content_bbox"]}
    content_width = max(content_bbox[2] - content_bbox[0], 1.0)
    wide_threshold = content_width * 0.62
    narrow = [block for block in text_blocks if (block["bbox"][2] - block["bbox"][0]) < wide_threshold]
    mid = (content_bbox[0] + content_bbox[2]) / 2
    left = [block for block in narrow if block["bbox"][2] <= mid + page_width * 0.06]
    right = [block for block in narrow if block["bbox"][0] >= mid - page_width * 0.06]
    substantial_left = [block for block in left if block.get("char_count", 0) >= 80]
    substantial_right = [block for block in right if block.get("char_count", 0) >= 80]
    signals = [
        f"narrow_blocks={len(narrow)}",
        f"left_blocks={len(left)}",
        f"right_blocks={len(right)}",
        f"substantial_left={len(substantial_left)}",
        f"substantial_right={len(substantial_right)}",
        f"wide_threshold={wide_threshold:.1f}",
    ]
    if len(substantial_left) >= 1 and len(substantial_right) >= 1:
        left_edge = median([block["bbox"][2] for block in left])
        right_edge = median([block["bbox"][0] for block in right])
        gap = right_edge - left_edge
        if gap >= 6:
            tall_left = max((block["bbox"][3] - block["bbox"][1]) for block in substantial_left)
            tall_right = max((block["bbox"][3] - block["bbox"][1]) for block in substantial_right)
            strong_evidence = (
                (len(substantial_left) >= 2 and len(substantial_right) >= 2)
                or (tall_left >= 120 and tall_right >= 120)
            )
            return {
                "columns": 2,
                "gutter_x": round((left_edge + right_edge) / 2, 3),
                "wide_threshold": round(wide_threshold, 3),
                "confidence": 0.82 if strong_evidence else 0.68,
                "signals": signals
                + [
                    f"gutter_gap={gap:.1f}",
                    f"tall_left={tall_left:.1f}",
                    f"tall_right={tall_right:.1f}",
                ],
            }
    return {
        "columns": 1,
        "gutter_x": None,
        "wide_threshold": round(wide_threshold, 3),
        "confidence": 0.55 if text_blocks else 0.2,
        "signals": signals,
    }


def _sort_group(group: list[dict], columns: int, gutter_x: float | None) -> list[dict]:
    if not group:
        return []
    if columns == 2 and gutter_x is not None:
        left = [block for block in group if (block["bbox"][0] + block["bbox"][2]) / 2 < gutter_x]
        right = [block for block in group if (block["bbox"][0] + block["bbox"][2]) / 2 >= gutter_x]
        left.sort(key=lambda block: (round(block["bbox"][1], 2), block["bbox"][0]))
        right.sort(key=lambda block: (round(block["bbox"][1], 2), block["bbox"][0]))
        return left + right
    return sorted(group, key=lambda block: (round(block["bbox"][1], 2), block["bbox"][0]))


def _reading_order_page(page_blocks: list[dict], page_info: dict) -> list[dict]:
    included = [block for block in page_blocks if block["disposition"] == "included"]
    if not included:
        return []
    if any(not block.get("bbox") for block in included):
        # Page-only fallback: preserve source order rather than invent geometry.
        return sorted(included, key=lambda block: (block.get("source_order") or 0, block["block_id"]))
    front_kinds = {"title", "author", "abstract"}
    front = sorted(
        [block for block in included if block.get("kind") in front_kinds],
        key=lambda block: (round(block["bbox"][1], 2), block["bbox"][0]),
    )
    rest = [block for block in included if block.get("kind") not in front_kinds]
    content_bbox = page_info.get("content_bbox")
    if not content_bbox:
        return sorted(included, key=lambda block: (round(block["bbox"][1], 2), block["bbox"][0]))
    content_width = max(content_bbox[2] - content_bbox[0], 1.0)
    wide_threshold = page_info.get("wide_threshold") or content_width * 0.62
    columns = page_info.get("columns", 1)
    gutter_x = page_info.get("gutter_x")

    ordered: list[dict] = list(front)
    group: list[dict] = []
    for block in sorted(rest, key=lambda item: (round(item["bbox"][1], 2), item["bbox"][0])):
        width = block["bbox"][2] - block["bbox"][0]
        if width >= wide_threshold:
            ordered.extend(_sort_group(group, columns, gutter_x))
            group = []
            ordered.append(block)
        else:
            group.append(block)
    ordered.extend(_sort_group(group, columns, gutter_x))
    return ordered


def _continuation_signal(previous: dict, following: dict) -> dict | None:
    if previous.get("type") != "text" or following.get("type") != "text":
        return None
    if previous.get("kind") in {"caption", "table", "formula", "reference", "header", "footer"}:
        return None
    if following.get("kind") in {"caption", "table", "formula", "reference", "header", "footer"}:
        return None
    left_text = (previous.get("text") or "").rstrip()
    right_text = (following.get("text") or "").lstrip()
    if not left_text or not right_text:
        return None
    hyphenated = bool(re.search(r"[A-Za-z]-\s*$", left_text))
    terminal = bool(re.search(r"[.!?。！？]\s*$", left_text))
    starts_lower = bool(re.match(r"[a-zà-öø-ÿ0-9(]", right_text))
    if hyphenated:
        return {"confidence": 0.88, "signals": ["previous_ends_with_hyphen"], "hyphenated": True}
    if not terminal and starts_lower:
        return {"confidence": 0.7, "signals": ["no_terminal_punctuation", "next_starts_lowercase"], "hyphenated": False}
    if not terminal and len(left_text) > 60:
        return {"confidence": 0.45, "signals": ["no_terminal_punctuation"], "hyphenated": False}
    return None


def _section_path(block: dict, current: list[str]) -> list[str]:
    text = normalize_space(block.get("text", ""))
    match = NUMBERED_HEADING_RE.match(text)
    if match:
        number = match.group(1)
        depth = number.count(".") + 1
        return current[: depth - 1] + [text]
    return current + [text]


def _block_locator(block: dict) -> dict:
    if block.get("bbox") is None:
        return {
            "type": "pdf_page",
            "page": block.get("page"),
            "bbox": None,
            "coordinate_system": None,
            "locator_quality": block.get("locator_quality", "page_only"),
        }
    return {
        "type": "pdf_page_region",
        "page": block.get("page"),
        "bbox": block.get("bbox"),
        "coordinate_system": LOCATOR_COORDINATE_SYSTEM,
        "locator_quality": block.get("locator_quality", "native_bbox"),
    }


def analyze_document(
    extraction: dict,
    *,
    case_id: str,
    ocr_state: dict,
    development_context: dict | None = None,
) -> dict:
    pages = extraction.get("pages", [])
    raw_blocks = extraction.get("blocks", [])
    page_heights = {page["page"]: float(page.get("height") or 0) for page in pages}
    page_widths = {page["page"]: float(page.get("width") or 0) for page in pages}
    page_count = len(pages)
    body_size = _weighted_body_size(raw_blocks, page_heights, page_count)
    repeat_counts: dict[str, set[int]] = {}
    for block in raw_blocks:
        if block.get("type") != "text":
            continue
        key = normalize_repeat_key(block.get("text", ""))
        if len(key) >= 4:
            repeat_counts.setdefault(key, set()).add(block.get("page"))

    canonical_blocks: list[dict] = []
    for block in raw_blocks:
        copy = {
            "block_id": block["block_id"],
            "page": block["page"],
            "source_order": block.get("source_order"),
            "type": block.get("type"),
            "bbox": block.get("bbox"),
            "text": block.get("text", ""),
            "char_count": block.get("char_count", 0),
            "line_count": block.get("line_count", 0),
            "span_count": block.get("span_count", 0),
            "span_ids": block.get("span_ids", []),
            "avg_font_size": block.get("avg_font_size"),
            "max_font_size": block.get("max_font_size"),
            "fonts": block.get("fonts", []),
            "source_tool": block.get("source_tool"),
            "schema_version": block.get("schema_version"),
            "extract_status": block.get("extract_status", "ok"),
            "locator_quality": block.get("locator_quality", "native_bbox"),
            "kind": "unknown",
            "disposition": "included",
            "classification_confidence": 0.5,
            "classification_signals": [],
            "reading_order": None,
            "reading_zone": None,
            "section_path": [],
            "continuation": None,
            "caption_for": None,
            "caption_label": None,
            "table_structure": None,
            "formula_text": None,
            "warnings": list(block.get("warnings", [])),
        }
        if copy["type"] == "image":
            copy["kind"] = "figure"
            copy["disposition"] = "excluded_nontext"
            copy["locator_quality"] = "native_bbox"
            copy["classification_confidence"] = 0.95
            copy["classification_signals"] = ["image_block"]
        elif copy["type"] == "text" and not (copy.get("text") or "").strip():
            # Guardrail: a text block whose text is whitespace-only carries no body
            # evidence. Classify it as non-text instead of `included`, so a stray
            # blank span (e.g. an 8pt space on page 1) cannot fail the whole run on
            # `included_text_not_empty`. The block and its bbox stay in the document
            # for reconciliation; it is simply not counted as body text.
            copy["kind"] = "unknown"
            copy["disposition"] = "excluded_nontext"
            copy["classification_confidence"] = 0.9
            copy["classification_signals"] = ["whitespace_only_text"]
        canonical_blocks.append(copy)

    # First pass: running headers/footers and page-1 publication metadata.
    for block in canonical_blocks:
        if block["type"] != "text":
            continue
        height = page_heights.get(block["page"], 0)
        repeat_pages = len(repeat_counts.get(normalize_repeat_key(block.get("text", "")), set()))
        is_hf, reason = _is_probable_header_footer(block, height, repeat_pages, page_count)
        if is_hf:
            block["kind"] = "header" if _page_band(block, height) == "top" else "footer"
            block["disposition"] = "excluded_boilerplate"
            block["classification_confidence"] = 0.9
            block["classification_signals"] = [reason]
            continue
        is_meta, reason = _is_metadata_block(
            block, block["page"], page_widths.get(block["page"], 0), height, body_size
        )
        if is_meta:
            block["kind"] = "affiliation" if "affiliation" in reason else "metadata"
            block["disposition"] = "excluded_front_matter"
            block["classification_confidence"] = 0.82
            block["classification_signals"] = [reason]

    # Second pass: title, authors, abstract on page 1.
    page_one = [
        block
        for block in canonical_blocks
        if block["page"] == 1 and block["type"] == "text" and block["disposition"] == "included" and block.get("bbox")
    ]
    page_one.sort(key=lambda block: (block["bbox"][1], block["bbox"][0]))
    if page_one:
        height = page_heights.get(1, 0) or 1
        page_content_width = max(
            (max(item["bbox"][2] for item in page_one) - min(item["bbox"][0] for item in page_one)),
            1.0,
        )
        candidates = [
            block
            for block in page_one
            if block["bbox"][1] <= height * 0.38
            and (block.get("avg_font_size") or 0) >= (body_size or 9.0) * 1.35
            and block.get("char_count", 0) >= 20
            and block.get("char_count", 0) <= 500
            and (block["bbox"][2] - block["bbox"][0]) >= page_content_width * 0.45
        ]
        if candidates:
            title = max(candidates, key=lambda block: (block.get("avg_font_size") or 0, -block["bbox"][1]))
            title["kind"] = "title"
            title["classification_confidence"] = 0.88
            title["classification_signals"] = [
                f"page1_top_large_avg_font={title.get('avg_font_size')}",
                f"body_size={body_size}",
            ]
            title_bottom = title["bbox"][3]
            for block in page_one:
                if block is title or block["kind"] != "unknown":
                    continue
                if block["bbox"][1] < title_bottom - 2 or block["bbox"][1] > title_bottom + 80:
                    continue
                text = normalize_space(block.get("text", ""))
                size = block.get("avg_font_size") or body_size or 9.0
                starts_lower = bool(re.match(r"[a-z]", text)) and not text.lower().startswith("and ")
                if (
                    10 <= len(text) <= 250
                    and size <= (body_size or 9.0) * 1.5
                    and not text.endswith((".", ",", ";", ":", "-", "–"))
                    and not starts_lower
                    and ("," in text or re.search(r"\band\b", text))
                ):
                    block["kind"] = "author"
                    block["classification_confidence"] = 0.7
                    block["classification_signals"] = ["page1_under_title_author_line"]
        # Abstract: wide page-1 blocks between front matter and the first
        # Introduction-like heading.
        intro_y = min(
            [
                block["bbox"][1]
                for block in page_one
                if block["kind"] == "unknown"
                and normalize_space(block.get("text", "")).lower().strip(" .:") in {"introduction", "background"}
            ]
            or [float("inf")]
        )
        for block in page_one:
            if block["kind"] != "unknown":
                continue
            if block["bbox"][1] >= intro_y - 2:
                continue
            text = normalize_space(block.get("text", ""))
            width = block["bbox"][2] - block["bbox"][0]
            content_width = max(
                (max(item["bbox"][2] for item in page_one) - min(item["bbox"][0] for item in page_one)),
                1.0,
            )
            if width >= content_width * 0.55 and len(text) >= 60:
                block["kind"] = "abstract"
                block["classification_confidence"] = 0.72
                block["classification_signals"] = ["page1_wide_pre_introduction_text"]

    # Third pass: headings, captions, tables, formulas, references.
    reference_mode = False
    abstract_mode = False
    for page in pages:
        page_number = page["page"]
        page_blocks = [block for block in canonical_blocks if block["page"] == page_number]
        page_blocks.sort(key=lambda block: (round(block["bbox"][1], 2), block["bbox"][0]) if block.get("bbox") else (0, 0))
        # Find the References heading first so entries after it are marked.
        for block in page_blocks:
            if block["type"] != "text" or block["disposition"] != "included":
                continue
            normalized = normalize_space(block.get("text", "")).lower().strip(" .:")
            if REFERENCE_SECTION_RE.match(normalized):
                reference_mode = True
        for block in page_blocks:
            if block["type"] != "text" or block["disposition"] != "included":
                continue
            if block.get("kind") != "unknown":
                # Keep title/author/abstract decisions from being re-read as
                # section headings in this pass.
                continue
            text = normalize_space(block.get("text", ""))
            lower = text.lower().strip(" .:■□▪●")
            caption = _caption_info(block.get("text", ""))
            known_heading = lower in HEADING_WORDS
            section_title = _section_title(block, body_size, known_heading)
            if section_title:
                block["kind"] = "section_heading"
                block["classification_confidence"] = 0.86 if known_heading else 0.7
                block["classification_signals"] = ["known_heading" if known_heading else "font_or_numbering_heading"]
                if REFERENCE_SECTION_RE.match(normalize_space(section_title).lower().strip(" .:■□▪●")):
                    reference_mode = True
                abstract_mode = normalize_space(section_title).lower().strip(" .:") == "abstract"
                continue
            if abstract_mode and block["kind"] == "unknown" and not caption:
                block["kind"] = "abstract"
                block["classification_confidence"] = 0.65
                block["classification_signals"] = ["inside_abstract_section"]
                continue
            if caption and block.get("char_count", 0) <= 700:
                is_table_body, table_conf, table_signals = _looks_table(block)
                block["caption_for"] = caption["target"]
                block["caption_label"] = caption["label"]
                if caption["target"] == "table" and is_table_body:
                    block["kind"] = "table"
                    block["table_structure"] = "candidate_only"
                    block["classification_confidence"] = max(table_conf, 0.8)
                    block["classification_signals"] = [
                        f"caption_prefix={caption['label']}",
                        "caption_and_table_text_in_one_block",
                        *table_signals,
                    ]
                else:
                    block["kind"] = "caption"
                    block["classification_confidence"] = 0.84
                    block["classification_signals"] = [f"caption_prefix={caption['label']}"]
                continue
            if (
                not reference_mode
                and PAREN_REFERENCE_RE.match(text)
                and block["page"] >= max(1, int(len(pages) * 0.5))
                and (DOI_RE.search(text) or re.search(r"(?:19|20)\d{2}", text))
            ):
                reference_mode = True
            if reference_mode:
                if REFERENCE_START_RE.match(text) or PAREN_REFERENCE_RE.match(text) or DOI_RE.search(text) or block.get("char_count", 0) > 200:
                    block["kind"] = "reference"
                    block["classification_confidence"] = 0.78
                    block["classification_signals"] = ["inside_reference_section"]
                    continue
            is_formula, formula_conf, formula_signals = _looks_formula(block)
            if is_formula:
                block["kind"] = "formula"
                block["formula_text"] = block["text"]
                block["classification_confidence"] = formula_conf
                block["classification_signals"] = formula_signals
                continue
            is_table, table_conf, table_signals = _looks_table(block)
            if is_table:
                block["kind"] = "table"
                block["table_structure"] = "candidate_only"
                block["classification_confidence"] = table_conf
                block["classification_signals"] = table_signals

    # Tables immediately under a Table caption are table candidates even when
    # their text is short or visually sparse.
    for page in pages:
        page_blocks = [block for block in canonical_blocks if block["page"] == page["page"] and block.get("bbox")]
        page_blocks.sort(key=lambda block: block["bbox"][1])
        for index, block in enumerate(page_blocks):
            if block.get("kind") != "caption" or block.get("caption_for") != "table":
                continue
            caption_box = block["bbox"]
            for following in page_blocks[index + 1 : index + 6]:
                if following.get("kind") in {"caption", "title"}:
                    break
                following_text = normalize_space(following.get("text", ""))
                following_lower = following_text.lower().strip(" .:■□▪●")
                following_is_heading = following.get("kind") == "section_heading"
                known_heading = following_lower in HEADING_WORDS
                bold_heading = following_is_heading and _is_bold_font(following.get("fonts", []))
                if known_heading or bold_heading:
                    break
                if following["bbox"][1] - caption_box[3] > 260 or following["bbox"][1] < caption_box[1]:
                    continue
                overlap = min(caption_box[2], following["bbox"][2]) - max(caption_box[0], following["bbox"][0])
                following_width = following["bbox"][2] - following["bbox"][0]
                same_column = overlap > 0
                wide_table_region = following_width >= (page_widths.get(following["page"], 0) or 0) * 0.5
                if not (same_column or wide_table_region):
                    continue
                lines = [line for line in (following.get("text") or "").splitlines() if line.strip()]
                table_like = (
                    following.get("kind") == "table"
                    or _looks_table(following)[0]
                    or wide_table_region
                    or (
                        following.get("char_count", 0) <= 600
                        and (
                            bool(re.search(r"\d", following_text))
                            or (lines and max(len(line) for line in lines) <= 22)
                        )
                    )
                )
                if table_like and following.get("kind") in {"unknown", "table", "section_heading"}:
                    following["kind"] = "table"
                    following["table_structure"] = "candidate_only"
                    following["classification_confidence"] = max(
                        following.get("classification_confidence", 0.0), 0.64
                    )
                    following["classification_signals"] = list(
                        dict.fromkeys(following.get("classification_signals", []) + ["under_table_caption"])
                    )

    # Nearby compact symbolic fragments around a confirmed formula candidate.
    # This is still a candidate classification; raw text is untouched.
    for page in pages:
        page_blocks = [block for block in canonical_blocks if block["page"] == page["page"] and block.get("bbox")]
        formula_blocks = [block for block in page_blocks if block.get("kind") == "formula"]
        if not formula_blocks:
            continue
        for block in page_blocks:
            if block.get("kind") not in {"unknown", "section_heading"}:
                continue
            if block.get("char_count", 0) > 140:
                continue
            lines = [line for line in (block.get("text") or "").splitlines() if line.strip()]
            if not lines or max(len(line) for line in lines) > 14:
                continue
            bx0, by0, bx1, by1 = block["bbox"]
            near = False
            for formula in formula_blocks:
                fx0, fy0, fx1, fy1 = formula["bbox"]
                overlap = min(bx1, fx1) - max(bx0, fx0)
                y_gap = abs(((by0 + by1) / 2) - ((fy0 + fy1) / 2))
                if overlap > 0 and y_gap <= 70:
                    near = True
                    break
            if near:
                block["kind"] = "formula"
                block["formula_text"] = block["text"]
                block["classification_confidence"] = max(block.get("classification_confidence", 0.0), 0.62)
                block["classification_signals"] = list(
                    dict.fromkeys(block.get("classification_signals", []) + ["nearby_formula_fragment"])
                )

    # Page layout and reading order.
    for page in pages:
        page_number = page["page"]
        page_blocks = [block for block in canonical_blocks if block["page"] == page_number]
        included = [block for block in page_blocks if block["disposition"] == "included" and block.get("bbox")]
        content_bbox = _page_content_bbox(included)
        layout = _detect_columns(included, page_widths.get(page_number, 0), content_bbox)
        page["content_bbox"] = content_bbox
        page["columns"] = layout["columns"]
        page["gutter_x"] = layout.get("gutter_x")
        page["wide_threshold"] = layout.get("wide_threshold")
        page["layout_confidence"] = layout["confidence"]
        page["layout_signals"] = layout["signals"]
        page["text_char_count"] = sum(block.get("char_count", 0) for block in page_blocks if block["type"] == "text")
        page["included_block_count"] = sum(1 for block in page_blocks if block["disposition"] == "included")
        page["excluded_block_count"] = sum(1 for block in page_blocks if block["disposition"] != "included")
        ordered = _reading_order_page(page_blocks, page)
        page["reading_order_block_ids"] = [block["block_id"] for block in ordered]
        page["reading_order_count"] = len(ordered)

    # Global reading order with section paths and continuation relations.
    ordered_all: list[dict] = []
    for page in pages:
        page_blocks = [block for block in canonical_blocks if block["page"] == page["page"]]
        by_id = {block["block_id"]: block for block in page_blocks}
        ordered_all.extend(by_id[block_id] for block_id in page.get("reading_order_block_ids", []) if block_id in by_id)
    current_sections: list[str] = []
    for index, block in enumerate(ordered_all, start=1):
        block["reading_order"] = index
        block["reading_zone"] = "front_matter" if block["page"] == 1 and block["kind"] in {"title", "author", "abstract"} else "body"
        if block["kind"] == "section_heading":
            current_sections = _section_path(block, current_sections)
        block["section_path"] = list(current_sections)
        block["locator"] = _block_locator(block)
    # Every block, including excluded headers/footers/images, needs a locator
    # so the evidence package is auditable even outside body reading order.
    for block in canonical_blocks:
        if not block.get("locator"):
            block["locator"] = _block_locator(block)

    relations: list[dict] = []
    # Cross-column continuation within each page segment.
    for page in pages:
        page_blocks = [block for block in canonical_blocks if block["page"] == page["page"] and block.get("bbox")]
        if page.get("columns") != 2 or not page.get("gutter_x"):
            continue
        gutter = page["gutter_x"]
        left = [block for block in page_blocks if block.get("reading_order") and (block["bbox"][0] + block["bbox"][2]) / 2 < gutter]
        right = [block for block in page_blocks if block.get("reading_order") and (block["bbox"][0] + block["bbox"][2]) / 2 >= gutter]
        if not left or not right:
            continue
        left_last = max(left, key=lambda block: block["reading_order"])
        right_first = min(right, key=lambda block: block["reading_order"])
        if left_last["reading_order"] < right_first["reading_order"]:
            signal = _continuation_signal(left_last, right_first)
            if signal:
                relations.append(
                    {
                        "type": "column_continuation",
                        "from_block": left_last["block_id"],
                        "to_block": right_first["block_id"],
                        "page_from": page["page"],
                        "page_to": page["page"],
                        **signal,
                    }
                )
                left_last["continuation"] = {"continues_to": right_first["block_id"], "type": "column_continuation", **signal}
                right_first["continuation"] = {"continued_from": left_last["block_id"], "type": "column_continuation", **signal}

    # Cross-page continuation.
    for page in pages[:-1]:
        current = [block for block in canonical_blocks if block["page"] == page["page"] and block.get("reading_order")]
        following = [block for block in canonical_blocks if block["page"] == page["page"] + 1 and block.get("reading_order")]
        if not current or not following:
            continue
        last = max(current, key=lambda block: block["reading_order"])
        first = min(following, key=lambda block: block["reading_order"])
        signal = _continuation_signal(last, first)
        if signal:
            relations.append(
                {
                    "type": "page_continuation",
                    "from_block": last["block_id"],
                    "to_block": first["block_id"],
                    "page_from": page["page"],
                    "page_to": page["page"] + 1,
                    **signal,
                }
            )
            last["continuation"] = {"continues_to": first["block_id"], "type": "page_continuation", **signal}
            first["continuation"] = {"continued_from": last["block_id"], "type": "page_continuation", **signal}

    # Unreadable / non-text regions. Figures on text-bearing pages are normal
    # non-text regions, not fabricated OCR targets.
    unreadable_regions = []
    non_text_regions = []
    for page in pages:
        page_number = page["page"]
        page_blocks = [block for block in canonical_blocks if block["page"] == page_number]
        text_chars = sum(block.get("char_count", 0) for block in page_blocks if block["type"] == "text")
        images = [block for block in page_blocks if block["type"] == "image"]
        if text_chars < 40:
            if images:
                for image in images:
                    region = {
                        "page": page_number,
                        "bbox": image.get("bbox"),
                        "type": "image_region_without_text_layer",
                        "ocr_needed": True,
                        "disposition": "unreadable",
                        "note": "No native text was extracted for this region; no OCR text is invented.",
                    }
                    unreadable_regions.append(region)
                    image["disposition"] = "unreadable"
                    image["kind"] = "unreadable_region"
                    image["classification_signals"] = ["page_has_no_usable_text_layer"]
            else:
                bbox = [0.0, 0.0, page_widths.get(page_number, 0), page_heights.get(page_number, 0)]
                unreadable_regions.append(
                    {
                        "page": page_number,
                        "bbox": bbox_list(bbox) if any(bbox) else None,
                        "type": "page_without_text_layer",
                        "ocr_needed": True,
                        "disposition": "unreadable",
                        "note": "The page exposes no native text; no OCR text is invented.",
                    }
                )
                page["unreadable"] = True
        else:
            for image in images:
                non_text_regions.append(
                    {
                        "page": page_number,
                        "bbox": image.get("bbox"),
                        "type": "figure_or_image",
                        "ocr_needed": False,
                        "note": "Page has a native text layer; the image is preserved as a non-text region.",
                    }
                )
        page["ocr_candidate"] = text_chars < 40

    # Canonical pages do not repeat block lists; block IDs and counts are enough.
    canonical_pages = []
    for page in pages:
        canonical_pages.append(
            {
                "page": page["page"],
                "width": page.get("width"),
                "height": page.get("height"),
                "rotation": page.get("rotation", 0),
                "columns": page.get("columns", 1),
                "gutter_x": page.get("gutter_x"),
                "wide_threshold": page.get("wide_threshold"),
                "content_bbox": page.get("content_bbox"),
                "layout_confidence": page.get("layout_confidence"),
                "layout_signals": page.get("layout_signals", []),
                "block_count": page.get("block_count"),
                "text_block_count": page.get("text_block_count"),
                "image_block_count": page.get("image_block_count"),
                "text_char_count": page.get("text_char_count"),
                "included_block_count": page.get("included_block_count"),
                "excluded_block_count": page.get("excluded_block_count"),
                "reading_order_count": page.get("reading_order_count"),
                "reading_order_block_ids": page.get("reading_order_block_ids", []),
                "ocr_candidate": page.get("ocr_candidate", False),
                "unreadable": page.get("unreadable", False),
            }
        )

    source = {
        "source_id": extraction.get("source_id"),
        "path": extraction.get("path"),
        "input_relative_path": extraction.get("input_relative_path"),
        "sha256": extraction.get("sha256"),
        "bytes": extraction.get("bytes"),
        "media_type": "application/pdf",
        "page_count": extraction.get("page_count"),
        "extraction_tool": extraction.get("tool"),
        "locator_quality": extraction.get("locator_quality"),
    }
    canonical = {
        "schema": SCHEMA_VERSION,
        "case_id": case_id,
        "source": source,
        "pages": canonical_pages,
        "blocks": canonical_blocks,
        "reading_order": [block["block_id"] for block in ordered_all],
        "relations": relations,
        "ocr": ocr_state,
        "unreadable_regions": unreadable_regions,
        "non_text_regions": non_text_regions,
        "reconciliation": {},
        "provenance": {
            "skill_version": SKILL_VERSION,
            "internal_evidence_schema": "r01-internal-evidence/v1",
            "native_extraction_schema": extraction.get("schema"),
            "native_extraction_tool": extraction.get("tool"),
            "layout_method": "deterministic_rules/v1",
            "body_font_size_estimate": body_size,
            "coordinate_system": LOCATOR_COORDINATE_SYSTEM,
            "generated_at": utc_now(),
            "development_context": development_context or {},
            "limits": [
                "Layout and block kinds are deterministic candidates, not verified semantic truth.",
                "No OCR text is produced without an explicit platform tool schema and actual response.",
                "Table and formula candidates preserve raw text but do not reconstruct full structures.",
            ],
        },
    }
    return canonical
