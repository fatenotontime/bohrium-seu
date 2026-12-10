"""Deterministic helpers shared by the Reading 15 evidence pipeline.

This module deliberately contains no LLM calls and no network access.  It only
does text normalization, hashing, JSON IO and quote matching so that every
locator used later can be re-checked against the original paragraph text.
"""
from __future__ import annotations

import datetime as _dt
import hashlib
import json
import os
import re
import tempfile
import unicodedata
from pathlib import Path
from typing import Any

SCHEMA_INDEX = "r15-evidence-index/v0.1"
SCHEMA_CANDIDATES = "r15-candidate-graph/v0.1"
SCHEMA_VALIDATION = "r15-candidate-validation/v0.1"
SCHEMA_GRAPH = "r15-evidence-graph/v0.1"
SCHEMA_QUERIES = "r15-query-spec/v0.1"
SCHEMA_QUERY_RESULTS = "r15-query-results/v0.1"
SCHEMA_RESULT = "r15-result/v0.1"
SCHEMA_CHECK = "r15-final-check/v0.1"
SCHEMA_RUN = "r15-run-manifest/v0.1"
SCHEMA_HANDOFF = "r15-chained-handoff/v0.1"

QUOTE_MATCH_MODES = ("raw_exact", "normalized_exact", "casefold_exact")


class PipelineError(RuntimeError):
    """A deterministic, user-facing pipeline failure."""


def now_utc() -> str:
    return _dt.datetime.now(_dt.timezone.utc).isoformat()


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha256_text(text: str) -> str:
    return sha256_bytes(text.encode("utf-8"))


def sha256_file(path: Path) -> str:
    return sha256_bytes(Path(path).read_bytes())


def canonical_json(value: Any) -> str:
    """Stable JSON used for signatures, never for presentation."""
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def signature(value: Any) -> str:
    return sha256_text(canonical_json(value))


def read_json(path: Path) -> Any:
    try:
        return json.loads(Path(path).read_text(encoding="utf-8"))
    except FileNotFoundError as exc:
        raise PipelineError(f"missing JSON file: {path}") from exc
    except json.JSONDecodeError as exc:
        raise PipelineError(f"invalid JSON in {path}: {exc}") from exc


def write_json_atomic(path: Path, value: Any) -> None:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=path.name + ".", suffix=".tmp", dir=str(path.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as handle:
            json.dump(value, handle, ensure_ascii=False, indent=2)
            handle.write("\n")
        os.replace(tmp_name, path)
    finally:
        if os.path.exists(tmp_name):
            os.unlink(tmp_name)


# Guardrail (glyph corruption), docs: ../../references/glyph-repair.md
# Some embedded fonts map ASCII punctuation onto Latin-Extended/private-use code
# points, so the paragraph text layer reads "(g(r)" as "\u0132g\u0132r". Repair
# documented mappings before NFKC so verbatim quotes that a reader would copy
# from the article are not rejected as fabrication.
FONT_GLYPH_REPAIRS = {
    "\u0132": "(",  # RSC CrystEngComm encodes "(" as LATIN CAPITAL LIGATURE IJ
    "\u0133": " ",
}
_SYMBOL_PUA_LO = 0xF020
_SYMBOL_PUA_HI = 0xF07E


def _repair_font_glyphs(value: str) -> str:
    for src_ch, dst in FONT_GLYPH_REPAIRS.items():
        value = value.replace(src_ch, dst)
    return "".join(
        chr(ord(ch) - 0xF000) if _SYMBOL_PUA_LO <= ord(ch) <= _SYMBOL_PUA_HI else ch
        for ch in value
    )


_WS_RE = re.compile(r"\s+")
_ZERO_WIDTH_RE = re.compile("[\u200b\u200c\u200d\ufeff]")


def normalize_text(text: str) -> str:
    """Normalize for matching while leaving the original text untouched.

    NFKC folds compatibility forms; whitespace (including NBSP, thin spaces and
    newlines) is collapsed to one ASCII space and trimmed.  Zero-width
    characters are removed.  The normalized form is only a matching aid and is
    always stored next to the raw paragraph text.
    """
    if not isinstance(text, str):
        return ""
    text = _repair_font_glyphs(text)
    text = unicodedata.normalize("NFKC", text)
    text = _ZERO_WIDTH_RE.sub("", text)
    text = text.replace("\u00a0", " ").replace("\u2009", " ").replace("\u202f", " ")
    return _WS_RE.sub(" ", text).strip()


def casefold_text(text: str) -> str:
    return normalize_text(text).casefold()


def short_quote(text: str, limit: int = 240) -> str:
    text = normalize_text(text)
    if len(text) <= limit:
        return text
    return text[: limit - 1].rstrip() + "…"


def match_quote(quote: str, paragraph_raw: str) -> dict[str, Any]:
    """Return the strongest deterministic match between a quote and a paragraph.

    ``ok`` is true only when the quote occurs verbatim after the recorded
    normalization step.  The mode tells the reviewer exactly how strict the
    match was, so a normalized match is never presented as a raw one.
    """
    if not isinstance(quote, str) or not quote.strip():
        return {"ok": False, "mode": None, "raw_quote": quote or "", "normalized_quote": ""}
    raw_quote = quote
    if quote in paragraph_raw:
        return {
            "ok": True,
            "mode": "raw_exact",
            "raw_quote": raw_quote,
            "normalized_quote": normalize_text(quote),
            "char_span": [paragraph_raw.index(quote), paragraph_raw.index(quote) + len(quote)],
        }
    nq = normalize_text(quote)
    np = normalize_text(paragraph_raw)
    if nq and nq in np:
        return {
            "ok": True,
            "mode": "normalized_exact",
            "raw_quote": raw_quote,
            "normalized_quote": nq,
            "normalized_span": [np.index(nq), np.index(nq) + len(nq)],
        }
    cq = casefold_text(quote)
    cp = casefold_text(paragraph_raw)
    if cq and cq in cp:
        return {
            "ok": True,
            "mode": "casefold_exact",
            "raw_quote": raw_quote,
            "normalized_quote": nq,
            "casefold_span": [cp.index(cq), cp.index(cq) + len(cq)],
        }
    return {
        "ok": False,
        "mode": None,
        "raw_quote": raw_quote,
        "normalized_quote": nq,
        "reason": "quote_not_found_after_raw_normalized_casefold",
    }


def safe_segment(value: str, fallback: str = "x") -> str:
    value = re.sub(r"[^A-Za-z0-9_.-]+", "-", str(value)).strip("-._")
    return value[:80] or fallback


def dedupe_preserving_order(items: list[Any]) -> list[Any]:
    seen: set[str] = set()
    out: list[Any] = []
    for item in items:
        key = canonical_json(item)
        if key in seen:
            continue
        seen.add(key)
        out.append(item)
    return out


def ensure_list(value: Any) -> list[Any]:
    if value is None:
        return []
    if isinstance(value, list):
        return value
    return [value]


def as_str_list(value: Any) -> list[str]:
    return [str(item) for item in ensure_list(value) if str(item).strip()]


def require(condition: bool, message: str) -> None:
    if not condition:
        raise PipelineError(message)


def relpath_inside(base: Path, candidate: Path) -> bool:
    try:
        Path(candidate).resolve().relative_to(Path(base).resolve())
        return True
    except ValueError:
        return False
