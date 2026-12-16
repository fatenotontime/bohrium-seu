---
name: reading-01-document-evidence
description: Diagnose and extract page/bbox-located evidence from an actual PDF case for Reading 01. Use when /input/case.json and task.md require structured document blocks, logical layout, reading order, source reconciliation, and honest OCR capability routing.
---

## Environment requirements

- Python 3.13. No package is mandatory: PyMuPDF is preferred, then pdfplumber, then a
  `pdftotext` binary. PyYAML is only read when an OCR resource manifest exists.
- Missing PyMuPDF/pdfplumber moves extraction to the next backend and is recorded in
  `document-diagnostics.json`; a page-only fallback is `partial`, never `success`.
- `python -m pip install -r requirements.txt` installs the preferred set.
- `python scripts/self_check.py --input <case>/input --output <output>` reports the interpreter,
  the extraction backend that will actually be used, and reruns the deterministic validator.

# Reading 01: document evidence with native extraction

This Skill turns an actual PDF case input into a **CanonicalDocument-like evidence package**. It diagnoses the real document and tools first, extracts native text spans/lines/blocks, assigns page and bbox locations, builds a logical layout and reading order, records continuation relations, and reconciles every source character and input file. It does **not** invent OCR text, table cells, formulas, or official case fields.

## Non-negotiable rules

1. Read the actual `case.json` and `task.md`. Keep every declared `output_contract` key and the actual `case_id` in `result.json`.
2. Use the actual input PDF. Do not use a local benchmark label, source-provenance field, or parent-project document as an official case field.
3. Write an honest partial `result.json` early, then improve it. Never leave only an initial placeholder.
4. OCR is on-demand only. If the runtime does not publish an actual OCR `tool_calling` schema and you cannot verify the call, keep the unreadable region and report `not_needed`, `unavailable`, `unconfirmed`, `failed`, or `partial`. Never guess parameters and never synthesize OCR text.
5. Preserve excluded text. Headers, footers, affiliations, and publication metadata are excluded from body reading order but remain in the canonical document and reconciliation accounting.
6. The deterministic validator proves contract and accounting properties. It does not prove scientific or semantic truth.

## Quick start

Run from this Skill's directory (the installed Skill root):

```bash
python scripts/r01_cli.py run --input /input --output /app/output
```

If `python` is not available in the pinned image, use the actual available interpreter (for example `python3`) after checking it. Do not install or assume packages that are not present.

The script writes staged artifacts immediately:

```text
/app/output/
  result.json                  # contract-shaped result, never a fabricated success
  canonical-document.json      # CanonicalDocument/v1 evidence package
  native-extraction.json       # full native spans/lines/blocks and tool provenance
  document-diagnostics.json    # actual PDF/tool diagnosis
  reconciliation.json          # file, character, reading-order and OCR accounting
  reading-order.json           # per-page order and section paths
  ocr-plan.json                # neutral internal request; NOT a platform schema
  case-context.json            # actual case/task/contract echo
  change-records.json          # actual processing and fallback records
  validation.json              # deterministic validator report
```

## What the extractor records

Every block keeps:

- `block_id`, `page`, `bbox` in PDF points with top-left origin, and a `locator`.
- Original `text` (never normalized in place), plus `char_count`, `line_count`, `span_count`.
- Native `span_ids`; full span font/size/flags/bbox evidence is in `native-extraction.json`.
- `kind`: title, author, abstract, section_heading, body, caption, table, formula, reference, header, footer, affiliation, metadata, figure, unreadable_region, unknown.
- `disposition`: included, excluded_boilerplate, excluded_front_matter, excluded_nontext, unreadable.
- `reading_order`, `reading_zone`, `section_path`, and continuation links.
- `source_tool`, internal `schema_version`, `extract_status`, `locator_quality`, and classification confidence/signals.

Table and formula kinds are **candidates**. Raw text is preserved; cell structure and mathematical structure are not asserted.

## Reading order and layout

The deterministic layout pass:

- detects repeated running headers/footers and page numbers;
- excludes page-1 publication metadata and affiliations with explicit signals;
- estimates body font size and detects title/authors/abstract/headings/captions/references;
- detects one- versus two-column pages from block geometry and a gutter;
- orders pages by horizontal bands separated by full-width blocks, then left column before right column;
- marks cross-column and cross-page continuation only on explicit textual signals (hyphen, missing terminal punctuation, lowercase continuation);
- leaves low-confidence column/order decisions visible in `layout_confidence` and `layout_signals`.

