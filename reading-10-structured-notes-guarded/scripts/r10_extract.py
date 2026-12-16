"""Reading 10 deterministic extractor: actual input -> CanonicalDocument/v1.

Adapters: PDF (PyMuPDF), plain text/Markdown, JATS XML. Anything else is an explicit
`unsupported` state, never fabricated text. This script never calls a model.

Usage:
  python r10_extract.py --case-dir <input dir> --out <work dir> \
      [--mode official|chained] [--canonical <frozen canonical-document.json>]
"""
from __future__ import annotations

import argparse
import datetime
import re
import statistics
import sys
from collections import Counter, defaultdict
from pathlib import Path

from r10_common import (
    CANONICAL_SCHEMA,
    CANONICAL_SCHEMA_VERSION,
    CAPTION_RE,
    FURNITURE_RE,
    MARKER_RE,
    NUMBERING_RE,
    atomic_write_json,
    clean_heading_text,
    is_back_matter,
    is_bold_font,
    is_known_top_section,
    load_json,
    normalize_text,
    sha256_file,
    stable_id,
)

CONTROL_FILES = {"case.json", "task.md", "source-provenance.json", "readme.md", "readme.txt"}
SUPPORTED_SUFFIXES = {".pdf": "pdf", ".xml": "jats", ".jats": "jats", ".txt": "text", ".md": "text"}


class ExtractError(Exception):
    pass


def now() -> str:
    return datetime.datetime.now(datetime.timezone.utc).isoformat()


# --------------------------------------------------------------------------- helpers


def spans_line_text(spans) -> str:
    ordered = sorted(spans, key=lambda s: (round(s["bbox"][0], 1), round(s["bbox"][1], 1)))
    parts = []
    prev = None
    for span in ordered:
        text = span["text"]
        if not text:
            continue
        if prev is not None:
            gap = span["bbox"][0] - prev["bbox"][2]
            threshold = max(1.0, 0.16 * max(span["size"], prev["size"], 6.0))
            if gap > threshold and parts and not parts[-1].endswith(" ") and not text.startswith(" "):
                parts.append(" ")
        parts.append(text)
        prev = span
    return "".join(parts).strip()


def join_lines(lines) -> str:
    out = ""
    for raw in lines:
        text = raw.strip()
        if not text:
            continue
        if not out:
            out = text
        elif out.endswith("-") or out.endswith("\u00ad"):
            out = out.rstrip("\u00ad") + text
        else:
            out = out + " " + text
    return out


def page_reading_order(blocks, page_width: float):
    """Column-aware block order with full-width blocks as band separators.

    This is a deterministic v0.1 layout approximation, not a pixel-perfect reproduction.
    """
    mid = page_width / 2.0
    full_width = [
        b for b in blocks
        if (b["bbox"][2] - b["bbox"][0]) >= 0.60 * page_width
        and b["bbox"][0] <= 0.25 * page_width
        and b["bbox"][2] >= 0.75 * page_width
    ]
    full_ids = {id(b) for b in full_width}

    def col(block):
        x0, _, x1, _ = block["bbox"]
        if x1 <= mid + 8:
            return 0
        if x0 >= mid - 8:
            return 1
        return 0

    ordered = []
    segment = []
    for block in sorted(blocks, key=lambda b: (b["bbox"][1], b["bbox"][0])):
        if id(block) in full_ids:
            if segment:
                ordered.extend(sorted(segment, key=lambda b: (col(b), b["bbox"][1], b["bbox"][0])))
                segment = []
            ordered.append(block)
        else:
            segment.append(block)
    if segment:
        ordered.extend(sorted(segment, key=lambda b: (col(b), b["bbox"][1], b["bbox"][0])))
    return ordered, bool(full_width)


# --------------------------------------------------------------------------- PDF


