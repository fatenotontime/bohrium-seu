"""Explicit chained-entry adapter for local A/B upstream hints.

Official mode never calls this module.  In chained mode the adapter reads the
upstream directory named on the command line and emits *hints only*.  It does
not trust upstream fields, does not copy a schema, and never writes a formal
node: every hint must still be cited by a candidate with an original paragraph
quote before validation can admit it.

The adapter accepts two shapes:

1. ``r15-handoff.json`` - a local, versioned handoff contract.
2. A tolerant recursive scan for dictionaries carrying ``source_id`` and
   ``paragraph_id`` plus a label-like field (CanonicalDocument/StructuredNotes
   style).  The scan is recorded as an adapter, not as an official schema.
"""
from __future__ import annotations

from pathlib import Path
from typing import Any, Iterator

from r15_common import (
    SCHEMA_HANDOFF,
    as_str_list,
    match_quote,
    now_utc,
    read_json,
    relpath_inside,
    sha256_file,
    short_quote,
    write_json_atomic,
)

LABEL_KEYS = ("label", "name", "title", "claim", "concept", "text")
NODE_TYPE_KEYS = ("node_type", "type", "kind")


def _walk(value: Any, path: str = "") -> Iterator[tuple[str, Any]]:
    if isinstance(value, dict):
        yield path, value
        for key, child in value.items():
            yield from _walk(child, f"{path}.{key}" if path else str(key))
    elif isinstance(value, list):
        for i, child in enumerate(value):
            yield from _walk(child, f"{path}[{i}]")


def _label(item: dict[str, Any]) -> str | None:
    for key in LABEL_KEYS:
        value = item.get(key)
        if isinstance(value, str) and value.strip():
            return value.strip()
    return None


