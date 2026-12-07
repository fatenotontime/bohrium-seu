import argparse
import hashlib
import json
import re
import unicodedata
from pathlib import Path

from preflight import library_entries, reconcile_snapshot
from reconcile import MARKER_START, NUMERIC_REFERENCE, read_library, unique_object


TERMINAL_PUNCTUATION = "。！？；，.!?;,"
ENDPOINT = re.compile(
    r"(?<![A-Za-z0-9])([CEIL]C|[EIT]D|T?LD|GI)[ _-]*"
    r"(10|20|25|50|75|80|90|95|99)(?![A-Za-z0-9])", re.IGNORECASE,
)
MATH = re.compile(r"<math\b[^>]*>(.*?)</math>", re.DOTALL | re.IGNORECASE)
MATH_TOKEN = re.compile(r"<m[in]\b[^>]*>\s*([A-Za-z0-9]+)\s*</m[in]>")
PENDING_REASONS = {
    "citation_missing", "source_missing", "candidate_unreadable", "evidence_not_located",
    "evidence_insufficient", "evidence_conflict", "tool_failure",
}


def required_text(record, key):
    value = record.get(key)
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"Expected nonempty text in {key}")
    return value


def source_path(source_root, file):
    path = (source_root / file).resolve()
    if source_root not in path.parents:
        raise ValueError(f"Source must resolve inside the source directory: {file}")
    return path


def read_inventory(source_root, inventory):
    if not isinstance(inventory, dict):
        raise ValueError("Source inventory must map relative files to records")
    entries = {}
    for file, record in inventory.items():
        path = source_path(source_root, file)
        role = record.get("role")
        if path in entries or role not in (None, "direct", "secondary"):
            raise ValueError(f"Duplicate source file or invalid inventory role: {file}")
        entries[path] = (required_text(record, "ref"), role)
    return entries


def find_quote(source_root, sources, library, evidence, cache, inventory, final_text):
    source_id = required_text(evidence, "source")
    source = sources.get(source_id)
    if not isinstance(source, dict):
        raise ValueError(f"Unknown source {source_id}")
    reference = required_text(source, "ref")
    if reference not in library:
        raise ValueError(f"Source {source_id} points to unknown reference {reference}")
    locator = required_text(source, "locator")
    file = required_text(source, "file")
    path = source_path(source_root, file)
    known_ref, known_role = inventory.get(path, (None, None))
    if known_ref is not None and reference != known_ref:
        raise ValueError(f"Source inventory assigns {file} to {known_ref}, not {reference}")
    if path not in cache:
        data = path.read_bytes()
        cache[path] = data.decode("utf-8-sig"), hashlib.sha256(data).hexdigest()
    body, digest = cache[path]
    quote = required_text(evidence, "quote")
    start = body.find(quote)
    if start < 0 or start != body.rfind(quote):
        raise ValueError(f"Quote must occur exactly once in source {source_id}")
    located = {
        "source": source_id, "ref": reference, "locator": locator,
        "file": path.relative_to(source_root).as_posix(), "sha256": digest,
        "span": [start, start + len(quote)], "quote": quote,
        "provenance": "inventory" if known_ref is not None else "agent",
    }
    if final_text is None:
        return located
    role = evidence.get("role", known_role)
    if role not in ("direct", "secondary") or known_role not in (None, role):
        raise ValueError(f"Missing or conflicting evidence role for {source_id}")
    located["role"] = role
    if role == "secondary":
        attribution = required_text(evidence, "attribution")
        if attribution not in final_text:
            raise ValueError(f"Secondary evidence {source_id} needs explicit attribution in final text")
        located["attribution"] = attribution
    retained = evidence.get("retain", {})
    if not isinstance(retained, dict) or retained.keys() - {"metric", "time"}:
        raise ValueError(f"Expected metric or time terms under retain for {source_id}")
    for field, terms in retained.items():
        if not isinstance(terms, list) or not terms or any(
            not isinstance(term, str) or not term.strip()
            or term not in quote or term not in final_text for term in terms
        ):
            raise ValueError(f"Retained {field} term must occur in source and final text: {source_id}")
    if retained:
        located["retained_terms"] = retained
    return located


