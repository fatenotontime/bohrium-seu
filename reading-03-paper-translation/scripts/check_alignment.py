"""Find numeric drift in aligned source and target segments."""
import argparse
from collections import Counter
import json
from pathlib import Path
import re


NUMERIC = re.compile(
    r"(?<![0-9.])(?:[+\-−])?(?:[0-9]+(?:[.,][0-9]+)*|\.[0-9]+)(?:[Ee][+\-−]?[0-9]+)?"
)
CJK_PUNCTUATION = str.maketrans({"−": "-", "０": "0", "１": "1", "２": "2", "３": "3",
                               "４": "4", "５": "5", "６": "6", "７": "7", "８": "8", "９": "9"})


def numbers(text):
    return Counter(token.lower() for token in NUMERIC.findall(text.translate(CJK_PUNCTUATION)))


def validate(rows):
    issues = []
    seen = set()
    for row in rows:
        identifier = row["id"]
        locator = row["locator"]
        if identifier in seen or not all(row[field].strip() for field in ("id", "locator", "source", "target")):
            issues.append({"id": identifier, "locator": locator, "issue": "incomplete_or_duplicate"})
        seen.add(identifier)
        original = numbers(row["source"])
        translated = numbers(row["target"])
        if original != translated:
            issues.append({"id": identifier, "locator": locator, "issue": "numeric_drift",
                           "missing": dict(original - translated), "added": dict(translated - original)})
    if not seen:
        issues.append({"issue": "empty_alignment"})
    return issues


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("alignment", type=Path)
    args = parser.parse_args()
    try:
        issues = validate(json.loads(args.alignment.read_text(encoding="utf-8-sig")))
    except (OSError, ValueError, TypeError, KeyError, AttributeError) as error:
        issues = [{"issue": "invalid_input", "detail": str(error)}]
    print(json.dumps({"issues": issues}, ensure_ascii=False, indent=2))
    return bool(issues)


if __name__ == "__main__":
    raise SystemExit(main())