def adapt_pdf(path: Path, source_id: str):
    import fitz  # imported lazily so non-PDF cases do not require it

    document = fitz.open(str(path))
    pages_raw = []
    line_records = []
    block_records = []
    block_global_index = 0
    for page_number, page in enumerate(document, start=1):
        width, height = float(page.rect.width), float(page.rect.height)
        data = page.get_text("dict")
        blocks = []
        for block in data.get("blocks", []):
            if block.get("type") != 0:
                continue
            lines = []
            for line in block.get("lines", []):
                spans = [s for s in line.get("spans", []) if s.get("text", "").strip()]
                if not spans:
                    continue
                text = spans_line_text(spans)
                if not text:
                    continue
                lines.append({
                    "text": text,
                    "bbox": [float(x) for x in line["bbox"]],
                    "max_size": max(float(s["size"]) for s in spans),
                    "all_bold": all(is_bold_font(s.get("font", "")) for s in spans),
                })
            if not lines:
                continue
            text = join_lines([line["text"] for line in lines])
            block_id = stable_id("blk", source_id, str(page_number), str(block_global_index), str(text)[:60])
            record = {
                "block_id": block_id,
                "bbox": [float(x) for x in block["bbox"]],
                "lines": lines,
                "text": text,
                "page": page_number,
                "block_index": block_global_index,
            }
            block_global_index += 1
            blocks.append(record)
            block_records.append(record)
            for line_index, line in enumerate(lines):
                line_records.append({
                    "page": page_number,
                    "block_id": block_id,
                    "line_index": line_index,
                    "text": line["text"],
                    "max_size": line["max_size"],
                    "all_bold": line["all_bold"],
                })
        pages_raw.append({"page": page_number, "width": width, "height": height, "blocks": blocks})

    # Repeated running headers/footers and explicit journal furniture.
    text_page_count = Counter()
    for rec in line_records:
        text_page_count[normalize_text(rec["text"])] += 1
    page_total = max(1, len(pages_raw))
    repeated = {
        text for text, count in text_page_count.items()
        if text and count >= max(3, int(0.4 * page_total)) and len(text) <= 120
    }
    for rec in line_records:
        norm = normalize_text(rec["text"])
        rec["furniture"] = bool(
            norm in repeated
            or FURNITURE_RE.match(norm)
            or (len(norm) <= 5 and norm.isdigit())
        )

    body_lines = [r for r in line_records if not r["furniture"] and len(r["text"].split()) >= 4]
    if body_lines:
        body_size = statistics.median([r["max_size"] for r in body_lines])
    else:
        body_size = statistics.median([r["max_size"] for r in line_records]) if line_records else 9.0

    def looks_like_heading(rec):
        clean = clean_heading_text(rec["text"])
        if not clean or len(clean) > 100 or rec.get("furniture"):
            return ""
        if CAPTION_RE.match(clean):
            return ""
        words = len(clean.split())
        if words == 0 or words > 18:
            return ""
        if clean.endswith((".", ",", ";", ":")):
            return ""
        return clean

    def emphasis(rec, clean):
        marker = bool(MARKER_RE.match(rec["text"])) or bool(NUMBERING_RE.match(clean))
        return marker or rec["all_bold"] or rec["max_size"] >= body_size * 1.10

    def heading_level(rec):
        clean = looks_like_heading(rec)
        if not clean:
            return 0
        words = len(clean.split())
        known = is_known_top_section(clean)
        if known and emphasis(rec, clean):
            return 1
        if body_size * 1.22 <= rec["max_size"] <= body_size * 4.0:
            # On the first page, only a known section name may be a level-1 section.
            if rec["page"] == 1:
                return 0
            return 1
        if rec["all_bold"] and words >= 2 and words <= 14 and clean[:1].isupper():
            if rec["page"] == 1:
                return 0
            return 2
        return 0

    for rec in line_records:
        rec["level"] = heading_level(rec)

    def title_line(rec):
        clean = looks_like_heading(rec)
        if not clean:
            return False
        if rec["max_size"] < 12:
            return False
        letters = [c for c in clean if c.isalpha()]
        if letters and all(c.isupper() for c in letters):
            return False
        return True

    # Title: first-page block whose lines are heading-like, large and multi-word, not all-caps.
    title_block_id = None
    title_text = ""
    candidates = []
    for block in pages_raw[0]["blocks"]:
        recs = [r for r in line_records if r["block_id"] == block["block_id"]]
        if not recs or not all(title_line(r) for r in recs):
            continue
        clean = clean_heading_text(join_lines([r["text"] for r in recs]))
        words = clean.split()
        letters = [c for c in clean if c.isalpha()]
        all_caps = bool(letters) and all(c.isupper() for c in letters)
        if len(words) >= 5 and recs[0]["max_size"] >= 12 and not all_caps:
            candidates.append((recs[0]["max_size"], -block["bbox"][1], block["block_id"], clean))
    if candidates:
        candidates.sort(reverse=True)
        _, _, title_block_id, title_text = candidates[0]

    # Reading order + section construction.
    ordered_blocks = []
    used_full_width = False
    for page in pages_raw:
        ordered, had_full = page_reading_order(page["blocks"], page["width"])
        used_full_width = used_full_width or had_full
        ordered_blocks.extend(ordered)

    blocks_by_id = {b["block_id"]: b for b in block_records}
    heading_groups = defaultdict(list)
    for block_id, block in blocks_by_id.items():
        groups = []
        current = []
        for index, rec in enumerate([r for r in line_records if r["block_id"] == block_id]):
            if rec["level"] > 0 and (not current or current[0]["level"] == rec["level"]):
                current.append(rec)
            elif rec["level"] > 0:
                groups.append(current)
                current = [rec]
            else:
                if current:
                    groups.append(current)
                    current = []
        if current:
            groups.append(current)
        heading_groups[block_id] = groups

    sections = []
    front_matter_id = stable_id("sec", source_id, "(front matter)", "0", "0")
    section_by_block = {}
    current_section_id = front_matter_id
    last_level1_id = None
    order_counter = 0
    front_matter_blocks = []
    saw_section = False

    def add_section(group, level, block_id):
        nonlocal order_counter, last_level1_id
        verbatim = join_lines([r["text"] for r in group])
        clean = clean_heading_text(verbatim)
        if FURNITURE_RE.match(normalize_text(clean)):
            return None
        page_start = group[0]["page"]
        order_counter += 1
        section_id = stable_id("sec", source_id, clean, str(page_start), str(order_counter))
        parent_id = last_level1_id if level == 2 else None
        if level == 1:
            last_level1_id = section_id
        sections.append({
            "section_id": section_id,
            "title": clean,
            "title_verbatim": verbatim,
            "level": level,
            "order": order_counter,
            "page_start": page_start,
            "page_end": page_start,
            "block_ids": [],
            "parent_id": parent_id,
            "synthetic": False,
            "note_required": bool(level == 1 and not is_back_matter(clean)),
            "note_status": "pending",
            "note_ids": [],
            "exclusion_reason": None,
        })
        return section_id

    lines_by_block = defaultdict(list)
    for rec in line_records:
        lines_by_block[rec["block_id"]].append(rec)

    ordered_pieces = []
    previous_piece = None
    piece_counter = 0

    def union_bbox(lines):
        boxes = [l.get("bbox") for l in lines if l.get("bbox")]
        if not boxes:
            return None
        return [min(b[0] for b in boxes), min(b[1] for b in boxes), max(b[2] for b in boxes), max(b[3] for b in boxes)]

    def make_piece(lines, original, suffix):
        nonlocal piece_counter
        text = join_lines([l["text"] for l in lines])
        piece_counter += 1
        block_id = stable_id("blk", source_id, str(original["page"]), f"{original['block_index']}.{suffix}", str(text)[:60])
        return {
            "block_id": block_id,
            "bbox": union_bbox(lines),
            "text": text,
            "page": original["page"],
            "block_index": original["block_index"],
            "section_id": None,
        }

    for block in ordered_blocks:
        original = block
        recs = lines_by_block.get(block["block_id"], [])
        groups = heading_groups.get(block["block_id"], [])
        groups = [g for g in groups if block["block_id"] != title_block_id]
        block_text = normalize_text(block.get("text", ""))
        if CAPTION_RE.match(block_text):
            groups = []
        if groups and previous_piece is not None and block.get("page") == previous_piece.get("page"):
            prev_text = normalize_text(previous_piece.get("text", ""))
            group_clean = clean_heading_text(join_lines([r["text"] for r in groups[0]]))
            continuation_like = ("=" in group_clean) or (group_clean[:1].islower())
            if CAPTION_RE.match(prev_text) and continuation_like and block["bbox"] is not None:
                gap = block["bbox"][1] - previous_piece["bbox"][3]
                if -2 <= gap <= 24:
                    groups = []

        group_by_start = {g[0]["line_index"]: g for g in groups}
        pieces = []
        body_lines = []
        index = 0
        while index < len(recs):
            group = group_by_start.get(index)
            if group:
                if body_lines:
                    pieces.append(("body", make_piece(body_lines, original, f"b{len(pieces)}")))
                    body_lines = []
                pieces.append(("heading", make_piece(group, original, f"h{len(pieces)}")))
                index += len(group)
            else:
                body_lines.append(recs[index])
                index += 1
        if body_lines:
            pieces.append(("body", make_piece(body_lines, original, f"b{len(pieces)}")))
        if not pieces:
            pieces.append(("body", block))

        for kind, piece in pieces:
            if kind == "heading":
                created = add_section([r for r in line_records if r["block_id"] == block["block_id"] and r["line_index"] in {x["line_index"] for x in groups[0]}], groups[0][0]["level"], original["block_id"]) if False else None
                # Resolve the group that produced this piece.
                group = None
                for candidate in groups:
                    if clean_heading_text(join_lines([r["text"] for r in candidate])) == clean_heading_text(piece["text"]):
                        group = candidate
                        break
                if group is not None:
                    saw_section = True
                    created = add_section(group, group[0]["level"], original["block_id"])
                    if created:
                        current_section_id = created
                piece["section_id"] = current_section_id
            else:
                piece["section_id"] = current_section_id
                if not saw_section:
                    front_matter_blocks.append(piece)
            ordered_pieces.append(piece)
            previous_piece = piece

    if front_matter_blocks:
        sections.insert(0, {
            "section_id": front_matter_id,
            "title": "(front matter)",
            "title_verbatim": "(front matter)",
            "level": 0,
            "order": 0,
            "page_start": front_matter_blocks[0]["page"],
            "page_end": front_matter_blocks[0]["page"],
            "block_ids": [],
            "parent_id": None,
            "synthetic": True,
            "note_required": False,
            "note_status": "pending",
            "note_ids": [],
            "exclusion_reason": None,
        })

    by_section = defaultdict(list)
    for piece in ordered_pieces:
        by_section[piece["section_id"]].append(piece)
    for section in sections:
        owned = by_section.get(section["section_id"], [])
        section["block_ids"] = [b["block_id"] for b in owned]
        pages = [b["page"] for b in owned]
        if pages:
            section["page_start"] = min(section["page_start"], min(pages))
            section["page_end"] = max(pages)

    pieces_by_page = defaultdict(list)
    for piece in ordered_pieces:
        pieces_by_page[piece["page"]].append(piece)
    for page in pages_raw:
        page["blocks"] = pieces_by_page.get(page["page"], [])

    canonical = {
        "schema": CANONICAL_SCHEMA,
        "schema_version": CANONICAL_SCHEMA_VERSION,
        "document_id": source_id,
        "source": {
            "source_id": source_id,
            "input_kind": "pdf",
            "path": str(path),
            "sha256": sha256_file(path),
            "pages": len(pages_raw),
            "title": title_text,
        },
        "extract": {
            "adapter": "pymupdf-dict-words/v0.1",
            "status": "ok",
            "tool": "PyMuPDF",
            "tool_version": getattr(fitz, "__version__", "unknown"),
            "warnings": [] if used_full_width else ["no full-width separator blocks detected; column order may be approximate"],
        },
        "reading_order": "per page: full-width blocks split vertical bands; within each band left column then right column, top-to-bottom",
        "pages": [{"page": p["page"], "width": p["width"], "height": p["height"], "blocks": [
            {
                "block_id": b["block_id"],
                "bbox": b["bbox"],
                "text": b["text"],
                "section_id": b.get("section_id"),
                "line_count": len(b.get("lines", [])),
            } for b in p["blocks"]
        ]} for p in pages_raw],
        "sections": sections,
        "title": title_text,
        "title_block_id": title_block_id,
        "warnings": [
            "heading/section candidates come from font size + bold font + known section names; verify odd layouts",
            "tables, formulas and figure captions are not reconstructed",
        ],
        "change_records": [
            {"step": "native_pdf_extract", "outcome": f"{len(pages_raw)} pages, {len(block_records)} text blocks, {len(sections)} section candidates"},
        ],
    }
    return canonical


