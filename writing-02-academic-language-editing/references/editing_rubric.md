# Academic Language Editing Rubric

## 1. Edit Taxonomy (`edit_type`)

Use standardized labels in `change_log` so reviewers can filter changes cleanly:

- `grammar`: Subject-verb agreement, tense, voice, articles (`a/an/the`), prepositions, singular/plural.
- `syntax`: Sentence structure, clause linking (e.g., removing `Because... so...` or `Although... but...`), dangling modifiers, parallel structure.
- `lexicon`: Word choice, academic collocations, replacing informal/vague words (*get*, *a lot of*, *big*, *very*) with precise scholarly terms.
- `conciseness`: Removing redundant filler (*in order to*, *it is worth noting that*, *due to the fact that*) without losing meaning.
- `terminology`: Enforcing document-wide term, abbreviation, hyphenation, and symbol consistency.
- `punctuation_mechanics`: Commas, semicolons, en/em dashes, US vs. UK spelling consistency, spacing around units/symbols.
- `register_and_hedging`: Adjusting tone to formal academic prose while preserving exact epistemic strength.

## 2. Epistemic Hedging Preservation Scale

Never shift a claim across tiers without flagging the author:

| Tier | Typical Markers | Rule |
| :--- | :--- | :--- |
| **Strong / Established** | *demonstrates, proves, establishes, confirms* | Keep strong; do not weaken unless grammatically broken. |
| **Moderate / Empirical** | *indicates, shows, reveals, supports* | Maintain empirical neutrality. |
| **Tentative / Hedged** | *suggests, may, might, could, appears to, is likely to* | Never upgrade to *shows* or *proves*. |
| **Statistical** | *significantly (p < 0.05), correlated, associated with* | Keep *significantly* only for statistical tests; never conflate correlation with causation (*associated with* -> *causes*). |

## 3. Common Bilingual (Chinese-to-English) Pitfalls

1. **Double Conjunctions**: `Because ... so ...`, `Although ... but ...` -> keep only one conjunction.
2. **Dangling / Topic-Comment Openings**: `In this paper, it proposes...` -> `In this paper, we propose...` or `This paper proposes...`.
3. **Unnecessary Intensifiers**: Overuse of `obviously`, `clearly`, `greatly`, `very`, `huge` -> remove or replace with quantitative/specific phrasing.
4. **Modal vs. Adverb Confusion**: `maybe` vs. `may be`; `everyday` vs. `every day`.
5. **Tense Drift in Methods/Results**: Switching randomly between past and present for completed experiments.

## 4. Minimal-Edit Guardrail

- Prefer targeted word/phrase fixes over full-sentence rewrites whenever the original structure is sound.
- Do not alter LaTeX macros (`\ref{}`, `\cite{}`, `\label{}`, `$...$`), Markdown links, or code spans.
