---
name: academic-language-editor
description: Perform minimal-edit, meaning-preserving academic language editing on scientific manuscripts (specialized for chemistry/materials) with primary focus on document-wide terminology consistency and scholarly register harmonization, backed by deterministic invariant and register-audit scripts. Use when polishing academic prose, unifying mixed units/abbreviations/US-UK spelling, fixing non-idiomatic chemistry phrasing, or auditing scholarly drafts under /input/case.json and task.md contracts.
---
# academic-language-editor

Polish academic manuscripts—with specialized focus on **document-wide terminology consistency (`术语一致`)** and **scholarly register (`语域性`)**—while strictly preserving original meaning, epistemic hedging, quantitative data, chemical entities, citations, and structural references. Every modification is logged with before/after text, edit category, and rationale for human review.

## Core Principles (The Four Pillars)

1. **Unify Terminology (`术语一致`)**: Eliminate mixed variants across the entire manuscript (e.g., `eq.` vs `equiv`, `room temperature` vs `r.t.` vs `rt`, `hours` vs `h`, `catalyzed` vs `catalysed`, US vs UK spelling) and enforce first-use abbreviation expansion.
2. **Harmonize Academic Register (`语域性`)**: Replace colloquialisms, contractions, promotional intensifiers (*obviously*, *clearly*), wordy filler, and chemistry Chinglish (*under N2 protection* -> *under an N2 atmosphere*) with concise, objective ACS/RSC/Angewandte prose.
3. **Preserve Meaning & Data (`没改坏`)**: Never alter numbers, units, chemical formulas/stereochemistry, statistical values, citation keys/numbers, figure/scheme/table pointers, or the strength of claims (e.g., never turn *may suggest* into *proves*).
4. **Explain Every Change (`讲得清`)**: Emit a structured change log (`original`, `revised`, `edit_type`, `rationale`, `location`) and explicitly flag any ambiguity, factual conflict, or missing context requiring author confirmation.

## Runtime & I/O Contract

- **Inputs**: Read `/input/case.json` and `task.md` (plus any attached `.tex`, `.md`, `.txt`, `.docx`, or `.pdf` source files).
- **Working Directory**: `/app/work` (store intermediate drafts, terminology maps, and audit reports here).
- **Outputs**: Write `/app/output/result.json` (preserving all required `output_contract` fields and `case_id`) and the edited manuscript file(s).
- **Budget Discipline**: Operate within 64 model requests, 900s wall-clock limit, and 16,384 tokens per response. Batch edits by section rather than sentence-by-sentence.

## Workflow

### Step 1: Ingest Scope, Venue & Pre-Edit Audit

1. Parse `/input/case.json` and `task.md` to identify target venue (e.g., JACS, ACS Catalysis, Angewandte, Chem. Mater.), language variant (`en-US` vs `en-GB`, default `en-US` for ACS), and edit level.
2. Run the terminology & register pre-audit on the raw text to locate all variant collisions and register violations before editing:
   ```bash
   python3 scripts/audit_terminology_and_register.py --original /app/work/original.txt
   ```

### Step 2: Lock Invariants & Build Document Glossary

1. **Lock Invariants**: Record all numbers, percentages, p-values, units, chemical formulas/oxidation states/stereochemistry (`references/chemistry_style_guide.md`), citation markers (`[1]`, `\cite{...}`, `(Author, 2023)`), and cross-references (`Fig. 1`, `Scheme 1`, `Table 2`, `图 1`).
2. **Build Canonical Glossary**: Choose one canonical form per variant group (e.g., `equiv`, `h`, `min`, `rt`, US spelling) and record it in `glossary` inside `result.json`.
3. **Flag Source Issues**: If a sentence is scientifically ambiguous or contains contradictory numbers/yields, record it in `flags_for_author` without guessing.

### Step 3: Perform Minimal-Edit Revision

Apply edits following `references/editing_rubric.md` and `references/chemistry_style_guide.md`:
- Unify all terminology, abbreviations, and US/UK spelling to the canonical glossary.
- Upgrade register and section-appropriate tense (Methods=past simple; established principles=present simple; Scheme/Table/Figure callouts=present simple).
- Leave already grammatical, clear, and idiomatic sentences untouched.

### Step 4: Deterministic Verification & Before/After Audit

1. Verify invariants and hedging preservation:
   ```bash
   python3 scripts/verify_invariants.py \
     --original /app/work/original.txt \
     --edited /app/work/edited.txt \
     --out /app/work/invariant_report.json
   ```
2. Verify terminology consistency & register improvement (confirm `after_inconsistent_groups == 0` and `after_issue_count == 0`):
   ```bash
   python3 scripts/audit_terminology_and_register.py \
     --original /app/work/original.txt \
     --edited /app/work/edited.txt
   ```
3. Assemble `/app/output/result.json` conforming to `references/output_schema.json`, preserving all `case_id` and `output_contract` fields.

## Local Regression Testing

Run the bundled 3-case chemistry benchmark suite:
```bash
python3 scripts/run_self_test.py
```

## Error Handling & Abstention

- **Missing/Corrupted Input**: Set `status` honestly (`"partial"` or `"blocked"`), document the missing path/issue, and never fabricate missing text.
- **Ambiguous Meaning**: Keep the original phrasing or offer a bracketed clarification in `flags_for_author` rather than altering the scientific claim.
