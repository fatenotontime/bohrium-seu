"""Regression test for the Reading 10 glyph-repair guardrail.

Keeps the high-signal property honest: documented font-glyph corruption must be
repaired (so correct quotes match), but genuine fabrication must still be
rejected. Run: python tests/test_glyph_guardrail.py
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import r10_common as m  # noqa: E402

# "(" was encoded as U+0132 (LATIN CAPITAL LIGATURE IJ) in this publisher's font.
CORRUPTED = "water (g" + chr(0x0132) + "r) = 2.0 for methanol and 1.7 for water)"
# Symbol font encodes "=" as private-use U+F03D; spaces are as in the PDF layer.
SYMBOL_CORRUPTED = "a " + chr(0xF03D) + " b"

MUST_MATCH = [
    "g(r) = 2.0 for methanol and 1.7 for water",                       # repaired quote
    "(g" + chr(0x0132) + "r) = 2.0 for methanol and 1.7 for water",    # raw corrupted as-is
]
MUST_REJECT = [
    "g(r) = 9.9 for methanol and 8.8 for water",                       # fabricated numbers
    "water is marginally weaker than methanol everywhere",             # fabricated wording
]


def main() -> int:
    failures = []
    for q in MUST_MATCH:
        if not m.quote_matches(q, CORRUPTED):
            failures.append(f"should MATCH but was rejected: {q!r}")
    for q in MUST_REJECT:
        if m.quote_matches(q, CORRUPTED):
            failures.append(f"should REJECT but matched: {q!r}")
    if not m.quote_matches("a = b", SYMBOL_CORRUPTED):
        failures.append("Symbol-font PUA U+F03D was not repaired to '='")
    if failures:
        print("FAIL")
        for f in failures:
            print("  -", f)
        return 1
    print(f"PASS: {len(MUST_MATCH)} repaired-match + {len(MUST_REJECT)} reject + 1 symbol-PUA checks")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
