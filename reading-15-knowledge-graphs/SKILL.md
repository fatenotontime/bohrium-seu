---
name: reading-15
description: Build an evidence-constrained, per-paper queryable graph from two independent papers, validate every node/edge locator, keep non-merges and conflicts, and execute at least three real script queries with subgraphs and evidence.
---

## Environment requirements

- Python 3.13 standard library only; no third-party packages.
- `python scripts/self_check.py --input <case>/input --output <output>` reports the interpreter,
  imports every script and optionally reruns the deterministic gate.

# Reading 15 — evidence-constrained cross-paper graph and real queries

This Skill turns the two independent papers in `input/` into a small, strict,
queryable evidence graph. Quality means **correct entities, directions,
conditions and evidence**, not edge count or a pretty graph.

## Non-negotiable rules

1. **Raw input is ground truth.** Read `input/case.json`, `input/task.md`,
   `input/material.json`, `input/corpus-manifest.json` and the material files
   named there. Never assign P1's DOI/title/authors to P2.
2. **No guessed fields or tools.** Do not invent official `output_contract`
   keys, JATS/OCR schemas or platform tools. Preserve every key in the actual
   `case.json` `output_contract` and the exact `case_id`.
3. **No prose-only queries.** The query script must traverse `graph.json`.
   Empty and conflict results are honest states; never fabricate rows.
4. **One paper per candidate node.** Cross-paper identity is expressed only by
   an alignment decision (`merge` / `no_merge` / `uncertain`). Never put P1 and
   P2 mentions on one candidate node.
5. **Every substantive node and edge needs** `source_id + paragraph_id +
   short quote` that matches the original paragraph. The pipeline rejects bad
   quotes; do not bypass it.
6. **No automatic merging.** Generic shared terms are not identity. Concepts
   may align by exact label/abbreviation/synonym; samples, polymorphs, model
   instances, datasets and measurements need explicit identity evidence from
   both papers; conditions are paper-scoped and never merged.
7. **Different conditions are not a conflict.** Use `no_merge` or
   `scope_difference`, not `genuine_conflict`.
8. **Separate attribution.** `author_direct` and `cited_paraphrase` may enter
   the formal graph when evidence is valid. `model_inference` is quarantined in
   v0.1 and must not be used to fill gaps.
9. **Finish fast.** Do one extraction pass, one repair pass at most, then run
   the deterministic check. Do not re-plan the graph after the check passes.

## Workflow (commands assume `scripts/` is the Skill's `scripts/` folder)

Use the interpreter provided by the task environment (for example `python3`); do not assume a fixed absolute path.

### 1. Write an early partial immediately

```bash
python3 scripts/r15_pipeline.py init --input input --output output
```

This writes `output/evidence_index.json` and an honest early
`output/result.json` (`status: partial`) even if the model turn is interrupted.
Read the index summary; confirm both documents, DOI independence, paragraph
counts and locator origins.

### 2. Propose a small candidate graph

Read the original paragraphs (the index contains raw and normalized text).
Write **`output/candidate_graph.json`** using
`references/templates/candidate_graph.template.json`. Keep it deliberately
small, for example 20–40 nodes and 15–40 edges total, unless the task genuinely
needs more.

Candidate node shape:

```json
{
  "candidate_id": "P1-concept-csp",
  "node_type": "Concept",
  "label": "crystal structure prediction",
  "mentions": [
    {"source_id": "P1", "paragraph_id": "generated-p00005",
     "quote": "crystal structure prediction", "mention_role": "author_claim"}
  ],
  "properties": {}
}
```

Candidate edge shape:

```json
{
  "candidate_id": "e-P1-aimnet2-predicts",
  "edge_type": "predicts_structure",
  "subject": "P1-model-aimnet2",
  "object": "P1-polymorph-form-iii",
  "direction": "subject_to_object",
  "assertion_origin": "author_direct",
  "conditions": ["300 K"],
  "evidence": [
    {"source_id": "P1", "paragraph_id": "generated-p00017",
     "quote": "3D overlay of AIMNet2-optimized structures"}
  ]
}
```

Alignment shape:

```json
{
  "candidate_id": "a-csp",
  "left": "P1-concept-csp",
  "right": "P2-concept-csp",
  "decision": "merge",
  "reason": "Both papers define the same CSP task and use the exact label.",
  "match_basis": ["exact_label"],
  "condition_relation": "same"
}
```

Conflict / boundary shape:

```json
{
  "candidate_id": "c-boundary",
  "kind": "not_reported",
  "left": "P1-method-aimnet2",
  "right": "P2-method-dftb3",
  "condition_relation": "unknown",
  "description": "P1 does not evaluate DFTB3; P2 does not use AIMNet2.",
  "absence_evidence": [
    {"source_id": "P1", "paragraph_id": "generated-p00004",
     "terms": ["DFTB3"]}
  ]
}
```

