# Proning — Provider Variation Methods Plan

Adapts Barker et al., *Role of Attending Practice Variability in Prone Positioning Initiation* (CHEST Crit Care 2025) to CLIF. Same question and model family (mixed-effects logistic, random intercept on attending, MOR, risk- and reliability-adjusted rates). The unit of analysis differs (see below).

Related: [proning_criteria.md](proning_criteria.md) (earlier window-based draft; see "Reconciliation" at the end).

---

## 1. What stays the same as Barker

| Element | Barker | This project |
|---|---|---|
| Question | Attending-level variability in prone initiation among eligible patients | Same |
| Eligibility physiology | PaO2/FiO2 ≤ 150, FiO2 ≥ 60%, PEEP ≥ 5 | PF ≤ 150, FiO2 ≥ 0.6, PEEP ≥ 5 — matches Barker's thresholds exactly, inclusive of 150. Whether `ards_eligible` also gates the cohort is a toggle (see below); by default it does, unlike Barker |
| Outcome | Prone within a fixed window after eligibility | Prone episode starts within 24 h of the trigger |
| Attribution | The attending at the moment eligibility is met; a later attending is not credited | Attending at the trigger hour |
| Model | Mixed-effects logistic, random attending intercept | `glmer` binomial, random intercept `prov_npi_shifted`, pooled with Rubin's Rules |
| Provider metrics | Median OR, caterpillar plot of risk/reliability-adjusted rates | MOR, ICC, provider AOR dot plot, provider proportion plot |
| Sensitivity analyses | ARDS-documented only; alive through window; attendings with ≥ 5 opportunities | ARDS-documented only is `prone_filter$require_ards_eligible` in the regression notebook (default `TRUE`, so it's actually the primary analysis here, not a sensitivity subset — the wrangler itself never gates on it); alive-through-window and provider-count sensitivities are in section 8, plus two new ones |
| Provider filter | Attendings with ≥ 2 eligible patients (primary), ≥ 5 (sensitivity); critical-care trained only | Minimum opportunities per provider in the regression step (section 4). The project's ≥ 25 vent-case filter is not used |
| Exclusions | Trach, ECMO before criteria, home vent, outside-hospital transfer on vent | Existing wrangler exclusions; home vent, laryngectomy and OSH-transfer handling to be confirmed (section 7) |

## 2. What changes: unit of analysis

Barker has one row per patient. Here, **one row per prone opportunity**: an event-triggered 24-hour clock, and a patient can contribute several opportunities.

1. **Trigger (time *t0*).** *t0 is the PaO2 draw time* (not the hour bucket), so a prone turn earlier in the same hour cannot earn credit. The first time the patient is *unproned* and meets all of:
   - on IMV, in ICU, episode 1, from intubation onward (as in Barker; the LTVV 5 h delay is not applied, revisit later if needed). The blood gas must be drawn after the first IMV record and before the end of vent episode 1. An optional cap (`PRONE_MAX_HOURS_POST_INTUBATION`, default none) can restrict triggers to early ventilation, as Barker's 72 h window does (open question in ask_nick.md)
   - paired PF ≤ 150 with PEEP ≥ 5 and FiO2 ≥ 0.6 at that hour (inclusive of 150, matching Barker exactly). **Every trigger must independently meet these criteria**, so nothing carries over from an earlier trigger
   - supine: a `not_prone` `position` record exists and is the latest one before the hour. **No position record yet = no trigger** (flagged in [ask_nick.md](ask_nick.md))
   - `ards_eligible` is joined onto every opportunity as a covariate, defaulting to 0 (not eligible) when the external classifier has no result — only a classifier-confirmed eligible result is `True`. The wrangler's own gate, `PRONE_REQUIRE_ARDS_ELIGIBLE`, defaults to `FALSE` (no exclusion here), so the parquet is a superset usable for any downstream ARDS decision. Whether a hospitalization or opportunity is actually excluded is decided in the regression notebook by `prone_filter$require_ards_eligible` (default `TRUE`); setting that `FALSE` matches Barker, who defined eligibility on hypoxemia physiology alone and used ARDS status only descriptively / in a sensitivity subgroup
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
PRONE_MIN_OPPORTUNITIES   = 20   # documented here; applied in the regression step (raised from 3; see ask_nick.md #4)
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
    `hospitalizations_joined_id, mdm_link_id, trigger_seq, trigger_dttm, window_end_full, window_end_observed, window_complete, prov_npi_shifted, prone_credit, hours_to_prone, hours_since_intubation, mortality_inhospital, pf_ratio, vent_fio2, vent_peep, ards_eligible` + covariates. `hours_since_intubation` allows a Barker-style first-72-h sensitivity analysis without re-running the wrangler.
11. **Flowchart counts.** The `fc` dictionary (hospitalizations, blood gases and triggers after each exclusion step) is printed and written to `output_to_box/prone_flowchart_counts.csv` for the Methods flow diagram.
12. **Table 1** (in the notebook, written as JAMA-style HTML to `output_to_box/`): stratified by in-hospital mortality (`mortality_inhospital` = death date on or before discharge date, or `discharge_category` ILIKE `%expired%`; hospice is not counted; added to the parquet). Two tables: trigger-level (one row per prone opportunity, all regression variables plus the outcome) and a hospitalization-level companion. Both describe the regression's analytic sample: admissions from 2014 on, then providers with ≥ 20 opportunities (`PRONE_MIN_ADMIT_YEAR`, `PRONE_MIN_OPPORTUNITIES`; keep in sync with `prone_filter` in the regression notebook). Median (IQR); P values from the Wilcoxon rank-sum test (continuous) and chi-square (Fisher exact for sparse 2×2, Monte Carlo permutation for sparse larger tables), formatted per JAMA. Trigger-level P values treat opportunities as independent (clustered within hospitalization), so they are descriptive; the hospitalization-level P values use independent units. Missing counts (before imputation) are in a footnote. Requires `scipy` (added to `pyproject.toml`/`requirements.txt`).

## 4. Regression plan

**Built:** `vent_ebp_prone_regression.ipynb` (R). Helper functions are reused from `vent_ebp_regressions.ipynb`; new pieces are pooled provider effects, Barker-style risk- and reliability-adjusted rates, and the sensitivity analyses. Tested on simulated data with a known provider effect (recovered MOR and covariate ORs within their CIs); not yet run on real data. Differences from the day-level notebook: the outcome is included in the imputation model, the provider and year filters are applied before imputation, provider AORs are pooled across all imputed models (not just the first), and `summarize_model` picks the provider variance by grouping name so it works with an added patient random intercept.

New 18-cell **"Prone (event-triggered) Model"** section following the existing pattern (formula → fit → fixed effects → random effects → summary). Existing helper functions (`fit_glmer_model`, `pool_fixed_effects`, `provider_proportion_plot`, `random_effect_aor`, `summarize_model`) should be reusable as-is.

- **Input.** `config.json` gets `data.prone_file` pointing at `intermediate_outputs/prone_opportunities.parquet`. `required_cols` for this dataset is defined separately from the day-level one (fail fast on a stale parquet).
- **Imputation.** MICE with the same `vars_for_impute` and `m = 5`, run on the trigger table. The Berlin-threshold derived columns are no longer needed (they are the trigger definition).
- **Outcome.** `prone_credit` (TRUE = adherent, consistent with the other models).
- **Adjustment set.** Age, race, sex, admit year (reference 2014, year ≥ 2014), Elixhauser, hospital, BMI, SF ratio, pCO2 (per 10 mmHg), pH (per 0.1), LAPS2 — the original day-level Prone model's set. `pf_ratio` (Barker's strongest patient-level predictor) is permanently excluded, redundant with the PF<=150 inclusion criterion. COVID and ICU type (Barker adjusted for ICU location; medical ICU is the reference) are computed but not included as model covariates; a toggle for adding them was tried and removed as temporary scaffolding. Code status and vasopressor level were tried (matching Barker's own adjustment set) and then permanently removed — see section 7.
- **Random effects.** Intercept on `prov_npi_shifted`.
- **Provider minimum.** `min_provider_days` becomes `min_provider_opportunities`, counted on this model's own triggers (raised to 20; Barker used 2 in the primary analysis and 5 in a sensitivity analysis). Applied *before* imputation, so it also defines Table 1's analytic sample. This is the only provider filter. Because it filters `data` before imputation, testing a *looser* threshold (below 20) isn't a simple constant change — it would need the filter moved after imputation, which was built and then deliberately reverted earlier in this project's history; ask before re-adding it.
- **Outputs.** Same as the other models: OR table, forest plot, provider proportion plot, provider AOR dot plot, MOR / ICC / NNT. Add Barker-style **risk- and reliability-adjusted rate** per provider for a reference patient (median continuous, most common categorical), shown as a caterpillar plot.
- **Retire or keep the day-level Prone model?** Recommendation: keep it in the notebook, labelled as a sensitivity comparison, until the new model has run on real data.

## 5. Statistical considerations

- **Repeated triggers per patient.** Barker used one row per patient, so repeated rows violate independence. The primary model keeps only the provider random intercept (as specified). Sensitivity: add a crossed patient random intercept `(1 | hospitalizations_joined_id)`, and a first-trigger-only model, which is the closest to Barker.
- **Sequence dependence.** A patient who fails one window and stays eligible generates further triggers with a possibly different provider. This is intended (each provider is judged on their own window) but inflates trigger counts for patients who never prone. Report triggers per patient and share of triggers that are `trigger_seq > 1`.
- **Rare outcome.** Barker saw 17% proned. Expect a similar or lower rate. Check provider-level zero-event counts before fitting, as the notebook already does for hypoglycemia.
- **Time trend.** Proning rose sharply in 2020–2022 (Barker Fig 3). Admit year is a fixed effect, and a COVID indicator should be added so the pandemic shift does not load onto providers.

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
| Hospitalization with no ARDS classifier row, or classified ARDS-ineligible | `ards_eligible` = 0 (only a classifier-confirmed eligible result is `True`); still triggers if physiologically eligible (`PRONE_REQUIRE_ARDS_ELIGIBLE` defaults `FALSE` in the wrangler) but is excluded from the regression model's analytic sample by default (`prone_filter$require_ards_eligible` = `TRUE`) |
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
6. **ARDS inclusion gate lives in the regression notebook, not the wrangler.** `ards_eligible` is always joined with a `LEFT JOIN` and defaults to 0 (not eligible — only a classifier-confirmed eligible result is `True`) when the external classifier has no result for a hospitalization, so it is always available as a covariate. `PRONE_REQUIRE_ARDS_ELIGIBLE` (wrangler constants cell) defaults to `FALSE`: the wrangler never excludes on ARDS status, so `prone_opportunities.parquet` is a superset population usable for any downstream ARDS decision. The actual gate is `prone_filter$require_ards_eligible` in the regression notebook (default `TRUE`, matching the historical inner-join-plus-filter behavior for the primary analysis); set it `FALSE` there to match Barker, who defined eligibility on hypoxemia physiology alone and never gated inclusion on ARDS status. Deciding this in the regression notebook, not the wrangler, means comparing both populations (or different provider thresholds) is a cheap re-run of `vent_ebp_prone_regression.ipynb`, not a re-run of the wrangler's DuckDB queries and external ARDS classifier script. (Setting `PRONE_REQUIRE_ARDS_ELIGIBLE = TRUE` in the wrangler bakes the exclusion into the parquet itself and cannot be undone downstream — only do this deliberately.)

**Still open:**
- Earliest trigger time is set to intubation for now (`PRONE_POST_INTUBATION_HR = 0`); revisit if early-hour PFs look unstable.
- Exclusions Barker used that the wrangler may not have: laryngectomy, home vent (Trilogy), direct outside-hospital vent transfer. The existing OSH-transfer counting cells (24–26) can be reused.

## 8. Sensitivity analyses

Implemented in `vent_ebp_prone_regression.ipynb`, each refitting the same model and adding a row to the summary report:

1. Complete-window opportunities only (`window_complete == TRUE`), the analogue of Barker's alive-through-window sensitivity.
2. First remaining opportunity per hospitalization (closest to Barker's one row per patient).
3. Opportunities in the first 72 h after intubation only (Barker's eligibility window; uses `hours_since_intubation`).
4. Providers with ≥ 50 opportunities (raised from 5, since 5 is now below the 20-opportunity primary filter and would otherwise be a no-op: it subsets the already-filtered `prone_data`, not the raw pre-filter data).
5. Patient (hospitalization) random intercept added for repeated opportunities.

Not implemented as a `sensitivity_defs` entry: since ARDS gating is the toggle `prone_filter$require_ards_eligible` (default `TRUE`; section 7, decision 6) rather than a fixed decision, the Barker-style comparison is to set it `FALSE` and re-run the notebook, not a subset within `sensitivity_defs`. Two temporary ad hoc sections at the end of the notebook (`run_prone_comparison_model` for `require_ards_eligible` x provider-threshold; `run_prone_covariate_year_comparison_model` for case-mix covariates x the 2014 floor) were used to compare these directly, refitting from a pristine pre-filter snapshot each time; their findings are now folded into `prone_filter`'s defaults and both sections have been removed from the notebook.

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
