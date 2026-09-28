# To do

## Prone (event-triggered) pipeline

- [x] **Swap out the vasopressor code** for the EoL project's vasopressor code, used as is: `vasopressor_ne.py` (helpers copied verbatim from EoL `pyCLIF.py`), `outlier_config.json` (vasoactive dose ranges) and the pipeline from EoL `EoL_data_wrangler.ipynb` cell 102, embedded unchanged in `vent_ebp_prone_wrangler.ipynb`.
  - Only glue was added: loading the meds from DuckDB, sorting by time (EoL's `first`/`last` per hour depend on row order), building the per-date weight table, and taking the last value of the latest completed hour at or before each trigger.
- [ ] **Bug in the EoL helper (kept as is, needs a decision):** `get_conversion_factor` converts weight-based vasopressin units (`milliunits/kg/hr`, `milli-units/kg/hr`, `milliunits/kg/min`, `milli-units/kg/min`) by *dividing* by weight instead of multiplying. Example: 0.5 milli-units/kg/hr at 80 kg should be 0.00067 units/min but returns ~0 (rounds to 0.0), so a site that charts vasopressin this way would lose the vasopressin contribution to NE entirely. Adult sites usually chart units/min or units/hr (converted correctly). Check which units your data uses (the notebook prints the units it sees); fix in `vasopressor_ne.py` if any weight-based vasopressin units appear.
- [ ] Review two behaviors of the EoL code that were kept as is: (1) doses outside `outlier_config.json` are dropped (epinephrine > 0.1 and vasopressin > 0.1 units/min removed), which undercounts the highest-dose patients; (2) a drug not charted in an hour counts as 0 for that hour, so a running infusion without a record can be missed. Decide whether to keep them.
- [x] **ARDS inclusion gate is now a toggle; lives in the regression notebook, not the wrangler.** `ards_eligible` is always joined via `LEFT JOIN` (defaults to 0 when the classifier has no result), so it's always available as a covariate. `PRONE_REQUIRE_ARDS_ELIGIBLE` in `vent_ebp_prone_wrangler.ipynb` defaults `FALSE` (no exclusion — the parquet is a superset). `prone_filter$require_ards_eligible` in `vent_ebp_prone_regression.ipynb` defaults `TRUE` and is the actual gate for the primary analysis; set it `FALSE` there for the Barker-style population. (First tried both defaulting `TRUE` — found that made the regression-level toggle a no-op, since the wrangler had already stripped every `ards_eligible == 0` row before the parquet was written. Flipped the wrangler to `FALSE` so the regression notebook can compare both populations without re-running the wrangler.) PF threshold also changed to `<=150` (inclusive), matching Barker's exact threshold (was `<150`) — unrelated to the toggle, kept as is.
- [x] **Added a 4-way ARDS x provider-threshold comparison** to `vent_ebp_prone_regression.ipynb` (`run_prone_comparison_model`, appended cells), producing an HTML report in the same format as `prone_opp_model_summary.html`. The existing 5 sensitivity analyses are temporarily disabled (`run_sensitivity_analyses <- FALSE`) while this runs. Requires re-running `vent_ebp_prone_wrangler.ipynb` first if the parquet on disk still reflects the old `PRONE_REQUIRE_ARDS_ELIGIBLE = TRUE` default (i.e. has no `ards_eligible == 0` rows).
- [ ] Decide whether to also add `ards_eligible` to `explanatory_vars` as a model covariate (separate from the inclusion-gate toggle above). Related open question: `ask_nick.md` #9 (whether to also add Barker's second-confirmatory-measurement requirement).

## Proposed, not yet decided

- [ ] **Think more about uncertainty intervals for MOR, ICC and provider AOR/rates** (`vent_ebp_prone_regression.ipynb`, summary and provider-effect cells). Rubin's Rules pools across imputations correctly, but the within-imputation variance is approximate: MOR/ICC use a delta-method Wald SE on the provider SD (crude for a variance component), and provider AOR/rate intervals use `condVar`, which ignores uncertainty in the fixed effects and the variance component. Decide whether that is acceptable for JAMA or whether to use profile-likelihood / bootstrap intervals (and how to combine those across imputations).

- [ ] Add a `hosp_with_abg_in_network` count to the flowchart (the hospital-network exclusion is now applied at the blood-gas level, so the flow diagram lost that box).
- [ ] Decide whether the pressor reference category should be low-dose (≤ 0.1, as in Barker's Table 2) instead of "none".
- [ ] Add first-eligible-day and patient-random-intercept sensitivity analyses to the daily models (SBT, SUP, hypoglycemia, hyperglycemia).
- [ ] Check on real data how often an SBT starts before 2 pm and how often the attending changes between SBT eligibility and 2 pm, to decide whether SBT needs an event-anchored attribution.
- [ ] Consider a one-opportunity-per-patient design for SUP (trigger at vent hour 48).

## Open questions

See [ask_nick.md](ask_nick.md).
