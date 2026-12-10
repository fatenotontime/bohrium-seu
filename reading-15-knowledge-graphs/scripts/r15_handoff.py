"""10 -> 15 handoff builder (shipped inside the Reading 15 package).

Reading 10 evidence locators are (source_id, block_id, page, quote). Reading 15 binds
evidence to (source_id, paragraph_id) and only accepts a quote that occurs inside one
paragraph.  The two unit systems do not line up: an R10 block can span several R15
paragraphs, so a verbatim substring match fails at the boundary.

This tool resolves the seam without changing either Skill: it matches each upstream
quote against the paragraphs of the official R15 input and emits ``r15-handoff.json``
(a shape R15's chained adapter already accepts).  When a quote crosses a paragraph
boundary the overlap inside each paragraph is emitted separately, always as a verbatim
slice of that paragraph, with the upstream quote recorded next to it.

Deterministic, no model calls, no network.  The handoff is a hint source only: R15
still requires a candidate citation before anything becomes a formal node.

Guardrail packaging: this adapter now lives at reading-15/scripts/r15_handoff.py, so
the 10->15 seam is testable without asking a maintainer for an out-of-package script.
Run: python r15_handoff.py --notes <structured-notes.json> --input <r15 input> --out <dir>
"""
from __future__ import annotations

import argparse
import datetime
import difflib
import json
import os
import re
import sys
import unicodedata
from pathlib import Path

_ZERO_WIDTH = re.compile("[\u200b\u200c\u200d\ufeff]")
_WS = re.compile(r"\s+")


def normalize_with_map(text: str) -> tuple[str, list[int]]:
    """Normalize like reading-15 and remember the source index of every output char."""
    out: list[str] = []
    idx: list[int] = []
    pending_space = False
    for i, ch in enumerate(text):
        if ch in "\u200b\u200c\u200d\ufeff":
            continue
        folded = unicodedata.normalize("NFKC", ch)
        if folded.isspace() or folded in ("\u00a0", "\u2009", "\u202f"):
            pending_space = True
            continue
        if pending_space and out:
            out.append(" ")
            idx.append(i)
        pending_space = False
        for c in folded:
            out.append(c)
            idx.append(i)
    return "".join(out), idx


def strip_boundary_punct(s: str) -> str:
    return s.strip(" \t\n\r.,;:!?\"'()[]{}<>—-·")


def best_overlap(quote_norm: str, para_norm: str) -> tuple[int, int, int, int]:
    matcher = difflib.SequenceMatcher(None, quote_norm, para_norm, autojunk=False)
    match = matcher.find_longest_match(0, len(quote_norm), 0, len(para_norm))
    return match.a, match.a + match.size, match.b, match.b + match.size


def load_notes(path: Path) -> dict:
    if path.is_dir():
        candidate = path / "structured-notes.json"
        if not candidate.is_file():
            raise SystemExit(f"no structured-notes.json under {path}")
        path = candidate
    return json.loads(path.read_text(encoding="utf-8"))


def iter_locators(notes: dict):
    """Yield (pointer, locator, label) for every evidence locator in StructuredNotes/v1."""
    for name, field in (notes.get("paper_card") or {}).items():
        for loc in (field or {}).get("evidence", []) or []:
            yield f"paper_card.{name}", loc, None
    for note in notes.get("section_notes", []) or []:
        for loc in note.get("evidence", []) or []:
            yield f"note.{note.get('note_id')}", loc, note.get("purpose") or None
        for claim in note.get("atomic_claims", []) or []:
            for loc in claim.get("evidence", []) or []:
                yield f"claim.{claim.get('claim_id')}", loc, claim.get("statement")
            for fact in claim.get("numeric_facts", []) or []:
                for loc in fact.get("evidence", []) or []:
                    yield f"numeric.{claim.get('claim_id')}", loc, claim.get("statement")
    for item in notes.get("knowledge_items", []) or []:
        for loc in item.get("evidence", []) or []:
            yield f"knowledge_item.{item.get('item_id')}", loc, item.get("statement")


