"""Flag numeric claims that extend a cited subgroup count to every group."""

import argparse
import json
import re
import unicodedata
from pathlib import Path
from typing import NamedTuple


GROUPS = {
    "batch": ("batch", "batches", "批", "批次"),
    "plate": ("plate", "plates", "板", "孔板"),
    "group": ("group", "groups", "组"),
    "cohort": ("cohort", "cohorts", "队列"),
    "run": ("run", "runs", "轮", "轮次"),
    "trial": ("trial", "trials", "试验"),
    "replicate": ("replicate", "replicates", "重复"),
}
UNITS = {
    "well": ("well", "wells", "孔", "孔位"),
    "condition": ("condition", "conditions", "条件", "个条件", "种条件"),
    "sample": ("sample", "samples", "样品", "个样品", "份样品"),
    "participant": ("participant", "participants", "受试者", "名受试者"),
    "measurement": ("measurement", "measurements", "次测量", "项测量"),
    "observation": ("observation", "observations", "个观测值", "项观测"),
}


def alias_index(aliases):
    return {spelling: key for key, spellings in aliases.items() for spelling in spellings}


def alternatives(index):
    return "|".join(re.escape(item) for item in sorted(index, key=lambda item: (-len(item), item)))


GROUP_BY_ALIAS = alias_index(GROUPS)
UNIT_BY_ALIAS = alias_index(UNITS)
GROUP = rf"(?P<group>{alternatives(GROUP_BY_ALIAS)})"
UNIT = rf"(?P<unit>{alternatives(UNIT_BY_ALIAS)})"
COUNT = r"(?P<count>[0-9]+(?:,[0-9]{3})*)(?![0-9,.])"
EN_LINK = r"\s+(?:(?:contained|contains|included|includes|had|has|used|uses|comprised|consisted of|tested)\s+)?"
ZH_LINK = r"\s*(?:均|都|各)?\s*(?:有|为|包含|含|包括|设置|采用|使用|测试了|测量了)?\s*"
EN_ALL = r"(?:each|every|all)\s+"
EN_SUBSET = r"(?:first|initial|control|pilot)\s+"
ZH_ALL = r"(?:每(?:一)?|各|所有|全部)(?:个|块)?\s*"
ZH_SUBSET = r"(?:首(?:个|块)?|初始|对照|第\s*(?:[0-9]+|[一二三四五六七八九十]+)\s*)"
NEGATION = re.compile(r"\b(?:not|never)\b[^,.;!?]*$|(?:并非|不是|并不是)[^，。；！？]*$", re.I)


def make_patterns(*items):
    return [re.compile(item, re.I) for item in items]


PER_GROUP = make_patterns(
    rf"\b{EN_ALL}{GROUP}\b{EN_LINK}{COUNT}\s+{UNIT}\b",
    rf"\b{COUNT}\s+{UNIT}\s+per\s+{GROUP}\b",
    rf"{ZH_ALL}{GROUP}{ZH_LINK}{COUNT}\s*{UNIT}",
)
SUBGROUP = make_patterns(
    rf"\b{EN_SUBSET}{GROUP}\b{EN_LINK}{COUNT}\s+{UNIT}\b",
    rf"\b{EN_SUBSET}{COUNT}(?:\s*-\s*|\s+){UNIT}\s+(?:screening\s+)?{GROUP}\b",
    rf"\b{GROUP}\s+[1-9][0-9]*{EN_LINK}{COUNT}\s+{UNIT}\b",
    rf"{ZH_SUBSET}{GROUP}{ZH_LINK}{COUNT}\s*{UNIT}",
)
POSSIBLE_PER_GROUP = make_patterns(
    rf"(?:[二两三四五六七八九十]+|[2-9]|[1-9][0-9]+)\s*{GROUP}\s*{COUNT}\s*{UNIT}(?:筛选|试验|实验)",
    rf"\b(?:two|three|four|five|six|seven|eight|nine|ten|[2-9]|[1-9][0-9]+)\s+{COUNT}"
    rf"\s*-\s*{UNIT}\s+(?:screening\s+)?{GROUP}\b",
)


class ScopedCount(NamedTuple):
    group: str
    value: int
    unit: str
    phrase: str


def scoped_counts(text, patterns):
    text = " ".join(unicodedata.normalize("NFKC", text).split())
    text = text.translate(str.maketrans({"‐": "-", "‑": "-", "–": "-", "—": "-"}))
    counts = []
    for pattern in patterns:
        for match in pattern.finditer(text):
            if NEGATION.search(text[max(0, match.start() - 25):match.start()]):
                continue
            item = ScopedCount(
                GROUP_BY_ALIAS[match["group"].lower()],
                int(match["count"].replace(",", "")),
                UNIT_BY_ALIAS[match["unit"].lower()],
                match[0],
            )
            if item not in counts:
                counts.append(item)
    return counts


