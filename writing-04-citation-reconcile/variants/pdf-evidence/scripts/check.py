"""Check bracketed numeric citations in a delivered Markdown file."""
import argparse
import hashlib
import json
import re
import sys
from collections import defaultdict
from pathlib import Path


REFERENCES = re.compile(r"^\s*(?:#{1,6}\s+)?(?:\d+(?:\.\d+)*[.、)]?\s+)?"
                        r"(?:参考文献|references?|bibliography)\s*$", re.I)
APPENDIX = re.compile(r"^\s*(?:#{1,6}\s+)?(?:附录(?:\s|[A-Z一二三四]|$)|appendix\b)", re.I)
ENTRY = re.compile(r"^\s*\[(\d+)\]\s+(\S.*)$")
MARKER = re.compile(r"(?<![\\!])\[(\s*\d+(?:\s*[,，;；–—-]\s*\d+)*\s*)\](?![ \t]*\()")
LINK_DEFINITION = re.compile(r"^ {0,3}\[\d+\]:[ \t]+\S")
DOI = re.compile(r"\b10\.\d{4,9}/[^\s<>\[\]\"']+", re.I)
GROUP = re.compile(r"[,，;；]")
RANGE = re.compile(r"[-–—]")
FENCE = re.compile(r"^ {0,3}(`{3,}|~{3,})(.*)$")
INLINE_CODE = re.compile(r"(`+)[^`].*?\1(?!`)")


def visible_lines(text):
    fence = None
    for number, line in enumerate(text.splitlines(), 1):
        match = FENCE.match(line)
        if fence:
            if match and match[1][0] == fence[0] and len(match[1]) >= len(fence) and not match[2].strip():
                fence = None
            continue
        if match:
            fence = match[1]
            continue
        yield number, INLINE_CODE.sub("", line)


def read_parts(text):
    lines = list(visible_lines(text))
    headings = [i for i, (_, line) in enumerate(lines) if REFERENCES.fullmatch(line)]
    if len(headings) != 1:
        raise ValueError("Expected one standalone Reference, References or 参考文献 heading")
    begin = headings[0] + 1
    end = next((i for i in range(begin, len(lines)) if APPENDIX.match(lines[i][1])), len(lines))
    entries = []
    for line_no, line in lines[begin:end]:
        match = ENTRY.match(line)
        if match:
            entries.append((int(match[1]), line_no, [match[2]]))
        elif entries and line.strip():
            entries[-1][2].append(line)
    if not entries:
        raise ValueError("Bibliography has no supported [n] entries")
    return lines[:begin - 1] + lines[end:], entries


def doi_of(lines):
    match = DOI.search(" ".join(lines))
    if not match:
        return None
    doi = match[0].lower().rstrip(".,;")
    while doi.endswith(")") and doi.count(")") > doi.count("("):
        doi = doi[:-1]
    return doi


def check(data, original):
    body, entries = read_parts(data.decode("utf-8-sig"))
    by_number = defaultdict(list)
    by_doi = defaultdict(list)
    errors, hints = [], []
    for number, line, text in entries:
        by_number[number].append(line)
        doi = doi_of(text)
        if doi:
            by_doi[doi].append(number)
    for number, locations in sorted(by_number.items()):
        if number < 1 or len(locations) > 1:
            kind = "invalid_reference_number" if number < 1 else "duplicate_reference_number"
            errors.append(dict(kind=kind, number=number, lines=locations))
    for doi, numbers in sorted(by_doi.items()):
        if len(set(numbers)) > 1:
            hints.append(dict(kind="duplicate_doi", doi=doi, numbers=sorted(set(numbers))))

    known = sorted(by_number)
    used = set()
    markers = 0
    for line_no, line in body:
        if LINK_DEFINITION.match(line):
            continue
        for marker in MARKER.finditer(line):
            markers += 1
            for part in GROUP.split(marker[1]):
                bounds = [int(value) for value in RANGE.split(part)]
                start, end = bounds[0], bounds[-1]
                if len(bounds) > 2 or start < 1 or start > end:
                    errors.append(dict(kind="invalid_citation_range", line=line_no, value=part.strip()))
                    continue
                cursor = start
                for number in known:
                    if number < start:
                        continue
                    if number > end:
                        break
                    if cursor < number:
                        errors.append(dict(kind="missing_reference", line=line_no, first=cursor, last=number - 1))
                    used.add(number)
                    cursor = number + 1
                if cursor <= end:
                    errors.append(dict(kind="missing_reference", line=line_no, first=cursor, last=end))
    for number in sorted(by_number.keys() - used):
        hints.append(dict(kind="uncited_reference", number=number, lines=by_number[number]))
    if original is not None:
        _, old_entries = read_parts(original.decode("utf-8-sig"))
        for number, _, text in old_entries:
            doi = doi_of(text)
            if doi and number not in by_doi.get(doi, []):
                new_numbers = sorted(set(by_doi.get(doi, [])))
                kind = "original_doi_renumbered" if new_numbers else "original_doi_missing"
                hints.append(dict(kind=kind, doi=doi, original_number=number, current_numbers=new_numbers))
    return markers, len(entries), errors, hints


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("manuscript", type=Path)
    parser.add_argument("--original", type=Path, help="Optional prior Markdown for DOI change notices")
    receipt = parser.add_mutually_exclusive_group()
    receipt.add_argument("--receipt", type=Path, help="Save a JSON inspection receipt")
    receipt.add_argument("--verify-receipt", type=Path, help="Compare delivered bytes to a previous successful receipt")
    parser.add_argument("--limit", type=int, default=12, help="Maximum listed items per category")
    args = parser.parse_args()
    if args.limit < 0:
        parser.error("--limit must be nonnegative")
    if args.receipt and any(args.receipt.resolve() == path.resolve()
                            for path in (args.manuscript, args.original) if path is not None):
        parser.error("Receipt must be separate from source and delivery")
    try:
        data = args.manuscript.read_bytes()
        original = args.original.read_bytes() if args.original else None
        digest = hashlib.sha256(data).hexdigest()
        markers, entries, errors, hints = check(data, original)
        if args.verify_receipt:
            previous = json.loads(args.verify_receipt.read_bytes())
            if not isinstance(previous, dict) or previous.get("status") != "pass" or previous.get("sha256") != digest:
                errors.append(dict(kind="receipt_mismatch"))
        report = dict(status="issues" if errors else "pass", sha256=digest, markers=markers,
                      entries=entries, error_count=len(errors), hint_count=len(hints),
                      errors=errors[:args.limit], hints=hints[:args.limit])
        output = json.dumps(report, ensure_ascii=False, separators=(",", ":"))
        if args.receipt:
            args.receipt.write_text(output + "\n", encoding="utf-8")
    except (OSError, ValueError) as error:
        print(json.dumps(dict(status="unavailable", reason=str(error)), ensure_ascii=False))
        return 2
    print(output)
    return int(bool(errors))


if __name__ == "__main__":
    sys.exit(main())
