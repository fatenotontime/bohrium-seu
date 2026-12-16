---
name: reading-10-structured-notes
description: Turn a real paper (PDF, text or JATS) into reusable StructuredNotes/v1 with a section map, field card, atomic claims, knowledge items and section/field/source reconciliation. Use for Reading 10 tasks, evidence-grounded literature note extraction, or when an agent must produce structured notes plus a deterministic fidelity gate without endlessly re-reading the paper.
license: MIT
compatibility: Requires Python 3.13 with PyMuPDF for PDF input and lxml for JATS; plain text needs only the standard library.
metadata:
  challenge: reading-10
  contract: StructuredNotes/v1 (candidate v0.1)
---

## Environment requirements

- Python 3.13, PyMuPDF (PDF input), lxml (JATS input), jsonschema (schema validation in the gate).
  Plain text/Markdown needs only the standard library.
- Missing PyMuPDF or lxml fails that input adapter only. Missing `jsonschema` (or an unlocatable
  schema) now records `notes.json_schema` as a **warning** and downgrades `recommendation` to
  `partial` — a degraded gate is never reported as a pass. "Not checked" is not "passed".
- `python -m pip install -r requirements.txt`.
- `python scripts/self_check.py --input <case>/input --output <output> [--canonical <file>]`
  reports the interpreter, imports every script, checks the installed dependencies and optionally
  reruns the gate.

# Reading 10 — structured, reconciled notes

You are producing a reusable note layer, not a paraphrase. The deliverable is a section map,
a paper-level field card, atomic claims with evidence, searchable knowledge items and a
"section — note — source" reconciliation. A deterministic gate must pass or honestly downgrade
the result before you claim success.

Work relative to this Skill directory. Run scripts with the task's actual Python (the interpreter provided by the task environment). Use an isolated work directory; never modify `input/`.

## 1. Read the actual contract first

Read `<case>/input/case.json` and `<case>/input/task.md`. The authoritative output contract is
always the original `output_contract` in that `case.json`, not this Skill. Do not treat local
mirror fields as verified official fields. Note `case_id`; it must be copied unchanged.

## 2. Extract once — stop re-extracting

Choose the entry mode explicitly:

- `official` (default): read only materials declared by this case. Files you discover later
  (extra PDFs, cached upstream JSON) must never override the declared input. The extractor
  records ignored extras in `change_records`.
- `chained`: only when the caller explicitly asks to consume a frozen `CanonicalDocument/v1`.
  Pass `--canonical <file>`. If it is missing, invalid or has a mismatched source hash, the
  extractor records the fallback and uses native extraction. Never invent upstream content.

```bash
python scripts/r10_extract.py --case-dir <case>/input --out <work> --mode official
# or: --mode chained --canonical <frozen canonical-document.json>
```

This writes `<work>/canonical-document.json` and `<work>/extract-report.json`. The adapters are:

| Input | Adapter | Locator |
|---|---|---|
| `.pdf` | PyMuPDF text blocks, column-aware ordering, font/bold heading candidates | `page + block_id + quote` |
| `.txt`, `.md` | paragraph/line blocks with markdown/numbered heading heuristics | `block_id + quote`, `page: null` |
| `.xml`, `.jats` | JATS `<sec>/<title>/<p>` hierarchy | `block_id + quote`, `page: null` |
| anything else | explicit `unsupported` status, never fabricated text | none |

Do not endlessly re-extract because headings look imperfect. Read `extract-report.json`, accept
the deterministic section map, and fix coverage through notes/explicit exclusions. Tables,
formulas and multi-column edge cases are approximate; say so instead of guessing.

## 3. Write an honest early partial immediately

Before the semantic pass, write a valid partial artifact from the scaffold. This guarantees that
a slow or interrupted run still leaves a reopenable, contract-shaped result.

```bash
python scripts/r10_assemble.py --case-dir <case>/input \
  --canonical <work>/canonical-document.json --stage scaffold --out <output>
```

## 4. Do the semantic pass (the only LLM-heavy step)

Create `<work>/semantics.json`. Use `assets/semantics.example.json` as the shape and
`references/semantics.md` for the field meanings. Rules:

- Work section by section in the paper's own order. Preserve the argument's continuity; do not
  impose a generic template.
