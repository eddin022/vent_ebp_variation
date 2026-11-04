# To do

Plan for the 10/26 meeting changes: [plans/261029_plan.md](plans/261029_plan.md). Status below is from the implementation on 11/02; **nothing has been run on real data** (the parquet and DuckDB files are not on the development machine). Everything with logic was checked on hand-built cases or simulated data: `python tests/test_prone_day.py`, `Rscript tests/crossed_random_effects_check.R`, and the end-to-end dry runs in `tests/e2e/` (see README).

## Done 11/03 (Nick's answers in `plans/261103.md`; see `plans/261103_status.md` for item by item)

- [x] Prone day-one gate now matches Anna: first qualifying gas within 36 h, second 12-24 h later, or proned within 24 h of the first gas; procedural location in the 48 h before excluded. Q6 settled (option B).
- [x] Prone covariates (pH, pCO2, SF ratio, hospital, ICU type) measured at the day's first qualifying gas; prone sample imputed on its own.
- [x] Tracheostomy: every day from a hospitalization's first tracheostomy record on is removed (was: only days whose anchor record was flagged).
- [x] SBT credit: any PS/CPAP/T-piece record after eligibility with no paralytic in the 2 h before; no 30 min hold; extubated with no trial is credited. PS <= 8 / PEEP <= 8 limits are a switch with both versions always built.
- [x] Abstract summary figure (two-panel dot plot: adjusted adherence of the 10th vs 90th percentile attending, MOR with CI and ICC): last cell of the regression notebook, `create_summary_figure`; writes `summary_figure_attending_variation.png/.pdf/_values.csv`. Check the layout on the real results (row labels, axis limits).
- [x] Attending entry (Nick, 11/03): **both** rules apply. The base rule (>= 25 day-one patients, in the wrangler `data` cell) is kept, and each model additionally requires `MIN_PROVIDER_OPPORTUNITY_DAYS = 10` days of its own opportunity. (I had removed the base rule earlier on 11/03; restored.)
- [x] First-eligible-day sensitivity (SBT, SUP, hypoglycemia, hyperglycemia); SBT refit with the other PS/PEEP definition.
- [x] Counts for Wednesday: `prone_timing_counts.csv` (afternoon gases, pronings between midnight and 06:00), `sbt_flowchart_counts.csv` (days that flip if the limits are dropped, eligible days with no daily row).
- [x] Hand-built tests: `tests/test_sbt_view.py` runs the notebook's SBT SQL on small cases; entry-gate, covariate-at-gas and timing cases added to `tests/test_prone_day.py`.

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
- [ ] Look at the real ARDS sensitivity: `t_enrollment` can equal the first prone time, so the enrollment day can be prone by construction (inflates the day-level sensitivity rate).

## Waiting on a decision

- [x] **Nick (`ask_nick.md` #12): settled, keep the base 25 day-one rule on top of the 10 opportunity days.** Optional: per-model sensitivity with attendings who have at least 25 distinct patients.
- [x] **Q6 (Nick): settled 11/03, option B** (`PRONE_ENTRY_PRONE_RULE = 'any_record'`).
- [ ] **Wednesday 11/05:** (1) prone credit window for afternoon gases (read `prone_timing_counts.csv`), (2) SBT PS <= 8 / PEEP <= 8 limits keep or drop (read `sbt_flowchart_counts.csv` and the SBT limits sensitivity), (3) is 10 opportunity days still the right per-model minimum on top of the base 25 rule, (4) eligible SBT days with no daily row (extubated before 14:00), (5) comfort-care extubations get SBT credit.
- [ ] Once-daily SUP dosing in the hour 48-72 window (look at `13_sup_dosing.csv` and the 36 h-lookback diagnostic first), and whether held / not-given doses should be excluded from the SUP view.
- [ ] SBT: a CPAP row with a blank pressure-support value fails the `PS <= 8` limit but counts without the limits; resolved by the Wednesday limits decision.
- [x] **Day-one attending for prone: settled 11/02.** Day one is credited to the attending 5 h after intubation, as for every daily EBP; later days use the 14:00 attending. This is what the code already does (no change). The old "14:00 attending owns the whole day" wording was corrected in the docs.
- [ ] Imputation shared by the four other outcomes with no outcome in the imputation model (prone is imputed on its own sample). Hospital for a stitched stay and as-of-gas covariates for prone are settled 11/03 (at the gas).

## Proposed, not decided

- [ ] MICU-only glucose runs (MICU-only raised the MOR in the LPV paper).
- [ ] Admission-year odds ratios around PROSEVA (needs a run with no 2014 floor); CRRT / devices as a severity marker.
- [ ] Uncertainty intervals for MOR, ICC and provider AOR / rates: MOR/ICC use a delta-method Wald SE on the attending SD (crude for a variance component) and AOR/rate intervals use `condVar`, ignoring uncertainty in the fixed effects and variance component. Decide whether profile-likelihood or bootstrap intervals are needed for JAMA.
- [ ] Add a `hosp_with_abg_in_network` style count to the prone flowchart if the network exclusion matters there.
- [ ] Plots and the trends/sites section (next meeting).

## Housekeeping

- [ ] `temp/` holds old notebook copies (`ebp_wrangler`, `ebp_regressions`); remove if no longer needed.
- [ ] Forest-plot axis ranges for the newer models are placeholders copied from Prone.
- [ ] `sf_ratio` is an explanatory variable but is not in `vars_for_impute`, so rows with a missing SF ratio drop out of the four non-prone models; confirm that is intended. (The prone model imputes it.)

## Open questions

See [ask_nick.md](ask_nick.md).