def claims_evidence(claim, lookup, required_split):
    def locate(owner):
        items = owner.get("evidence")
        if not isinstance(items, list):
            raise ValueError("Expected an evidence array")
        final_text = claim["after"] if owner["decision"] in ("supported", "qualified") else None
        return [lookup(item, final_text) for item in items]

    parts = claim.get("subclaims")
    if parts is None:
        if required_split:
            raise ValueError("A multi-citation claim needs separate subclaim evidence")
        return [], locate(claim)
    if not isinstance(parts, list) or not parts or claim.get("evidence"):
        raise ValueError("Supply evidence under each subclaim")
    rows, support, seen = [], [], set()
    sole_evidence = set()
    for part in parts:
        text = required_text(part, "text")
        status = part.get("decision")
        if text in seen or status not in ("supported", "qualified", "pending", "unsupported"):
            raise ValueError("Duplicate subclaim or invalid subclaim decision")
        seen.add(text)
        evidence = locate(part)
        if status in ("supported", "qualified"):
            if not evidence:
                raise ValueError("A supported subclaim needs evidence")
            locations = {(item["file"], tuple(item["span"])) for item in evidence}
            if len(locations) == 1:
                location = next(iter(locations))
                if location in sole_evidence:
                    raise ValueError("Distinct supported subclaims need separately located evidence")
                sole_evidence.add(location)
            support.extend(evidence)
        if status == "unsupported" and (
            part.get("disposition") != "removed" or text in claim["after"]
        ):
            raise ValueError("An unsupported subclaim must be removed or handled as a separate pending claim")
        rows.append({
            "text": text, "decision": status, "reason": required_text(part, "reason"),
            "located_excerpts": evidence, "anchor": part.get("anchor"),
        })
    if support and (claim["decision"] == "pending" or any(row["decision"] == "pending" for row in rows)):
        raise ValueError("Separate supported and pending subclaims into different claim spans")
    return rows, support


def endpoint_tokens(text):
    text = MATH.sub(lambda match: " " + "".join(MATH_TOKEN.findall(match[1])) + " ",
                    unicodedata.normalize("NFKC", text))
    return {prefix.upper() + percentile for prefix, percentile in ENDPOINT.findall(text)}


def check_endpoint_tokens(after, evidence):
    source_tokens = set().union(*(endpoint_tokens(item["quote"]) for item in evidence))
    final_tokens = endpoint_tokens(after)
    unlocated = final_tokens - source_tokens
    if unlocated:
        raise ValueError("Unlocated endpoints in rewrite: " + ", ".join(sorted(unlocated)))
    if source_tokens and not final_tokens:
        raise ValueError("Rewrite omits all located endpoints: " + ", ".join(sorted(source_tokens))
                         + ". Narrow the excerpt, split the claim, or mark it pending.")
    return sorted(final_tokens)


def keeps_wording(before, after):
    without_markers = NUMERIC_REFERENCE.sub("", before)
    without_spaces = re.sub(r"[ \t]+(?=" + NUMERIC_REFERENCE.pattern + ")", "", before)
    without_spaces = NUMERIC_REFERENCE.sub("", without_spaces)
    return after in (without_markers, without_spaces)


def insert_citation(before, after, numbers, subclaims, numbering, decision, citation_at=None):
    markers = list(NUMERIC_REFERENCE.finditer(before))
    unchanged = keeps_wording(before, after)
    if markers and decision == "supported" and not unchanged:
        raise ValueError("Keep the original supported wording or describe the necessary correction as qualified")
    if len(markers) > 1:
        anchored = [set() for _ in markers]
        for part in subclaims:
            if part["decision"] in ("supported", "qualified"):
                anchor = part["anchor"]
                if type(anchor) is not int or not 0 <= anchor < len(markers):
                    raise ValueError("Set a zero-based anchor for each subclaim of an unchanged multi-position citation")
                anchored[anchor].update(numbering[item["ref"]] for item in part["located_excerpts"])
        if not numbers or not unchanged or any(
            not same_numbers(marker[0], keys) for marker, keys in zip(markers, anchored)
        ):
            raise ValueError("Split changes at multiple citation positions into separate claim spans")
        return before, [marker[0] for marker in markers]
    if len(markers) == 1 and numbers:
        original = markers[0]
        left, right = before[:original.start()], before[original.end():]
        if unchanged:
            marker = original[0] if same_numbers(original[0], numbers) else numeric_marker(numbers)
            return left + marker + right, [marker]
    if citation_at is None:
        citation_at = len(after.rstrip().rstrip(TERMINAL_PUNCTUATION))
    if type(citation_at) is not int or not 0 <= citation_at <= len(after):
        raise ValueError("Invalid citation_at")
    marker = numeric_marker(numbers) if numbers else "〔待核验〕"
    return after[:citation_at] + marker + after[citation_at:], [marker] if numbers else []


