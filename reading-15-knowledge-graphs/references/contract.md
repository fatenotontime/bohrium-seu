# Reading 15 artifact contract (local v0.1)

## Artifact layout

Written to the run's separate output directory:

| file | producer | meaning |
|-|-|-|
| `evidence_index.json` | `init` | deterministic `(source_id, paragraph_id) -> raw/normalized text` map plus checks |
| `candidate_graph.json` | model | untrusted candidate extraction |
| `candidate_suggestions.json` | `init --mode chained` | untrusted upstream hints (chained only) |
| `graph.json` | `build` | formal evidence graph |
| `candidate_validation.json` | `build` | accepted/quarantined counts and reasons |
| `query_results.json` | `query` | real script query executions |
| `final_check.json` | `check` | deterministic gate report |
| `run_manifest.json` | every command | hashes, stage status, change records |
| `result.json` | every command | the case output preserving the real `output_contract` |

## `evidence_index.json`

- `documents[source_id]`: DOI, PMCID, title, authors, journal, license,
  material file hash, declared vs actual paragraph counts, locator origins.
- `paragraphs[]`: `source_id`, `paragraph_id`, `paragraph_index`,
  `section_path`, `locator_origin`, `raw_text`, `normalized_text`,
  `raw_sha256`, `normalized_sha256`.
- `checks`: independent DOIs/titles/PMCIDs, duplicate/missing paragraph ids,
  metadata cross-contamination, paragraph counts, locator origins.
- `status`: `pass`, `warn` or `fail`.

## `graph.json`

- `nodes[]`: `id`, `type`, `label`, `labels_by_source`, `source_ids`,
  `mentions[]` (each with `source_id`, `paragraph_id`, `quote`, `match_mode`,
  `locator_origin`, `mention_role`), `member_candidate_ids`, `merge`.
- `edges[]`: `id`, `candidate_id`, `type`, `subject`, `object`, `direction`,
  `assertion_origin`, `cited_work`, `conditions`, `evidence[]`.
- `alignments[]`: decision, reason, match basis, condition relation, node ids.
- `conflicts[]`: kind, condition relation, evidence, absence evidence.
- `quarantine`: rejected raw candidates with reasons.
- `counts`, `content_hash` (stable; excludes `generated_at` and the hash field itself).

Only nodes/edges/alignments/conflicts in the formal arrays are queryable;
quarantine is never queryable.

## `query_results.json`

Each query records `expression` (operator, params, graph content hash),
`executed`, `engine`, `status` (`ok|empty|conflict|unexpected_nonempty|invalid`),
`result_count`, `subgraph`, `evidence_chain` and a stable `result_signature`.
`check` re-runs every query and compares signatures.

## `result.json`

Preserves every key from the actual `input/case.json` `output_contract` and the
exact `case_id`. `result.graph` and `result.queries` point at the formal
artifacts. `sources` lists valid input locators (`source_id + paragraph_id +
short_quote` scheme). `uncertainty` lists real unresolved items, including
quarantine reasons and honest empty/conflict query states. `change_records`
mirrors the run manifest's actual processing/fallback records.

Status is derived, never declared:

- `failed`: Step-1 index has hard errors.
- `partial`: no formal nodes/edges, fewer than three executed queries, an
  invalid query, or a failing deterministic gate.
- `success`: index does not fail, graph has nodes and edges, at least three real
  queries executed, and the deterministic gate passed.
