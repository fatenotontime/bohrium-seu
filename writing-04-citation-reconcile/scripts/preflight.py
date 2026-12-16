import argparse
import re
from collections import defaultdict
from pathlib import Path

from reconcile import NUMERIC_REFERENCE, write_result


ENTRY = re.compile(r"^[ \t]*\[(\d+)\][ \t]+(?=\S)", re.MULTILINE)
RANGE = re.compile(r"\s*[-–—]\s*")
GROUP = re.compile(r"\s*[,，;；]\s*")


def library_entries(bibliography):
    starts = list(ENTRY.finditer(bibliography))
    entries = []
    for index, match in enumerate(starts):
        end = starts[index + 1].start() if index + 1 < len(starts) else len(bibliography)
        entries.append({
            "number": int(match[1]),
            "line": bibliography.count("\n", 0, match.start()) + 1,
            "text": bibliography[match.end():end].strip(),
        })
    return entries


def reconcile_snapshot(body, bibliography):
    entries = library_entries(bibliography)
    if bibliography.strip() and not entries:
        raise ValueError("No [n] bibliography entries recognized")
    by_number = defaultdict(list)
    by_text = defaultdict(list)
    for entry in entries:
        number = entry["number"]
        by_number[number].append(entry)
        by_text[" ".join(entry["text"].casefold().split())].append(number)
    catalog_numbers = sorted(by_number)

    citations = []
    used = set()
    for match in NUMERIC_REFERENCE.finditer(body):
        found = {}
        missing = []
        invalid = []
        for part in GROUP.split(match[0][1:-1].strip()):
            bounds = RANGE.split(part)
            start, end = int(bounds[0]), int(bounds[-1])
            if len(bounds) > 2 or start < 1 or end < start:
                invalid.append(part)
                continue
            cursor = start
            for number in catalog_numbers:
                if number < start:
                    continue
                if number > end:
                    break
                if cursor < number:
                    missing.append([cursor, number - 1])
                found[number] = len(by_number[number])
                cursor = number + 1
            if cursor <= end:
                missing.append([cursor, end])
        used.update(found)
        citations.append({
            "marker": match[0], "span": list(match.span()),
            "matched_numbers": list(found), "missing_ranges": missing,
            "ambiguous_numbers": [number for number, count in found.items() if count > 1],
            "invalid_ranges": invalid,
        })
    return {
        "citations": citations, "bibliography_entries": entries,
        "duplicate_numbers": [number for number in catalog_numbers if len(by_number[number]) > 1],
        "same_entry_text_at_multiple_numbers": [
            sorted(set(numbers)) for numbers in by_text.values() if len(set(numbers)) > 1
        ],
        "uncited_numbers": sorted(by_number.keys() - used),
    }


def main():
    parser = argparse.ArgumentParser(description="Map bracketed numeric citations to a bibliography snapshot")
    parser.add_argument("body", type=Path)
    parser.add_argument("bibliography", type=Path)
    parser.add_argument("report", type=Path)
    args = parser.parse_args()
    if args.report.resolve() in {args.body.resolve(), args.bibliography.resolve()}:
        parser.error("Report must be separate from input files")
    try:
        body = args.body.read_bytes().decode("utf-8-sig")
        bibliography = args.bibliography.read_bytes().decode("utf-8-sig")
        write_result(args.report, reconcile_snapshot(body, bibliography))
    except (OSError, ValueError) as error:
        parser.exit(1, f"{error}\n")


if __name__ == "__main__":
    main()