# --------------------------------------------------------------------------- text / JATS


def adapt_text(path: Path, source_id: str):
    raw = path.read_text(encoding="utf-8", errors="replace").replace("\r\n", "\n")
    lines = [line.rstrip() for line in raw.split("\n")]
    blocks = []

    def add_block(text, index):
        text = text.strip()
        if not text:
            return
        block_id = stable_id("blk", source_id, "text", str(index), str(text)[:60])
        blocks.append({"block_id": block_id, "bbox": None, "text": text, "page": None, "block_index": index})

    buffer = []
    index = 0
    for line in lines:
        stripped = line.strip()
        if not stripped:
            if buffer:
                add_block(" ".join(buffer), index)
                index += 1
                buffer = []
            continue
        if re.match(r"^(#{1,6})\s+", stripped) or re.match(r"^\d+(\.\d+)*[.)]?\s+[A-Z]", stripped):
            if buffer:
                add_block(" ".join(buffer), index)
                index += 1
                buffer = []
            add_block(stripped, index)
            index += 1
        else:
            buffer.append(stripped)
    if buffer:
        add_block(" ".join(buffer), index)

    sections = []
    current_id = stable_id("sec", source_id, "(front matter)", "0", "0")
    front = []
    order = 0
    last_level1 = None
    saw = False
    for block in blocks:
        text = block["text"].lstrip("# ").strip()
        heading = bool(re.match(r"^#{1,6}\s+", block["text"])) or (
            len(text) <= 90 and text[:1].isupper() and not text.endswith((".", ";", ":"))
            and len(text.split()) <= 14 and is_known_top_section(text)
        )
        if heading and not re.match(r"^(table|figure|fig\.?)\s*\d", text, re.IGNORECASE):
            saw = True
            level = 1 if is_known_top_section(text) or re.match(r"^#\s+", block["text"]) else 2
            order += 1
            current_id = stable_id("sec", source_id, clean_heading_text(text), "None", str(order))
            if level == 1:
                last_level1 = current_id
            sections.append({
                "section_id": current_id, "title": clean_heading_text(text), "title_verbatim": block["text"],
                "level": level, "order": order, "page_start": None, "page_end": None, "block_ids": [block["block_id"]],
                "parent_id": last_level1 if level == 2 else None, "synthetic": False,
                "note_required": bool(level == 1 and not is_back_matter(text)),
                "note_status": "pending", "note_ids": [], "exclusion_reason": None,
            })
        else:
            block["section_id"] = current_id
            if not saw:
                front.append(block["block_id"])
            else:
                for section in sections:
                    if section["section_id"] == current_id:
                        section["block_ids"].append(block["block_id"])
                        break
    if front:
        sections.insert(0, {
            "section_id": current_id if not saw else stable_id("sec", source_id, "(front matter)", "0", "0"),
            "title": "(front matter)", "title_verbatim": "(front matter)", "level": 0, "order": 0,
            "page_start": None, "page_end": None, "block_ids": front, "parent_id": None,
            "synthetic": True, "note_required": False, "note_status": "pending", "note_ids": [], "exclusion_reason": None,
        })
        for block in blocks:
            if block["block_id"] in front:
                block["section_id"] = sections[0]["section_id"]
    for block in blocks:
        if "section_id" not in block:
            block["section_id"] = sections[-1]["section_id"] if sections else None

    return {
        "schema": CANONICAL_SCHEMA, "schema_version": CANONICAL_SCHEMA_VERSION, "document_id": source_id,
        "source": {"source_id": source_id, "input_kind": "text", "path": str(path), "sha256": sha256_file(path), "pages": None, "title": ""},
        "extract": {"adapter": "text-lines/v0.1", "status": "ok", "tool": "python-stdlib", "tool_version": sys.version.split()[0], "warnings": ["plain text has no page locators; evidence uses block_id + quote"]},
        "reading_order": "document order as written",
        "pages": [{"page": None, "synthetic": True, "blocks": [{"block_id": b["block_id"], "bbox": None, "text": b["text"], "section_id": b.get("section_id"), "line_count": 1} for b in blocks]}],
        "sections": sections,
        "title": "",
        "title_block_id": None,
        "warnings": ["heading detection for plain text is heuristic"],
        "change_records": [{"step": "native_text_extract", "outcome": f"{len(blocks)} blocks, {len(sections)} section candidates"}],
    }


