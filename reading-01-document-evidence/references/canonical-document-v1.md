# CanonicalDocument/v1

Status: internal evidence contract for Reading 01 candidate v0.1. It is not a
platform tool request/response schema and it does not override any case's
original `output_contract`.

## Purpose

`CanonicalDocument/v1` is a downstream-consumable evidence package for Reading
10 and for explicit local chaining. It preserves:

- actual source file identity (`source.path`, `sha256`, byte count, page count);
- page geometry and layout decisions;
- every extracted block, its original text, and its page/bbox locator;
- block kind, disposition, reading order, section path, and continuation;
- OCR capability state and unreadable regions;
- file/character/reading-order reconciliation.

`native-extraction.json` holds the full span/line evidence. The canonical
document references spans by `span_ids` to keep the main artifact readable.

## Block

Required fields: `block_id`, `page`, `type`, `bbox`, `text`, `kind`,
`disposition`, `reading_order`, `locator`, `source_tool`, `schema_version`,
`extract_status`.

`bbox` is `[x0, y0, x1, y1]` in PDF points, top-left origin, or `null` when the
active extractor can only provide page-level text.

`kind` is a classification candidate. `table` and `formula` do not assert full
structure. `disposition = excluded_*` means the text is preserved but removed
from included body accounting and reading order.

## Reading order

`reading_order` is a flat list of included text block IDs after page-level
layout ordering. Excluded headers, footers, front matter, and non-text blocks
have `reading_order = null`.

`relations` records only explicit cross-column or cross-page continuation
signals. A relation must point to existing blocks.

## Entry modes

- `official`: default. The Skill reads the actual `/input/case.json` and
  `task.md`, discovers only declared materials (otherwise PDFs in `/input`),
  and never overwrites the input.
- `chained`: explicitly requested with `--mode chained --canonical <path>`.
  The supplied frozen canonical document is consumed and copied as output; the
  source PDF is not re-read or changed.

## Reconciliation fields

`reconciliation.text_preservation` must satisfy:

```text
source_text_chars == included + excluded_boilerplate + excluded_front_matter
                     + excluded_nontext + unreadable
unaccounted_chars == 0
```

`reconciliation.source_disposition` lists every file in `/input` with a
disposition. `development_context` is local-only metadata and is never copied
into a declared official contract field.
