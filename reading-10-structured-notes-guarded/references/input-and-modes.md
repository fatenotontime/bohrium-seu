# Input modes and evidence locators

## Mode selection

| Mode | When | Behaviour |
|---|---|---|
| `official` | default for a benchmark case | Only the case's declared input is used. Extra files are listed in `change_records` and never override the declared material. |
| `chained` | caller explicitly supplies a frozen `CanonicalDocument/v1` | Frozen upstream is consumed first. Missing, invalid or hash-mismatched upstream falls back to native extraction and records why. |

The source id comes from `source-provenance.json` (`source_id`) when present. If several
supported files exist and none matches the source id, official mode refuses with
`ambiguous_official_input` instead of picking one silently.

## Adapters and status

| Kind | Status | Page locator | Notes |
|---|---|---|---|
| PDF | `ok` / `failed` | integer page | PyMuPDF text layer; column-aware block order; heading candidates from font size, bold font names and known section names; repeated headers/footers filtered. |
| plain text/Markdown | `ok` | `null` | Paragraph blocks and markdown/numbered heading heuristics. |
| JATS XML | `ok` | `null` | `<sec>/<title>/<p>`; abstract handled separately; tables/figures not reconstructed. |
| other extension | `unsupported` | none | Explicitly recorded; result status becomes `unable_to_determine`. |

Extraction status is separate from processing status: an unreadable or unsupported input is not
a model failure. `failed` means the adapter raised an error; `unsupported` means no adapter
applies. Neither state may be filled with invented text.

## Locator rules

- PDF: `source_id + page + block_id + quote`.
- text/JATS: `source_id + block_id + quote`, `page` must be `null`.
- `quote` is 8–400 normalized characters, verbatim from the block.
- The gate checks block existence, page equality/range and quote match independently.
- A locator may add `section_id`; if it disagrees with the canonical block assignment the gate
  reports it as `info`, not a hard failure, because a quote can legitimately be reused by a
  neighbouring section note.

## Determinism

Block and section IDs are content-derived (`blk-`, `sec-`) and reproducible for the same input
and extractor version. Note/claim/knowledge-item IDs derive from section/content (`nte-`, `clm-`,
`ki-`). Re-running on identical input must yield identical IDs; the gate recomputes them.

## Layout limits (v0.1)

Headings are heuristic. Multi-column figures, full-width mid-page elements, tables, formulas and
figure captions may disturb reading order. The extractor records warnings; the gate does not
pretend these are reconstructed. Prefer explicit honest notes over invented structure.
