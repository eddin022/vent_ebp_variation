# Proning — Provider Variation Methods Plan

Adapts Barker et al., *Role of Attending Practice Variability in Prone Positioning Initiation* (CHEST Crit Care 2025) to CLIF. Same question and model family (mixed-effects logistic, random intercept on attending, MOR, risk- and reliability-adjusted rates). The unit of analysis differs (see below).

Related: [proning_criteria.md](proning_criteria.md) (earlier window-based draft; see "Reconciliation" at the end).

---

## 1. What stays the same as Barker

| Element | Barker | This project |
|---|---|---|
| Question | Attending-level variability in prone initiation among eligible patients | Same |
| Eligibility physiology | PaO2/FiO2 ≤ 150, FiO2 ≥ 60%, PEEP ≥ 5 | PF ≤ 150, FiO2 ≥ 0.6, PEEP ≥ 5 — matches Barker's thresholds exactly, inclusive of 150. `ards_eligible` does not gate the primary analysis (same as Barker); the ARDS-eligible population is a sensitivity analysis (see 7, decision 6) |
| Outcome | Prone within 72 h of intubation or within 24 h of meeting criteria, whichever is later | Prone episode starts within 24 h of the trigger |
| Attribution | The attending when criteria are first met (from H&P/progress notes). If the patient is not proned and a *different* attending prones them inside the window, the placement is counted for that second attending (15% of non-proned patients had a second attending; 1 was proned by them) | Attending at the trigger hour from the hourly provider table; credit is not reassigned within a window. A later attending is judged only on their own later opportunity (see 2.5) |
| Model | Mixed-effects logistic, random attending intercept | `glmer` binomial, random intercept `prov_npi_shifted`, pooled with Rubin's Rules |
| Provider metrics | Median OR, caterpillar plot of risk/reliability-adjusted rates | MOR, ICC, provider AOR dot plot, provider proportion plot |
| Sensitivity analyses | ARDS-documented only; alive through window; attendings with ≥ 5 opportunities | ARDS-classifier eligible (`ards_eligible == 1`, opportunity chain re-sequenced from `t_enrollment`) is a sensitivity analysis in the regression notebook, the analogue of her ARDS-documented subgroup; alive-through-window and provider-count sensitivities are in section 8, plus new ones |
| Provider filter | Attendings with ≥ 2 eligible patients (primary), ≥ 5 (sensitivity); critical-care trained only | Minimum opportunities per provider in the regression step (section 4). The project's ≥ 25 vent-case filter is not used |
| Exclusions | Trach, ECMO before criteria, home vent, outside-hospital transfer on vent | Existing wrangler exclusions; home vent, laryngectomy and OSH-transfer handling to be confirmed (section 7) |

## 2. What changes: unit of analysis

Barker has one row per patient. Here, **one row per prone opportunity**: an event-triggered 24-hour clock, and a patient can contribute several opportunities.

1. **Trigger (time *t0*).** *t0 is the PaO2 draw time* (not the hour bucket), so a prone turn earlier in the same hour cannot earn credit. The first time the patient is *unproned* and meets all of:
   - on IMV, in ICU, episode 1, from intubation onward (as in Barker; the LTVV 5 h delay is not applied, revisit later if needed). The blood gas must be drawn after the first IMV record and before the end of vent episode 1. An optional cap (`PRONE_MAX_HOURS_POST_INTUBATION`, default none) can restrict triggers to early ventilation, as Barker's 72 h window does (open question in ask_nick.md)
   - paired PF ≤ 150 with PEEP ≥ 5 and FiO2 ≥ 0.6 at that hour (inclusive of 150, matching Barker exactly). **Every trigger must independently meet these criteria**, so nothing carries over from an earlier trigger
   - supine: a `not_prone` `position` record exists and is the latest one before the hour. **No position record yet = no trigger** (flagged in [ask_nick.md](ask_nick.md))
   - `ards_eligible` is joined onto every opportunity as a covariate, defaulting to 0 (not eligible) when the external classifier has no result — only a classifier-confirmed eligible result is `True`. The wrangler's own gate, `PRONE_REQUIRE_ARDS_ELIGIBLE`, defaults to `FALSE` (no exclusion here), so the parquet is a superset usable for any downstream ARDS decision. The primary analysis keeps every hospitalization (`prone_filter$require_ards_eligible` defaults `FALSE`; set it `TRUE` only to gate the primary analysis), as in Barker, who defined eligibility on hypoxemia physiology alone and used ARDS status in a sensitivity subgroup. The wrangler also carries `t_enrollment` (local time) and a descriptive `on_or_after_enrollment` (`trigger_dttm >= t_enrollment`) on the primary opportunities, and writes the re-sequenced sensitivity opportunities to their own parquet. `t_enrollment` comes from `ards_classifier.R` (min of the second qualifying PROSEVA PF and the first prone time) and is written to `ards_classifier_cohort.csv` in **UTC** (plain string, no offset); the wranglers parse it as UTC and convert to the same naive local (`R_timezone`) wall-clock as everything else.