def numeric_marker(numbers):
    return "[" + ", ".join(map(str, numbers)) + "]"


def same_numbers(marker, numbers):
    entries = "".join(f"[{number}] Reference {number}\n" for number in numbers)
    mapping = reconcile_snapshot(marker, entries)["citations"][0]
    return (set(mapping["matched_numbers"]) == set(numbers)
            and not mapping["missing_ranges"] and not mapping["invalid_ranges"])


def check_original_entries(bibliography, original_numbers, library, removed):
    entries = library_entries(bibliography)
    originals = {entry["number"]: entry["text"] for entry in entries}
    if (bibliography.strip() and not entries) or len(entries) != len(originals):
        raise ValueError("Original bibliography needs distinct [n] entries")
    kept = {number: key for key, number in original_numbers.items()}
    if kept.keys() - originals.keys():
        raise ValueError("reference_numbers contains a number absent from the original bibliography")
    if not isinstance(removed, dict) or removed.keys() != {
        str(number) for number in originals.keys() - kept.keys()
    }:
        raise ValueError("Every omitted original bibliography number needs a removal reason")
    display = {key: record["display"] for key, record in library.items()}
    for number, key in kept.items():
        record = library[key]
        original = originals[number].replace("\r\n", "\n")
        if record["display"].split() == original.split():
            display[key] = original
            continue
        if required_text(record, "original_display").split() != original.split():
            raise ValueError(f"Original display does not match bibliography entry [{number}]")
        required_text(record, "identity_note")
    removals = [
        {"number": number, "original_display": originals[number],
         "reason": required_text(removed, str(number))}
        for number in sorted(originals.keys() - kept.keys())
    ]
    return max(originals, default=0) + 1, removals, display


