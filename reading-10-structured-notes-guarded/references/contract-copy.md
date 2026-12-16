# Contract copy provenance（StructuredNotes/v1 schema）

- Shared contract (authoritative, owned by the center agent):
  `arena/shared/structured-notes/structured-notes.schema.json`
- Copy shipped with this Skill: `references/structured-notes.schema.json`
- Both files are byte-identical. SHA256:
  `372b2e8a45247a342b15dfbe86a4bf1aa2a1f5dbdcba7db1fd4e005a28f839f1` (7760 bytes)

Why a copy: `scripts/r10_gate.py` used to resolve the schema through
`Path(__file__).resolve().parents[3] / "shared" / ...`. That only holds for the repository layout
`arena/skills/reading-10/scripts/`. Once the Skill is deployed as `<run>/skills/weekly-skill`,
`parents[3]` becomes the run directory and the lookup fails, so the json-schema check was recorded
as skipped while the gate still reported success. v0.1.1 resolves the schema from `references/`
first and keeps the old location as the last fallback.

Sync rule: if the shared schema changes, update the copy in the same change and restate its hash
here. The Skill does not change `StructuredNotes/v1` semantics on its own.
