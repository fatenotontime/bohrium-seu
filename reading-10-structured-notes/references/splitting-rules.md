# Section splitting and block indexing

## Blocks (deterministic, done by the script)

`index` splits each physical page on blank lines into ordered blocks
(`block_id = p####-b###`) and stores raw + normalized text. That step is
mechanical and never guesses.

## Sections (the model's job, aligned to the paper)

Do **not** impose a generic template. Recover the paper's own structure:

1. **Find headings.** Look for the source's own headings (`1 Introduction`,
   `Materials and Methods`, `Results`, `Discussion`, `Conclusion`, `References`,
   figure/table captions, supplementary markers). Keep them in source order.
2. **Number them 1..N** as they appear, including back matter (References,
   Acknowledgements, Supplementary). Record `order`.
3. **One `section_notes` entry per heading.** For each, fill only the fields the
   section actually contains (a Methods section has `method`, a Results section
   has `results`, etc.). Leave inapplicable fields `null` — do not force every
   section into purpose/method/results/conclusion.
4. **Preserve the connecting argument** in `links_to` (e.g. Results → the
   Discussion that interprets it). This is the "对得上" requirement.
5. **Sections without a printed heading.** If the source flows without headings,
   segment by topic and give each a descriptive `heading` prefixed with
   `inferred:` so the inference is visible.

## Atomic claims and numeric facts

Inside a section, split prose into independently checkable claims
(`atomic_claims[]`). A claim is atomic when it has one subject, one predicate and
one scope. Attach:

- `polarity`: `supports` / `refutes` / `neutral` / `unclear`;
- `evidence`: the anchor(s) that carry it;
- `numeric_facts[]`: each `{value, unit, comparator, conditions, evidence[]}` for
  measured or reported numbers.

## Known-hard inputs (say what you did)

| situation | handling |
|-|-|
| scanned / no text layer | `index` marks the doc `no_text_layer`; use OCR tooling if present, else record `kind: "needs_ocr"` in `uncertainty` and keep the doc `partial` |
| two-column disorder | blocks may interleave columns; if a block mixes columns, split the note by reading order and note `kind: "column_order_risk"` |
| encrypted / permission-limited | extractor fails → `documents[*].status = unreadable`, `uncertainty.kind = "unreadable_source"` |
| oversized document | index all pages first (cheap); summarize each section once; never re-read |
| non-Chinese paper | notes are written in the case's language; quotes stay in the **original** language verbatim |
| missing figures/tables | note the absence in the claim (`figure X not present in extraction`) rather than inventing values |

Never fabricate a heading, a number, or a condition. When the source is silent,
the correct note is an `uncertainty` entry.
