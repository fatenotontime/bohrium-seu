"""Check a candidate's declared evidence against the case's local source files."""

from collections import defaultdict
import hashlib
import json
from pathlib import Path
import re
import shutil
import subprocess

from check_grounding import check_anchor, find_spans, layout_text


NON_TEXT = {"figure", "formula", "image", "ocr", "visual"}
PENDING = {
    "blocked", "cannot_judge", "conflicting", "figure_qualitative_only",
    "not_attempted", "ocr_degraded", "partial", "unclear", "unreported",
    "unresolved", "unverifiable", "unverified",
}


def value(obj, *keys):
    return next((obj[key] for key in keys if obj.get(key) is not None), None)


def records(obj, *keys):
    items = value(obj, *keys)
    return items if isinstance(items, list) else []


def make_path(root, name):
    if not isinstance(name, str) or not name.strip():
        return None
    try:
        path = (root / name).resolve()
        path.relative_to(root)
        return path if path.is_file() else None
    except (OSError, ValueError):
        return None


def source_paths(case, result, root):
    paths = {}
    for owner in (case, result):
        for key in ("materials", "source_documents", "sources"):
            for item in records(owner, key):
                if isinstance(item, str):
                    item = {"path": item}
                if not isinstance(item, dict):
                    continue
                name = value(item, "path", "filename", "file_name", "file")
                path = make_path(root, name)
                if path:
                    for alias in (name, path.name, value(item, "source_id", "id")):
                        if isinstance(alias, str) and alias:
                            paths.setdefault(alias, set()).add(path)
    return paths


def evidence_rows(result):
    shared = {
        value(row, "evidence_id", "id"): row
        for row in records(result, "evidence") if isinstance(row, dict)
        and isinstance(value(row, "evidence_id", "id"), str)
    }
    claimed = records(result, "nanopublications", "claims", "assertions")
    for index, claim in enumerate(claimed, 1):
        if not isinstance(claim, dict):
            continue
        cid = value(claim, "id", "claim_id") or f"claim[{index}]"
        uncertainty = claim.get("uncertainty")
        status = value(claim, "audit_status", "status")
        if isinstance(uncertainty, dict):
            status = uncertainty.get("status", status)
        pending = isinstance(status, str) and status.casefold() in PENDING
        items = [*records(claim, "evidence"), *records(claim, "evidence_ids")]
        prov = claim.get("provenance")
        if isinstance(prov, dict) and value(prov, "evidence_quote", "quote") is not None:
            items.extend([prov, *records(prov, "additional_evidence")])
        for number, row in enumerate(items or [None], 1):
            if isinstance(row, str):
                row = shared.get(row)
            yield f"{index}:{number}", str(cid), pending, row


def pdf_views(path, requested):
    pages = defaultdict(list)
    count = None
    try:
        import fitz
        with fitz.open(path) as pdf:
            count = len(pdf)
            for page in requested:
                if page <= count:
                    pages[page].extend(pdf[page - 1].get_text(sort=sort) for sort in (False, True))
    except Exception:
        # Reader/tool failures leave the affected page for review.
        pass
    try:
        try:
            from pypdf import PdfReader
        except ImportError:
            from PyPDF2 import PdfReader
        pdf = PdfReader(str(path))
        count = len(pdf.pages)
        for page in requested:
            if page <= count:
                pages[page].append(pdf.pages[page - 1].extract_text() or "")
    except Exception:
        pass
    if count is None and shutil.which("pdftotext"):
        try:
            run = subprocess.run(
                ["pdftotext", "-enc", "UTF-8", "-layout", str(path), "-"],
                capture_output=True, check=True, timeout=25,
            )
            texts = run.stdout.decode("utf-8").split("\f")
            if texts and not texts[-1].strip():
                texts.pop()
            count = len(texts)
            for page in requested:
                if page <= count:
                    pages[page].append(texts[page - 1])
        except (OSError, ValueError, subprocess.SubprocessError):
            pass
    return count, {page: list(dict.fromkeys(text for text in texts if text.strip()))
                   for page, texts in pages.items()}


def file_views(path, requested):
    if path.suffix.casefold() == ".pdf":
        return pdf_views(path, requested)
    if path.suffix.casefold() in {".txt", ".md"}:
        try:
            text = path.read_text(encoding="utf-8-sig")
            return 1, {1: [text]} if text.strip() else {}
        except (OSError, UnicodeError):
            pass
    return None, {}


def compact(text):
    # Strip extraction whitespace only; keep signs, digits and punctuation.
    return "".join(layout_text(text).split())


def crosses_next_page(quote, current, following):
    quote = compact(quote)
    if len(quote) < 40:
        return False
    next_views = [compact(text) for text in following]
    for text in current:
        text = compact(text)
        for start, _ in find_spans(text, quote[:20]):
            split = 20
            while split < len(quote) and text[start + split:start + split + 1] == quote[split]:
                split += 1
            if len(quote) - split >= 20 and any(quote[split:] in view for view in next_views):
                return True
    return False


