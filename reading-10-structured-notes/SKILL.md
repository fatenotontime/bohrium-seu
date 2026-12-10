---
name: reading-10-structured-notes
description: Turn a research paper (or a small set of papers) into structured, section-aligned reading notes where every key claim, number and condition is anchored to a verbatim quote at a specific (source_id, block_id, page) location. Use when a task asks for paper summaries, structured notes, paper cards, section-by-section summaries, knowledge extraction, or evidence-linked reading of a PDF/text paper. Produces output/result.json that preserves the case's real output_contract.
---

# Reading 10 — section-aligned structured notes with anchored evidence

This Skill converts a provided paper into **structured notes**:

- **对得上 (aligned):** the note skeleton follows the paper's *own* sections and
  argument order, not a generic summary template.
- **留得住 (retained):** research question, data, method conditions, findings and
  limitations are all recorded — including the preconditions a conclusion needs.
- **找得回 (retrievable):** every key note points back to a specific section,
  page, block and a verbatim quote.
- **用得上 (reusable):** notes are field-structured, searchable and comparable.

## When to use / not use

- Use for: summarizing, carding, section-summarizing or extracting knowledge from
  a real paper; producing evidence-linked notes.
- Not for: writing new prose, translation-only tasks, or tasks whose deliverable
  is an essay rather than notes. (A note task may *include* a translation field;
  it does not replace this workflow.)

## Environment

- Python 3.8+ **standard library only**; no third-party dependencies, no network,
  no model calls inside the scripts.
- PDF text is read through whichever backend is present (pypdf, pymupdf, or
  `pdftotext`), with a sibling `.txt` fallback. The backend actually used is
  recorded per document. If none works the document is marked honestly.

## Non-negotiable rules

1. **Raw input is ground truth.** Read `input/case.json`, `input/task.md` and the
   material files they name. Never assume content from a filename or a label.
2. **Preserve the contract.** Copy every key in the case's real `output_contract`
   and the exact `case_id`. Do not invent contract keys.
3. **No unanchored claims.** Every key note carries an anchor
   `{source_id, block_id, page, quote}` whose quote is a verbatim slice of that
   block. If it cannot be grounded, it goes to `uncertainty`.
4. **Sections follow the paper.** Do not impose a fixed template on the section
   list; mirror the source's headings/order.
5. **Conditions are part of the finding.** A number without its condition (units,
   comparator, model, temperature, dose) is not a finding.
6. **Honest status.** `success` / `partial` / `blocked` are *derived* by the
   checker, not declared.
7. **Finish fast.** One extraction pass, at most one repair pass, then run the
   deterministic check. Do not re-plan after it passes.

## Workflow

Paths assume `scripts/` is this Skill's folder and the case lives at `input/`
with a writable `output/`.

### 1. Index the source (write an early honest partial)

```bash
python3 scripts/r10_pipeline.py index --input input --output output
```

Writes `output/blocks.json` (deterministic block index: per-document metadata,
page/block ids, raw + normalized text, hashes, warnings) and an early
`output/result.json` with `status: partial` so an interruption still leaves an
honest deliverable. **Read `blocks.json`** — it is the only source of valid
`source_id`, `block_id` and `page` values. Confirm each document's `status`
(`ok` / `no_text_layer` / `unreadable`) and the `checks.warnings`.

### 2. Author the notes

Write **`output/structured-notes.json`** using `references/templates/structured-notes.template.json`
and the field dictionary in `references/field-dictionary.md`. Read the actual
block text in `blocks.json`; do not read the notes off filenames.

- `paper_card` — one card per document (question, data, methods+conditions,
  findings, limitations, conclusion, abbreviations).
- `section_notes` — one entry per **original** section, in order; fill only the
  fields a section actually has.
- `knowledge_items` — searchable `concept` / `variable` / `method` / `result` /
  `material` entries with aliases.
- `uncertainty` — every not-reported / ambiguous / conflicting / unverifiable item.

See `references/splitting-rules.md` for section recovery and hard-input handling,
and `references/anchors.md` for the anchor contract.

### 3. Check (deterministic fabrication + contract gate)

```bash
python3 scripts/r10_pipeline.py check --input input --output output
```

Re-opens `blocks.json`, re-matches **every** quote against its block
(`exact` / `overlap` / `unmatched`), verifies `page` matches the block's page,
and re-derives `status`. Writes `output/notes_validation.json`,
`output/final_check.json` and the final `output/result.json`.

If it reports `unmatched` / `page_mismatch` locators, fix **only those** anchors
(correct the quote, block id or page), then rerun `check`. One repair pass.

### One-shot

```bash
python3 scripts/r10_pipeline.py all --input input --output output
```

`all` still writes the early partial first, then checks if notes exist.

## Output

- `output/result.json` — the deliverable. Preserves every key in the real
  `output_contract` and the exact `case_id`; also exposes the full note payload
  under `structured_notes`, plus `sources`, `uncertainty`, `change_records` and a
  `run_summary` with the honest status reason and contract-key mapping.
- `output/blocks.json` — the deterministic index (evidence base).
- `output/notes_validation.json`, `output/final_check.json` — the check evidence.

Status is derived:

- `failed` — the index has hard errors (no blocks / duplicate ids).
- `partial` — notes missing, or some locators did not ground, or a source was
  unreadable / needed OCR.
- `success` — index not failed and every locator grounded.

## Stop and report

Stop when `final_check.json` says `passed`, or when the remaining failure is a
genuine evidence gap (unreadable/scan-only source). In the final message report:

- output paths and the real `case_id`;
- block/section/knowledge counts from `blocks.json` / `result.json`;
- `status`, the reason, and the unresolved `uncertainty` kinds;
- the exact check command and whether it passed;
- boundaries: which documents needed OCR/fallback, and that this gate is a
  deterministic evidence/contract check — **not** human grading or semantic truth.

## Files

- `scripts/r10_pipeline.py` — CLI: `index` / `check` / `result` / `all`.
- `references/field-dictionary.md` — StructuredNotes/v1 fields.
- `references/anchors.md` — the `(source_id, block_id, page, quote)` anchor contract.
- `references/splitting-rules.md` — section recovery + hard-input handling.
- `references/templates/structured-notes.template.json` — a filled skeleton.
- `examples/` — a synthetic smoke input and a schema check (not a formal case).
