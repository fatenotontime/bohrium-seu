"""Deterministic shared helpers for the Reading 10 Skill (StructuredNotes/v1).

No model calls and no network. Everything here is reproducible from the extracted
CanonicalDocument/v1 plus the agent-authored semantics file. The module is intentionally
self-contained so the Skill folder can be loaded on its own.
"""
from __future__ import annotations

import hashlib
import json
import re
import unicodedata
from pathlib import Path

SCHEMA = "StructuredNotes/v1"
SCHEMA_VERSION = "1.0.0"
CANONICAL_SCHEMA = "CanonicalDocument/v1"
CANONICAL_SCHEMA_VERSION = "1.0.0"

FIELD_NAMES = [
    "research_question",
    "data_materials",
    "methods_conditions",
    "findings",
    "conclusions",
    "author_stated_limitations",
    "design_bounds",
    "not_reported",
]

FIELD_STATUS = [
    "reported",
    "partially_reported",
    "not_reported",
    "unable_to_verify",
    "not_applicable",
    "extraction_failed",
]
CLAIM_TYPES = [
    "author_stated",
    "author_reported_result",
    "literature_reported",
    "agent_synthesis",
    "agent_inference",
]
SUPPORT_STATUS = [
    "supported",
    "partially_supported",
    "conflicted",
    "not_reported",
    "unverifiable",
    "extraction_failed",
]
KI_TYPES = ["finding", "method", "condition", "limitation", "definition", "open_question"]
NOTE_STATUS = ["noted", "excluded", "pending", "unavailable"]
INPUT_KINDS = ["pdf", "text", "jats", "unsupported"]

# Level-1 sections that are supporting/back matter, not argument chapters. They may be
# explicitly excluded instead of noted.
BACK_MATTER_KEYS = [
    "references",
    "reference",
    "bibliography",
    "acknowledgements",
    "acknowledgments",
    "acknowledgement",
    "acknowledgment",
    "author contributions",
    "authors",
    "author information",
    "conflicts of interest",
    "conflict of interest",
    "competing interests",
    "data availability",
    "associated content",
    "supporting information",
    "supplementary information",
    "funding",
    "notes",
    "author information",
]

TOP_SECTION_NAMES = [
    "abstract",
    "introduction",
    "background",
    "methods",
    "method",
    "materials and methods",
    "experimental",
    "experimental section",
    "results",
    "results and discussion",
    "discussion",
    "conclusions",
    "conclusion",
    "conclusions and outlook",
    "outlook",
    "references",
    "associated content",
    "author information",
    "acknowledgments",
    "acknowledgements",
]

LIGATURES = {
    "\ufb00": "ff",
    "\ufb01": "fi",
    "\ufb02": "fl",
    "\ufb03": "ffi",
    "\ufb04": "ffl",
    "\ufb05": "st",
    "\ufb06": "st",
}
DASHES = {
    "\u2010": "-",
    "\u2011": "-",
    "\u2012": "-",
    "\u2013": "-",
    "\u2014": "-",
    "\u2015": "-",
    "\u2212": "-",
    "\u2043": "-",
    "\u00ad": "",
}
QUOTES = {
    "\u2018": "'",
    "\u2019": "'",
    "\u201a": "'",
    "\u201b": "'",
    "\u201c": '"',
    "\u201d": '"',
    "\u201e": '"',
    "\u00ab": '"',
    "\u00bb": '"',
    "\u2032": "'",
    "\u2033": '"',
}
# Some PDF text layers encode ligatures as private-use glyphs (seen in RSC PDFs).
PUA_GLYPHS = {
    "": "fi",
    "": "fl",
    "": "ft",
}

# Guardrail (glyph corruption). Some embedded fonts map ordinary ASCII
# punctuation onto Latin-Extended or private-use code points, so the PDF *text
# layer* reads e.g. "the (g(r) peak" as "the \u0132g\u0132r\u0132 peak". Those
# bytes are not the author's words. Repair them with a documented mapping so a
# verbatim-quote gate matches what a human reading the article sees, instead of
# rejecting a correct quote as fabrication (failure found in the 2026-12-09
# bare-model control run). See references/glyph-repair.md.
FONT_GLYPH_REPAIRS = {
    "\u0132": "(",  # RSC CrystEngComm encodes "(" as LATIN CAPITAL LIGATURE IJ
    "\u0133": " ",  # its lowercase sibling
}
_SYMBOL_PUA_LO = 0xF020  # Symbol-font private-use block U+F020..U+F07E
_SYMBOL_PUA_HI = 0xF07E  # maps to ASCII U+0020..U+007E by subtracting 0xF000


def _repair_font_glyphs(value: str) -> str:
    for src_ch, dst in FONT_GLYPH_REPAIRS.items():
        value = value.replace(src_ch, dst)
    return "".join(
        chr(ord(ch) - 0xF000) if _SYMBOL_PUA_LO <= ord(ch) <= _SYMBOL_PUA_HI else ch
        for ch in value
    )


