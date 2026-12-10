"""Reading 10 pipeline — deterministic block index, notes validation, contract-preserving result.

Standard library only (Python 3.8+). No network. No model calls.
PDF text extraction degrades gracefully across backends and is always recorded
honestly, never guessed.

Commands
    index   build output/blocks.json (+ early partial output/result.json)
    check   validate output/structured-notes.json against the real block index
    result  assemble output/result.json preserving the real case.json output_contract
    all     index -> (check if notes exist) -> result

Everything a model produces lives in output/structured-notes.json. Everything a
script produces is deterministic and re-runnable.
"""
from __future__ import annotations

import argparse
import datetime
import difflib
import hashlib
import json
import os
import re
import sys
import unicodedata
from pathlib import Path

ZERO_WIDTH = re.compile("[​‌‍﻿]")
WS = re.compile(r"\s+")
SCHEMA_BLOCKS = "r10-blocks/local-v0.1"
SCHEMA_NOTES = "StructuredNotes/v1"
SCHEMA_CHECK = "r10-check/local-v0.1"

TEXT_EXT = {".txt", ".md", ".markdown", ".text", ".rst", ".csv", ".tsv", ".json"}
PDF_EXT = {".pdf"}


# --------------------------------------------------------------------------- #
# small utilities
# --------------------------------------------------------------------------- #
def utcnow() -> str:
    return datetime.datetime.now(datetime.timezone.utc).isoformat()


def sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def load_json(path: Path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def write_json(path: Path, obj) -> None:
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(obj, ensure_ascii=False, indent=2), encoding="utf-8")


def normalize(text: str) -> str:
    """NFKC, drop zero-width, collapse whitespace. Matches index normalization."""
    out = []
    pending = False
    for ch in text:
        if ch in "​‌‍﻿":
            continue
        f = unicodedata.normalize("NFKC", ch)
        if f.isspace() or f in (" ", " ", " "):
            pending = True
            continue
        if pending and out:
            out.append(" ")
        pending = False
        out.append(f)
    return "".join(out)


def normalize_with_map(text: str):
    out, idx = [], []
    pending = False
    for i, ch in enumerate(text):
        if ch in "​‌‍﻿":
            continue
        f = unicodedata.normalize("NFKC", ch)
        if f.isspace() or f in (" ", " ", " "):
            pending = True
            continue
        if pending and out:
            out.append(" ")
            idx.append(i)
        pending = False
        for c in f:
            out.append(c)
            idx.append(i)
    return "".join(out), idx


def strip_boundary_punct(s: str) -> str:
    return s.strip(" \t\n\r.,;:!?\"'()[]{}<>—-·")


def longest_overlap(quote_norm: str, block_norm: str):
    m = difflib.SequenceMatcher(None, quote_norm, block_norm, autojunk=False)
    a = m.find_longest_match(0, len(quote_norm), 0, len(block_norm))
    return a.a, a.a + a.size, a.b, a.b + a.size


# --------------------------------------------------------------------------- #
# PDF text extraction (graceful, recorded)
# --------------------------------------------------------------------------- #
def _pdf_pages_pypdf(path: Path):
    from pypdf import PdfReader  # type: ignore

    reader = PdfReader(str(path))
    return [pg.extract_text() or "" for pg in reader.pages], "pypdf"


def _pdf_pages_fitz(path: Path):
    import fitz  # type: ignore

    doc = fitz.open(str(path))
    return [page.get_text("text") for page in doc], "pymupdf"


