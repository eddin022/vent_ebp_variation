# To do

Plan for the 11/09 meeting changes: `plans/261110_plan.md` (gitignored); Nick's answers: `plans/261110_questions_for_nick.md`. Status below is from the implementation of 11/11. **Nothing has been run on real data**: every rule is tested on hand-built cases, a synthetic mini CLIF dry run (`tests/e2e/`) executes all wrangler and regression cells, and the known attending effects are recovered there. Run `python tests/run_all.py` for the tests.

## Done 11/10-11/11 (shifts and the Barker prone design)

- [x] Every model on 7 AM to 7 AM shifts with the shifted provider (`SHIFT_START_HOUR = 7`; 0 reproduces calendar days). The daily table, the 5 h day-one anchor and the 14:00 rule are gone; `date` now means the shift start date.
- [x] Prone: primary = Time 0 row (Barker's windows) + shift rows; secondary = Time 0 only; starter-only credit, 4 h rule, 1 h episode merge, "should be proned" state, late-onset entry, inherited-credit sensitivity. Procedural-location exclusion dropped (count only).
- [x] Gas settings: FiO2 / PEEP from the draw hour and the 2 h before (nearest hour within 2 h when the draw hour has no FiO2); no earlier position record = supine unless the first record is prone.
- [x] SBT: screen 1-7 AM, two 6 h chances, screen 2, PS/PEEP limits off, comfort care or death within 12 h removes the shift, thresholds strict as in Nick's email.
- [x] SUP: one row per patient at hour 48, given doses after intubation only, covariates from the first 24 h of ventilation; the daily model after hour 48 is a sensitivity.
- [x] Glucose on shifts clipped to ventilated time, valid range > 0, >= 4 h on the ventilator per shift.
- [x] Covariates measured before the row's anchor for every model (pH, pCO2, SpO2, SF ratio, BMI); SF ratio imputed in every model; loud row-count check after each fit.
- [x] Attrition: drop-reason table, per-gas criteria counts, rule ladder (S0-S4), flow counts, before/after attending table for the base 25 rule (`base_rule_attending_before_after.csv`, real IDs for Nick); all of it, plus glucose counts, is collected in `output_to_box/for_nick/` with a `meaning` column per row and the manifest `FOR_NICK.txt` (`nick_outputs.py`, test `test_nick_outputs.py`), provider-table checks, hourly-table FiO2 unit check, waterfall forward-fill test.
- [x] Tests: `tests/test_prone_phase1.py`, `test_prone_shifts.py`, `test_prone_audit.py`, `test_sbt_shifts.py`, `test_sup_shifts.py`, `test_invariants.py`, `test_oracle_shift_rows.py` / `test_oracle_sbt.py` / `test_oracle_time0.py` / `test_oracle_glucose.py` (naive independent re-implementations compared on random cohorts), `test_shift_table.py`, `test_covariates_anchor.py`, `test_glucose_view.py`, `test_waterfall_ffill.py`, `test_regression_helpers.R`, `test_docs_consistency.py`, `test_exports.py`, `test_decision_coverage.py`.

## Done 12/17 (Nick's email answering Casey's comments on the 261215 page; plan `plans/261217.md`; tested on hand-built cases and the mini CLIF dry run, not yet rerun on real data)

- [x] Main text: Table 1, Figure 1 cohort flow, Figure 2 MOR | ICC (NNT column dropped), Figure 3 rates by year (Figure 2 panel order, every panel with its year axis, one-line legend).
- [x] Supplement: Table S1 (every model with the NNT and fit health), Figures S1-S8 (four panels per primary model, letters instead of titles; the old Figure 3 is S1 A), Tables S2-S9 (ORs, race included).
- [x] Every figure as PNG, PDF and TIFF; `output_to_box/manuscript_output/{main,supplement}/` named by final number, with `MANIFEST.txt`; cross-checks 7 (files) and 8 (MORs = 261215).
- [x] `methods_draft.md`: full paper; M Health Fairview, IRB, STROBE, PROSEVA 2014 sentence, code link; figure list; fit-health footnote.
- [ ] Casey: `casey_to_do.md` (IRB wording vs the letter, repo visibility, final run, Box upload for Claire, reply to Nick).

## Done 11/24 (Nick's reply to the summary page; `meetings/261124.md`, `plans/261124.md`; tested on hand-built cases and the mini CLIF dry runs, not yet rerun on real data)

- [x] Prone: three models, **Prone: Initial (Time 0) the primary**, Prone: Subsequent (shift rows), Prone: All (both); each its own attendings; the shift-only sensitivity is now Subsequent.
- [x] Prone: the count of credited Time 0 rows proned before the criteria-met gas (by owner) and the criteria-met-owner sensitivity (`prone_*_a1`, its own imputation); the transfer exclusion on Initial too; the timeout and low-FiO2 rows' covariates at their own anchor (own imputations); the 157 rows without a shift row split by reason; the hospital from the shift row when the gas hour has none.
- [x] SUP: two eras (2011-2021, 2022-2025) as the main result, all years in the supplement, "from 2022" retired, SUP daily split; by hospital = the rate-band table, no per-hospital fits.
- [x] SBT: the 4-of-6 non-PS sensitivity (`sbt_screen_non_ps_hours`); `for_nick/sbt_race_counts.csv`; `for_nick/race_odds_ratios_all_models.csv` (eight models).
- [x] Glucose: `hyper_first_controlled` ON, its diagnostics gate fixed (the 4 h rule); NNT "not meaningful" at MOR 1.00.
- [x] Figures: one MOR figure with the eight primary rows; rates by admission year (raw and adjusted, per practice and one panel figure).
- [x] Fixes: the manifest is rebuilt after the regressions; the 1,923 vs 1,972 attendings explained (either rule vs the new rule); the legacy Task 8 / 9 outputs go to `intermediate_outputs/` only; `methods_draft.md`.
- [x] Rerun on real data (261125); summary page with the three questions (https://claude.ai/artifact/4caZJfnHYFJriV3b6Gm8j3); all three settled 11/25.

## Done 11/25 (meeting with Nick, `meetings/261125.md`; wrap-up plan `plans/261125.md`; tested on hand-built cases and the mini CLIF dry runs, not yet rerun on real data)

- [x] SUP: the daily model after hour 48 in two eras is the primary SUP result (own sections, the MOR figure, the race table, rates by year, diagnostics, flow counts per era, a daily by-hospital rate-band table); the hour-48 models are the supplement; the `sup_daily` switch retired.
- [x] Quasi-separation: "cannot calculate" in the OR tables (|log OR| > log 1000 or SE > 10), left out of the forest plots, flagged in the race table.
- [x] Pooled-sparse-levels sensitivity on both SUP daily eras (`sup_pooled_levels`, `pool_sparse_levels`), merged levels in `for_nick/sup_pooled_levels_merged.csv`.
- [x] The prone rows without a shift row split by named reason (`prone_audit.unlinked_reasons`), with Time 0 examples printed in the notebook only.
- [x] MOR figure grouped by practice, p10 / p90 labels beside their points, a supplement version with the hour-48 SUP rows; the rates-by-year legend on two rows.
- [x] DST test for the daily SUP window (naive wall-clock: no change needed).
- [x] Kept: the row-type term in Prone: All; the 48 h timeout as the priority sensitivity; Prone: Subsequent = every shift row; a preemptive prone keeps its Time 0 credit.
- [ ] Casey: commit, back up the 261125 parquet, run the final pipeline, read the unlinked-row examples (decide if the reason is not "no ICU IMV hour"), set up next week's meeting.
- [x] Final results page from 261130 (https://claude.ai/artifact/U8Damh3zqUetgEVSEjGumG); the SUP credit window settled at 48 h (Casey 12/01).

## Done 12/14 (Casey's 12/01 comments on the 261130 page; plan `plans/261214.md`; tested on hand-built cases and the mini CLIF dry runs, not yet rerun on real data)

- [x] The 42 Time 0 rows with no shift row (shift attending fails the base rule, no attending, gas before the ICU hours) are moved to the hospitalization's next shift row (`prone_audit.relink_time0_to_next_shift`); moved / not moved counts in the prone flow table. Reason renamed `shift_attending_fails_base_rule`.
- [x] SUP pooling: a lone sparse level merges with the smallest other non-reference level (the variable is dropped when there is none); per-imputation fixed effects (`ebp_diagnostics/15_sup_daily_fe_by_imputation.csv`); level counts per era (`16_sup_daily_level_counts.csv`, rate bands); SUP daily 2011-2021 without the ICU-type term (`sup_no_icu_type`).
- [x] Figure 1 = the MOR | ICC figure (ATS abstract style) with a results table beside it (MOR and ICC with 95% CI, adherence, NNT, rows); SUP labels say "(daily)"; the rates legend names; Figure 3 = Prone: Initial fixed effects (`figure3_prone_initial_fixed_effects.png` / `.pdf`). Race table to the supplement (`methods_draft.md`).
- [x] Pre-commit review (12/14): Figure 3 on a log axis fitted to the data (the 0-5 axis had silently dropped pH, SARS-CoV-2 and four hospital intervals); every forest plot names a value beyond its axis; the relink exercised in the mini CLIF; NNT footnote, race section, prone docs, diagnostics README.
- [x] Casey 12/14: pH per 0.1 unit; the reference hospital in every OR table and forest plot; the cohort flow figure (`figure_cohort_flow.png`); Table 1 = the analytic cohort in one Overall column (`table1_cohort.html`), the by-mortality tables S1-S3 with small cells suppressed.
- [x] Aggregate check files for checking the work after the site run (no PHI): `ebp_diagnostics/17_check_counts.csv` (wrangler gates, relink detail, Table 1 counts), `18_cross_checks.csv` (PASS / FAIL between the wrangler, Table 1, the flow figure, Figure 1, Figure 3 and the models), `19_covariate_units.csv` (unit plausibility, pH x 10), `20_forest_plot_axes.csv`.
- [ ] Casey: commit, run the pipeline on the site server, send back `ebp_diagnostics/17`-`20` (every cross-check should PASS), read diagnostics 15 / 16 and the no-ICU-type MOR for the pooling question; check Figure 3, the flow figure and Table 1.

## 12/15 (review of `output_to_box/261215`)

- [x] Read 261215: 77 / 77 cross-checks and 25 / 25 integrity checks pass; flow 51,957 -> 24,666 -> 23,739 -> 21,659 -> 20,968 -> 19,418 stays.
- [x] FIXED 12/15 (tests: equal to mitml with the same terms, toy fits with a dropped term, cross-check 6 on all 11 models; rerun `--steps regressions`). BUG: `pool_fixed_effects` (mitml 0.4-5) pooled coefficients by POSITION; SUP daily 2011-2021 had ICU "mixed specialty" (imputed rows only) in fits 1 and 5, not 2-4, so its OR table, forest plot and race row are scrambled (Black race 0.63 per fit, published 0.71 (0.15-3.49)). MOR / ICC not affected. Fix: pool by term name, "cannot calculate" for a term missing in any fit, a cross-check that every fit has the same terms; rerun the regression notebook only.
- [x] `raw_table_profile.py`: aggregate profile of the raw tables for checking the cohort (`output_to_box/raw_profile/`).
- [x] Regression rerun 12/15 with the fix: 88 / 88 cross-checks pass (all 11 "matched by term name"); SUP daily 2011-2021 Black race 0.63 (0.56-0.71), ICU mixed specialty "cannot calculate" with its footnote, race CSV corrected; MORs unchanged.
- [x] Raw profile read 12/15: its funnel equals the wrangler's (51,957; 24,666). Last step (-1,550) = hospitals mapped to 'delete' (1,673 cohort stays before the other steps; age 0, no hospital 0, no attending < 10). Tracheostomy (-2,080 whole stays): 2,047 have the first trach record before the first ICU IMV hour (1,862 in the 24 h before). ECMO (-691): 742 have ECMO before / within 24 h of the first ICU IMV hour; 931 / 981 ECMO ids match. Attending coverage 99.9% of IMV hours.
- [ ] Hospital 5: a tracheostomy record in 37.9% of cohort stays (others 10-23%); check whether its flag marks a tracheostomy (trach timing by hospital in the raw profile).
- [ ] Next wrangler run: split the last exclusion step (age / hospital / attending) in `cohort_flow_counts.csv`.

## First site run (needs the real data)

- [ ] Back up the 11/04 `LPV_final_data.parquet` and results before the rebuild overwrites them (tag `1b1594f`).
- [ ] Run `vent_ebp_wrangler.ipynb`, then `vent_ebp_regressions.ipynb`, top to bottom (`python run_pipeline.py --run-tests`). Read the `ebp_diagnostics/` integrity file first (every check must PASS), then the provider-table printout, `prone_drop_reason_counts.csv`, `prone_rule_ladder.csv`, `prone_flowchart_counts.csv`, `sbt_flowchart_counts.csv`, `sup_flowchart_counts.csv`, `base_rule_attending_before_after.csv`, `prone_attending_counts_by_min_rows.csv`.
- [ ] Verify the printed site values: SUP `mar_action_category` values (`SUP_NOT_GIVEN_ACTIONS`), SBT mode and code-status categories (`SBT_COMFORT_CODE_STATUS`), which `clifpy` version built the hourly table.
- [ ] Hypoglycemia MOR (1.077 on 10/13, about 1.02 later): run `compare_lme4_fits.R` on `intermediate_outputs/hypo_data_for_refit.rds` under the old and the new lme4 / Matrix; pin the version in `r_requirements.yaml` (currently `r-lme4=1.1_37`).
- [ ] SUP jump: read `sup_by_hospital_year.csv` to name the hospital; Nick's missing-data check is a rerun on the other data build (switch `config.json`).
- [ ] Send Nick the SBT race OR (0.73 for Black patients on 11/12) from the rerun under the new screen rule, before anything is written.
- [ ] Deferred (Casey 11/17, come back later): clifpy version from the run info, hyperglycemia funnel vs model rows, per-sample imputation runtime. (1,923 vs 1,972 attendings: explained 11/24.)
- [ ] Look at the real ARDS sensitivity: `t_enrollment` can equal the first prone time, so the enrollment shift can be prone by construction.

## Open (see `ask_nick.md`)

- [ ] The 10-row attending minimum on the real counts; the Time 0 covariate anchor; the comfort-care source (kept as built, Casey 11/17); whether `prov_npi_shifted` is truly 7 AM to 7 AM (confirmed, Casey 11/17).

## Proposed, not decided

- [ ] MICU-only glucose runs (MICU-only raised the MOR in the LPV paper).
- [ ] Admission-year odds ratios around PROSEVA (needs a run with no 2014 floor); CRRT / devices as a severity marker.
- [x] Uncertainty intervals for MOR and ICC: **decided with Nick 11/17**: the fast nAGQ = 0 profile (likelihood-ratio) interval for the attending SD on every imputed fit, pooled across imputations, for every model; the delta-method Wald interval is dropped. Implemented 11/17 (`pool_variance_ci.R`, `summarize_model`); not yet run on real data. Provider AOR / rate intervals are unchanged (`condVar`).
- [x] Imputation with the outcome (review M8): Nick 11/13, the outcome goes in and the attending stays out; implemented 11/17 as one imputation per model sample (`impute_sample` in the regression notebook). Not yet run on real data (runtime of the extra glucose and SBT imputations unknown).
- [ ] Plots and the trends/sites section (next meeting).

## History (before the shift redesign)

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
- [x] Prone sensitivities: ARDS classifier (days on or after enrollment), day one only, 07:00-19:00 window, complete days, first 72 h, attendings >= 50 days.
- [x] ICU type in all five daily models; unmatched ADT rows now stay missing instead of `general_icu`.
- [x] SUP sensitivity (one opportunity per patient, vent hour 48-72, attending at hour 72) and a dosing diagnostic (`13_sup_dosing.csv`).
- [x] Hyperglycemia: direction confirmed (flag is TWA > 180; "at or below 180" described the avoidance outcome, wording fixed); first-controlled-glucose sensitivity (drops never-controlled hospitalizations).
- [x] `fit_glmer_model` and `summarize_model` take the attending as the only random effect (hospitalization-intercept sensitivities removed 11/04: they did not converge).
- [x] Pooled provider effects, risk- and reliability-adjusted rates and caterpillar plots for all five models; fit health (singular / convergence messages), package versions and the NNT definition in the summary report.
- [x] JAMA-style Table 1 (`table1.py`): cohort, prone days, prone hospitalizations.
- [x] Aggregate diagnostics updated for the new prone gate, SUP and glucose sensitivities.

## Deadline run (11/04)

- [x] Sensitivity analyses are OFF by default for a faster run: `run_sensitivity_analyses <- FALSE` (regression notebook, same cell as `model_summaries`). Set TRUE for the full set (`EBP_SENSITIVITIES=1` does it in the e2e runner).
- [x] Hospitalization random-intercept (crossed) sensitivity analyses removed for all five models; the attending is the only random effect.

## First site run (needs the real data)

- [ ] Back up the 10/13 `LPV_final_data.parquet` and results before the rebuild overwrites them.
- [ ] Run `vent_ebp_wrangler.ipynb` then `vent_ebp_regressions.ipynb` top to bottom; compare counts with the 10/13 baseline (cohort effects first, then the prone change). SBT eligible / delivered counts should rise (pressure-mode days now have rows).
- [ ] Read the wrangler's printed checks: the SBT CPAP blank-pressure-support table, the ICU-type no-match count, the SUP 36 h-lookback diagnostic, `prone_flowchart_counts.csv`, `ebp_diagnostics/` (integrity checks must all pass).
- [ ] Hypoglycemia MOR (1.077 on 10/13, about 1.02 later): run `compare_lme4_fits.R` on `intermediate_outputs/hypo_data_for_refit.rds` under the old and the new lme4 / Matrix; then pin the version in `r_requirements.yaml` (currently `r-lme4=1.1_37`). Ask which lme4 the site machine had on 10/13.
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
- [x] Uncertainty intervals for MOR and ICC: decided with Nick 11/17 (fast nAGQ = 0 profile interval for every model, Wald dropped; see above). Still open: AOR/rate intervals use `condVar`, ignoring uncertainty in the fixed effects and variance component.
- [ ] Add a `hosp_with_abg_in_network` style count to the prone flowchart if the network exclusion matters there.
- [ ] Plots and the trends/sites section (next meeting).

## Housekeeping

- [ ] `temp/` holds old notebook copies (`ebp_wrangler`, `ebp_regressions`); remove if no longer needed.
- [ ] Forest-plot axis ranges for the newer models are placeholders copied from Prone.
- [ ] `sf_ratio` is an explanatory variable but is not in `vars_for_impute`, so rows with a missing SF ratio drop out of the four non-prone models; confirm that is intended. (The prone model imputes it.)

## Open questions

See [ask_nick.md](ask_nick.md).
