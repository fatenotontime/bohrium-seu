#!/usr/bin/env python3
"""Deterministic invariant & hedging-drift checker for academic language editing."""

import argparse
import difflib
import json
import re
from collections import Counter
from pathlib import Path


NUMBER_RE = re.compile(r"(?<![A-Za-z_])[-+]?\d+(?:\.\d+)?")
BRACKET_CITE_RE = re.compile(r"\[(?:\d+(?:\s*[-,]\s*\d+)*)\]")
LATEX_CITE_RE = re.compile(r"\\cite[a-zA-Z]*\{[^}]+\}")
AUTHOR_YEAR_RE = re.compile(
    r"\([A-Z][A-Za-z\-]+(?:\s+(?:et\s+al\.|&\s+[A-Z][A-Za-z\-]+|and\s+[A-Z][A-Za-z\-]+))?,\s*\d{4}[a-z]?\)"
)
FIG_TABLE_RE = re.compile(
    r"(?:\b(?:Fig\.?|Figure|Table|Scheme|Eq\.?|Equation|Section|Sec\.?)\s*\(?\d+[A-Za-z]?(?:\.\d+)*\)?|[图表式]\s*\(?\d+(?:\.\d+)*\)?)",
    re.IGNORECASE,
)
CHEM_FORMULA_RE = re.compile(
    r"(?:\\ce\{[^}]+\}|\b(?:[A-Z][a-z]?\d*){2,}(?:\([IVX]+\)|[+-]\d*|\d*[+-])?\b|\b[A-Z][a-z]?\((?:I|II|III|IV|V|VI|VII|0)\)\b)"
)
NON_FORMULA_ACRONYMS = {
    "NMR", "XRD", "FTIR", "BET", "TGA", "SEM", "TEM", "STEM", "EDX", "XPS",
    "TLC", "HPLC", "GC", "MS", "HRMS", "IR", "UV", "LED", "THF", "DMSO",
    "DMF", "DCM", "LDH", "MOF", "DFT", "ACS", "RSC", "JACS", "RT", "DNA",
    "RNA", "PBS", "PEG", "PVP", "CTAB", "TON", "TOF", "TONs", "TOFs",
}

TENTATIVE_HEDGES = {"may", "might", "could", "suggest", "suggests", "suggested", "appears", "appear", "presumably", "likely", "possibly"}
STRONG_CLAIMS = {"prove", "proves", "proved", "proven", "establish", "establishes", "established", "confirm", "confirms", "confirmed"}


def normalize_ref(ref: str) -> str:
    s = re.sub(r"\s+", " ", ref.strip().lower())
    s = re.sub(r"^fig\.?\s+", "figure ", s)
    s = re.sub(r"^eq\.?\s+", "equation ", s)
    s = re.sub(r"^sec\.?\s+", "section ", s)
    return s


def diff_counters(orig: list[str], edit: list[str]) -> dict[str, list[str]]:
    c_orig = Counter(orig)
    c_edit = Counter(edit)
    missing = list((c_orig - c_edit).elements())
    added = list((c_edit - c_orig).elements())
    return {"missing": missing, "added": added}


def check_hedge_drift(original_text: str, edited_text: str) -> dict:
    orig_words = set(re.findall(r"\b[a-z]+\b", original_text.lower()))
    edit_words = set(re.findall(r"\b[a-z]+\b", edited_text.lower()))
    dropped_tentative = sorted(orig_words & TENTATIVE_HEDGES - edit_words)
    added_strong = sorted(edit_words & STRONG_CLAIMS - orig_words)
    return {
        "hedge_drift_warning": bool(dropped_tentative and added_strong),
        "dropped_tentative_markers": dropped_tentative,
        "added_strong_markers": added_strong,
    }


def verify(original_text: str, edited_text: str) -> dict:
    num_diff = diff_counters(NUMBER_RE.findall(original_text), NUMBER_RE.findall(edited_text))

    orig_cites = (
        BRACKET_CITE_RE.findall(original_text)
        + LATEX_CITE_RE.findall(original_text)
        + AUTHOR_YEAR_RE.findall(original_text)
    )
    edit_cites = (
        BRACKET_CITE_RE.findall(edited_text)
        + LATEX_CITE_RE.findall(edited_text)
        + AUTHOR_YEAR_RE.findall(edited_text)
    )
    cite_diff = diff_counters(orig_cites, edit_cites)

    orig_refs = [normalize_ref(r) for r in FIG_TABLE_RE.findall(original_text)]
    edit_refs = [normalize_ref(r) for r in FIG_TABLE_RE.findall(edited_text)]
    ref_diff = diff_counters(orig_refs, edit_refs)

    orig_chem = [c for c in CHEM_FORMULA_RE.findall(original_text) if c not in NON_FORMULA_ACRONYMS]
    edit_chem = [c for c in CHEM_FORMULA_RE.findall(edited_text) if c not in NON_FORMULA_ACRONYMS]
    chem_diff = diff_counters(orig_chem, edit_chem)
    hedge_report = check_hedge_drift(original_text, edited_text)

    seq = difflib.SequenceMatcher(None, original_text.split(), edited_text.split())
    edit_ratio = round(1.0 - seq.ratio(), 4)

    return {
        "numbers_preserved": not num_diff["missing"] and not num_diff["added"],
        "citations_preserved": not cite_diff["missing"] and not cite_diff["added"],
        "figure_table_refs_preserved": not ref_diff["missing"] and not ref_diff["added"],
        "chemical_formulas_preserved": not chem_diff["missing"] and not chem_diff["added"],
        "hedge_drift_warning": hedge_report["hedge_drift_warning"],
        "edit_ratio": edit_ratio,
        "details": {
            "numbers": num_diff,
            "citations": cite_diff,
            "figure_table_refs": ref_diff,
            "chemical_formulas": chem_diff,
            "hedging": hedge_report,
        },
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Verify invariants between original and edited academic text.")
    parser.add_argument("--original", required=True, help="Path to original text file")
    parser.add_argument("--edited", required=True, help="Path to edited text file")
    parser.add_argument("--out", required=False, help="Optional output JSON report path")
    args = parser.parse_args()

    orig_text = Path(args.original).read_text(encoding="utf-8")
    edit_text = Path(args.edited).read_text(encoding="utf-8")
    report = verify(orig_text, edit_text)

    formatted = json.dumps(report, indent=2, ensure_ascii=False)
    if args.out:
        Path(args.out).write_text(formatted + "\n", encoding="utf-8")
    print(formatted)


if __name__ == "__main__":
    main()
