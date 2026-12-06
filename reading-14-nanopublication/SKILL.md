---
name: nanopub-evidence-audit
description: Extract atomic scientific claims, ground them in documents, and audit fields and relationships in web chat or Harbor.
---

# Nanopublication Evidence Audit

Use the supplied sources and the caller's scope, language, and output contract.

## Run mode

- **Harbor.** Read `/input/case.json`, `/input/task.md` (or the declared task path), source paths, and any declared resource manifest. Preserve `output_contract` fields, types, enums, and paths, with the original top-level `case_id`. Save work under `/app/work` and write `/app/output/result.json` plus declared artifacts. Honor 64 requests, 900 seconds, and 16,384 tokens per response. Save partial output only if permitted.
- **Web chat.** Open the attachments using the session's tools. Use file output for JSON when available and a complete JSON block otherwise.
- **Field-only control.** If claims are supplied, keep their IDs and run 3A on them. Otherwise run 1 then 3A. For supplied claims, return patches and unresolved fields unless asked for a merged result. In a full run, perform all phases.

## Tools

Use the tools exposed by the current session in either mode, including file and PDF access, search within files, rendering, crop or zoom, OCR, and code or shell when available. In an audit, open the cited place first and expand the search when it is insufficient. Reuse extracted text and rendered pages. For figure labels, image-only templates, and cells that depend on table layout, inspect the relevant visual region. Try another available read method when the first fails. Check decisive signs, values, and alignment against the visible source.

Use the publication check in Output for a single batch audit of candidate anchors. For exact offsets or a working page index, scripts/check_grounding.py remains available with --pages <pages.json> --anchors <anchors.json> --layout. Pages map source ID to physical page number (1-based) and extracted text. In layout mode a page may hold multiple extraction orders. The first text defines optional zero-based, end-exclusive offsets.

## Workflow

1. **Extract.** Read the relevant sections, methods, figures, tables, and supplements. Split claims into independently checkable propositions. Keep stable IDs and attach precise evidence. Capture subject and preparation, predicate and direction, metric, polarity and strength, signed value and unit, comparator, conditions and time, and attribution. Distinguish observations and comparisons from interpretation or mechanism. Label physical and printed pages separately when visible.
2. **Flag relations.** Group claims that share a task-relevant entity, metric, or comparator. Flag likely links or mismatches and name the fields or anchors to check.
3. **Audit.** Apply 3A before checking relationships in 3B.

   **3A. Fields and anchors.** Reopen each claim’s evidence. Read the cited row, panel, or paragraph with its header, caption, or scope. Match the claim’s subject (material, sample, batch, plate, or population) and metric to that source before transferring a value. Carry over its unit, comparator or denominator, and origin (measured, calculated, model-read, or independently repeated). A label supports only the feature it annotates. Reuse reads when claims share an anchor.

   - **Keep** a field when its evidence supports it.
   - **Patch** only with a precise locator and readable evidence for the replacement. Establish an omission only in a fully inspected, bounded source. Captions or prose alone cannot settle the content of an uninspected figure or table.
   - **Mark unresolved** when decisive evidence remains inaccessible or ambiguous. Leave the original field pending and keep it out of verified results as the contract allows. Record different source wordings separately with their locators.

   **3B. Relationships.** Verify each side independently, then classify as support, qualification, apparent conflict, true conflict, separate scope, or unresolved. Cite both anchors. Require comparable scope and independently supported incompatible findings for a true conflict.

Before export, read each affected claim as a standalone statement. Apply every resolved material correction to the assertion itself (or emit an assertion patch for supplied inputs). If a note changes its subject, scope, provenance, comparator, or meaning, qualify or narrow the assertion. If the evidence is insufficient, leave the affected field unresolved. Mark a claim verified only after comparing the final assertion with its supporting anchor. Resolve inconsistencies between claims, patches, and audit notes using the existing reads. Preserve source disagreements with their own anchors.

Run the bundled scope check once on the candidate. It reads claims, nanopublications, or assertions. If the case uses a different output shape, check the working assertion array before mapping it to the case contract.
    python scripts/check_claim_scope.py --result <candidate.json>

For a finding, reopen the named anchor and confirm the group-wide count, narrow the assertion, or mark it unresolved. The report covers group-wide counts with subgroup evidence only. Zero candidates means the rule was not exercised.

## Output

Use the caller's contract. In Harbor, read the case contract before extracting and construct the candidate at /app/work/result.json using its exact field names, types and status vocabulary. Resolve the bundled scripts under the loaded Skill directory (Harbor: /skills/weekly-skill). Before finalizing, run:
    python /skills/weekly-skill/scripts/check_contract.py --case /input/case.json --result /app/work/result.json --publish /app/output/result.json

The command validates the declared case contract, then checks candidate evidence against local source files next to case.json and publishes the candidate's exact bytes when clear. Keep actual source filenames and physical pages with each quote. For a sentence spanning pages, cite the fragments separately. Record a table row with its identifier and columns. A located quote confirms location only.

If publication needs review, follow only the reported evidence IDs. Reopen the original page, table row or panel and correct unsupported text, locators, signs, or identifiers. Visual material and unresolved layout matches require the original page to be inspected. If the citation is sound, save a review JSON with result_sha256 from the report and reviewed mapping the reported evidence ID to a short source-based reason. Pass it with --reviewed-evidence and rerun once on those exact candidate bytes. A missing or wrong physical-page citation must be corrected in the candidate. When evidence remains inadequate, mark it pending using a status allowed by the case, or omit the unsupported claim and report partial completion if allowed. The checker reports findings and does not upgrade claim statuses.

Python 3.8+ supports the basic contract check. Full JSON Schema uses jsonschema when preinstalled. PDF text comes from available local PDF readers or pdftotext; review unavailable pages with the harness tools. If contract rules or evidence encodings are not exercised automatically, verify them from the original case and report any remaining gap. Save required companion files at the declared paths.

When there is no case contract, return a readable summary and structured JSON with status (complete, partial, or blocked) and a brief run_summary of actual tools used, material inspected, and attempted versus fully checked claims. Keep supplied IDs in audit reports.

- Full results include `sources`, `claims`, and `evidence`, plus `relationships` when audited. Give each claim its ID, atomic assertion or typed fields, evidence IDs, audit status, and any uncertainty. Evidence names the source, exact locator, excerpt or visual reading, and how it supports the claim.
- Patches use `change_records` with `claim_id`, `field`, `before`, `after`, `locator`, and `basis`. Include `unresolved` with the claim ID, field, and evidence gap.

`examples/synthetic-assertions.json` is an offline development fixture. examples/contract-smoke.json is a fabricated interface example. Save its case and result values as JSON, and write its source_text to synthetic.txt in the same folder as case.json, to try the publication check.