def render(manuscript, plan, source_root, bibliography, inventory):
    library = read_library(json.dumps(plan["references"]).encode("utf-8"))
    sources = plan["sources"]
    claims = plan["claims"]
    if not isinstance(sources, dict) or not isinstance(claims, list) or not claims:
        raise ValueError("Expected a sources object and a nonempty claims array")
    if MARKER_START.search(manuscript):
        raise ValueError("Manuscript contains reserved citation markup")

    original_numbers = plan.get("reference_numbers", {})
    if (not isinstance(original_numbers, dict) or any(
        key not in library or type(number) is not int or number < 1
        for key, number in original_numbers.items()
    ) or len(set(original_numbers.values())) != len(original_numbers)):
        raise ValueError("reference_numbers must map existing keys to distinct positive numbers")
    numbering = original_numbers.copy()
    next_number, removals, display = check_original_entries(
        bibliography, original_numbers, library, plan.get("removed_references", {}),
    )
    inventory = read_inventory(source_root, inventory)
    ids = set()
    previous_end = 0
    output_length = 0
    fragments = []
    cache = {}
    records = []
    used_keys = set()
    for claim in claims:
        claim_id = required_text(claim, "id")
        if claim_id in ids:
            raise ValueError(f"Duplicate claim id {claim_id}")
        ids.add(claim_id)
        start = claim.get("start")
        before = required_text(claim, "before")
        after = required_text(claim, "after")
        if type(start) is not int or start < previous_end or not manuscript.startswith(before, start):
            raise ValueError(f"Claim {claim_id} is out of order, overlapping, or differs from the manuscript")
        end = start + len(before)
        unchanged = manuscript[previous_end:start]
        if NUMERIC_REFERENCE.search(unchanged) or NUMERIC_REFERENCE.search(after):
            raise ValueError(f"Unmapped numeric reference at or before claim {claim_id}")
        if MARKER_START.search(after):
            raise ValueError(f"Claim {claim_id} contains reserved citation markup")

        decision = claim.get("decision")
        if decision not in ("supported", "qualified", "pending"):
            raise ValueError(f"Unknown decision for claim {claim_id}")
        pending_reason = claim.get("pending_reason")
        if (
            decision == "pending" and pending_reason not in PENDING_REASONS
            or decision != "pending" and pending_reason is not None
        ):
            raise ValueError(f"Invalid pending reason for claim {claim_id}")
        markers = list(NUMERIC_REFERENCE.finditer(before))
        if pending_reason == "citation_missing" and markers:
            raise ValueError(f"Claim {claim_id} has an original citation")
        multiple_original = len(markers) > 1 or any(
            any(separator in marker[0] for separator in ",，;；–—-") for marker in markers
        )
        subclaims, evidence = claims_evidence(
            claim, lambda item, final_text: find_quote(
                source_root, sources, library, item, cache, inventory, final_text,
            ), multiple_original,
        )
        if decision != "pending" and not evidence:
            raise ValueError(f"Claim {claim_id} needs supporting evidence")
        checks_rewrite = decision != "pending" and not keeps_wording(before, after)
        endpoints = check_endpoint_tokens(after, evidence) if checks_rewrite else []

        keys = list(dict.fromkeys(item["ref"] for item in evidence)) if decision != "pending" else []
        if len(keys) > 1 and not subclaims:
            raise ValueError(f"Claim {claim_id} needs separate subclaim evidence")
        for key in keys:
            if key not in numbering:
                numbering[key] = next_number
                next_number += 1
        numbers = sorted(numbering[key] for key in keys)
        used_keys.update(keys)
        final, markers = insert_citation(
            before, after, numbers, subclaims, numbering, decision, claim.get("citation_at"),
        )
        claim_start = output_length + len(unchanged)
        output_length = claim_start + len(final)
        fragments.extend((unchanged, final))
        records.append({
            "id": claim_id,
            "semantic_assessment": {
                "assessed_by": "agent",
                "decision": decision,
                "reason": required_text(claim, "reason"),
                "pending_reason": pending_reason,
                "subclaims": subclaims,
            },
            "before": before, "after": after, "input_span": [start, end],
            "output_span": [claim_start, output_length], "keys": keys,
            "citation_numbers": numbers, "markers": markers, "final": final,
            "machine_checks": {"located_excerpts": evidence, "matched_endpoint_tokens": endpoints},
        })
        previous_end = end

    tail = manuscript[previous_end:]
    if NUMERIC_REFERENCE.search(tail):
        raise ValueError("Unmapped numeric reference after the final claim")
    fragments.append(tail)
    body = "".join(fragments)
    entries = [
        {"key": key, "number": number, "display": display[key],
         "source": library[key]["source"], "cited": key in used_keys,
         **{name: library[key][name] for name in ("original_display", "identity_note")
            if name in library[key]}}
        for key, number in sorted(numbering.items(), key=lambda item: item[1])
    ]
    bibliography = "".join(f'[{item["number"]}] {item["display"]}\n' for item in entries)
    crosscheck = reconcile_snapshot(body, bibliography)
    if crosscheck["duplicate_numbers"] or any(
        citation["missing_ranges"] or citation["invalid_ranges"]
        for citation in crosscheck["citations"]
    ):
        raise ValueError("Generated manuscript and bibliography are inconsistent")
    expected_markers = [marker for record in records for marker in record["markers"]]
    if [citation["marker"] for citation in crosscheck["citations"]] != expected_markers:
        raise ValueError("Generated manuscript contains citations outside the approved edits")
    if bibliography:
        body += "\n\n## 参考文献\n\n" + bibliography
    return body, {
        "case_id": required_text(plan, "case_id"),
        "artifacts": {"manuscript": "manuscript.md", "audit": "audit.json",
                      "verification": "verification.json"},
        "citation_findings": records,
        "bibliography_findings": entries,
        "removed_original_entries": removals,
        "uncited_keys": sorted(library.keys() - used_keys),
        "pending": [
            {"id": record["id"], "reason": record["semantic_assessment"]["reason"],
             "pending_reason": record["semantic_assessment"]["pending_reason"],
             "input_span": record["input_span"], "output_span": record["output_span"]}
            for record in records
            if record["semantic_assessment"]["decision"] == "pending"
        ],
    }