2. **Provider.** The attending in the hourly `provider` table at the trigger hour (`prov_npi_shifted`).
3. **Clock.** The provider has `[t0, t0 + 24 h)` to prone.
   - **Credit (`prone_credit = 1`):** a new prone episode *starts* in that window.
   - **Ding (`prone_credit = 0`):** none does.
4. **Re-trigger.** After the window closes, the next trigger is the first qualifying supine hour at or after `t0 + 24 h`, attributed to whoever is on at that hour. Repeat until the end of the vent episode.
   - The clock is fixed at 24 h. It does not restart when the patient is turned supine mid-window, so this differs from the earlier draft in proning_criteria.md.
   - A patient proned at hour 3 who stays prone has no supine hours, so no trigger fires. A trigger can only recur after the patient is supine, PF < 150 and 24 h have passed.
5. **No back-credit.** A provider is credited only for an episode that starts inside their own window. A patient already prone at a handoff is not a new opportunity for the incoming attending.

Covariates are measured **as of *t0*** (latest value at or before *t0*, with the existing 1-day carry-forward), not aggregated over calendar days. The prone model is therefore not part of the day-level `LPV_final_data.parquet` row structure.

## 3. Wrangler plan: new notebook `vent_ebp_prone_wrangler.ipynb`

The trigger table is not day-level, so it gets its own notebook instead of a section in `vent_ebp_wrangler.ipynb`. Same style as the existing wrangler: DuckDB views for extraction, pandas for the sequential logic, named constants at the top of each cell, `config.json` for paths, `SET TimeZone` from `R_timezone`.

**Setup and what is reused from the main wrangler:**
- Copy the config/connection cells and the `cohort_meta` cell (episode 1, ≥ 24 h, ICU) so the cohort is identical.
- Rebuild only the lightweight pieces here: patient, hospitalization, height/BMI, ICU type, COVID, hourly PF pairing (cells 58–61), SF ratio, pH/pCO2.
- Read, rather than recompute, the externally generated results: `ards_classifier_cohort.csv` and `laps2_data.parquet`. These come from the main wrangler's `run_ards.bat` / `run_laps2.bat` steps, so **the main wrangler must have been run first**.
- Apply the main wrangler's exclusions (age < 18, trach, ECMO, missing provider). The hospital-network exclusion (unmapped/`'delete'`) is applied to the hospital *at the trigger* (hourly table `hospital_id`), not the first hospital of the encounter, because a stitched encounter can span hospitals; the same trigger-time hospital is the model's hospital covariate. The IBW-not-null exclusion is skipped: it is an LTVV requirement and IBW is not a covariate here.
- Status: notebook built (`vent_ebp_prone_wrangler.ipynb`). Verified two ways: (1) unit checks on the sequencing/credit/episode functions inside the notebook, (2) an end-to-end run on a hand-built mini CLIF dataset (12 scenarios, all outputs matched hand-computed expectations) and a run on stand-in tables built from the synthetic dataset (schema/type compatibility only). Not yet run on real data.

