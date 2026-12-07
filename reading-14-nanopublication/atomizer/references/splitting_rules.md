# Atomic Splitting Rules and Examples

## Example 1: Splitting Coordinated Results + Method Warnings

### Bundled Source Text (Do Not Emit as One Claim)
> "We found an RMS error of 6.4 ± 0.3 kJ/mol and a Pearson R of 0.933 ± 0.008; meanwhile, MBAR is recommended as the best general-purpose estimator while EXP should be avoided due to asymmetric bias."

### Correct Atomic Split

1. **Claim 1 (`finding`)**: FreeSolv v0.5 calculated hydration free energies have an RMS error of 6.4 ± 0.3 kJ/mol compared with experiment.
   - `evidence_quote`: "a root-mean-square (RMS) error of 6.4 ± 0.3 kJ·mol-1"
   - `location`: `2017-FreeSolv.pdf`, page 5, `FreeSolv Hydration Free Energy Results`

2. **Claim 2 (`finding`)**: FreeSolv v0.5 calculated hydration free energies have a Pearson R of 0.933 ± 0.008 against experiment.
   - `evidence_quote`: "a Pearson R value of 0.933 ± 0.008"
   - `location`: `2017-FreeSolv.pdf`, page 5, `FreeSolv Hydration Free Energy Results`

3. **Claim 3 (`method`)**: MBAR is recommended as the preferred general-purpose alchemical free energy estimator.
   - `evidence_quote`: "we recommend MBAR as the best and most reliable general-purpose estimator."
   - `location`: `2017-FreeSolv.pdf`, page 4, `Considerations for Successful Alchemical Calculations`

4. **Claim 4 (`boundary`)**: EXP should generally be avoided for free energy estimation because of asymmetric bias and sensitivity to distribution tails.
   - `evidence_quote`: "EXP should generally be avoided because of its asymmetric bias and sensitivity to the tails of the distribution."
   - `location`: `2017-FreeSolv.pdf`, page 3, `THEORY AND PRACTICAL ASPECTS`

## Example 2: Splitting Bundled Method Subsystems & Keeping Complete Schedules

### Bad (Bundled Subsystems + Truncated Schedule)
> Statement: "Simulations used PME cutoff 1.2 nm, vdW cutoff 1.0 nm, friction tau_t 2.0 ps, and a 20-state vdW lambda schedule."
> Evidence quote: "vdW lambda schedule: 0.0, 0.0, 0.0, 0.0, 0.0..." (TRUNCATED!)

### Good (Split by Subsystem + Full Verbatim Quote)

1. **Claim M1 (`method`)**: Electrostatics in GROMACS 4.6.7 used PME with a 1.2 nm cut-off, PME order 6, and 0.10 nm Fourier spacing.
   - `evidence_quote`: "PME cut-off: 1.2 nm. PME order: 6. Fourier spacing = 0.10 nm"
   - `location`: `je7b00104_si_001.pdf`, page 2, `Section V (Electrostatics)`

2. **Claim M2 (`method`)**: Van der Waals interactions used a 1.0 nm cut-off switched at 0.9 nm with DispCorr = AllEnerPres.
   - `evidence_quote`: "Cut-off: 1.0 nm. Switch at 0.9 nm. DispCorr = AllEnerPres"
   - `location`: `je7b00104_si_001.pdf`, page 2, `Section V (vdW interactions)`

3. **Claim M3 (`method`)**: Langevin friction used tau_t = 2.0 ps and pressure used the Parrinello-Rahman barostat (tau_p = 10 ps, compressibility = 4.5e-5 bar^-1).
   - `evidence_quote`: "Friction coefficient = mass_particle/tau_t, tau_t = 2.0 ps. Parrinello-Rahman barostat: tau_p = 10 ps and compressibility = 4.5 * 10^-5 bar^-1."
   - `location`: `je7b00104_si_001.pdf`, page 2, `Section V (General information)`

4. **Claim M4 (`method`)**: Free energy calculations used a 20-state vdW lambda schedule from 0.0 to 1.0.
   - `evidence_quote`: "vdW lambda schedule: 0.0, 0.0, 0.0, 0.0, 0.0, 0.05, 0.1, 0.2, 0.3, 0.4, 0.5, 0.6, 0.65, 0.7, 0.75, 0.8, 0.85, 0.9, 0.95, 1.0"
   - `location`: `je7b00104_si_001.pdf`, page 2, `Section V (Free Energy calculation control parameters)`

## Example 3: Preserving Qualitative Figure Trends & Data-Availability Boundaries

- **Figure Trend (`finding`, `figure_qualitative_only`)**: Figure 3 shows that solutes with strong conformational shifts upon hydration (such as 2-nitrophenol, ketoprofen, xylose, mannitol, and d-glucose) exhibit large negative conformational enthalpy components (Delta H_conf^hyd) with corresponding T*Delta S_hyd terms.
- **Data-Availability Boundary (`boundary`)**: Experimental hydration enthalpies and entropies are not available for every compound in FreeSolv (only 11 compounds from ORCHYD have experimental enthalpy/entropy values).
