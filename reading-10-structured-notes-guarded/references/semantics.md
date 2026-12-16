# Semantics input for Reading 10

`semantics.json` is the only hand/model-authored layer. It is merged into canonical
`StructuredNotes/v1` by `scripts/r10_assemble.py`. Every locator is `block_id + quote`
(optionally `section_id`); the assembler fills `source_id` and `page` from the canonical
document and the gate rejects unresolvable locators.

```json
{
  "mode": "official",
  "paper_card": {
    "research_question": {"status": "reported", "value": "...", "evidence": [{"block_id": "blk-...", "quote": "verbatim short quote"}]},
    "data_materials": {"status": "reported", "value": "...", "evidence": []},
    "methods_conditions": {"status": "reported", "value": "...", "evidence": []},
    "findings": {"status": "reported", "value": "...", "evidence": []},
    "conclusions": {"status": "reported", "value": "...", "evidence": []},
    "author_stated_limitations": {"status": "reported", "value": ["..."], "evidence": []},
    "design_bounds": {"status": "reported", "value": "...", "evidence": []},
    "not_reported": {"status": "not_reported", "value": ["..."], "evidence": []}
  },
  "sections": {
    "sec-...": {
      "note_status": "noted",
      "purpose": "what this section does in the argument",
      "continuity": "how it connects to the surrounding sections",
      "conditions": ["..."],
      "limitations": ["..."],
      "claims": [
        {
          "statement": "atomic claim",
          "claim_type": "author_reported_result",
          "support_status": "supported",
          "conditions": ["..."],
          "numeric_facts": [
            {"label": "what the number is", "value": "1.84", "unit": "kJ mol-1", "estimate": false}
          ],
          "evidence": [{"block_id": "blk-...", "quote": "verbatim short quote containing 1.84"}]
        }
      ],
      "evidence": [{"block_id": "blk-...", "quote": "section-level evidence"}]
    },
    "sec-back-matter": {"note_status": "excluded", "exclusion_reason": "back matter, not argument"}
  },
  "knowledge_items": [
    {
      "type": "finding",
      "statement": "retrievable one-sentence fact",
      "claim_type": "author_reported_result",
      "support_status": "supported",
      "section_id": "sec-...",
      "conditions": ["..."],
      "searchable_terms": ["optional", "synonyms"],
      "evidence": [{"block_id": "blk-...", "quote": "verbatim short quote"}]
    }
  ],
  "uncertainty": ["unresolved or unavailable item"],
  "change_records": [{"step": "semantic_note_pass", "outcome": "..."}]
}
```

## Contract notes

- `status` values: `reported | partially_reported | not_reported | unable_to_verify | not_applicable | extraction_failed`.
- A `reported`/`partially_reported` field must have a non-empty value and evidence.
- `not_reported` may list what is missing; the list is not a claim that it exists.
- `supported`/`partially_supported`/`conflicted` claims and knowledge items require evidence.
- `not_reported`/`unverifiable`/`extraction_failed` claims must carry no unsupported assertion;
  gate surfaces them as warnings so they appear in `uncertainty`.
- `estimate: true` is required when the evidence wording is approximate (`about`, `around`,
  `approximately`, `~`, `∼`, `on the order of`). Numbers in `statement` should also appear in
  the evidence or in `numeric_facts`.
- `section_id` is optional on a locator; if present it must match the canonical block's section
  (mismatch is reported as info). The assembler always fills missing IDs and pages.
- Quotes are matched after NFKC, ligature/private-use folding, dash/quote folding, whitespace
  collapse and an optional dehyphenation fallback. They are still expected to be verbatim.
