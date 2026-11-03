# To do

Plan for the 10/26 meeting changes: [plans/261029_plan.md](plans/261029_plan.md). Status below is from the implementation on 11/02; **nothing has been run on real data** (the parquet and DuckDB files are not on the development machine). Everything with logic was checked on hand-built cases or simulated data: `python tests/test_prone_day.py`, `Rscript tests/crossed_random_effects_check.R`, and the end-to-end dry runs in `tests/e2e/` (see README).

## Done (implemented, tested on synthetic / hand-built data)

- [x] Cohort rebuild: the set-tidal-volume rule, the IBW exclusion and the Task 14 non-VC counts are gone from `vent_ebp_wrangler.ipynb`; Figure 1 numbers rewritten. LTVV columns are legacy.
- [x] Day-level prone: `prone_day.py` + wrangler cell "Day-level prone opportunities" + regression "Prone model" (outcome `prone_credit`). Event-triggered notebooks archived (`archive/`).
- [x] Prone sensitivities: ARDS classifier (days on or after enrollment), day one only, 07:00-19:00 window, complete days, first 72 h, attendings >= 50 days, hospitalization intercept.
- [x] ICU type in all five daily models; unmatched ADT rows now stay missing instead of `general_icu`.
- [x] SUP sensitivity (one opportunity per patient, vent hour 48-72, attending at hour 72) and a dosing diagnostic (`13_sup_dosing.csv`).
- [x] Hyperglycemia: direction confirmed (flag is TWA > 180; "at or below 180" described the avoidance outcome, wording fixed); first-controlled-glucose sensitivity (drops never-controlled hospitalizations).
- [x] Hospitalization intercept sensitivity for all daily models; `fit_glmer_model` takes several random effects; `summarize_model` picks the attending variance by name and puts every variance in the ICC denominator; `crossed_random_effects_check.R` confirms the formula is crossed.
- [x] Pooled provider effects, risk- and reliability-adjusted rates and caterpillar plots for all five models; fit health (singular / convergence messages), package versions and the NNT definition in the summary report.
- [x] JAMA-style Table 1 (`table1.py`): cohort, prone days, prone hospitalizations.
- [x] Aggregate diagnostics updated for the new prone gate, SUP and glucose sensitivities.

## First site run (needs the real data)

- [ ] Back up the 10/13 `LPV_final_data.parquet` and results before the rebuild overwrites them.
- [ ] Run `vent_ebp_wrangler.ipynb` then `vent_ebp_regressions.ipynb` top to bottom; compare counts with the 10/13 baseline (cohort effects first, then the prone change). SBT eligible / delivered counts should rise (pressure-mode days now have rows).
- [ ] Read the wrangler's printed checks: the SBT CPAP blank-pressure-support table, the ICU-type no-match count, the SUP 36 h-lookback diagnostic, `prone_flowchart_counts.csv`, `ebp_diagnostics/` (integrity checks must all pass).
- [ ] Hypoglycemia MOR (1.077 on 10/13, about 1.02 later): run `compare_lme4_fits.R` on `intermediate_outputs/hypo_data_for_refit.rds` under the old and the new lme4 / Matrix; then pin the version in `r_requirements.yaml` (currently `r-lme4=1.1_37`). Ask which lme4 the site machine had on 10/13.
- [ ] Hospitalization intercept: read the variance components from the real crossed fits. In the 10/13 event-level run the printed ICC (0.008) and MOR (1.33) together implied a hospitalization variance near 8, which is too large to be identified by clusters of about two opportunities. The same signature appeared in simulation: with a near-ceiling outcome (98% adherent) the hospitalization variance ran off while the MOR barely moved and the ICC fell about tenfold. The summary report now prints the other random-effect variance next to the fit health.
- [ ] Check how often an SBT starts before 14:00 and how often the attending changes between eligibility and 14:00 (decides whether SBT needs its own attribution).
- [ ] Look at the real ARDS sensitivity: `t_enrollment` can equal the first prone time, so the enrollment day can be prone by construction (inflates the day-level sensitivity rate).

## Waiting on a decision

- [ ] **Q6 (Nick):** what counts as "proned within 24 h of the first qualifying gas" (`ask_nick.md` #11). Default option B (`PRONE_ENTRY_PRONE_RULE = 'any_record'`); only the day-one entry gate depends on it.
- [ ] Once-daily SUP dosing in the hour 48-72 window (look at `13_sup_dosing.csv` and the 36 h-lookback diagnostic first), and whether held / not-given doses should be excluded from the SUP view.
- [ ] SBT: whether a CPAP row with a blank pressure-support value should count as a delivered trial (it fails `PS <= 8` today).
- [x] **Day-one attending for prone: settled 11/02.** Day one is credited to the attending 5 h after intubation, as for every daily EBP; later days use the 14:00 attending. This is what the code already does (no change). The old "14:00 attending owns the whole day" wording was corrected in the docs.
- [ ] Hospital for a stitched stay (first hospital today); as-of-gas covariates for prone (daily values today); imputation shared by five outcomes with no outcome in the imputation model.

## Proposed, not decided

- [ ] First-eligible-day sensitivity for the SBT, SUP, hypoglycemia and hyperglycemia models.
- [ ] MICU-only glucose runs (MICU-only raised the MOR in the LPV paper).
- [ ] Admission-year odds ratios around PROSEVA (needs a run with no 2014 floor); CRRT / devices as a severity marker.
- [ ] Uncertainty intervals for MOR, ICC and provider AOR / rates: MOR/ICC use a delta-method Wald SE on the attending SD (crude for a variance component) and AOR/rate intervals use `condVar`, ignoring uncertainty in the fixed effects and variance component. Decide whether profile-likelihood or bootstrap intervals are needed for JAMA.
- [ ] Add a `hosp_with_abg_in_network` style count to the prone flowchart if the network exclusion matters there.
- [ ] Plots and the trends/sites section (next meeting).

## Housekeeping

- [ ] `temp/` holds old notebook copies (`ebp_wrangler`, `ebp_regressions`); remove if no longer needed.
- [ ] Forest-plot axis ranges for the newer models are placeholders copied from Prone.
- [ ] `sf_ratio` is an explanatory variable but is not in `vars_for_impute`, so rows with a missing SF ratio drop out of every model; confirm that is intended.

## Open questions

See [ask_nick.md](ask_nick.md).