**Constants (top of first cell):**
```python
PRONE_PF_THRESHOLD        = 150   # PF <= 150 (Barker's exact threshold; inclusive)
PRONE_PEEP_MIN            = 5     # PEEP >= 5
PRONE_FIO2_MIN            = 0.6   # FiO2 >= 0.60
PRONE_WINDOW_HOURS        = 24    # provider has this long to prone
PRONE_POST_INTUBATION_HR  = 0     # earliest trigger = intubation, as in Barker (LTVV uses 5)
PRONE_MIN_OPPORTUNITIES   = 10   # applied in the regression step and Table 1 (raised from 3, then 20/25, then lowered to 10; see ask_nick.md #4)
MIN_SUPINE_GAP_HOURS      = 0     # 0 = off. > 0 drops a candidate drawn within this many hours of the last prone episode ending (ask_nick.md #7); output goes to prone_opportunities_gap<N>h.parquet
```
There is no episode gap constant: any supine record between two prone records splits an episode (open question in [ask_nick.md](ask_nick.md)).

**Steps:**

1. **Candidate blood gases.** Each arterial PaO2 is paired with the hourly IMV row (FiO2, PEEP) for the hour that contains it (backward as-of on the hour start, within 1 h). This deliberately differs from the main wrangler's nearest-hour pairing, which can use settings recorded *after* the gas (e.g. FiO2 raised because the gas was poor). A gas outside any IMV hour of vent episode 1 gets no pair. Then filter: PF ≤ threshold, FiO2 ≥ min, PEEP ≥ min, draw time ≥ intubation + `PRONE_POST_INTUBATION_HR`. `ards_eligible` is not a filter here (see section 7). `hour_ts` is naive local time, so all position and provider joins go through the same local-time conversion used elsewhere.
2. **Supine flag.** `merge_asof` each candidate hour to the latest prior `position` record per patient (position timestamps converted to naive local). Keep rows where that record is `not_prone`. A hour with no earlier position record is dropped (no trigger). Log how many candidates this removes, so the effect of Nick's answer can be sized.
3. **Prone episodes.** Build an episode table from `position`. An episode starts at a `prone` record whose previous record is `not_prone` (or that is the first record), and ends at the last consecutive `prone` record. No minimum gap is applied. Keep `episode_start` and `episode_end`.
4. **Sequential trigger selection.** Per `hospitalizations_joined_id`, sort the candidates and walk forward:
   ```
   t = first candidate
   while t exists:
       emit trigger t
       t = first candidate with hour_ts >= t + 24h
   ```
   This depends on the previous trigger, so it is not a pure SQL window. Implement it in pandas (`groupby` + `np.searchsorted` on the sorted candidate times), not a row loop.
5. **Outcome.** `prone_credit` = 1 if any `episode_start` falls in `[t0, t0 + 24h)`. Also emit `hours_to_prone` (NaN if none) for descriptives.
6. **Window observability.** Record `window_end_observed` = `min(t0 + 24h, ep1_end, discharge/death)`. Set `window_complete` = FALSE when the vent episode, ECMO start, death or discharge cuts the window short. **No trigger is dropped for an incomplete window**, matching Barker's primary analysis (she keeps patients who died in the window and counts them as not proned). The flag is kept only so a sensitivity analysis can restrict to `window_complete == TRUE` (her alive-through-window sensitivity). A window that ended early *because* the patient was proned counts as complete.
7. **Provider join.** `provider_data` at `(date, recorded_hour)` of `t0`. Drop rows with null or `'None'` NPI, as in the existing exclusions.
8. **Covariates as of t0.** Join to the trigger row:
   - static: age, sex, race, admit year, Elixhauser, hospital, BMI, ICU type, COVID
   - dynamic, latest at or before t0: pH, pCO2, SF ratio, LAPS2 (the value for the local date of t0), vent hours since intubation
   - trigger physiology: `pf_ratio` at trigger, `vent_fio2`, `vent_peep`
   - **Code status and vasopressor level were tried and then permanently removed as covariates** (decision below). In Barker's own model, code status (DNAR/partial vs. full code) was a significant predictor (OR 0.17, 95% CI 0.06–0.48) but vasopressor dose was not (both CIs crossed 1); the wrangler no longer computes either. `code_status_path` and the EoL vasopressor-NE pipeline (`vasopressor_ne.py`, `outlier_config.json`, Goradia et al. 2021 formula) were removed from `vent_ebp_prone_wrangler.ipynb`, and `code_not_full`/`pressor_level` were removed from every model's `explanatory_vars`/`factor_vars`/`reference_levels` in `vent_ebp_prone_regression.ipynb`.