def write_receipt(output, receipt):
    (output / "verification.json").write_bytes(
        (json.dumps(receipt, ensure_ascii=False, indent=2) + "\n").encode("utf-8")
    )


def publish(output, files):
    output.mkdir()
    created = []
    try:
        for name, data in files.items():
            target = output / name
            with target.open("xb") as handle:
                created.append(target)
                handle.write(data)
        receipt = verify_files(output, files)
        if receipt["mismatches"]:
            raise ValueError("Generated files changed before verification")
        return receipt
    except (OSError, ValueError):
        (output / "verification.json").unlink(missing_ok=True)
        for path in reversed(created):
            path.unlink(missing_ok=True)
        output.rmdir()
        raise


def verify_files(output, files):
    hashes = {}
    failures = []
    for name, expected in files.items():
        actual = (output / name).read_bytes()
        hashes[name] = hashlib.sha256(actual).hexdigest()
        if actual != expected:
            failures.append(name)
    receipt = {
        "status": "fail" if failures else "pass",
        "files_sha256": hashes, "mismatches": failures,
    }
    write_receipt(output, receipt)
    return receipt


def main():
    parser = argparse.ArgumentParser(description="Render a citation edit plan and verify its source quotes")
    parser.add_argument("manuscript", type=Path)
    parser.add_argument("plan", type=Path)
    parser.add_argument("sources", type=Path)
    parser.add_argument("output", type=Path, help="a new output directory with an existing parent")
    parser.add_argument("--bibliography", type=Path, required=True,
                        help="the unchanged original bibliography snapshot, empty if absent")
    parser.add_argument("--source-inventory", type=Path,
                        help="independent file-to-publication mappings where available")
    parser.add_argument("--verify", action="store_true", help="compare existing artifacts with the original plan and sources")
    args = parser.parse_args()
    try:
        if args.verify:
            write_receipt(args.output, {"status": "running"})
        elif args.output.exists():
            raise ValueError("Output directory already exists")
        draft_data = args.manuscript.read_bytes()
        plan_data = args.plan.read_bytes()
        plan = json.loads(plan_data.decode("utf-8-sig"), object_pairs_hook=unique_object)
        bibliography = args.bibliography.read_bytes()
        inventory = args.source_inventory.read_bytes() if args.source_inventory else None
        body, audit = render(
            draft_data.decode("utf-8-sig"), plan, args.sources.resolve(), bibliography.decode("utf-8-sig"),
            json.loads(inventory.decode("utf-8-sig"), object_pairs_hook=unique_object)
            if inventory is not None else {},
        )
        body_data = body.encode("utf-8")
        audit["sha256"] = {
            "original": hashlib.sha256(draft_data).hexdigest(),
            "plan": hashlib.sha256(plan_data).hexdigest(),
            "original_bibliography": hashlib.sha256(bibliography).hexdigest(),
            "manuscript": hashlib.sha256(body_data).hexdigest(),
        }
        if inventory is not None:
            audit["sha256"]["source_inventory"] = hashlib.sha256(inventory).hexdigest()
        report_data = (json.dumps(audit, ensure_ascii=False, indent=2, allow_nan=False) + "\n").encode("utf-8")
        files = {"manuscript.md": body_data, "audit.json": report_data}
        if args.verify:
            receipt = verify_files(args.output, files)
        else:
            receipt = publish(args.output, files)
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as error:
        if args.verify and args.output.is_dir():
            try:
                write_receipt(args.output, {"status": "fail", "error": str(error)})
            except OSError:
                pass
        parser.exit(1, f"{error}\n")
    if receipt["mismatches"]:
        parser.exit(1, "Delivered files differ from the checked plan: " + ", ".join(receipt["mismatches"]) + "\n")
    print("PASS: verified final manuscript.md and audit.json; see verification.json")


if __name__ == "__main__":
    main()