def build_handoff(notes: dict, paragraphs: list[dict], min_overlap: int = 24, max_quote: int = 400) -> dict:
    prepared = []
    for para in paragraphs:
        norm, idx = normalize_with_map(para.get("raw_text", ""))
        prepared.append({"para": para, "norm": norm, "idx": idx})

    suggestions = []
    unmatched = []
    stats = {"exact": 0, "overlap": 0, "unmatched": 0, "locators": 0}
    for pointer, loc, label in iter_locators(notes):
        stats["locators"] += 1
        quote = loc.get("quote") or ""
        if not isinstance(quote, str) or not quote.strip():
            unmatched.append({"pointer": pointer, "reason": "no_quote"})
            stats["unmatched"] += 1
            continue
        quote_norm, _ = normalize_with_map(quote)
        if not quote_norm:
            unmatched.append({"pointer": pointer, "reason": "empty_after_normalization"})
            stats["unmatched"] += 1
            continue

        exact_hit = None
        for item in prepared:
            if quote_norm in item["norm"]:
                exact_hit = item
                break
        if exact_hit is not None:
            suggestions.append(
                {
                    "source_id": exact_hit["para"]["source_id"],
                    "paragraph_id": exact_hit["para"]["paragraph_id"],
                    "label": (label or pointer)[:200],
                    "node_type": None,
                    "quote": strip_boundary_punct(quote)[:max_quote],
                    "origin": {"pointer": pointer, "r10_block_id": loc.get("block_id"), "r10_page": loc.get("page")},
                    "match": {"kind": "exact", "overlap_chars": len(quote_norm)},
                }
            )
            stats["exact"] += 1
            continue

        # Boundary case: keep the part of the quote that each paragraph actually contains.
        emitted = 0
        for item in prepared:
            a, b, c, d = best_overlap(quote_norm, item["norm"])
            size = b - a
            if size < min_overlap:
                continue
            raw_start = item["idx"][c]
            raw_end = item["idx"][d - 1] + 1
            piece = strip_boundary_punct(item["para"]["raw_text"][raw_start:raw_end])[:max_quote]
            piece_norm, _ = normalize_with_map(piece)
            if len(piece_norm) < min_overlap:
                continue
            suggestions.append(
                {
                    "source_id": item["para"]["source_id"],
                    "paragraph_id": item["para"]["paragraph_id"],
                    "label": (label or pointer)[:200],
                    "node_type": None,
                    "quote": piece,
                    "origin": {"pointer": pointer, "r10_block_id": loc.get("block_id"), "r10_page": loc.get("page")},
                    "match": {
                        "kind": "boundary_overlap",
                        "overlap_chars": size,
                        "quote_chars": len(quote_norm),
                        "coverage": round(size / max(1, len(quote_norm)), 3),
                    },
                }
            )
            emitted += 1
        if emitted:
            stats["overlap"] += 1
        else:
            unmatched.append(
                {
                    "pointer": pointer,
                    "reason": "no_paragraph_overlap",
                    "quote": quote_norm[:80],
                    "block_id": loc.get("block_id"),
                    "page": loc.get("page"),
                }
            )
            stats["unmatched"] += 1

    covered = stats["exact"] + stats["overlap"]
    return {
        "schema": "r15-handoff/local-v0.1",
        "generated_at": datetime.datetime.now(datetime.timezone.utc).isoformat(),
        "source_notes": notes.get("document_id") or notes.get("case_id"),
        "suggestions": suggestions,
        "unmatched": unmatched,
        "stats": {
            **stats,
            "locators_covered": covered,
            "coverage": round(covered / max(1, stats["locators"]), 3),
            "suggestions_emitted": len(suggestions),
            "min_overlap": min_overlap,
        },
        "caveat": (
            "Hints only. Reading 15 must still cite the original paragraph in candidate_graph.json; "
            "boundary_overlap quotes are verbatim slices of the target paragraph, not the full upstream quote."
        ),
    }


def load_r15_index(input_dir: Path, scripts_dir: Path) -> dict:
    sys.path.insert(0, str(scripts_dir))
    from r15_index import build_index  # noqa: PLC0415

    return build_index(input_dir)


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Build r15-handoff.json from StructuredNotes/v1")
    parser.add_argument("--notes", required=True, help="structured-notes.json or its directory")
    parser.add_argument("--input", required=True, help="official Reading 15 case input directory")
    parser.add_argument("--out", required=True, help="output directory for r15-handoff.json")
    parser.add_argument("--min-overlap", type=int, default=24)
    parser.add_argument("--source", default="P1", help="only match paragraphs from this source_id")
    parser.add_argument(
        "--r15-scripts",
        default=str(Path(__file__).resolve().parent),
        help="Reading 15 scripts directory used to build the evidence index (default: this package's scripts/)",
    )
    args = parser.parse_args(argv)

    notes = load_notes(Path(args.notes))
    index = load_r15_index(Path(args.input), Path(args.r15_scripts))
    paragraphs = [p for p in index.get("paragraphs", []) if p.get("source_id") == args.source]
    payload = build_handoff(notes, paragraphs, min_overlap=args.min_overlap)

    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    handoff = {k: payload[k] for k in ("schema", "generated_at", "source_notes", "suggestions", "caveat")}
    (out / "r15-handoff.json").write_text(json.dumps(handoff, ensure_ascii=False, indent=2), encoding="utf-8")
    (out / "handoff-report.json").write_text(
        json.dumps({k: payload[k] for k in ("stats", "unmatched")}, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    print(json.dumps(payload["stats"], ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
