# Query playbook

Queries are Python traversals of the formal graph. The default spec already
covers the task's three required families. Add domain queries only if they add a
real check; every query must be run by `r15_pipeline.py query`.

## Built-in operators

| operator | purpose | useful params |
|-|-|-|
| `shared_concepts` | alignments with per-paper labels, sections, conditions and differences | `node_types` |
| `evidence_chain` | BFS over typed relations with evidence on every hop | `seed_node_ids`, `seed_labels_contains`, `seed_node_types`, `edge_types`, `max_depth` 1–4, `max_paths`, `direction` |
| `conflicts_boundaries` | genuine conflicts, measurement disagreements, scope differences, not-reported boundaries, non-merges | none |
| `alias_alignment` | abbreviation/synonym decisions | none |
| `directional_relation` | direction-sensitive relation audit | `edge_types`, `direction`, `assertion_origins` |
| `condition_scope` | Condition nodes and their related edges | none |
| `term_probe` | honest presence/absence probe | `terms`, `expected_absent` |

## Status semantics

- `ok`: the traversal returned at least one item.
- `empty`: the expression ran and matched nothing. This is a valid honest state,
  not a failure.
- `conflict`: the conflict query found a genuine conflict or measurement
  disagreement.
- `unexpected_nonempty`: an `expected_absent` probe found a match. Investigate;
  do not hide it.
- `invalid`: unknown operator or invalid expression. `check` fails on it.

## Example domain query spec

```json
{
  "schema": "r15-query-spec/v0.1",
  "queries": [
    {"query_id": "Q1", "requirement": "shared_concepts_with_per_paper_differences",
     "operator": "shared_concepts", "params": {}},
    {"query_id": "Q2", "requirement": "performance_evidence_chain",
     "operator": "evidence_chain",
     "params": {"seed_labels_contains": ["AIMNet2", "DFTB3"],
                "edge_types": ["uses_method", "computed_with", "measured_by",
                               "reports_property", "faster_than", "more_accurate_than",
                               "predicts_structure"],
                "max_depth": 2, "max_paths": 25}},
    {"query_id": "Q3", "requirement": "conflicts_and_not_reported_boundaries",
     "operator": "conflicts_boundaries", "params": {}},
    {"query_id": "Q4", "requirement": "direction_audit",
     "operator": "directional_relation",
     "params": {"edge_types": ["faster_than", "more_accurate_than", "predicts_structure"]}},
    {"query_id": "Q5", "requirement": "empty_probe",
     "operator": "term_probe",
     "params": {"terms": ["a-term-not-in-either-paper"], "expected_absent": true}}
  ]
}
```

Do not hand-write `query_results.json`. The checker verifies that stored
signatures match an actual re-execution against the current graph hash.