def adapt_jats(path: Path, source_id: str):
    from lxml import etree

    tree = etree.parse(str(path))
    root = tree.getroot()

    def local(tag):
        return tag.split("}")[-1] if isinstance(tag, str) and "}" in tag else tag

    def text_of(node):
        return normalize_text(" ".join(node.itertext())) if node is not None else ""

    title_nodes = [n for n in root.iter() if local(n.tag) == "article-title"]
    article_title = text_of(title_nodes[0]) if title_nodes else ""
    bodies = [n for n in root.iter() if local(n.tag) == "body"]
    body = bodies[0] if bodies else root
    blocks = []
    sections = []
    index = 0
    order = 0

    def add_block(text, section_id, kind="p"):
        nonlocal index
        text = text.strip()
        if not text:
            return None
        block_id = stable_id("blk", source_id, "jats", str(index), str(text)[:60])
        blocks.append({"block_id": block_id, "bbox": None, "text": text, "page": None, "block_index": index, "section_id": section_id})
        index += 1
        return block_id

    # abstract (before body)
    for abstract in [n for n in root.iter() if local(n.tag) == "abstract"]:
        abstract_title = ""
        for child in abstract:
            if local(child.tag) == "title":
                abstract_title = text_of(child)
                break
        sec_id = stable_id("sec", source_id, abstract_title or "Abstract", "None", str(order + 1))
        order += 1
        sections.append({
            "section_id": sec_id, "title": clean_heading_text(abstract_title or "Abstract"), "title_verbatim": abstract_title or "Abstract",
            "level": 1, "order": order, "page_start": None, "page_end": None, "block_ids": [],
            "parent_id": None, "synthetic": False, "note_required": not is_back_matter(abstract_title or "Abstract"),
            "note_status": "pending", "note_ids": [], "exclusion_reason": None,
        })
        for para in [n for n in abstract.iter() if local(n.tag) == "p"]:
            block_id = add_block(text_of(para), sec_id)
            if block_id:
                sections[-1]["block_ids"].append(block_id)

    def walk(node, parent_id=None, depth=1):
        nonlocal order
        for child in node:
            tag = local(child.tag)
            if tag == "sec":
                title = ""
                for sub in child:
                    if local(sub.tag) == "title":
                        title = text_of(sub)
                        break
                order += 1
                level = min(depth, 3)
                sec_id = stable_id("sec", source_id, clean_heading_text(title), "None", str(order))
                sections.append({
                    "section_id": sec_id, "title": clean_heading_text(title), "title_verbatim": title,
                    "level": level, "order": order, "page_start": None, "page_end": None, "block_ids": [],
                    "parent_id": parent_id, "synthetic": False,
                    "note_required": bool(level == 1 and not is_back_matter(title)),
                    "note_status": "pending", "note_ids": [], "exclusion_reason": None,
                })
                for sub in child:
                    subtag = local(sub.tag)
                    if subtag == "p":
                        block_id = add_block(text_of(sub), sec_id)
                        if block_id:
                            sections[-1]["block_ids"].append(block_id)
                walk(child, sec_id, depth + 1)
            elif tag == "p" and parent_id:
                block_id = add_block(text_of(child), parent_id)
                if block_id:
                    for section in sections:
                        if section["section_id"] == parent_id:
                            section["block_ids"].append(block_id)
                            break

    walk(body)
    for block in blocks:
        if block["section_id"] is None:
            block["section_id"] = sections[0]["section_id"] if sections else None
    if not sections:
        sec_id = stable_id("sec", source_id, "Body", "None", "1")
        sections.append({
            "section_id": sec_id, "title": "Body", "title_verbatim": "Body", "level": 1, "order": 1,
            "page_start": None, "page_end": None, "block_ids": [b["block_id"] for b in blocks],
            "parent_id": None, "synthetic": False, "note_required": True, "note_status": "pending",
            "note_ids": [], "exclusion_reason": None,
        })
    return {
        "schema": CANONICAL_SCHEMA, "schema_version": CANONICAL_SCHEMA_VERSION, "document_id": source_id,
        "source": {"source_id": source_id, "input_kind": "jats", "path": str(path), "sha256": sha256_file(path), "pages": None, "title": article_title},
        "extract": {"adapter": "jats-lxml/v0.1", "status": "ok", "tool": "lxml", "tool_version": getattr(etree, "__version__", "unknown"), "warnings": ["JATS has no page locators; evidence uses block_id + quote"]},
        "reading_order": "JATS section/paragraph order",
        "pages": [{"page": None, "synthetic": True, "blocks": [{"block_id": b["block_id"], "bbox": None, "text": b["text"], "section_id": b["section_id"], "line_count": 1} for b in blocks]}],
        "sections": sections,
        "title": article_title,
        "title_block_id": None,
        "warnings": ["JATS tables/figures are not reconstructed"],
        "change_records": [{"step": "native_jats_extract", "outcome": f"{len(blocks)} paragraphs, {len(sections)} sections"}],
    }