- `purpose` = what this section does in the argument; `continuity` = how it connects to the
  previous/next section.
- `claims` = atomic statements. Tag `claim_type` as `author_stated`,
  `author_reported_result`, `literature_reported`, `agent_synthesis` or `agent_inference`.
  Never present the authors' claims as your own inference or vice versa.
- Every claim that asserts something must carry at least one evidence locator with a short
  verbatim quote copied from the canonical block text. Do not invent quotes, pages or sources.
- Keep author-stated limitations, design bounds and not-reported items in three separate slots
  (`author_stated_limitations`, `design_bounds`, `not_reported`). Never upgrade one into another.
- Put every number/unit/variable you assert into `numeric_facts` with `estimate: true` when the
  source words it as approximate. Numbers must literally occur in the cited evidence.
- `knowledge_items` are the retrievable layer for downstream readers/R15: one statement each,
  with type `finding|method|condition|limitation|definition|open_question`, conditions and
  evidence. Reading 15 may start from these but must return to the original paper for final
  evidence.
- Explicitly exclude back matter (`note_status: "excluded"` + `exclusion_reason`) rather than
  silently skipping it. If a required section genuinely has no note, gate will fail.

Keep quotes short (about 8–400 normalized characters). The normalizer folds NFKC, common
ligatures/private-use ligature glyphs, dashes, curly quotes, whitespace and optional line
hyphenation, but it does not repair wrong wording.

## 5. Final assembly and deterministic gate

```bash
python scripts/r10_assemble.py --case-dir <case>/input \
  --canonical <work>/canonical-document.json \
  --semantics <work>/semantics.json --stage final --out <output>
```

`r10_assemble.py` writes `structured-notes.json`, `result.json` and `gate-report.json`, then
applies the gate. To re-run the gate alone:

```bash
python scripts/r10_gate.py --case-dir <case>/input --canonical <work>/canonical-document.json \
  --structured-notes <output>/structured-notes.json --result <output>/result.json \
  --out <output>/gate-report.json --apply
```

The gate checks the original contract keys, `case_id`, schema, stable IDs, source/block/page
validity, quote matching, numeric facts and estimate markers, field/claim evidence, section
coverage and reconciliation completeness. It is a consistency gate, not proof of scientific
truth. **If it reports hard errors, fix the note or downgrade the claim/field; do not leave a
warning and still claim full success.** `status` must become `partial` or
`unable_to_determine` when the gate says so.

## 6. Output checklist

- `result.json` contains every key from the original `output_contract` and the same `case_id`.
- `result.notes` has `section_notes`, `paper_card` and `knowledge_items`.
- `result.reconciliation` has `sections`, `fields`, `sources` and `knowledge_items`.
- `structured-notes.json` validates against `StructuredNotes/v1`. The gate resolves the schema from
  `references/structured-notes.schema.json` (byte-identical copy of the shared contract, SHA256
  `372b2e8a45247a342b15dfbe86a4bf1aa2a1f5dbdcba7db1fd4e005a28f839f1`), then `schemas/`, then
  `../shared/structured-notes/` for in-repo layouts. If no copy is found the check is recorded as
  skipped (`info`), never as a silent pass.
- `gate-report.json` records checks, not-checked items and the final recommendation.
- `uncertainty` lists unresolved items; `change_records` lists the actual extraction/mode/gate
  steps and any fallback.

Do not copy the paper's full text into deliverables; only short evidence quotes and derived
notes are allowed.

## Guardrail notes (high-signal checks)

- **Glyph repair.** Some publisher PDFs corrupt punctuation in the text layer (`(`→`Ĳ`, Symbol-font
  private-use glyphs). `normalize_text` repairs these documented mappings before matching, so a
  correct quote of what the article shows is not rejected as fabrication. See
  `references/glyph-repair.md`. The repair is matching-only; raw text is never rewritten.
- **No silent degradation.** A schema check that could not run (missing `jsonschema` or schema) is a
  warning that yields `partial`, never an `info` that still passes.
- **Correct catches (keep).** Cross-block/cross-page quote splices, a block_id the quote is not in,
  and numbers absent from the cited evidence are real errors — the gate should fail them. These are
  the checks worth keeping.
