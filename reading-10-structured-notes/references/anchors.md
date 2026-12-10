# Anchor format — (source_id, block_id, page, quote)

An anchor is what makes a note checkable. A note without a resolvable anchor is
a claim, not a note.

## Shape

```json
{"source_id": "P1", "block_id": "p0004-b002", "page": 4,
 "quote": "the exact sentence copied from the PDF"}
```

| part | source of truth |
|-|-|
| `source_id` | `output/blocks.json` → `documents[*].source_id` |
| `block_id` | `output/blocks.json` → `blocks[*].block_id` (`p####-b###`) |
| `page` | the physical page number where that block sits (1-based) |
| `quote` | verbatim slice of that block's `raw_text` |

## Granularity rule

Match the anchor to the claim:

- a **section-level** statement → quote the heading or topic sentence;
- a **numeric fact** → quote the sentence carrying the number, including units;
- a **method condition** → quote the sentence naming the condition;
- a **figure/table value** → quote the caption text that names it, and say
  `figure` / `table` in the claim statement.

Do not cite a whole page for a single number, and do not cite a lone keyword for
a whole claim.

## Page numbers

`page` is the **physical** 1-based page counter of the extracted document, not the
printed page number. If the PDF prints `S12`, record `page: 12` and mention
`printed page S12` inside the claim statement.

## When the quote cannot be found

If the block text came from a bad text layer or a scanned page with no text,
the quote may not ground. Then:

- record the item in `uncertainty` with `kind: "unverifiable_quote"` and the
  block/page you inspected;
- if OCR or rendering is available, re-read and try again;
- never paraphrase-and-pretend, and never drop the anchor silently.

## Verification

`python3 scripts/r10_pipeline.py check --input <input> --output <output>` re-opens
`blocks.json`, re-matches every `quote` against its block, and reports per
locator `exact` / `overlap` / `unmatched`. A locator is accepted when the quote
occurs in the block (`exact`) or overlaps it by ≥ 24 normalized characters
(`overlap`, e.g. a quote that straddles two blocks in the PDF). Anything else is
`unmatched` and forces `status: partial`.