# --------------------------------------------------------------------------- input selection


def select_official_input(case_dir: Path, case_config: dict, provenance: dict):
    source_id = str(provenance.get("source_id") or case_config.get("case_id") or "source")
    files = [p for p in sorted(case_dir.iterdir()) if p.is_file() and p.name.lower() not in CONTROL_FILES]
    supported = [p for p in files if p.suffix.lower() in SUPPORTED_SUFFIXES]
    ignored = [p.name for p in files if p not in supported]
    preferred = [p for p in supported if p.stem.lower() == source_id.lower()]
    if preferred:
        chosen = preferred[0]
    elif len(supported) == 1:
        chosen = supported[0]
    elif not supported:
        raise ExtractError(f"no supported input file in {case_dir}; supported suffixes: {sorted(SUPPORTED_SUFFIXES)}")
    else:
        raise ExtractError(f"ambiguous official input in {case_dir}: {[p.name for p in supported]}")
    ignored += [p.name for p in supported if p != chosen]
    return source_id, chosen, ignored


def canonical_is_valid(doc: dict) -> bool:
    if not isinstance(doc, dict) or doc.get("schema") != CANONICAL_SCHEMA:
        return False
    if not isinstance(doc.get("source"), dict) or not doc["source"].get("source_id"):
        return False
    if not isinstance(doc.get("pages"), list) or not isinstance(doc.get("sections"), list):
        return False
    return any(page.get("blocks") for page in doc["pages"])