9. **Exclusions.** Apply the existing pandas exclusions to the trigger table: trach, ECMO (any ECMO before or at t0 removes that trigger, and later ones), age < 18, hospital `'delete'`, missing IBW, missing provider.
10. **Output.** `intermediate_outputs/prone_opportunities.parquet`, one row per trigger:
    `hospitalizations_joined_id, mdm_link_id, trigger_seq, trigger_dttm, window_end_full, window_end_observed, window_complete, prov_npi_shifted, prone_credit, hours_to_prone, hours_since_intubation, mortality_inhospital, pf_ratio, vent_fio2, vent_peep, ards_eligible, t_enrollment, on_or_after_enrollment` + covariates (`opportunity_set` is used internally and not written; the ARDS sensitivity opportunities go to a second parquet with the same columns). `hours_since_intubation` allows a Barker-style first-72-h sensitivity analysis without re-running the wrangler.
11. **Flowchart counts.** The `fc` dictionary (hospitalizations, blood gases and triggers after each exclusion step) is printed and written to `output_to_box/prone_flowchart_counts.csv` for the Methods flow diagram.
12. **Table 1** (in the notebook, written as JAMA-style HTML to `output_to_box/`): stratified by in-hospital mortality (`mortality_inhospital` = death date on or before discharge date, or `discharge_category` ILIKE `%expired%`; hospice is not counted; added to the parquet). Two tables: trigger-level (one row per prone opportunity, all regression variables plus the outcome) and a hospitalization-level companion. Both describe the regression's analytic sample: admissions from 2014 on, then providers with ≥ 10 opportunities (`PRONE_MIN_ADMIT_YEAR`, `PRONE_MIN_OPPORTUNITIES`; keep in sync with `prone_filter` in the regression notebook). Median (IQR); P values from the Wilcoxon rank-sum test (continuous) and chi-square (Fisher exact for sparse 2×2, Monte Carlo permutation for sparse larger tables), formatted per JAMA. Trigger-level P values treat opportunities as independent (clustered within hospitalization), so they are descriptive; the hospitalization-level P values use independent units. Missing counts (before imputation) are in a footnote. Requires `scipy` (added to `pyproject.toml`/`requirements.txt`).

## 4. Regression plan

**Built:** `vent_ebp_prone_regression.ipynb` (R). Helper functions are reused from `vent_ebp_regressions.ipynb`; new pieces are pooled provider effects, Barker-style risk- and reliability-adjusted rates, and the sensitivity analyses. Tested on simulated data with a known provider effect (recovered MOR and covariate ORs within their CIs); not yet run on real data. Differences from the day-level notebook: the outcome is included in the imputation model, the provider and year filters are applied before imputation, provider AORs are pooled across all imputed models (not just the first), and `summarize_model` picks the provider variance by grouping name so it works with an added patient random intercept.

New 18-cell **"Prone (event-triggered) Model"** section following the existing pattern (formula → fit → fixed effects → random effects → summary). Existing helper functions (`fit_glmer_model`, `pool_fixed_effects`, `provider_proportion_plot`, `random_effect_aor`, `summarize_model`) should be reusable as-is.

