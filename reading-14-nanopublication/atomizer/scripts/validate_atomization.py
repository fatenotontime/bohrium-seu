import json
import re
import sys
from pathlib import Path


def word_count(text: str) -> int:
    en = re.findall(r"[A-Za-z0-9_.\-]+", text or "")
    zh = re.findall(r"[\u4e00-\u9fff]", text or "")
    return len(en) + len(zh)


def validate_file(path: Path) -> int:
    data = json.loads(path.read_text(encoding="utf-8"))
    errors = []
    warnings = []

    for key in ["case_id", "status", "source_documents", "nanopublications"]:
        if key not in data:
            errors.append(f"Missing top-level field: {key}")

    source_docs = data.get("source_documents", [])
    nanopubs = data.get("nanopublications", [])
    if not isinstance(nanopubs, list) or not nanopubs:
        errors.append("nanopublications must be a non-empty list")
        print(json.dumps({"ok": False, "errors": errors}, ensure_ascii=False, indent=2))
        return 1

    coverage_counts = {"finding": 0, "method": 0, "boundary": 0}
    figure_claims = 0
    si_claims = 0

    contrast_pattern = re.compile(r"\b(whereas|however|meanwhile|in contrast|while also)\b", re.I)
    subsystem_groups = [
        ("electrostatics", re.compile(r"\b(pme|electrostatic|fourier)\b", re.I)),
        ("vdw", re.compile(r"\b(vdw|van der waals|lennard-jones|dispcorr|switch)\b", re.I)),
        ("thermostat_barostat", re.compile(r"\b(friction|barostat|parrinello|thermostat|tau_t|tau_p)\b", re.I)),
        ("lambda_schedule", re.compile(r"\b(lambda|schedule|soft-core)\b", re.I)),
    ]

    for idx, item in enumerate(nanopubs):
        np_id = item.get("id", f"index-{idx}")
        tag = item.get("coverage_tag")
        if tag in coverage_counts:
            coverage_counts[tag] += 1
        else:
            warnings.append(f"{np_id}: missing or invalid coverage_tag ({tag})")

        a = item.get("assertion", {})
        stmt = a.get("statement", "")
        if not stmt:
            errors.append(f"{np_id}: empty assertion.statement")
        elif word_count(stmt) > 55:
            warnings.append(f"{np_id}: statement exceeds 55 words ({word_count(stmt)}); check if bundled")

        if contrast_pattern.search(stmt):
            warnings.append(f"{np_id}: contains contrast conjunction; consider splitting into two claims")

        # Check for bundled independent method subsystems
        matched_subsystems = [name for name, pat in subsystem_groups if pat.search(stmt)]
        if tag == "method" and len(matched_subsystems) >= 3:
            warnings.append(
                f"{np_id}: bundles {len(matched_subsystems)} method subsystems ({', '.join(matched_subsystems)}); split by subsystem"
            )

        if a.get("numeric_value") not in (None, "") and not a.get("unit"):
            warnings.append(f"{np_id}: numeric_value present without unit")

        p = item.get("provenance", {})
        ev_type = p.get("evidence_type", "")
        if ev_type == "figure":
            figure_claims += 1

        quote = str(p.get("evidence_quote", "")).strip()
        if len(quote) < 15:
            errors.append(f"{np_id}: evidence_quote too short or missing")
        if "..." in quote or "…" in quote:
            warnings.append(f"{np_id}: evidence_quote contains ellipsis ('...'); ensure list/schedule is not truncated")

        # Detect truncated numeric schedule in quote when statement mentions a larger count
        m_count = re.search(r"\b(1[0-9]|2[0-9]|3[0-9])\s*(?:-|\s)?(?:state|step|lambda|item|compound)", stmt, re.I)
        if m_count and "schedule" in stmt.lower():
            expected_n = int(m_count.group(1))
            quoted_nums = re.findall(r"\d+\.\d+|\b\d+\b", quote)
            if len(quoted_nums) < expected_n:
                errors.append(
                    f"{np_id}: statement cites {expected_n}-item schedule, but evidence_quote only has {len(quoted_nums)} numbers (truncated quote)"
                )

        loc = p.get("location", {})
        fname = str(loc.get("filename", ""))
        if not fname or loc.get("page") in (None, ""):
            errors.append(f"{np_id}: provenance.location missing filename or page")
        if "si" in fname.lower() or "supp" in fname.lower() or "table s" in str(loc.get("anchor", "")).lower() or "fig. s" in str(loc.get("anchor", "")).lower():
            si_claims += 1

        u = item.get("uncertainty", {})
        if not u.get("status") or not u.get("confidence_basis"):
            errors.append(f"{np_id}: uncertainty.status or confidence_basis missing")

    for bucket, count in coverage_counts.items():
        if count == 0:
            warnings.append(f"Coverage gap: 0 claims tagged as '{bucket}'")

    if figure_claims == 0:
        warnings.append("Coverage gap: 0 claims with evidence_type='figure' (check if figure trends were missed)")

    if isinstance(source_docs, list) and len(source_docs) > 1 and si_claims == 0:
        warnings.append("Coverage gap: multiple source_documents provided, but 0 claims cite SI/Supporting Information")

    ok = len(errors) == 0
    print(json.dumps({
        "ok": ok,
        "total_claims": len(nanopubs),
        "coverage_counts": coverage_counts,
        "figure_claims": figure_claims,
        "si_claims": si_claims,
        "errors": errors,
        "warnings": warnings
    }, ensure_ascii=False, indent=2))
    return 0 if ok else 1


if __name__ == "__main__":
    if len(sys.argv) < 2:
        print("Usage: python3 validate_atomization.py <result.json>")
        sys.exit(2)
    sys.exit(validate_file(Path(sys.argv[1])))