# --------------------------------------------------------------------------- main


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Reading 10 extractor -> CanonicalDocument/v1")
    parser.add_argument("--case-dir", required=True, help="case input directory containing case.json")
    parser.add_argument("--out", required=True, help="work directory for canonical-document.json")
    parser.add_argument("--mode", choices=["official", "chained"], default="official")
    parser.add_argument("--canonical", help="frozen CanonicalDocument/v1 to prefer in chained mode")
    args = parser.parse_args(argv)

    case_dir = Path(args.case_dir).resolve()
    out_dir = Path(args.out).resolve()
    out_dir.mkdir(parents=True, exist_ok=True)
    case_path = case_dir / "case.json"
    if not case_path.is_file():
        print(f"error: missing {case_path}", file=sys.stderr)
        return 2
    case_config = load_json(case_path)
    provenance = {}
    if (case_dir / "source-provenance.json").is_file():
        provenance = load_json(case_dir / "source-provenance.json")

    change_records = []
    warnings = []
    canonical = None
    mode = args.mode

    if mode == "chained":
        if args.canonical and Path(args.canonical).is_file():
            try:
                candidate = load_json(Path(args.canonical))
            except Exception as exc:  # noqa: BLE001
                candidate = None
                warnings.append(f"chained upstream could not be parsed: {type(exc).__name__}: {exc}")
            if candidate is not None and canonical_is_valid(candidate):
                canonical = candidate
                canonical.setdefault("change_records", []).append({"step": "chained_upstream_consumed", "outcome": "frozen CanonicalDocument/v1 used as primary input"})
                change_records.append({"step": "mode_chained", "outcome": "consumed frozen CanonicalDocument/v1"})
                # Hash check only when the original file is also present.
                try:
                    source_id, chosen, ignored = select_official_input(case_dir, case_config, provenance)
                    if canonical.get("source", {}).get("sha256") and sha256_file(chosen) != canonical["source"]["sha256"]:
                        warnings.append("chained upstream hash differs from local input file; upstream kept, source verified separately")
                        change_records.append({"step": "chained_hash_mismatch", "outcome": "kept frozen upstream, recorded mismatch"})
                except ExtractError:
                    pass
            else:
                warnings.append("chained upstream missing or invalid; fell back to native extraction")
                change_records.append({"step": "chained_fallback_native", "outcome": "upstream missing/invalid"})
        else:
            warnings.append("chained mode requested without a usable --canonical file; fell back to native extraction")
            change_records.append({"step": "chained_fallback_native", "outcome": "no canonical path"})

    if canonical is None:
        try:
            source_id, chosen, ignored = select_official_input(case_dir, case_config, provenance)
        except ExtractError as exc:
            source_id = str(provenance.get("source_id") or case_config.get("case_id") or "source")
            canonical = {
                "schema": CANONICAL_SCHEMA, "schema_version": CANONICAL_SCHEMA_VERSION, "document_id": source_id,
                "source": {"source_id": source_id, "input_kind": "unsupported", "path": "", "sha256": "", "pages": None, "title": ""},
                "extract": {"adapter": "none", "status": "unsupported", "reason": str(exc), "tool": None, "tool_version": None, "warnings": []},
                "reading_order": "not available", "pages": [], "sections": [], "title": "", "title_block_id": None,
                "warnings": [str(exc)], "change_records": [{"step": "input_selection_failed", "outcome": str(exc)}],
            }
            warnings.append(str(exc))
            change_records.append({"step": "input_selection_failed", "outcome": str(exc)})
        else:
            kind = SUPPORTED_SUFFIXES[chosen.suffix.lower()]
            try:
                if kind == "pdf":
                    canonical = adapt_pdf(chosen, source_id)
                elif kind == "text":
                    canonical = adapt_text(chosen, source_id)
                elif kind == "jats":
                    canonical = adapt_jats(chosen, source_id)
                else:  # pragma: no cover
                    raise ExtractError(f"unhandled kind {kind}")
            except Exception as exc:  # noqa: BLE001
                canonical = {
                    "schema": CANONICAL_SCHEMA, "schema_version": CANONICAL_SCHEMA_VERSION, "document_id": source_id,
                    "source": {"source_id": source_id, "input_kind": kind, "path": str(chosen), "sha256": sha256_file(chosen), "pages": None, "title": ""},
                    "extract": {"adapter": kind, "status": "failed", "reason": f"{type(exc).__name__}: {exc}", "tool": None, "tool_version": None, "warnings": []},
                    "reading_order": "not available", "pages": [], "sections": [], "title": "", "title_block_id": None,
                    "warnings": [f"extraction failed: {type(exc).__name__}: {exc}"], "change_records": [],
                }
                warnings.append(canonical["extract"]["reason"])
                change_records.append({"step": "native_extract_failed", "outcome": canonical["extract"]["reason"]})
            else:
                change_records.append({"step": "mode_official", "outcome": f"official declared material only: {chosen.name}; ignored extra files: {ignored or 'none'}"})
                if ignored:
                    warnings.append(f"ignored non-declared/extra files in official mode: {ignored}")

    canonical.setdefault("change_records", [])
    canonical["change_records"] = list(canonical.get("change_records", [])) + change_records
    canonical.setdefault("warnings", [])
    for warning in warnings:
        if warning not in canonical["warnings"]:
            canonical["warnings"].append(warning)

    sections = canonical.get("sections", [])
    extract_report = {
        "schema": "r10-extract-report/v1",
        "generated_at": now(),
        "mode": mode,
        "case_id": case_config.get("case_id"),
        "source": canonical.get("source"),
        "extract": canonical.get("extract"),
        "title": canonical.get("title"),
        "page_count": len(canonical.get("pages", [])),
        "block_count": sum(len(page.get("blocks", [])) for page in canonical.get("pages", [])),
        "section_count": len(sections),
        "required_section_count": sum(1 for s in sections if s.get("note_required")),
        "sections": [
            {
                "section_id": s["section_id"], "title": s["title"], "level": s["level"],
                "order": s["order"], "page_start": s.get("page_start"), "page_end": s.get("page_end"),
                "required": s.get("note_required"), "synthetic": s.get("synthetic"),
                "block_count": len(s.get("block_ids", [])),
            } for s in sections
        ],
        "warnings": canonical.get("warnings", []),
        "change_records": canonical.get("change_records", []),
    }
    atomic_write_json(out_dir / "canonical-document.json", canonical)
    atomic_write_json(out_dir / "extract-report.json", extract_report)
    print(json_summary(extract_report))
    return 0


def json_summary(report: dict) -> str:
    import json
    return json.dumps({
        "mode": report["mode"],
        "input_kind": report.get("source", {}).get("input_kind"),
        "extract_status": report.get("extract", {}).get("status"),
        "sections": report["section_count"],
        "required": report["required_section_count"],
        "title": report.get("title"),
        "outputs": ["canonical-document.json", "extract-report.json"],
    }, ensure_ascii=True)


if __name__ == "__main__":
    raise SystemExit(main())
