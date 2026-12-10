# Reading 10 · Paper Summaries and Structured Notes — submission

This directory is the contest submission for **Reading 10** (challenge
`product-arena-06-6d8cf72b`). It contains the Skill only — no prepared answers
and no formal test outputs, per the task's Harbor contract.

## What it is

A Skill that turns a provided paper into **section-aligned structured notes**
where every key claim, number and condition is anchored to a verbatim quote at a
specific `(source_id, block_id, page)` location.

- 对得上 — the note skeleton follows the paper's own sections/order.
- 留得住 — question, data, method conditions, findings, limitations recorded.
- 找得回 — every key note points back to a page/block + verbatim quote.
- 用得上 — field-structured, searchable, comparable notes.

## Layout

```
SKILL.md                          the Skill (frontmatter: name, description)
scripts/r10_pipeline.py           CLI: index / check / result / all  (stdlib only)
scripts/self_check.py             interpreter + import + fixture gate
references/field-dictionary.md    StructuredNotes/v1 field dictionary
references/anchors.md             the (source_id, block_id, page, quote) contract
references/splitting-rules.md     section recovery + hard-input handling
references/templates/…            a filled JSON skeleton
tests/guard_test.py               proves fabricated quotes / wrong pages are rejected
examples/synthetic-case/          a synthetic smoke fixture (NOT a formal case)
```

## Run it (one case)

```bash
python3 scripts/r10_pipeline.py index --input input --output output   # block index + early partial
#   ... author output/structured-notes.json from references/templates/ ... 
python3 scripts/r10_pipeline.py check --input input --output output   # deterministic gate
```

`input/` holds `case.json`, `task.md` and the paper material. `output/` gets
`blocks.json`, `notes_validation.json`, `final_check.json` and the deliverable
`result.json` (preserving the case's real `output_contract` and `case_id`).

## Requirements

Python 3.8+ standard library only. PDF text uses whichever backend is present
(pypdf / pymupdf / `pdftotext`) with a sibling-`.txt` fallback; the backend used
is recorded, and an unreadable/scanned source is marked honestly as
`no_text_layer` → `partial`, never guessed.

## Verify

```bash
python3 scripts/self_check.py
python3 tests/guard_test.py
```

The gate grounds every quote against the block index, checks page consistency,
and derives `status` (`success` / `partial` / `failed`). It is a deterministic
evidence/contract check — **not** human grading or semantic truth.

See `SKILL.md` for the full workflow, field dictionary, anchors and boundaries.
