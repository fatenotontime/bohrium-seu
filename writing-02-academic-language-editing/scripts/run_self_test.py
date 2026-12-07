#!/usr/bin/env python3
"""Run local self-test across the 3-case chemistry test suite (invariants + terminology + register)."""

import argparse
import json
from pathlib import Path
from verify_invariants import verify
from audit_terminology_and_register import compare


def main() -> None:
    parser = argparse.ArgumentParser(description="Local self-test for academic-language-editor.")
    parser.add_argument(
        "--suite",
        default=str(Path(__file__).resolve().parent.parent / "references" / "chemistry_test_suite.json"),
        help="Path to JSON benchmark suite",
    )
    args = parser.parse_args()

    cases = json.loads(Path(args.suite).read_text(encoding="utf-8"))
    all_ok = True
    summary = []
    for case in cases:
        inv = verify(case["original_text"], case["reference_edited_text"])
        aud = compare(case["original_text"], case["reference_edited_text"])
        ok = (
            inv["numbers_preserved"]
            and inv["citations_preserved"]
            and inv["figure_table_refs_preserved"]
            and inv["chemical_formulas_preserved"]
            and not inv["hedge_drift_warning"]
            and aud["terminology"]["after_inconsistent_groups"] == 0
            and aud["register"]["after_issue_count"] == 0
        )
        all_ok = all_ok and ok
        summary.append({
            "case_id": case["case_id"],
            "venue": case["venue"],
            "passed": ok,
            "invariants_ok": (
                inv["numbers_preserved"]
                and inv["citations_preserved"]
                and inv["figure_table_refs_preserved"]
                and inv["chemical_formulas_preserved"]
            ),
            "terminology_inconsistent_before_after": [
                aud["terminology"]["before_inconsistent_groups"],
                aud["terminology"]["after_inconsistent_groups"],
            ],
            "register_issues_before_after": [
                aud["register"]["before_issue_count"],
                aud["register"]["after_issue_count"],
            ],
        })

    print(json.dumps(summary, indent=2, ensure_ascii=False))
    if not all_ok:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