def _collect_from_document(
    document: Any,
    document_path: Path,
    index: dict[str, Any],
    adapter: str,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    para_map = {
        (p["source_id"], p["paragraph_id"]): p for p in index.get("paragraphs", [])
    }
    suggestions: list[dict[str, Any]] = []
    notes: list[dict[str, Any]] = []
    for pointer, item in _walk(document):
        sid = item.get("source_id")
        pid = item.get("paragraph_id")
        if not isinstance(sid, str) or not isinstance(pid, str):
            continue
        if (sid, pid) not in para_map:
            notes.append(
                {
                    "code": "upstream_locator_not_in_official_input",
                    "source_id": sid,
                    "paragraph_id": pid,
                    "adapter": adapter,
                    "pointer": pointer,
                }
            )
            continue
        label = _label(item)
        if not label:
            continue
        quote = item.get("quote") or item.get("short_quote") or item.get("evidence_quote")
        quote_match = None
        if isinstance(quote, str) and quote.strip():
            quote_match = match_quote(quote, para_map[(sid, pid)]["raw_text"])
        suggestion = {
            "origin": "chained_upstream",
            "trust": "untrusted_hint",
            "adapter": adapter,
            "upstream_file": document_path.name,
            "pointer": pointer,
            "source_id": sid,
            "paragraph_id": pid,
            "label": label,
            "node_type": next(
                (item[k] for k in NODE_TYPE_KEYS if isinstance(item.get(k), str)), None
            ),
            "quote_hint": short_quote(quote) if isinstance(quote, str) else None,
            "quote_matches_official_paragraph": bool(quote_match and quote_match.get("ok")),
            "quote_match_mode": quote_match.get("mode") if quote_match else None,
            "requires_candidate_citation": True,
            "note": "This hint is not a formal node or edge; cite the original paragraph in candidate_graph.json.",
        }
        suggestions.append(suggestion)
        if not suggestion["quote_matches_official_paragraph"]:
            notes.append(
                {
                    "code": "upstream_hint_without_valid_quote",
                    "source_id": sid,
                    "paragraph_id": pid,
                    "adapter": adapter,
                    "pointer": pointer,
                }
            )
    return suggestions, notes


def consume_upstream(upstream_dir: Path, index: dict[str, Any]) -> dict[str, Any]:
    upstream_dir = Path(upstream_dir).resolve()
    consumed: list[dict[str, Any]] = []
    suggestions: list[dict[str, Any]] = []
    notes: list[dict[str, Any]] = []
    if not upstream_dir.is_dir():
        return {
            "schema": SCHEMA_HANDOFF,
            "generated_at": now_utc(),
            "mode": "chained",
            "consumed_files": [],
            "suggestions": [],
            "notes": [{"code": "upstream_directory_missing", "path": str(upstream_dir)}],
            "formal_effect": "none; hints only",
        }
    for path in sorted(upstream_dir.rglob("*.json")):
        if not path.is_file() or not relpath_inside(upstream_dir, path):
            continue
        try:
            document = read_json(path)
        except Exception as exc:  # noqa: BLE001 - record unreadable upstream
            notes.append({"code": "upstream_json_unreadable", "file": path.name, "detail": str(exc)})
            continue
        adapter = "r15-handoff/local-v0.1" if path.name == "r15-handoff.json" else "tolerant-recursive-v0.1"
        consumed.append(
            {
                "file": path.name,
                "sha256": sha256_file(path),
                "adapter": adapter,
                "schema_declared": document.get("schema") if isinstance(document, dict) else None,
            }
        )
        if path.name == "r15-handoff.json" and isinstance(document, dict):
            for raw in document.get("suggestions") or []:
                if not isinstance(raw, dict):
                    notes.append({"code": "handoff_suggestion_not_object"})
                    continue
                sid = raw.get("source_id")
                pid = raw.get("paragraph_id")
                para_map = {(p["source_id"], p["paragraph_id"]): p for p in index.get("paragraphs", [])}
                if (sid, pid) not in para_map:
                    notes.append({"code": "handoff_locator_not_in_input", "source_id": sid, "paragraph_id": pid})
                    continue
                quote = raw.get("quote")
                match = match_quote(quote, para_map[(sid, pid)]["raw_text"]) if isinstance(quote, str) else {"ok": False}
                if not match.get("ok"):
                    notes.append(
                        {
                            "code": "upstream_hint_without_valid_quote",
                            "source_id": sid,
                            "paragraph_id": pid,
                            "adapter": adapter,
                        }
                    )
                suggestions.append(
                    {
                        "origin": "chained_upstream",
                        "trust": "untrusted_hint",
                        "adapter": adapter,
                        "upstream_file": path.name,
                        "source_id": sid,
                        "paragraph_id": pid,
                        "label": raw.get("label"),
                        "node_type": raw.get("node_type"),
                        "quote_hint": short_quote(quote) if isinstance(quote, str) else None,
                        "quote_matches_official_paragraph": bool(match.get("ok")),
                        "quote_match_mode": match.get("mode"),
                        "requires_candidate_citation": True,
                    }
                )
            if document.get("suggestions"):
                continue
        found, found_notes = _collect_from_document(document, path, index, adapter)
        suggestions.extend(found)
        notes.extend(found_notes)

    deduped: list[dict[str, Any]] = []
    seen: set[str] = set()
    for suggestion in suggestions:
        key = "|".join(
            str(suggestion.get(k)) for k in ("source_id", "paragraph_id", "label", "node_type", "upstream_file")
        )
        if key in seen:
            continue
        seen.add(key)
        deduped.append(suggestion)
    return {
        "schema": SCHEMA_HANDOFF,
        "generated_at": now_utc(),
        "mode": "chained",
        "upstream_dir": str(upstream_dir),
        "consumed_files": consumed,
        "suggestions": deduped,
        "notes": notes,
        "formal_effect": "none; candidate hints only. Formal nodes/edges still require original-paragraph evidence.",
        "adapter_caveat": (
            "The tolerant adapter is not an official CanonicalDocument/v1 or StructuredNotes/v1 schema. "
            "It only mines untrusted locator+label hints."
        ),
    }


def write_upstream_suggestions(upstream_dir: Path, index: dict[str, Any], output_dir: Path) -> dict[str, Any]:
    payload = consume_upstream(upstream_dir, index)
    write_json_atomic(Path(output_dir) / "candidate_suggestions.json", payload)
    return payload
