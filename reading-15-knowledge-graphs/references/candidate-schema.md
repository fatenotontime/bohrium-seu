# Reading 15 candidate contract (local v0.1)

This is an internal candidate format, not an official platform schema and not an
official `input/case.json` field. The formal graph is produced only after
deterministic validation.

## Top level

| key | required | meaning |
|-|-|-|
| `schema` | yes | `r15-candidate-graph/v0.1` |
| `case_id` | recommended | must match input when present |
| `nodes` | yes | paper-scoped entity mentions |
| `edges` | no | controlled relations between admitted nodes |
| `alignments` | no | merge / no_merge / uncertain decisions |
| `conflicts` | no | conflicts and not-reported boundaries |

## Node

| key | required | rule |
|-|-|-|
| `candidate_id` | yes | unique, stable string |
| `node_type` | yes | one of the controlled node types |
| `label` | yes | exact surface label used in the paper |
| `mentions` | yes | at least one valid `source_id + paragraph_id + quote` |
| `properties` | no | scalar/list facts such as `conditions`, `value`, `unit` |

A candidate node may carry mentions from **exactly one** paper. If a term appears
in both papers, create one node per paper and an alignment decision.

## Edge

| key | required | rule |
|-|-|-|
| `candidate_id` | yes | unique |
| `edge_type` | yes | controlled vocabulary and legal subject/object types |
| `subject`, `object` | yes | admitted candidate ids |
| `direction` | yes | `subject_to_object` or `object_to_subject` |
| `assertion_origin` | yes | `author_direct`, `cited_paraphrase`, `model_inference` |
| `cited_work` | for paraphrase | non-empty attribution string |
| `conditions` | no | strings and/or `{"node": "<condition candidate id>"}` |
| `evidence` | yes | valid locator(s); each endpoint must be represented by at least one evidence source |

`model_inference` is quarantined in v0.1. For an edge between two single-paper
nodes from different papers, both papers must appear in the evidence. If an
endpoint is a merged node with several papers, one evidence source per endpoint
is enough: a merged node keeps multi-source provenance, but its edges do not
have to be double-sourced.

## Alignment

| key | required | rule |
|-|-|-|
| `candidate_id` | yes | unique |
| `left`, `right` | yes | admitted, paper-scoped candidate ids |
| `decision` | yes | `merge`, `no_merge`, `uncertain` |
| `reason` | yes | human-readable reason |
| `match_basis` | yes | controlled match bases |
| `condition_relation` | yes | `same`, `different`, `unknown` |
| `identity_evidence` | for instance merge | valid locators from both papers |
| `instance_identity` | for instance merge | must be `true` |

Merge gates:

- `Condition` nodes are never merged.
- Instance-like types (`Material`, `Polymorph`, `Sample`, `ModelInstance`,
  `Dataset`, `Measurement`) need identity evidence from both papers.
- Concept-like types need `exact_label`, `abbreviation` or `synonym`, not only
  `shared_term`.
- Same-paper pairs cannot be `merge`; use `no_merge`/`uncertain`.
- A merge component may contain at most one node per paper, which blocks
  transitive wrong merges.
- Differing conditions reject a `merge`; record `no_merge` or `uncertain`.

## Conflict

| key | required | rule |
|-|-|-|
| `candidate_id` | yes | unique |
| `kind` | yes | `genuine_conflict`, `measurement_disagreement`, `scope_difference`, `not_reported`, `uncertain` |
| `left`, `right` | yes | formal graph node ids after validation |
| `condition_relation` | yes | `genuine_conflict` needs `same`; `scope_difference` needs `different` |
| `evidence` | for non-absence kinds | valid locator(s) |
| `absence_evidence` | for `not_reported` | paragraph plus `terms` that are actually absent there |

## Quarantine

Anything that fails validation stays in `graph.quarantine` with explicit reasons.
It is visible in `candidate_validation.json` and in `result.uncertainty`, and it
never appears in the formal `nodes`/`edges`/`alignments`/`conflicts`.
