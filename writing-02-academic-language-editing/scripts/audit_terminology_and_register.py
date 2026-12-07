#!/usr/bin/env python3
"""Deterministic terminology-consistency & academic-register auditor for chemistry manuscripts."""

import argparse
import json
import re
from pathlib import Path


VARIANT_GROUPS = {
    "room_temperature": [r"\broom temperature\b", r"\br\.t\.", r"\brt\b", r"\bambient temperature\b"],
    "equivalents": [r"\bequivalents\b", r"\bequiv\.?\b", r"\beq\.\b"],
    "hours": [r"\bhours\b", r"\bhrs\b", r"\bh\b"],
    "minutes": [r"\bminutes\b", r"\bmins\b", r"\bmin\b"],
    "us_vs_uk_catalyze": [r"\bcatalyz(?:e|ed|ing)\b", r"\bcatalys(?:e|ed|ing)\b"],
    "us_vs_uk_characterize": [r"\bcharacteriz(?:e|ed|ing|ation)\b", r"\bcharacteris(?:e|ed|ing|ation)\b"],
    "us_vs_uk_color_vapor": [r"\bcolor\b|\bvapor\b|\bfavor\b", r"\bcolour\b|\bvapour\b|\bfavour\b"],
    "reaction_medium": [r"\bsolvent\b", r"\breaction medium\b"],
    "nitrogen_atmosphere": [r"\bunder (?:an )?N2 atmosphere\b", r"\bunder nitrogen\b", r"\bunder N2 protection\b"],
}

REGISTER_ANTI_PATTERNS = {
    "colloquial_quantifier": re.compile(r"\b(?:a lot of|lots of|tons of|pretty much|kind of|sort of)\b", re.I),
    "informal_verb": re.compile(r"\b(?:get|got|gotten|give us|find out|come up with|look into)\b", re.I),
    "promotional_intensifier": re.compile(r"\b(?:obviously|clearly|undoubtedly|amazingly|hugely|greatly|very good|very high)\b", re.I),
    "wordy_connector": re.compile(r"\b(?:in order to|due to the fact that|it is worth noting that|needless to say)\b", re.I),
    "contraction": re.compile(r"\b(?:don't|doesn't|didn't|can't|couldn't|won't|wouldn't|isn't|aren't|it's|we've|they're)\b", re.I),
    "chemistry_chinglish": re.compile(r"\b(?:under N2 protection|reacted for \d+|prove the mechanism)\b", re.I),
    "double_conjunction": re.compile(r"\bBecause\b[^.?!]{1,120},\s*\bso\b|\bAlthough\b[^.?!]{1,120},\s*\bbut\b", re.I),
}


def audit_terminology(text: str) -> dict:
    text = re.sub(r"\broom temperature\s*\(r\.?t\.?\)", "rt", text, flags=re.I)
    inconsistent_groups = {}
    for group_name, patterns in VARIANT_GROUPS.items():
        found = {}
        for pat in patterns:
            matches = re.findall(pat, text)
            if matches:
                found[pat] = len(matches)
        if len(found) > 1:
            inconsistent_groups[group_name] = found
    return {
        "inconsistent_group_count": len(inconsistent_groups),
        "inconsistent_groups": inconsistent_groups,
    }


def audit_register(text: str) -> dict:
    findings = {}
    total = 0
    for name, regex in REGISTER_ANTI_PATTERNS.items():
        matches = regex.findall(text)
        if matches:
            findings[name] = matches
            total += len(matches)
    return {
        "register_issue_count": total,
        "issues_by_category": findings,
    }


def compare(original_text: str, edited_text: str) -> dict:
    orig_term = audit_terminology(original_text)
    edit_term = audit_terminology(edited_text)
    orig_reg = audit_register(original_text)
    edit_reg = audit_register(edited_text)
    return {
        "terminology": {
            "before_inconsistent_groups": orig_term["inconsistent_group_count"],
            "after_inconsistent_groups": edit_term["inconsistent_group_count"],
            "before_details": orig_term["inconsistent_groups"],
            "after_details": edit_term["inconsistent_groups"],
        },
        "register": {
            "before_issue_count": orig_reg["register_issue_count"],
            "after_issue_count": edit_reg["register_issue_count"],
            "before_details": orig_reg["issues_by_category"],
            "after_details": edit_reg["issues_by_category"],
        },
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Audit terminology consistency and academic register.")
    parser.add_argument("--original", required=True, help="Path to original text")
    parser.add_argument("--edited", required=False, help="Optional path to edited text for before/after comparison")
    args = parser.parse_args()

    orig_text = Path(args.original).read_text(encoding="utf-8")
    if args.edited:
        edit_text = Path(args.edited).read_text(encoding="utf-8")
        result = compare(orig_text, edit_text)
    else:
        result = {
            "terminology": audit_terminology(orig_text),
            "register": audit_register(orig_text),
        }
    print(json.dumps(result, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