- **Input.** `config.json` gets `data.prone_file` pointing at `intermediate_outputs/prone_opportunities.parquet`. `required_cols` for this dataset is defined separately from the day-level one (fail fast on a stale parquet).
- **Imputation.** MICE with the same `vars_for_impute` and `m = 5`, run on the trigger table. The Berlin-threshold derived columns are no longer needed (they are the trigger definition).
- **Outcome.** `prone_credit` (TRUE = adherent, consistent with the other models).
- **Adjustment set.** Age, race, sex, admit year (reference 2014, year ≥ 2014), Elixhauser, hospital, BMI, SF ratio, pCO2 (per 10 mmHg), pH (per 0.1), LAPS2 — the original day-level Prone model's set. `pf_ratio` (Barker's strongest patient-level predictor) is permanently excluded, redundant with the PF<=150 inclusion criterion. COVID and ICU type (Barker adjusted for ICU location; medical ICU is the reference) are computed but not included as model covariates; a toggle for adding them was tried and removed as temporary scaffolding. Code status and vasopressor level were tried (matching Barker's own adjustment set) and then permanently removed — see section 7.
- **Random effects.** Intercept on `prov_npi_shifted`.
- **Provider minimum.** `min_provider_days` becomes `min_provider_opportunities`, counted on this model's own triggers (10; raised from 3, then 20/25, then lowered; Barker used 2 in the primary analysis and 5 in a sensitivity analysis). Applied *before* imputation, so it also defines Table 1's analytic sample. This is the only provider filter. Because it filters `data` before imputation, testing a *looser* threshold (below 10) isn't a simple constant change — it would need the filter moved after imputation, which was built and then deliberately reverted earlier in this project's history; ask before re-adding it.
- **Outputs.** Same as the other models: OR table, forest plot, provider proportion plot, provider AOR dot plot, MOR / ICC / NNT. Add Barker-style **risk- and reliability-adjusted rate** per provider for a reference patient (median continuous, most common categorical), shown as a caterpillar plot.
- **Retire or keep the day-level Prone model?** Recommendation: keep it in the notebook, labelled as a sensitivity comparison, until the new model has run on real data.

## 5. Statistical considerations

- **Repeated triggers per patient.** Barker used one row per patient, so repeated rows violate independence. The primary model keeps only the provider random intercept (as specified). Sensitivity: add a crossed patient random intercept `(1 | hospitalizations_joined_id)`, and a first-trigger-only model, which is the closest to Barker.
- **Sequence dependence.** A patient who fails one window and stays eligible generates further triggers with a possibly different provider. This is intended (each provider is judged on their own window) but inflates trigger counts for patients who never prone. Report triggers per patient and share of triggers that are `trigger_seq > 1`.
- **Rare outcome.** Barker saw 17% proned. Expect a similar or lower rate. Check provider-level zero-event counts before fitting, as the notebook already does for hypoglycemia.
- **Time trend.** Proning rose sharply in 2020–2022 (Barker Fig 3). Admit year is a fixed effect. Barker found COVID-19 status the strongest patient-level predictor (OR 4.5, 95% CI 2.0-10.1; pre-pandemic OR 0.42) and a 37% pandemic-era rate vs about 10% before and after. `covid`/`icu_type` were tried here and are not model covariates (still computed in the wrangler); the year effects absorb the pandemic shift.

## 6. Validation plan

The synthetic dataset lacks the hourly parquet and `hospitalizations_joined_id`, and its data are sparse (see CLAUDE.md), so validate the sequencing logic with small **hand-built ground-truth cases**, run against the actual trigger function:

| Case | Expected |
|---|---|
| Single eligible supine hour, prone at +10 h | 1 trigger, credit |
| Eligible, never proned, remains eligible for 60 h | Triggers at 0, 24, 48 h, all dings, with the provider at each trigger hour |
| Proned at +3 h, prone 16 h, turned supine at +19 h with PF < 150 | Only the first trigger. The +19 h hour falls inside the running clock, so no new trigger. Next trigger at ≥ +24 h if still eligible |
| Attending changes at +7 h, patient proned at +8 h | Credit to the +0 h attending only |
| Episode starts exactly at t0 + 24 h | Not credited (window is half-open) and creates the next trigger |
| Trigger hour with PEEP 4, FiO2 0.55, or PF 151 | No trigger |
| Trigger hour with PF exactly 150 | Triggers (inclusive threshold, matching Barker) |
| Hospitalization with no ARDS classifier row, or classified ARDS-ineligible | `ards_eligible` = 0 (only a classifier-confirmed eligible result is `True`); still triggers if physiologically eligible (`PRONE_REQUIRE_ARDS_ELIGIBLE` defaults `FALSE` in the wrangler) and stays in the primary analytic sample (`prone_filter$require_ards_eligible` = `FALSE`); it is outside the ARDS sensitivity analysis |
| Eligible hour with no earlier position record | No trigger |
| Second eligible hour at +24 h fails PEEP or FiO2 criteria | No trigger; the next passing hour triggers instead |
| Extubated at +6 h without proning | Kept as a ding, `window_complete = FALSE` |
| Already prone at an eligible hour | No trigger |
| Hospitalization spanning DST change | Not handled: the hourly table is naive local time, so the window is 24 wall-clock hours (23 or 25 elapsed on the two DST days). Accepted; affects at most 1 h of a window twice a year |

Set `SET TimeZone` explicitly when testing SQL (machine default is Europe/Rome).

## 7. Decisions

**Settled:**
1. **Episode gap threshold:** none for now; any supine record splits an episode. Flagged in [ask_nick.md](ask_nick.md).
2. **Criteria at every trigger:** each trigger must independently meet PF (≤ 150, inclusive), PEEP and FiO2. Barker's two-measurement sustained-hypoxemia requirement is not used (open question 9 in [ask_nick.md](ask_nick.md): should a second confirmatory measurement be required, as she did?).
3. **No position record:** no trigger. Flagged in [ask_nick.md](ask_nick.md) (treat as supine?).
4. **Extra covariates:** code status and vasopressor level were tried, then permanently removed from every model and from the wrangler itself. In Barker's own model, code status was a significant predictor (OR 0.17, 95% CI 0.06–0.48) but vasopressor dose was not (CIs crossed 1); both are dropped here regardless of that distinction.
5. **Provider filter:** Barker used only a minimum number of eligible patients per attending (≥ 2 primary, ≥ 5 sensitivity). Plan: no upstream ≥ 25 vent-case filter for this table, only the minimum-opportunities filter in the regression step.
6. **ARDS classifier is a marker, not an exclusion; the ARDS-eligible population is a sensitivity analysis.** (Changed from an ARDS-gated primary analysis.) The primary analysis keeps every hospitalization. The sensitivity analysis (`vent_ebp_prone_regression.ipynb`, "Sensitivity: ARDS-classifier eligible, re-sequenced from enrollment") uses `ards_eligible == 1` hospitalizations only. The ARDS-eligible sensitivity set is built **inside the wrangler by re-sequencing the 24 h trigger chain from `t_enrollment`**: for `ards_eligible == 1` hospitalizations only blood gases at or after `t_enrollment` can trigger, and the chain restarts there. Filtering the primary opportunities to `trigger_dttm >= t_enrollment` would be wrong because a pre-enrollment trigger's 24 h clock can displace the first post-enrollment opportunity (gas at 0 h, enrollment at 13 h: the 13 h opportunity would be lost and the first one would be at 30 h). It is written to its own file, `prone_opportunities_ards_sensitivity.parquet` (config `data.prone_ards_sensitivity_file`); the regression notebook prepares it (same filters, rescaling and MICE settings, own means/SDs) and fits the same model. The primary parquet is unchanged and keeps `on_or_after_enrollment` as a descriptive column. `t_enrollment` comes from `ards_classifier.R` (min of the second qualifying PROSEVA PF and the first prone time) and is written to `ards_classifier_cohort.csv` in **UTC** (plain string, no offset); the wranglers parse it as UTC and convert to the same naive local (`R_timezone`) wall-clock as everything else. Because `t_enrollment` can equal the first prone time, primary opportunities before it (which can earn credit) are not in the sensitivity set; the notebooks print how many, by `prone_credit`. At the day level (main pipeline) the rule is `date >=` the local date of `t_enrollment`, so the enrollment day is included; when enrollment equals the first prone time that day is prone by construction, which inflates the day-level sensitivity prone rate (accepted, documented). **Tested against the data in both wranglers:** `check_enrollment_time_match` requires the converted `t_enrollment` to equal a PaO2 collect time or a prone position record of the same hospitalization (within 1 s; by construction in `ards_classifier.R` it is one of those), prints the match rate (also reading the CSV as already local, to diagnose a time zone mix-up), warns below 90% and raises below 50% (with >= 20 enrolled hospitalizations). Earlier text, kept for the mechanics: `ards_eligible` is always joined with a `LEFT JOIN` and defaults to 0 (not eligible — only a classifier-confirmed eligible result is `True`) when the external classifier has no result for a hospitalization, so it is always available as a covariate. `PRONE_REQUIRE_ARDS_ELIGIBLE` (wrangler constants cell) defaults to `FALSE`: the wrangler never excludes on ARDS status, so `prone_opportunities.parquet` is a superset population usable for any downstream ARDS decision. The optional gate is `prone_filter$require_ards_eligible` in the regression notebook (now default `FALSE`; it used to default `TRUE`); `FALSE` matches Barker, who defined eligibility on hypoxemia physiology alone and never gated inclusion on ARDS status. Deciding this in the regression notebook, not the wrangler, means comparing both populations (or different provider thresholds) is a cheap re-run of `vent_ebp_prone_regression.ipynb`, not a re-run of the wrangler's DuckDB queries and external ARDS classifier script. (Setting `PRONE_REQUIRE_ARDS_ELIGIBLE = TRUE` in the wrangler bakes the exclusion into the parquet itself and cannot be undone downstream — only do this deliberately.)

**Still open:**
- Earliest trigger time is set to intubation for now (`PRONE_POST_INTUBATION_HR = 0`); revisit if early-hour PFs look unstable.
- Exclusions Barker used that the wrangler may not have: laryngectomy, home vent (Trilogy), direct outside-hospital vent transfer. The existing OSH-transfer counting cells (24–26) can be reused.

## 8. Sensitivity analyses

Implemented in `vent_ebp_prone_regression.ipynb`, each refitting the same model and adding a row to the summary report (six, including the ARDS-classifier one below):

1. Complete-window opportunities only (`window_complete == TRUE`), the analogue of Barker's alive-through-window sensitivity.
2. First remaining opportunity per hospitalization (closest to Barker's one row per patient).
3. Opportunities in the first 72 h after intubation only (Barker's eligibility window; uses `hours_since_intubation`).
4. Providers with ≥ 50 opportunities (raised from 5, since 5 is now below the 10-opportunity primary filter and would otherwise be a no-op: it subsets the already-filtered `prone_data`, not the raw pre-filter data).
5. Patient (hospitalization) random intercept added for repeated opportunities.

6. ARDS-classifier eligible, re-sequenced from enrollment: `ards_eligible == 1` hospitalizations from `prone_opportunities_ards_sensitivity.parquet` (section 7, decision 6), with the same year floor and provider minimum applied before its own imputation. The toggle `prone_filter$require_ards_eligible` (default `FALSE`) is kept only to gate the primary analysis. Two temporary ad hoc sections at the end of the notebook (`run_prone_comparison_model` for `require_ards_eligible` x provider-threshold; `run_prone_covariate_year_comparison_model` for case-mix covariates x the 2014 floor) were used to compare these directly, refitting from a pristine pre-filter snapshot each time; their findings are now folded into `prone_filter`'s defaults and both sections have been removed from the notebook.

## 9. Reconciliation with proning_criteria.md

That draft defines 7 am–7 am windows for all covariates and a credit rule on `episode_start` within a window. This plan replaces that structure for the prone model:
- Covariates are as-of-trigger, not window aggregates.
- The 24 h clock is fixed and event-anchored, not restarted by the next supine PF (the draft's last bullet in "Eligibility Trigger").
- The forward-looking trigger, supine-PF as-of join, and initiating-provider credit rule are carried over unchanged.

Once agreed, proning_criteria.md should be trimmed to match, and CLAUDE.md updated (Wrangler step 4 covariate list, EBP outcomes table, regression model table).

## 10. Build order

1. Prone wrangler notebook: candidate hours → supine flag → episode table → sequential triggers → outcome → provider/covariates → parquet.
2. Ground-truth tests (section 6) before touching real data.
3. Regression (deferred until the trigger table is checked): `prone_file` config, required columns, imputation, model section, outputs.
4. Sensitivity analyses.
5. Update CLAUDE.md and proning_criteria.md.

## 11. Known limitations (implementation review)

- **Selection.** The starter cohort requires a first vent episode of at least 24 h (inherited from the main wrangler), so patients extubated or dying earlier are not in the population; Barker had no such requirement.
- **Imputation ignores clustering by provider** (as in the day-level notebook), which can bias the provider variance slightly toward zero. Provider AOR intervals use the conditional variance of the random effects and do not include uncertainty in the fixed effects or variance parameters; the MOR CI is a delta-method Wald interval.

- **Collect vs result time.** The clock starts at the blood gas *collection* time; the result is available later. A prone turn between collection and result still earns credit.
- **PaO2 outliers are not screened** (the main wrangler doesn't either). A spuriously low PaO2 creates a trigger; consider CLIF's outlier range for `po2_arterial`.
- **Awake proning after extubation** counts as credit if it starts inside the window. The notebook prints how many credited triggers this affects (`credited_after_vent_end`).
- **Supine** relies on the latest earlier position record regardless of its age.
- **Daylight saving:** windows are 24 wall-clock hours in naive local time.
- Questions for the study team are collected in [ask_nick.md](ask_nick.md).

## 12. Benchmark: Barker et al. (the paper this adapts)

Barker AK, Harlan EA, Kerlin MP, Valley TS, Sjoding MW. Role of attending practice variability in prone positioning initiation: a retrospective cohort study. *CHEST Crit Care*. 2025;3(3):100158. doi:10.1016/j.chstcc.2025.100158 (PDF in the repo: `nihms-2111186.pdf`).

**Design and results (for comparison with ours):**
- Single 1,100-bed academic center, 2 ICUs (78% medical, 22% surgical), intubated 2015-06/2024; 514 eligible patients, 48 attendings with >= 2 patients; 87 (17%) proned; median 8 opportunities per attending (IQR 4-14).
- Eligibility: PaO2:FiO2 <= 150 with FiO2 >= 60% and PEEP >= 5 on one measurement at 0-36 h *and* one at 36-72 h after intubation ("sustained"), or a single qualifying measurement at 0-72 h with proning within 24 h ("nonsustained"). ARDS was not required.
- Outcome: proned within 72 h of intubation or within 24 h of meeting criteria, whichever later. Proning identified from flowsheet terms "prone"/"swim" (validated against notes, 100% match).
- Attending: from H&P/progress/death/discharge notes; critical-care-trained attendings only (pulm, surgery, anesthesia, EM).
- Model: mixed-effects logistic, random attending intercept. Covariates: age, BMI, COVID-19 (positive / negative / before pandemic), code status, minimum PaO2:FiO2 between intubation and meeting criteria, vasopressor use (none / NE-equivalent <= 0.1 / > 0.1 ug/kg/min), ICU type (medical vs surgical); APACHE IV also in Table 2. No sex, race, admit year or hospital terms. A chest tube was not modelled (1 patient).
- Provider metrics: median OR 2.6 (95% CI 1.7-5.2; Table 2 reports 2.56, 1.72-5.23); risk- and reliability-adjusted rates 14.9% to 74.2% for a typical patient (median/most-common covariates: 59-y man, full code, COVID-negative, BMI 30, APACHE IV 76, PF 76, low-dose pressors, medical ICU).
- Fixed effects: PF (per 10 mm Hg decrease) OR 1.31 (1.11-1.54); COVID-19 positive 4.50 (2.00-10.09); pre-pandemic 0.42 (0.20-0.90); DNAR/partial code 0.17 (0.06-0.48); surgical ICU 0.18 (0.06-0.60); vasopressors not significant. The attending effect exceeded a 30 mm Hg PF drop (OR 2.2).
- Sensitivity: ARDS documented in notes on the criteria day (n = 276, 40 attendings): MOR 2.4 (1.5-7.3); alive through the window (n = 454): 2.5; attendings with >= 5 patients (33 attendings, n = 456): 2.5.
- Limitations she lists: one center, ARDS unreliable to identify (pragmatic hypoxemia definition), sustained-hypoxemia requirement, first-attending attribution, no nurse/RT data.

**Where this project differs (check before writing the Methods/Discussion):**
- Unit of analysis (repeated 24 h opportunities vs one row per patient), multi-hospital CLIF data, hourly provider table instead of note-derived attending, no critical-care-training filter.
- ARDS: Barker's sensitivity cohort uses *clinical-note documentation* on the criteria day; ours uses the external PROSEVA-style classifier (`ards_eligible`), and does not gate the primary analysis on it (sensitivity analysis only, with the opportunity chain re-sequenced from `t_enrollment`).
- Credit: Barker counts a second attending's proning inside the window; we do not reassign credit (ask_nick.md #10).
- Covariates: ours add sex, race, admit year, hospital, Elixhauser, SF ratio, pCO2, pH, LAPS2; ours drop COVID, code status, vasopressor level and PF (PF is the inclusion criterion). Code status was her strongest non-COVID predictor, so omitting it is a likely reviewer comment.
- Exclusions: she also excludes tracheostomy within 48 h of intubation, laryngectomy, home vent and direct OSH ventilated transfers; ours drops blood gases after the first trach record, and the others are still open (section 7).
- Intervals: her MOR CI comes from the model; ours is a delta-method Wald interval (see todo.md).