def field(record, *keys):
    return next((record[key] for key in keys if isinstance(record.get(key), str) and record[key].strip()), "")


def textual_anchors(claim, evidence_by_id):
    entries = claim.get("evidence", [])
    provenance = claim.get("provenance")
    if isinstance(provenance, dict) and isinstance(entries, list):
        extra = provenance.get("additional_evidence", [])
        entries = [*entries, provenance, *(extra if isinstance(extra, list) else [])]
    ids = claim.get("evidence_ids", [])
    if not isinstance(entries, list) or not isinstance(ids, list):
        return
    for entry in [*entries, *ids]:
        if isinstance(entry, str):
            entry = evidence_by_id.get(entry)
        if not isinstance(entry, dict):
            continue
        kind = field(entry, "reading", "evidence_type", "type").casefold()
        if kind in {"derived", "calculated", "visual", "image", "figure", "formula", "unreported"}:
            continue
        quote = field(entry, "quote", "excerpt", "evidence_quote")
        if quote:
            yield entry, quote


def describe_anchor(entry, count):
    locator = entry.get("locator", entry.get("location"))
    page = entry.get("pdf_page")
    if page is None and isinstance(locator, dict):
        page = locator.get("pdf_page", locator.get("page"))
    return {
        "evidence_id": field(entry, "evidence_id", "id"),
        "source_id": field(entry, "source_id") or (field(locator, "filename") if isinstance(locator, dict) else ""),
        "pdf_page": page,
        "locator": locator,
        "matched_phrase": count.phrase,
        "unit": count.unit,
    }


def check_scope(result):
    claims = None
    if isinstance(result, dict):
        claims = next((result[key] for key in ("claims", "nanopublications", "assertions")
                       if isinstance(result.get(key), list)), None)
    if not isinstance(claims, list):
        raise ValueError("expected a claims, nanopublications, or assertions array")
    evidence = result.get("evidence", [])
    if not isinstance(evidence, list):
        evidence = []
    evidence_by_id = {
        field(item, "evidence_id", "id"): item
        for item in evidence
        if isinstance(item, dict) and field(item, "evidence_id", "id")
    }
    findings = []
    explicit_count_claims = 0
    claims_checked = 0
    for claim in claims:
        if not isinstance(claim, dict):
            continue
        nested = claim.get("assertion")
        assertion = field(nested, "statement") if isinstance(nested, dict) else field(claim, "assertion", "statement")
        explicit = scoped_counts(assertion, PER_GROUP)
        possible = scoped_counts(assertion, POSSIBLE_PER_GROUP)
        if not explicit and not possible:
            continue
        explicit_count_claims += 1
        anchors = list(textual_anchors(claim, evidence_by_id))
        if not anchors:
            continue
        claims_checked += 1
        broad = {
            count[:3] for _, quote in anchors for count in scoped_counts(quote, PER_GROUP)
        }
        narrow = [
            (entry, count)
            for entry, quote in anchors
            for count in scoped_counts(quote, SUBGROUP)
        ]
        for count in dict.fromkeys(explicit + possible):
            if count[:3] in broad:
                continue
            compatible_units = {"well", "condition"} if count.unit in {"well", "condition"} else {count.unit}
            relevant = [
                describe_anchor(entry, source_count)
                for entry, source_count in narrow
                if count[:2] == source_count[:2] and source_count.unit in compatible_units
            ]
            if not relevant:
                continue
            findings.append({
                "claim_id": field(claim, "id", "claim_id"),
                "kind": "scope_expansion" if count in explicit else "ambiguous_multi_group_scope",
                "claim_phrase": count.phrase,
                "group": count.group,
                "value": count.value,
                "claim_unit": count.unit,
                "subgroup_evidence": relevant,
                "action": "Locate evidence for the per-group count or restrict the claim to the supported scope.",
            })
    return {
        "check": "numeric_scope_expansion",
        "claims_with_scope_candidates": explicit_count_claims,
        "claims_checked_against_text": claims_checked,
        "findings": findings,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--result", required=True, type=Path)
    args = parser.parse_args()
    try:
        with args.result.open(encoding="utf-8-sig") as stream:
            report = check_scope(json.load(stream))
    except (OSError, UnicodeError, ValueError) as error:
        parser.exit(2, f"{error}\n")
    print(json.dumps(report, ensure_ascii=True))
    return 1 if report["findings"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
