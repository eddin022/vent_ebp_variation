# To do

## Prone (event-triggered) pipeline

- [x] **Vasopressor level (and code status) removed again.** The EoL norepinephrine-equivalent code (`vasopressor_ne.py`, `outlier_config.json`, embedded in `vent_ebp_prone_wrangler.ipynb`) and the code-status join were added as covariates, then permanently removed — from the wrangler (no longer computed at all) and from every model's `explanatory_vars`/`factor_vars`/`reference_levels` in `vent_ebp_prone_regression.ipynb`. In Barker's own model, code status was significant (OR 0.17, 95% CI 0.06–0.48) but vasopressor dose was not (CIs crossed 1); both are dropped regardless. This also resolves the two items previously tracked here about EoL helper quirks (weight-based vasopressin unit bug, dropped-outlier-dose behavior) — moot now that the code is gone. If vasopressor level is ever re-added, re-check both before reusing `vasopressor_ne.py` as is.
- [x] **ARDS inclusion gate is now a toggle; lives in the regression notebook, not the wrangler.** `ards_eligible` is always joined via `LEFT JOIN` (defaults to 0 when the classifier has no result), so it's always available as a covariate. `PRONE_REQUIRE_ARDS_ELIGIBLE` in `vent_ebp_prone_wrangler.ipynb` defaults `FALSE` (no exclusion — the parquet is a superset). `prone_filter$require_ards_eligible` in `vent_ebp_prone_regression.ipynb` defaults `TRUE` and is the actual gate for the primary analysis; set it `FALSE` there for the Barker-style population. (First tried both defaulting `TRUE` — found that made the regression-level toggle a no-op, since the wrangler had already stripped every `ards_eligible == 0` row before the parquet was written. Flipped the wrangler to `FALSE` so the regression notebook can compare both populations without re-running the wrangler.) PF threshold also changed to `<=150` (inclusive), matching Barker's exact threshold (was `<150`) — unrelated to the toggle, kept as is.
- [x] **Ran a 4-way ARDS x provider-threshold comparison and a case-mix-covariates x 2014-floor comparison** as two temporary ad hoc sections appended to `vent_ebp_prone_regression.ipynb` (`run_prone_comparison_model`, `run_prone_covariate_year_comparison_model`). Findings folded into the primary model: `prone_filter$require_ards_eligible = TRUE`, `prone_filter$min_admit_year_enabled = TRUE`, `prone_filter$min_provider_opportunities = 10`, covid/code status/pressor level/pf_ratio excluded as covariates (see the entries above). Both temporary sections, and the now-dead `data_raw_for_comparison` snapshot they used, have been removed from the notebook.
- [ ] Decide whether to also add `ards_eligible` to `explanatory_vars` as a model covariate (separate from the inclusion-gate toggle above). Related open question: `ask_nick.md` #9 (whether to also add Barker's second-confirmatory-measurement requirement).

## Proposed, not yet decided

- [ ] **Think more about uncertainty intervals for MOR, ICC and provider AOR/rates** (`vent_ebp_prone_regression.ipynb`, summary and provider-effect cells). Rubin's Rules pools across imputations correctly, but the within-imputation variance is approximate: MOR/ICC use a delta-method Wald SE on the provider SD (crude for a variance component), and provider AOR/rate intervals use `condVar`, which ignores uncertainty in the fixed effects and the variance component. Decide whether that is acceptable for JAMA or whether to use profile-likelihood / bootstrap intervals (and how to combine those across imputations).

- [ ] Add a `hosp_with_abg_in_network` count to the flowchart (the hospital-network exclusion is now applied at the blood-gas level, so the flow diagram lost that box).
- [ ] Add first-eligible-day and patient-random-intercept sensitivity analyses to the daily models (SBT, SUP, hypoglycemia, hyperglycemia).
- [ ] Check on real data how often an SBT starts before 2 pm and how often the attending changes between SBT eligibility and 2 pm, to decide whether SBT needs an event-anchored attribution.
- [ ] Consider a one-opportunity-per-patient design for SUP (trigger at vent hour 48).

## Open questions

See [ask_nick.md](ask_nick.md).