def _pdf_pages_pdftotext(path: Path):
    import shutil
    import subprocess
    import tempfile

    exe = shutil.which("pdftotext")
    if not exe:
        raise FileNotFoundError("pdftotext not on PATH")
    with tempfile.TemporaryDirectory() as td:
        out = Path(td) / "out.txt"
        subprocess.run([exe, "-layout", str(path), str(out)], check=True,
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        txt = out.read_text(encoding="utf-8", errors="replace")
    return txt.split("\f"), "pdftotext"


def _pdf_pages_sibling_text(path: Path):
    for ext in (".txt", ".text", ".md"):
        cand = path.with_suffix(ext)
        if cand.is_file():
            txt = cand.read_text(encoding="utf-8", errors="replace")
            return txt.split("\f"), f"sibling:{cand.name}"
    raise FileNotFoundError("no sibling text file")


PDF_BACKENDS = (_pdf_pages_pypdf, _pdf_pages_fitz, _pdf_pages_pdftotext, _pdf_pages_sibling_text)


def extract_pdf(path: Path):
    """Return (pages:list[str], backend:str, errors:list[str])."""
    errors = []
    for backend in PDF_BACKENDS:
        try:
            pages, name = backend(path)
            return pages, name, errors
        except Exception as exc:  # noqa: BLE001
            errors.append(f"{backend.__name__}: {type(exc).__name__}: {exc}")
    return [], "none", errors


# --------------------------------------------------------------------------- #
# source discovery + block indexing
# --------------------------------------------------------------------------- #
def discover_sources(input_dir: Path):
    """Return ordered list of (source_id, path, kind). Skips the case/task files."""
    skip_names = {"case.json", "task.md", "config.json", "resources.yaml"}
    candidates = []
    for p in sorted(input_dir.rglob("*")):
        if not p.is_file() or p.name in skip_names:
            continue
        ext = p.suffix.lower()
        if ext in TEXT_EXT or ext in PDF_EXT:
            candidates.append(p)
    # stable source ids: prefer explicit prefix already in name, else P<n>
    out = []
    for i, p in enumerate(candidates, 1):
        sid = f"P{i}"
        m = re.match(r"^(P\d+)[-_]", p.name)
        if m:
            sid = m.group(1)
        out.append((sid, p, "pdf" if p.suffix.lower() in PDF_EXT else "text"))
    return out


def split_blocks(text: str, page: int):
    """Split one page's text into ordered blocks separated by blank lines."""
    raw = re.split(r"\n[ \t]*\n", text)
    blocks = []
    for chunk in raw:
        t = chunk.strip("\n")
        if t.strip() == "":
            continue
        blocks.append(t)
    return blocks


def build_index(input_dir: Path):
    sources = discover_sources(input_dir)
    documents = {}
    blocks = []
    warnings = []

    for sid, path, kind in sources:
        if kind == "text":
            text = path.read_text(encoding="utf-8", errors="replace")
            pages = text.split("\f")
            backend = "file"
            errors = []
        else:
            pages, backend, errors = extract_pdf(path)

        page_records = []
        nonempty_pages = 0
        for pno, page_text in enumerate(pages, 1):
            blks = split_blocks(page_text, pno)
            if blks:
                nonempty_pages += 1
            for bno, btext in enumerate(blks, 1):
                bid = f"p{pno:04d}-b{bno:03d}"
                norm = normalize(btext)
                blocks.append({
                    "source_id": sid,
                    "block_id": bid,
                    "page": pno,
                    "block_index_on_page": bno,
                    "raw_text": btext,
                    "normalized_text": norm,
                    "raw_sha256": sha256_text(btext),
                    "normalized_sha256": sha256_text(norm),
                })
                page_records.append(bid)

        empty = len(pages) == 0 or nonempty_pages == 0
        doc_status = "ok"
        if kind == "pdf":
            if empty:
                doc_status = "no_text_layer"
                warnings.append(f"{sid}: PDF yielded no text (backend={backend}); may need OCR.")
            elif backend == "none":
                doc_status = "unreadable"
                warnings.append(f"{sid}: no PDF backend succeeded: {errors}")
        documents[sid] = {
            "source_id": sid,
            "filename": path.name,
            "path": str(path),
            "kind": kind,
            "pdf_backend": backend,
            "page_count": len(pages),
            "block_count": len(page_records),
            "sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
            "status": doc_status,
            "extract_errors": errors,
        }

    # duplicate block ids guard
    seen = set()
    dupes = []
    for b in blocks:
        key = (b["source_id"], b["block_id"])
        if key in seen:
            dupes.append(key)
        seen.add(key)

    status = "pass"
    if any(d["status"] in ("unreadable", "no_text_layer") for d in documents.values()):
        status = "warn"
    if not blocks:
        status = "fail"
    if dupes:
        status = "fail"

    return {
        "schema": SCHEMA_BLOCKS,
        "generated_at": utcnow(),
        "input_dir": str(input_dir),
        "documents": documents,
        "blocks": blocks,
        "checks": {
            "status": status,
            "duplicate_block_ids": [f"{s}/{b}" for s, b in dupes],
            "warnings": warnings,
        },
        "counts": {
            "documents": len(documents),
            "blocks": len(blocks),
        },
    }


# --------------------------------------------------------------------------- #
# notes validation (fabrication guard)
# --------------------------------------------------------------------------- #
def iter_locators(notes: dict):
    """Yield (pointer, locator_dict, label) for every evidence locator in the notes."""
    for name, field in (notes.get("paper_card") or {}).items():
        if isinstance(field, dict):
            for loc in field.get("evidence") or []:
                yield f"paper_card.{name}", loc, name
    for note in notes.get("section_notes") or []:
        nid = note.get("note_id")
        for loc in note.get("evidence") or []:
            yield f"note.{nid}", loc, note.get("purpose")
        for claim in note.get("atomic_claims") or []:
            cid = claim.get("claim_id")
            for loc in claim.get("evidence") or []:
                yield f"claim.{cid}", loc, claim.get("statement")
            for fact in claim.get("numeric_facts") or []:
                for loc in fact.get("evidence") or []:
                    yield f"numeric.{cid}", loc, claim.get("statement")
    for item in notes.get("knowledge_items") or []:
        for loc in item.get("evidence") or []:
            yield f"knowledge_item.{item.get('item_id')}", loc, item.get("statement")


def build_block_lookup(index: dict):
    by_id = {}
    for b in index["blocks"]:
        by_id[(b["source_id"], b["block_id"])] = b
    return by_id


def validate_notes(index: dict, notes: dict, min_overlap: int = 24, max_quote: int = 400):
    by_id = build_block_lookup(index)
    doc_ids = set(index["documents"].keys())
    findings = []
    stats = {"locators": 0, "exact": 0, "overlap": 0, "unmatched": 0, "bad_source": 0, "bad_page": 0}
    matched_blocks = set()

    for pointer, loc, label in iter_locators(notes):
        stats["locators"] += 1
        sid = loc.get("source_id")
        bid = loc.get("block_id")
        page = loc.get("page")
        quote = loc.get("quote") or ""
        rec = {"pointer": pointer, "source_id": sid, "block_id": bid, "page": page}

        if sid not in doc_ids:
            rec["status"] = "bad_source"
            stats["bad_source"] += 1
            findings.append(rec)
            continue
        block = by_id.get((sid, bid))
        if block is None:
            rec["status"] = "unknown_block"
            stats["unmatched"] += 1
            findings.append(rec)
            continue
        if page is not None and page != block["page"]:
            rec["status"] = "page_mismatch"
            rec["expected_page"] = block["page"]
            stats["bad_page"] += 1
            findings.append(rec)
            continue
        if not isinstance(quote, str) or not quote.strip():
            rec["status"] = "no_quote"
            stats["unmatched"] += 1
            findings.append(rec)
            continue

        qn = normalize(quote)
        bn = block["normalized_text"]
        if not qn:
            rec["status"] = "empty_after_normalization"
            stats["unmatched"] += 1
            findings.append(rec)
            continue
        if qn in bn:
            rec["status"] = "exact"
            stats["exact"] += 1
            matched_blocks.add((sid, bid))
            findings.append(rec)
            continue
        a, b, c, d = longest_overlap(qn, bn)
        size = b - a
        if size >= min_overlap:
            rec["status"] = "overlap"
            rec["overlap_chars"] = size
            rec["coverage"] = round(size / max(1, len(qn)), 3)
            stats["overlap"] += 1
            matched_blocks.add((sid, bid))
        else:
            rec["status"] = "unmatched"
            rec["overlap_chars"] = size
            stats["unmatched"] += 1
        findings.append(rec)

    covered = stats["exact"] + stats["overlap"]
    ok = stats["locators"] > 0 and stats["unmatched"] == 0 and stats["bad_source"] == 0 and stats["bad_page"] == 0
    return {
        "schema": "r10-notes-validation/local-v0.1",
        "generated_at": utcnow(),
        "stats": {**stats, "covered": covered,
                  "coverage": round(covered / max(1, stats["locators"]), 3),
                  "matched_blocks": len(matched_blocks)},
        "findings": findings,
        "ok": ok,
    }


# --------------------------------------------------------------------------- #
# contract-preserving result assembly
# --------------------------------------------------------------------------- #
def load_contract(input_dir: Path):
    case = None
    case_path = Path(input_dir) / "case.json"
    if case_path.is_file():
        case = load_json(case_path)
    contract = {}
    case_id = None
    if isinstance(case, dict):
        case_id = case.get("case_id") or case.get("id")
        contract = case.get("output_contract") or {}
    return case_id, contract, case


def contract_keys(contract):
    """Return list of (key, declared_type) from either {k: type} or JSON-schema shape."""
    keys = []
    if not isinstance(contract, dict):
        return keys
    props = contract.get("properties")
    if isinstance(props, dict):
        for k, v in props.items():
            t = v.get("type") if isinstance(v, dict) else v
            keys.append((k, t))
        return keys
    for k, v in contract.items():
        t = v.get("type") if isinstance(v, dict) else v
        keys.append((k, t))
    return keys


def derive_status(index: dict, validation: dict | None, notes: dict | None):
    hard_fail = index["checks"]["status"] == "fail"
    if hard_fail:
        return "failed", "index has hard errors (no blocks or duplicate ids)"
    if not notes:
        return "partial", "no structured-notes.json produced yet"
    if validation and not validation["ok"]:
        return "partial", "some evidence locators did not ground in the original blocks"
    return "success", "blocks indexed, notes grounded, deterministic check passed"


def assemble_result(index: dict, notes: dict | None, validation: dict | None):
    case_id, contract, _ = load_contract(Path(index["input_dir"]))
    status, reason = derive_status(index, validation, notes)

    notes = notes or {}
    payload = {
        "paper_card": notes.get("paper_card"),
        "section_notes": notes.get("section_notes"),
        "knowledge_items": notes.get("knowledge_items"),
        "cross_references": notes.get("cross_references"),
    }

    result = {}
    filled = []
    unknown = []
    for key, _t in contract_keys(contract):
        lk = key.lower()
        if lk in ("case_id", "id"):
            result[key] = case_id
            filled.append(key)
        elif lk == "status":
            result[key] = status
            filled.append(key)
        elif lk in ("paper_card", "card"):
            result[key] = payload["paper_card"]
            filled.append(key)
        elif lk in ("section_notes", "sections", "notes"):
            result[key] = payload["section_notes"]
            filled.append(key)
        elif lk in ("knowledge_items", "knowledge", "items"):
            result[key] = payload["knowledge_items"]
            filled.append(key)
        elif lk in ("sources", "evidence", "citations"):
            result[key] = notes.get("sources") or []
            filled.append(key)
        elif lk in ("uncertainty", "uncertainties", "limits"):
            result[key] = notes.get("uncertainty") or []
            filled.append(key)
        elif lk in ("structured_notes", "result", "data", "notes_full"):
            result[key] = payload
            filled.append(key)
        else:
            result[key] = payload if _t in ("object", None) else None
            unknown.append(key)

    # always expose the full intended shape under a stable key and the metadata
    result.setdefault("case_id", case_id)
    result.setdefault("status", status)
    result["structured_notes"] = payload
    result["sources"] = notes.get("sources") or []
    result["uncertainty"] = notes.get("uncertainty") or []
    result["change_records"] = notes.get("change_records") or []
    result["run_summary"] = {
        "schema": SCHEMA_NOTES,
        "status_reason": reason,
        "block_index_status": index["checks"]["status"],
        "documents": {k: v["status"] for k, v in index["documents"].items()},
        "notes_validation": (validation or {}).get("stats"),
        "contract_keys_filled": filled,
        "contract_keys_unmapped": unknown,
    }
    return result


# --------------------------------------------------------------------------- #
# commands
# --------------------------------------------------------------------------- #
def cmd_index(args):
    inp, out = Path(args.input), Path(args.output)
    index = build_index(inp)
    write_json(out / "blocks.json", index)
    if not (out / "structured-notes.json").is_file():
        write_json(out / "structured-notes.json", {
            "schema": SCHEMA_NOTES, "case_id": load_contract(inp)[0],
            "paper_card": {}, "section_notes": [], "knowledge_items": [],
            "sources": [], "uncertainty": [{"kind": "not_yet_written",
                                            "detail": "notes not authored yet"}],
            "change_records": [],
        })
    # early honest result
    result = assemble_result(index, None, None)
    write_json(out / "result.json", result)
    print(json.dumps({"counts": index["counts"], "status": index["checks"]["status"],
                      "warnings": index["checks"]["warnings"]}, ensure_ascii=False))
    return 0


def _load_notes(out: Path):
    p = out / "structured-notes.json"
    return load_json(p) if p.is_file() else None


def cmd_check(args):
    inp, out = Path(args.input), Path(args.output)
    index = load_json(out / "blocks.json") if (out / "blocks.json").is_file() else build_index(inp)
    notes = _load_notes(out)
    validation = validate_notes(index, notes) if notes else None
    if validation:
        write_json(out / "notes_validation.json", validation)
    result = assemble_result(index, notes, validation)
    write_json(out / "result.json", result)
    final = {
        "schema": SCHEMA_CHECK,
        "generated_at": utcnow(),
        "status": result["status"],
        "reason": result["run_summary"]["status_reason"],
        "index_status": index["checks"]["status"],
        "notes_ok": bool(validation and validation["ok"]),
        "passed": result["status"] == "success",
        "validation_stats": (validation or {}).get("stats"),
    }
    write_json(out / "final_check.json", final)
    print(json.dumps(final, ensure_ascii=False))
    return 0


def cmd_result(args):
    inp, out = Path(args.input), Path(args.output)
    index = load_json(out / "blocks.json") if (out / "blocks.json").is_file() else build_index(inp)
    notes = _load_notes(out)
    validation = validate_notes(index, notes) if notes else None
    write_json(out / "result.json", assemble_result(index, notes, validation))
    print("wrote result.json")
    return 0


def cmd_all(args):
    cmd_index(args)
    if _load_notes(Path(args.output)):
        cmd_check(args)
    else:
        cmd_result(args)
    return 0


def main(argv=None):
    p = argparse.ArgumentParser(description="Reading 10 structured-notes pipeline")
    sub = p.add_subparsers(dest="cmd", required=True)
    for name, fn in (("index", cmd_index), ("check", cmd_check),
                     ("result", cmd_result), ("all", cmd_all)):
        sp = sub.add_parser(name)
        sp.add_argument("--input", required=True)
        sp.add_argument("--output", required=True)
        sp.set_defaults(func=fn)
    args = p.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
