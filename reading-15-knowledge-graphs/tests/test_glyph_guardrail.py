"""Regression test for the R15 glyph-repair guardrail (high-signal property).

Keeps the guarantee honest: documented font-glyph corruption must be repaired
(so a correct quote matches), but genuine fabrication must still be rejected.
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import r15_common as m  # noqa: E402

# "(" was encoded as U+0132 (LATIN CAPITAL LIGATURE IJ) in this publisher's font.
CORRUPTED = "water (g" + chr(0x0132) + "r) = 2.0 for methanol and 1.7 for water)"
# Symbol font encodes "=" as private-use U+F03D; spaces are as in the PDF layer.
SYMBOL_CORRUPTED = "a " + chr(0xF03D) + " b"
REJECT = "g(r) = 9.9 for methanol and 8.8 for water"


def main() -> int:
    ok = True
    if not m.match_quote("g(r) = 2.0 for methanol and 1.7 for water", CORRUPTED)["ok"]:
        print("FAIL: correct repaired quote was rejected"); ok = False
    if not m.match_quote("(g" + chr(0x0132) + "r) = 2.0 for methanol and 1.7 for water", CORRUPTED)["ok"]:
        print("FAIL: raw corrupted quote was rejected"); ok = False
    if m.match_quote(REJECT, CORRUPTED)["ok"]:
        print("FAIL: fabricated numbers were accepted"); ok = False
    if not m.match_quote("a = b", SYMBOL_CORRUPTED)["ok"]:
        print("FAIL: Symbol-font PUA U+F03D not repaired"); ok = False
    print("PASS" if ok else "FAILED")
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
