# Glyph repair: matching quotes against a corrupted PDF text layer

## The problem

Some publisher PDFs embed fonts whose glyph table maps ordinary ASCII
punctuation to unrelated code points. The PDF *text layer* then reads text that
no human sees in the rendered article. Real examples found in the 2026-12-09
bare-model control run:

| Rendered article shows | PDF text layer reads | Code point |
|---|---|---|
| `(g(r) = 2.0 …` | `ĲgĲrĲ = 2.0 …` | `(` → U+0132 LATIN CAPITAL LIGATURE IJ |
| `a = b − c` | `a  b  c` | Symbol-font private-use U+F03D / U+F02D |

A verbatim-quote gate that does a raw substring test will therefore **reject a
correct quote as fabrication** whenever the model (rightly) writes what the
article shows. In the control run this made a correct extraction look like it
had a 11.5% fabrication rate; after glyph repair the true fabrication rate was
~0.

## The repair

`normalize_text` (in `r10_common.py`, `r15_common.py`) now calls
`_repair_font_glyphs` **before** NFKC:

1. `FONT_GLYPH_REPAIRS`: documented Latin-Extended → ASCII punctuation
   substitutions (`Ĳ`→`(`, `ĳ`→` `).
2. Symbol-font private-use block: code points U+F020..U+F07E map to ASCII
   U+0020..U+007E by subtracting `0xF000`.

The repair is **matching-only**: the raw text is always stored unchanged
alongside the normalized form, and the original bytes remain in
`native-extraction.json` / the paragraph record. The repair never rewrites the
evidence; it only decides whether a quote matches.

## Why this is high-signal

- It only *adds* matches for strings a reader would genuinely copy from the
  article, so it does not mask invented quotes.
- It is deterministic, offline and reversible.
- It is scoped to code points that have no legitimate use as body text.

## When to extend it

If a new PDF family corrupts other characters, add the mapping to
`FONT_GLYPH_REPAIRS` with a comment naming the journal/font, and add a
regression case. Do **not** broaden it into fuzzy matching: a repaired quote
must still be an exact match after this documented normalization, otherwise the
gate's signal collapses.