## OCR policy

`scripts/r01_ocr.py` looks for an actual resource manifest (`environment/resources.yaml`, `resources.yaml`, `/app/environment/resources.yaml`, or `R01_RESOURCES_YAML`). It records what was found. A locally discoverable `tesseract` binary is **not** evidence of a platform OCR tool or schema.

- If no OCR is needed: `ocr.status = not_needed`.
- If OCR is needed but no verified schema exists: `ocr.status = unavailable` or `unconfirmed`, `ocr.performed = false`, and the page/image remains an `unreadable_region`.
- `ocr-plan.json` is an internal neutral description. It is not a request payload for an external tool.
- No v0.1 adapter calls an external OCR tool. If the runtime supplies an actual schema, read it first, implement a reviewed adapter, and preserve the actual response provenance. Do not use conceptual fields from this Skill as platform parameters.

## Validate deterministically

```bash
python scripts/r01_cli.py validate --input /input --output /app/output
```

The validator checks at least:

- `result.json` parses, `case_id` matches, and every declared contract key exists;
- `status`, `sources`, `uncertainty`, and `change_records` have the declared shape;
- every block has a valid page and bbox inside the actual page range;
- reading order is a permutation of included text blocks;
- all input files and all source characters have an explicit disposition;
- `source_text_chars == included + excluded + unreadable` and `unaccounted == 0`;
- canonical block text equals native extraction text;
- continuation relations point to real blocks;
- OCR is not claimed without actual tool evidence;
- artifacts listed in the result reopen as JSON/JSONL/text.

A failed check is a real failure. Do not edit the validator to make it pass; fix the extraction or report an honest `partial`/`failed` state.

## Chained mode (explicit only)

For later Reading 10 consumption, a frozen `CanonicalDocument/v1` can be consumed explicitly:

```bash
python scripts/r01_cli.py run \
  --input /input --output /app/output \
  --mode chained --canonical /path/to/frozen/canonical-document.json
```

Chained mode does not re-extract or overwrite the official input. Official mode is the default and never consumes upstream documents unless this mode is explicitly requested.

## Failure handling

| Actual state | Result |
|---|---|
| Valid PDF with native text on every page | `success` |
| Some pages/blocks unreadable, fallback used, or OCR needed but not performed | `partial` plus explicit `uncertainty` |
| Empty file, bad PDF magic, encrypted/undecodable PDF, no usable native text | `failed`, with a canonical shell and no invented text |
| No identifiable material or contract | `unable_to_determine` |

`status = success` requires no unreadable regions, no OCR need, and a passing reconciliation. Excluded headers/footers do not count as text loss because their text remains in the canonical document.

## Resource layout

```text
SKILL.md
scripts/r01_cli.py           # command entry point
scripts/r01_contract.py      # case/task and output_contract handling
scripts/r01_diagnose.py      # actual PDF/tool diagnosis
scripts/r01_extract.py       # native span/line/block extraction and fallbacks
scripts/r01_layout.py        # layout, classification, reading order, relations
scripts/r01_reconcile.py     # file/character/OCR accounting
scripts/r01_validate.py      # deterministic gate
scripts/r01_ocr.py           # capability gate; never guesses
scripts/r01_common.py        # standard-library helpers
schemas/canonical-document.schema.json
references/canonical-document-v1.md
references/validation-rules.md
references/ocr-capability.md
examples/minimal-case.json    # schema-shaped illustration only; not a case answer
```

## Known limits in this candidate

- Native extraction depends on what the runtime actually provides. PyMuPDF is preferred, then pdfplumber, then pdftotext. A page-only fallback has page-only locators and is reported as partial.
- Reading order and block kinds are deterministic candidates, not human-verified ground truth.
- Tables are not reconstructed into cells; formulas are not converted to MathML/LaTeX.
- OCR is not invoked in v0.1 without an actual platform schema and adapter.
- The validator does not score semantic quality, and no official benchmark score is claimed.

## Guardrail notes (high-signal checks)

- **Whitespace-only text blocks** are classified `excluded_nontext` with signal `whitespace_only_text`, not `included`. They stay in the document and in reconciliation, but no longer fail the run. `included_text_not_empty` is a *warning*, not a hard failure, because its characters are still accounted for by `text_not_silently_lost`. This removes a false negative where one stray blank span failed a whole document whose 120+ real blocks were valid.
- Character accounting (`source = included + excluded + unreadable`, `unaccounted == 0`) remains the primary loss gate; a real loss still fails.
