"""Validate evidence attached to reproducibility records."""
import argparse
import json
from pathlib import Path


def validate(rows):
    issues = []
    seen = set()
    for row in rows:
        key = (row["run_id"], row["field"])
        label = "/".join(key)
        if not all(part.strip() for part in key) or key in seen:
            issues.append(f"{label}: empty or duplicate run field")
        seen.add(key)
        observations = row.get("observations", [])
        values = set()
        for entry in observations:
            if not entry["locator"].strip() or not entry["value"].strip():
                issues.append(f"{label}: observation needs a value and source locator")
            values.add(entry["value"])
        state = row.get("state")
        value = row.get("value")
        if state == "confirmed":
            if value not in values:
                issues.append(f"{label}: selected value is missing from source observations")
            if len(values) > 1 and not row.get("decision_reason", "").strip():
                issues.append(f"{label}: conflicting sources require selection rationale")
        elif state in {"missing", "conflict"}:
            if value is not None or not row.get("impact", "").strip():
                issues.append(f"{label}: unresolved fields need impact and no selected value")
            if state == "conflict" and len(values) < 2:
                issues.append(f"{label}: conflict needs differing source values")
            if state == "missing" and values:
                issues.append(f"{label}: missing field cannot have observed values")
        else:
            issues.append(f"{label}: unsupported state")
    if not seen:
        issues.append("At least one field is required")
    return issues


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("ledger", type=Path)
    args = parser.parse_args()
    try:
        issues = validate(json.loads(args.ledger.read_text(encoding="utf-8-sig")))
    except (OSError, ValueError, TypeError, KeyError, AttributeError) as error:
        issues = [f"Invalid input: {error}"]
    print(json.dumps({"issues": issues}, ensure_ascii=False, indent=2))
    return bool(issues)


if __name__ == "__main__":
    raise SystemExit(main())
