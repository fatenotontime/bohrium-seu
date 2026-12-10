# Field dictionary — StructuredNotes/v1

Notes are authored in `output/structured-notes.json`. Every field is optional
except the top-level object itself; produce what the source actually supports and
record the rest as honest gaps. Never invent a value to fill a field.

## Top level

| field | type | meaning |
|-|-|-|
| `schema` | string | literal `StructuredNotes/v1` |
| `case_id` | string | copied verbatim from `input/case.json` |
| `document_id` | string\|null | paper DOI/PMID if stated in the source, else null |
| `paper_card` | object | one card per document (see below) |
| `section_notes` | array | one entry per **original section**, in source order |
| `knowledge_items` | array | searchable concept/variable/method/result entries |
| `sources` | array | every source used, with `source_id` + filename + page span |
| `uncertainty` | array | not-reported / ambiguous / conflicting items |
| `change_records` | array | parsing fallbacks and manual take-over points |

## `paper_card` (one per document)

| field | type | notes |
|-|-|-|
| `research_question` | object | `{text, evidence[]}` |
| `hypothesis` | object | optional |
| `data` | object | datasets, samples, cohorts, N, provenance |
| `methods` | object | technique + **conditions** (temperature, dose, model, etc.) |
| `key_findings` | object | findings with the numeric facts that carry them |
| `limitations` | object | author-stated + evidence-implied limits |
| `conclusion` | object | author's own conclusion, scoped |
| `abbreviations` | array | `{short, long, evidence[]}` |

Each field value is `{ "text": <string or array>, "evidence": [<locator>...] }`.
`text` may be a string, a list of strings, or a small structured object.

## `section_notes` (one per original section, source order)

| field | type | notes |
|-|-|-|
| `note_id` | string | stable, e.g. `sec-4.2` |
| `heading` | string | **exact** heading text from the source |
| `order` | integer | position among sections, 1-based |
| `purpose` | string | the section's job in the paper's argument |
| `method` | string\|null | only if the section describes method |
| `results` | string\|null | only if the section reports results |
| `conclusion` | string\|null | only if the section concludes |
| `links_to` | array | `note_id`s of adjacent sections to preserve flow |
| `atomic_claims` | array | `{claim_id, statement, polarity, evidence[], numeric_facts[]}` |
| `evidence` | array | locators backing `purpose`/`method`/`results`/`conclusion` |

`polarity` ∈ `supports` | `refutes` | `neutral` | `unclear`.

## `knowledge_items` (searchable)

| field | type | notes |
|-|-|-|
| `item_id` | string | stable, e.g. `ki-ros` |
| `type` | string | `concept`\|`variable`\|`method`\|`result`\|`material` |
| `term` | string | canonical label |
| `aliases` | array | abbreviations / synonyms actually used in the source |
| `statement` | string | what this item asserts or denotes |
| `related` | array | other `item_id`s |
| `evidence` | array | locators |

## Locator (the anchor — see `anchors.md`)

```json
{"source_id": "P1", "block_id": "p0004-b002", "page": 4,
 "quote": "verbatim text copied from that block"}
```

- `source_id` / `block_id` / `page` must exist in `output/blocks.json`.
- `quote` must appear **verbatim** in that block's `raw_text` (normalized
  whitespace is tolerated; wording is not).
- Keep quotes short (≤ 400 chars) and self-contained.
