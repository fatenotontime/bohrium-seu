"""Check links and scopes in a claim-to-evidence table."""
import argparse
import json
from pathlib import Path


def validate(data):
    issues = []
    sources = {}
    for row in data["sources"]:
        identifier = row["id"]
        if not identifier.strip() or identifier in sources:
            issues.append(f"Blank or duplicate source ID: {identifier!r}")
        if row.get("role") not in {"literature", "manuscript"} or not all(
            str(row.get(field, "")).strip() for field in ("locator", "evidence")
        ):
            issues.append(f"{identifier}: source needs role, locator and evidence")
        sources[identifier] = row.get("role")
    seen = set()
    for claim in data["claims"]:
        identifier = claim["id"]
        kind = claim.get("kind")
        if not identifier.strip() or identifier in seen or not claim.get("text", "").strip():
            issues.append(f"{identifier}: each claim needs unique ID and text")
        seen.add(identifier)
        if kind not in {"background", "comparison", "gap", "contribution"}:
            issues.append(f"{identifier}: invalid claim kind")
        if kind in {"comparison", "gap"} and not claim.get("scope", "").strip():
            issues.append(f"{identifier}: missing comparison scope")
        links = claim.get("source_ids", [])
        if not links or len(links) != len(set(links)):
            issues.append(f"{identifier}: supply distinct evidence source IDs")
        for source in links:
            if source not in sources:
                issues.append(f"{identifier}: unknown source {source}")
        required = "manuscript" if kind == "contribution" else "literature"
        if required not in {sources.get(source) for source in links}:
            issues.append(f"{identifier}: missing {required} evidence")
    if not seen:
        issues.append("At least one claim is required")
    return issues


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("map", type=Path)
    args = parser.parse_args()
    try:
        issues = validate(json.loads(args.map.read_text(encoding="utf-8-sig")))
    except (OSError, ValueError, TypeError, KeyError, AttributeError) as error:
        issues = [f"Invalid input: {error}"]
    print(json.dumps({"issues": issues}, ensure_ascii=False, indent=2))
    return bool(issues)


if __name__ == "__main__":
    raise SystemExit(main())
