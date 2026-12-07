# Chemistry Academic Language & Style Guide

## 1. Chemical Nomenclature & Typography Invariants

Never alter chemical identities, stoichiometry, or stereochemistry during editing:

- **Formulas & Ions**: Preserve subscripts, superscripts, charges, and LaTeX `\ce{...}` / `$...$` blocks verbatim (e.g., `H2O`, `CO2`, `Fe(III)`, `Pd(OAc)2`, `[Ru(bpy)3]2+`).
- **Stereochemistry & Locants**: Keep *R*/*S*, *E*/*Z*, *cis*/*trans*, *syn*/*anti*, *o*-/*m*-/*p*-, *n*-/*iso*-/*tert*-, and numbering locants (`2,2'-bipyridine`, `1,4-addition`) exact.
- **Isotopes & Nuclei**: Preserve mass numbers and NMR nuclei (`13C`, `1H`, `19F`, `31P`).
- **Latin & Physical Constants**: Keep standard italics where applicable (*in situ*, *in operando*, *in vacuo*, *et al.*, *p*Kₐ, *K*ₘ, *k*cat, *R*f, *m/z*).

## 2. Units, Conditions & Experimental Reporting

- **Spacing**: Insert a space between value and unit (`25 °C`, `10 mL`, `0.5 mmol`, `1.2 equiv`, `400 MHz`), except `%` (`92%`, not `92 %`) and `°` in angles (`90°`).
- **Reaction Conditions**: Standardize phrasing such as `room temperature (rt)` or `25 °C`, `under an N2 atmosphere` (not `under N2 protection` — common Chinglish), `stirred for 12 h` (not `reacted for 12 hours` when describing mixing/stirring).
- **Spectroscopic & Analytical Data**: Preserve NMR/HRMS/IR peak strings verbatim; only fix surrounding prose.
- **Yields & Selectivity**: Distinguish `yield` (isolated vs. NMR yield), `conversion`, `ee` (enantiomeric excess), and `dr` (diastereomeric ratio) — never swap these terms.

## 3. Common Chemistry Chinglish / Draft Fixes

| Draft / Non-idiomatic | Preferred ACS / RSC / Angewandte Style |
| :--- | :--- |
| `under N2 protection` | `under an N2 atmosphere` / `under nitrogen` |
| `reacted at 80 °C for 6 h` | `heated at 80 °C for 6 h` / `stirred at 80 °C for 6 h` |
| `The structure was characterized by 1H NMR.` | `The product was characterized by 1H NMR spectroscopy.` |
| `It obviously shows high catalytic activity.` | `The catalyst exhibits high activity (TOF = ...).` (flag if no metric) |
| `Because of steric hindrance, so the yield decreased.` | `Owing to steric hindrance, the yield decreased.` |
| `get a high yield` | `afforded the product in high yield` / `achieved a high yield` |

## 4. Section Tense Conventions (ACS / RSC)

- **Abstract & Introduction**: Present tense for established chemical principles; present perfect for prior literature; past tense for what this work accomplished (*Herein, we report...* or *We synthesized...*).
- **Experimental / Methods**: Past simple (*was added dropwise*, *was purified by flash column chromatography*).
- **Results & Discussion**: Past simple for observed results (*afforded 3a in 88% yield*); present simple for referring to schemes/figures/tables (*Scheme 1 illustrates...*, *Table 1 summarizes...*) and mechanistic interpretations (with appropriate hedging: *suggests*, *is consistent with*, *presumably proceeds via*).
