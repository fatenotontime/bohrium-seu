---
name: nanopub-claim-atomizer
description: Split bundled scientific claims into independently verifiable atomic nanopublications with complete verbatim evidence, physical location provenance, and preserved coverage of key findings, methods, and applicability boundaries. Use when extracting structured knowledge or nanopublications from scientific papers, PDFs, or supporting information.
---
# nanopub-claim-atomizer

Extract atomic, independently falsifiable nanopublications from scientific literature while ensuring every split claim retains complete, non-truncated supporting evidence and full coverage of key findings, methods, and applicability boundaries.

## When to Use

- Converting dense scientific paragraphs, tables, figures, and Supporting Information (SI) into machine-readable nanopublications.
- Splitting multi-clause sentences (lists of metrics, contrasts, exceptions, or multi-subsystem method parameters) where sub-claims can be verified true or false independently.
- Auditing coverage across main text and SI so figures, secondary correlations, and data-availability limits are never dropped.

## Core Workflow

### Step 1: Ground in Actual Source Files and Task Scope

1. Read the task specification (`/input/case.json`, `task.md`, or user prompt) and inspect every provided PDF or text file (both main paper and Supporting Information).
2. Never infer or fabricate values from domain labels or prior knowledge.
3. Record bibliographic metadata (`filename`, `title`, `doi`, `authors`, `year`, `version`) directly from source headers.
4. Note any OCR degradation (garbled equations, dropped minus signs in axis labels) or qualitative-only figures so downstream uncertainty flags stay accurate.

### Step 2: Three-Bucket and Multi-Modality Coverage Scan

Before splitting, scan every section, table, and figure in both main text and SI, tagging candidate items into three coverage buckets:

1. `finding`: Quantitative results, statistical metrics, **all** reported pairwise/secondary correlations (including SI figure statistics such as entropy vs. free energy), qualitative figure trends (e.g., conformational change patterns in bar/scatter plots), and counter-examples.
2. `method`: Protocols, estimators, force fields, software versions, and subsystem parameters.
3. `boundary`: Applicability limits (e.g., neutral molecules only), **data-availability restrictions** (e.g., experimental values not available for every compound), theoretical caveats (e.g., non-state-function decompositions), and unverified gaps.

Audit checklist before finalizing: every figure in main text/SI with a distinct trend, every statistical correlation pair in SI, and every explicit data-coverage limitation must appear in at least one atomic claim.

### Step 3: Apply the 6 Atomic Splitting Rules

Split bundled text into single-predicate claims using these rules:

1. **Coordinated Metrics and Lists**: Split bundled statistics or multi-entity results (e.g., "RMS error is X, AAE is Y, and Pearson R is Z") into separate claims when each value can be checked independently.
2. **Contrast and Exception Clauses**: Split "X agrees with experiment, whereas Y deviates by Z" into separate entity-specific claims rather than keeping two subjects in one statement.
3. **Method-Subsystem Separation (Never Bundle Distinct Parameter Groups)**: Split independent methodological subsystems into separate atomic `method` claims. For example, electrostatics (PME cutoff/order/spacing), van der Waals interactions (cutoff/switch/dispersion correction), thermostat/barostat/friction settings, and alchemical lambda schedules are separate verifiable claims. Do not merge them into one omnibus parameter claim.
4. **Condition Binding (Do Not Over-Split)**: Keep essential truth conditions (`temperature`, `pressure`, `force field`, `water model`, `sample size`) inside `assertion.conditions` of the claim they qualify rather than detaching them into predicate-less fragments.
5. **Boundary and Data-Availability Preservation**: Never strip qualifiers such as "not available for every compound", "when the integrand is smooth", or "not a state function". Attach them to `assertion.conditions` or emit a dedicated `boundary` claim.
6. **Unreported and Qualitative-Only Guard**: If a chart has no printed numeric values or a requested property is absent from experimental tables, emit an explicit claim with `uncertainty.status` set to `figure_qualitative_only` or `unreported` instead of guessing numbers.

### Step 4: Bind Complete Verbatim Evidence and Cross-Document Provenance

Every split nanopublication must stand on its own complete evidence:

- `provenance.evidence_quote`: Copy the **complete** minimal verbatim substring from the source that supports that single claim.
- **No Truncated Lists or Schedules**: When a claim cites a multi-item schedule, array, or list (such as a 20-state lambda schedule), `evidence_quote` MUST contain the entire list verbatim. Never truncate after the first few items or insert `...` to omit cited values.
- `provenance.location`: Always populate `filename`, `page`, and `section` or `anchor` (such as `Table S1`, `Figure 3`, `Figure S1(b)`, `Section V`).
- **Cross-Document Resolution**: When main text summarizes data whose exact values, correlations, or parameters live in Supporting Information (SI), resolve and cite the SI `filename`, `page`, and anchor directly.

### Step 5: Validate Atomization, Evidence Completeness, and Coverage

Before finalizing `/app/output/result.json` (or the target output JSON), run the bundled validator:

```bash
python3 scripts/validate_atomization.py <path_to_result_json>
```

Fix every flagged error or warning:

- Multi-subsystem parameter bundling in `method` claims.
- Truncated `evidence_quote` (ellipses `...` or incomplete item counts vs. claim statement).
- Overly long statements (`> 55` words) or contrast conjunctions.
- Missing `figure` claims, missing SI citations (when multiple documents exist), or missing `finding`/`method`/`boundary` coverage.

## Gotchas

- **Omnibus Method Claims**: Grouping PME, vdW, barostat, and lambda schedules into one claim makes partial verification impossible and almost always causes truncated quotes. Always split by subsystem.
- **Overlooking Secondary SI Correlations and Figure Trends**: Agents often extract primary enthalpy correlations and skip entropy correlations (`Figure S1(b)`) or qualitative bar-chart trends (`Figure 3`). Explicitly iterate over every figure and SI statistics block.
- **OCR Traps in Equations and Figures**: PDF OCR layers frequently corrupt math symbols or drop minus signs on plot axes. Cross-check against surrounding prose or tables, and mark `ocr_degraded` if uncertain.
