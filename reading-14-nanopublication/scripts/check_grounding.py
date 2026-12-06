"""Check exact quotation anchors against text extracted from the original PDF pages."""

import argparse
import json
import re
import unicodedata
from pathlib import Path


def load_json(path, expected_type):
    with path.open(encoding="utf-8-sig") as stream:
        value = json.load(stream)
    if not isinstance(value, expected_type):
        raise ValueError(f"{path} must contain a JSON {expected_type.__name__}")
    return value


def find_spans(text, quote):
    spans = []
    start = text.find(quote)
    while start != -1:
        spans.append([start, start + len(quote)])
        start = text.find(quote, start + 1)
    return spans


LIGATURES = str.maketrans({
    "ﬀ": "ff", "ﬁ": "fi", "ﬂ": "fl", "ﬃ": "ffi", "ﬄ": "ffl", "\u00ad": "",
})


def layout_text(text):
    text = unicodedata.normalize("NFC", text).translate(LIGATURES)
    text = re.sub(r"(?<=[A-Za-z])-\s*\n[ \t]*(?=[A-Za-z])", "", text)
    return " ".join(text.split())


def layout_status(texts, quote):
    quote = layout_text(quote)
    if not quote:
        return "no_exact_match"
    matches = max((len(find_spans(layout_text(text), quote)) for text in texts), default=0)
    if matches == 0:
        return "no_exact_match"
    return "ambiguous" if matches > 1 else "located"


def check_anchor(pages, anchor, *, layout=False):
    if not isinstance(anchor, dict):
        raise ValueError("each anchor must be a JSON object")
    anchor_id = anchor.get("id")
    source_id = anchor.get("source_id")
    page = anchor.get("pdf_page")
    quote = anchor.get("quote")
    if not isinstance(anchor_id, str) or not anchor_id.strip():
        raise ValueError("each anchor needs a nonempty string id")
    if not isinstance(source_id, str) or not source_id.strip():
        raise ValueError(f"{anchor_id}: source_id must be a nonempty string")
    if type(page) is not int or page < 1:
        raise ValueError(f"{anchor_id}: pdf_page must be a 1-based integer")
    if not isinstance(quote, str) or not quote.strip():
        raise ValueError(f"{anchor_id}: quote must contain text")
    start = anchor.get("char_start")
    end = anchor.get("char_end")
    has_offsets = start is not None or end is not None
    if has_offsets and (type(start) is not int or type(end) is not int or not 0 <= start < end):
        raise ValueError(f"{anchor_id}: offsets must be a nonempty half-open span")

    source_pages = pages.get(source_id, {})
    if not isinstance(source_pages, dict):
        raise ValueError(f"{source_id}: expected an object mapping page numbers to strings")
    text = source_pages.get(str(page))
    result = {"id": anchor_id, "source_id": source_id, "pdf_page": page}
    if text is None:
        return {**result, "status": "page_unavailable", "matches": []}
    texts = text if isinstance(text, list) and layout else [text]
    if not texts or any(not isinstance(candidate, str) for candidate in texts):
        raise ValueError(f"{source_id} page {page}: expected page text or --layout text alternatives")

    spans = find_spans(texts[0], quote)
    if has_offsets:
        status = "located" if [start, end] in spans else "offset_mismatch"
    elif len(spans) > 1:
        status = "ambiguous"
    elif spans:
        status = "located"
    elif layout:
        status = layout_status(texts, quote)
        if status in {"located", "ambiguous"}:
            return {**result, "status": status, "matches": [], "matching": "layout"}
    else:
        status = "no_exact_match"
    return {**result, "status": status, "matches": spans}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--pages", required=True, type=Path)
    parser.add_argument("--anchors", required=True, type=Path)
    parser.add_argument("--layout", action="store_true", help="Accept page-text alternatives and normalize PDF typography for quotes without offsets")
    args = parser.parse_args()
    try:
        pages = load_json(args.pages, dict)
        anchors = load_json(args.anchors, list)
        if not anchors:
            raise ValueError("anchors must contain at least one entry")
        results = [check_anchor(pages, anchor, layout=args.layout) for anchor in anchors]
        ids = [record["id"] for record in results]
        if len(ids) != len(set(ids)):
            raise ValueError("anchor ids must be unique")
    except (OSError, ValueError) as error:
        parser.exit(2, f"{error}\n")

    check = "quote_location_with_layout" if args.layout else "exact_quote_location_only"
    print(json.dumps({"check": check, "results": results}, ensure_ascii=True))
    return 0 if all(record["status"] == "located" for record in results) else 1


if __name__ == "__main__":
    raise SystemExit(main())