SPACES = {
    "\u00a0": " ",
    "\u2002": " ",
    "\u2003": " ",
    "\u2009": " ",
    "\u200a": " ",
    "\u202f": " ",
    "\u2060": "",
    "\u200b": "",
    "\u200c": "",
    "\u200d": "",
    "\ufeff": "",
}
APPROX_RE = re.compile(
    r"(?:\bapprox(?:\.|imately)?\b|\babout\b|\baround\b|\bestimated?\b|\broughly\b|\bnearly\b|"
    r"\bcirca\b|\bca\.\b|~|\u223c|\bon the order of\b)",
    re.IGNORECASE,
)
NUMBER_RE = re.compile(r"(?<![A-Za-z\d])-?\d+(?:[.,]\d+)?")
BOLD_FONT_RE = re.compile(r"(semi|bold|smbd|black|heavy|subhead|\.B(?:\+|$)|-B(?:\+|$))", re.IGNORECASE)
CAPTION_RE = re.compile(r"^(table|figure|fig\.?|scheme|chart|equation|eq\.?)\s*\d", re.IGNORECASE)
FURNITURE_RE = re.compile(
    r"^("
    r"chemical science|edge article|"
    r"acs physical chemistry au.*|pubs\.acs\.org.*|"
    r"access metrics.*|article recommendations.*|cite this.*|"
    r"published on .*|licensed under .*|received:.*|accepted:.*|"
    r"©.*|copyright.*|this journal is ©.*|"
    r"view article online|view journal|download.*|"
    r"supporting information|associated content"
    r")$",
    re.IGNORECASE,
)
MARKER_RE = re.compile(r"^[\s\u25a0\u25aa\u2022\u00b7\u25cf\u25e6\u2023\u2043\-–—]+")
NUMBERING_RE = re.compile(r"^(\d+(?:\.\d+)*)[.)]?\s+")


def stable_id(prefix: str, *parts: str) -> str:
    digest = hashlib.sha256("\x1f".join(parts).encode("utf-8")).hexdigest()
    return f"{prefix}-{digest[:12]}"


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with Path(path).open("rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def normalize_text(text: str) -> str:
    """Documented normalization used for quote/field/number matching."""
    if text is None:
        return ""
    value = str(text)
    value = _repair_font_glyphs(value)
    for src, dst in PUA_GLYPHS.items():
        value = value.replace(src, dst)
    value = unicodedata.normalize("NFKC", value)
    for src, dst in LIGATURES.items():
        value = value.replace(src, dst)
    for src, dst in DASHES.items():
        value = value.replace(src, dst)
    for src, dst in QUOTES.items():
        value = value.replace(src, dst)
    for src, dst in SPACES.items():
        value = value.replace(src, dst)
    value = value.replace("\n", " ").replace("\r", " ").replace("\t", " ")
    value = re.sub(r"\s+", " ", value)
    return value.strip()


def normalize_dehyphenated(text: str) -> str:
    value = normalize_text(text)
    value = re.sub(r"-\s+", "", value)
    value = value.replace(" ", "")
    return value


def quote_matches(quote: str, block_text: str) -> bool:
    q = normalize_text(quote)
    b = normalize_text(block_text)
    if not q or not b:
        return False
    if q in b:
        return True
    return normalize_dehyphenated(q) in normalize_dehyphenated(b)


def numeric_tokens(value: str):
    out = []
    for match in NUMBER_RE.finditer(normalize_text(value)):
        token = match.group(0).replace(",", ".")
        if token not in out:
            out.append(token)
    return out


def has_approx_marker(text: str) -> bool:
    return bool(APPROX_RE.search(normalize_text(text)))


def is_bold_font(font_name: str) -> bool:
    return bool(BOLD_FONT_RE.search(font_name or ""))


def clean_heading_text(text: str) -> str:
    value = normalize_text(text)
    value = MARKER_RE.sub("", value)
    value = NUMBERING_RE.sub("", value)
    value = re.sub(r"\s+", " ", value).strip()
    return value


def title_key(title: str) -> str:
    value = clean_heading_text(title).lower()
    value = re.sub(r"[^a-z ]+", "", value)
    return re.sub(r"\s+", " ", value).strip()


def is_back_matter(title: str) -> bool:
    key = title_key(title)
    for candidate in BACK_MATTER_KEYS:
        ckey = title_key(candidate)
        if key == ckey or (len(ckey.split()) >= 1 and key.startswith(ckey)):
            return True
    return False


def is_known_top_section(title: str) -> bool:
    key = title_key(title)
    return key in {title_key(x) for x in TOP_SECTION_NAMES}


def load_json(path: Path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def atomic_write_json(path: Path, value) -> None:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(value, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(path)


def build_block_index(canonical: dict) -> dict:
    index = {}
    for page in canonical.get("pages", []):
        for block in page.get("blocks", []):
            index[block["block_id"]] = {
                "block_id": block["block_id"],
                "page": page.get("page"),
                "text": block.get("text", ""),
                "section_id": block.get("section_id"),
                "synthetic_page": bool(page.get("synthetic")),
            }
    return index


def page_bounds(canonical: dict):
    pages = [p.get("page") for p in canonical.get("pages", []) if isinstance(p.get("page"), int)]
    if not pages:
        return (None, None)
    return (min(pages), max(pages))