Use the controlled vocabulary in `references/controlled-vocabulary.json`.
Prefer exact named entities (AIMNet2, DFTB3/3OB, CALYPSO, celecoxib form III,
X23, PBE-D3, Young's modulus) and only a few high-value relations. Mark a
relation `cited_paraphrase` only when the paragraph attributes it to another
work, and include `cited_work`.

### 3. Build and validate the formal graph

```bash
python3 scripts/r15_pipeline.py build \
  --input input --output output --candidates output/candidate_graph.json
```

Review `output/candidate_validation.json` and `output/graph.json` `quarantine`.
Fix only concrete evidence/type errors (for example a quote that is not in the
paragraph or a relation whose endpoint type is wrong). Do not reintroduce a
`model_inference` edge. One repair pass is enough.

### 4. Execute real queries

```bash
python3 scripts/r15_pipeline.py query --input input --output output
```

The built-in spec covers the task's required query families:

1. shared concepts with per-paper differences;
2. a method/material performance evidence chain;
3. conflicts and not-reported boundaries;
4. alias/abbreviation decisions;
5. an honest empty probe;
6. condition isolation.

Optionally add a domain query spec with the `directional_relation` or
`term_probe` operator. Do not replace the mandated families.

### 5. Final deterministic gate

```bash
python3 scripts/r15_pipeline.py check --input input --output output
```

`output/final_check.json` must pass. It re-reads the index, revalidates every
locator, checks merge/condition rules, re-runs every query and compares stable
signatures, and verifies `result.json` against the real `output_contract`.
If it fails, repair only the named failures, then rerun `build`/`query`/`check`.

### One-shot alternative

```bash
python3 scripts/r15_pipeline.py all \
  --input input --output output --candidates output/candidate_graph.json
```

`all` still writes the early partial first. Use it only after the candidate file
already exists.

## Dual entry (explicit only)

Official mode is the default and reads only the original paragraph input.
Chained mode is opt-in and may consume upstream A/B hints:

```bash
python3 scripts/r15_pipeline.py init \
  --input input --output output --mode chained --upstream /path/to/upstream
```

Upstream suggestions are written to `output/candidate_suggestions.json` with
`trust: untrusted_hint`. They are never formal nodes. The official entry still
requires an original-paragraph quote in `candidate_graph.json`. Never use
`--upstream` in official mode.

## Stop and report

Stop when `final_check.json` passes or when the remaining failure is a genuine
evidence gap. In the final answer report:

- actual model/run id if known, and the output paths;
- node/edge/mention counts and query count from `result.json`;
- `status`, uncertainty and any quarantined object counts;
- the exact check command and whether it passed;
- known boundaries (e.g. semantic review still required, thin graph areas).

Do not claim official grading, human acceptance, or semantic truth. This Skill's
check is a deterministic evidence/contract gate only.

## Files

- `scripts/r15_pipeline.py` — CLI entry point.
- `scripts/r15_index.py` — Step 1 deterministic paragraph index and checks.
- `scripts/r15_candidates.py` — candidate validation, merge gates, formal graph.
- `scripts/r15_query.py` — real graph query engine and rerun signatures.
- `scripts/r15_check.py` — final deterministic gate.
- `scripts/r15_chained.py` — explicit chained upstream hint adapter.
- `scripts/r15_handoff.py` — **in-package** 10→15 handoff builder (see below).
- `scripts/r15_result.py` — result.json assembly preserving the real contract.
- `references/` — contract, candidate schema, controlled vocabulary, templates, glyph-repair notes.

## 10 → 15 handoff (now shipped)

Reading 10 locators are `(source_id, block_id, page, quote)`; Reading 15 binds evidence to
paragraphs. The adapter that bridges them ships **in this package** as `scripts/r15_handoff.py`,
so the seam is testable without an out-of-package script:

```bash
python scripts/r15_handoff.py --notes <structured-notes.json> --input <r15 input dir> --out <dir>
python scripts/r15_pipeline.py init --input <r15 input dir> --output <out> --mode chained --upstream <dir>
```

The handoff is a **hint source only**: every hint still needs a candidate citation with an original
paragraph quote before it becomes a formal node.

## Guardrail notes (high-signal checks)

- **Glyph repair.** Paragraph text from corrupt PDF fonts is repaired by documented mappings
  (`(`→`Ĳ`, Symbol-font private-use → ASCII) before quote matching, so a correct quote is not
  rejected as fabrication. See `references/glyph-repair.md`.