def table_literal(quote, texts):
    columns = [part.strip() for part in quote.split("|")]
    if len(columns) < 2 or not columns[0]:
        return None
    # Use the first cell to find the source row. Some PDF extractors render
    # underscores in identifiers as a space, so allow that layout variation.
    key = r"[\s_]+".join(re.escape(part) for part in re.split(r"[\s_]+", columns[0]))
    row_start = re.compile(rf"(?<!\w){key}(?!\w)")
    rows = [line for text in texts for line in text.splitlines() if row_start.search(line)]
    if not rows:
        return None
    # An unlabelled mixed alphanumeric cell may be an exact identifier.
    for cell in columns[1:]:
        if re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9@+\[\]()=/#\\.\-]*", cell) and (
            any(c.isalpha() for c in cell) and any(c.isdigit() for c in cell)
        ):
            token = re.compile(rf"(?<![A-Za-z0-9]){re.escape(cell)}(?![A-Za-z0-9])")
            if not any(token.search(row) for row in rows):
                return cell
    return None


def issue_for(anchor, kind, total_pages, pages):
    page = anchor["pdf_page"]
    quote = anchor["quote"]
    if total_pages is not None and page > total_pages:
        return "page_out_of_range", None
    texts = pages.get(page, [])
    if kind == "table":
        missing = table_literal(quote, texts)
        if missing:
            return "table_literal_unlocated", missing
        return "visual_review", None
    if kind in NON_TEXT or kind == "unreported":
        return "visual_review" if kind != "unreported" else "absence_review", None
    if not texts:
        return "page_text_unavailable", None
    status = check_anchor({anchor["source_id"]: {str(page): texts}}, anchor, layout=True)["status"]
    if status == "located":
        return None, None
    if status == "no_exact_match" and crosses_next_page(quote, texts, pages.get(page + 1, [])):
        return "quote_crosses_page", page + 1
    return status, None


def parse_anchor(row):
    if not isinstance(row, dict):
        return None, None, None, None
    location = value(row, "location", "locator")
    location = location if isinstance(location, dict) else {}
    name = value(location, "filename", "file_name", "source_file", "source_id")
    name = name or value(row, "source_id", "source_file", "filename")
    page = value(row, "source_page", "pdf_page", "page")
    page = page if page is not None else value(location, "pdf_page", "page")
    kind = value(row, "evidence_type", "type", "reading")
    quote = value(row, "evidence_quote", "quote", "excerpt")
    return name, page, quote, str(kind or "direct").casefold()


def audit(case, result, data, root, review_file):
    digest = hashlib.sha256(data).hexdigest()
    reviewed = {}
    if review_file:
        review = json.loads(review_file.read_text(encoding="utf-8-sig"))
        if not isinstance(review, dict) or review.get("result_sha256") != digest:
            raise ValueError("Evidence review must match the current result_sha256")
        reviewed = review.get("reviewed")
        if not isinstance(reviewed, dict) or any(
            not isinstance(note, str) or not note.strip() for note in reviewed.values()
        ):
            raise ValueError("reviewed must map evidence IDs to nonempty source review notes")

    root = root.resolve()
    aliases = source_paths(case, result, root)
    queue = []
    requested = defaultdict(set)
    for aid, cid, pending, row in evidence_rows(result):
        name, page, quote, kind = parse_anchor(row)
        candidates = aliases.get(name, set()) if isinstance(name, str) else set()
        path = next(iter(candidates)) if len(candidates) == 1 else (
            make_path(root, name) if not candidates else None
        )
        queue.append((aid, cid, pending, name, page, quote, kind, path))
        if path and type(page) is int and page > 0:
            requested[path].update((page, page + 1))
    opened = {path: file_views(path, pages) for path, pages in requested.items()}
    issues = []
    located = 0
    for aid, cid, pending, name, page, quote, kind, path in queue:
        if not isinstance(quote, str) or not quote.strip() or type(page) is not int or page < 1:
            code, detail = "incomplete_anchor", None
        elif path is None:
            code, detail = "source_unavailable", None
        else:
            count, pages = opened[path]
            anchor = {"id": aid, "source_id": str(name), "pdf_page": page, "quote": quote}
            code, detail = issue_for(anchor, kind, count, pages)
        if code is None:
            located += 1
            continue
        # A wrong physical page needs an updated anchor rather than an override.
        acknowledgement = reviewed.get(aid) if code not in {
            "quote_crosses_page", "page_out_of_range", "incomplete_anchor"
        } else None
        issues.append({
            "evidence_id": aid, "claim_id": cid, "file": name, "page": page,
            "issue": code, "detail": detail, "manual_basis": acknowledgement,
            "blocking": not pending and acknowledgement is None,
        })
    known = {row["evidence_id"] for row in issues}
    if reviewed.keys() - known:
        raise ValueError("Evidence review contains IDs without a finding in the current candidate")
    return {
        "result_sha256": digest,
        "anchors": len(queue),
        "located": located,
        "status": (
            "not_exercised" if not queue else
            "review_required" if any(row["blocking"] for row in issues) else
            "reviewed_with_findings" if issues else "checked"
        ),
        "findings": issues,
    }
