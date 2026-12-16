# Deterministic validation rules (candidate v0.1)

`scripts/r01_validate.py` is a contract and accounting gate, not a scientific
quality score. It writes `validation.json` and returns a non-zero exit code
when a hard check fails.

## Hard checks

1. `result.json` parses.
2. `case.json` parses and contains the actual `case_id`.
3. `result.case_id` equals the input `case_id`.
4. Every field declared by the original `output_contract` is present.
5. `status` is one of `success|partial|failed|unable_to_determine`.
6. `result` is an object, `sources`/`uncertainty`/`change_records` are arrays.
7. `sources` contains resolvable input-specific locators.
8. A canonical document exists (`result.result.document` or
   `canonical-document.json`) with schema `canonical-document/v1` and matching
   `case_id`.
9. The canonical source file exists and its recorded SHA-256 matches the bytes.
10. Block IDs are unique; each block has a valid page and a bbox inside the
    page range; kinds/dispositions use documented enums.
11. Included text blocks are non-empty.
12. Reading order contains every included text block exactly once and no
    unknown IDs.
13. Every relation points to real blocks.
14. `source_text_chars == included + excluded + unreadable` and
    `unaccounted_chars == 0`.
15. Every file in `/input` appears in `source_disposition`; every primary
    material is marked used.
16. OCR status is a documented enum. `used` requires actual `performed=true`,
    a declared schema, and OCR-sourced blocks. Non-`used` states must not
    contain OCR-sourced text.
17. `success` requires no unreadable regions, no needed OCR pages, OCR status
    `not_needed`, and a non-failing reconciliation.
18. Canonical block text equals native extraction text for the same block ID.
19. Listed artifacts exist, are relative, are not path-traversal, and reopen
    as JSON/JSONL/text.
20. `canonical-document.json` exists on disk independently of `result.json`.

## Deliberate non-goals

- Does not prove that a title is semantically the title.
- Does not prove table cells, formula structure, or reading order are perfect.
- Does not validate a semantic claim against the paper.
- Does not accept an OCR result without actual tool evidence.
- Does not turn a failed check into a warning to make a result pass.
