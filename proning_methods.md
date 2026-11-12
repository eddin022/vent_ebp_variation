# Proning: provider variation methods (Time 0 and shifts)

Adapts Barker et al., *Role of attending practice variability in prone positioning initiation* (CHEST Crit Care 2025) to CLIF. Same question and model family (mixed-effects logistic, random intercept on attending, MOR, risk- and reliability-adjusted rates). Design of 11/10-11/11 (plan: `plans/261110_plan.md`, gitignored): two phases per patient, attributed to the shifted provider on **7 AM to 7 AM shifts**. Code: `prone_day.py` (gas level, Time 0 gate), `prone_shift.py` (episodes, Time 0 rows, shift rows), `prone_audit.py` (drop reasons, rule ladder), `shift_logic.py` (shift helpers); wrangler cells "Prone positioning on shifts" and the regression "Prone model" sections. Everything here is tested on hand-built cases (`tests/`); **nothing has been run on real data yet**.

## 1. What stays the same as Barker, and what differs

| Element | Barker | This project |
|---|---|---|
| Question | attending variation in prone initiation | same |
| Model | mixed-effects logistic, random attending intercept; MOR, adjusted rates | same (`glmer`, MICE, Rubin's rules) |
| Entry (Time 0) | PaO2:FiO2 <= 150, FiO2 >= 60%, PEEP >= 5 at 0-36 h **and** at 36-72 h after intubation (sustained), or one such measurement at 0-72 h plus proned within 24 h (nonsustained) | the same windows (back to the paper, Casey 11/11) |
| Outcome window | proned within 72 h of intubation or 24 h of meeting criteria, whichever is later | same |
| Attending | from notes | the shifted provider column (`prov_npi_shifted`, 7 AM to 7 AM) |
| Unit | one row per patient | **primary:** a Time 0 row per patient plus shift-by-shift rows; **secondary:** the Time 0 rows alone (Barker replication) |

## 2. Definitions

1. **Qualifying gas.** An arterial PaO2 paired with the hourly vent row of the draw hour. PF = PaO2 / FiO2 of the draw hour (if that hour has no FiO2, the nearest hourly row within +/- 2 h, ties to the earlier row). FiO2 >= 0.6 and PEEP >= 5 are judged on the draw hour and the **2 hours before** it (the 2 h after count only when the draw hour has no FiO2); a FiO2 turned up after a poor gas is a reaction to it and is not used. PF <= 150 is inclusive. `PRONE_SETTINGS_WINDOW = 'both_2h'` is the 11/09 meeting wording (sensitivity). Gases are restricted to vent episode 1, before the first ECMO or tracheostomy record.
2. **Position.** Supine = the latest earlier position record is `not_prone`, or there is no earlier record and the first documented position is not prone (a hospitalization with no position record is supine). A prone episode runs from a prone record to the next `not_prone` record, held at most 24 h after the last prone record (stale charting expires); a supine stretch under 1 h between two prone records merges them (`PRONE_EPISODE_MERGE_HOURS`; 0 restores the 11/03 rule that any not_prone record splits). A patient whose first-ever record is prone "arrived prone": not a start, but proned for Time 0.
3. **Time 0 entry (Barker's windows).** *Sustained:* a qualifying gas in [0, 36) h and another in [36, 72] h after intubation. *Nonsustained:* a qualifying gas in [0, 72] h with the patient proned within 24 h of it (any prone record in [gas, gas + 24 h], including already prone). Sustained takes precedence. `criteria_met` = the first gas in [36, 72] (sustained) or the first gas with a prone record within 24 h (nonsustained). Window end = max(intubation + 72 h, criteria_met + 24 h). A procedural location in the 48 h before the first gas is **flagged and counted, not excluded** (it is not in Barker; Nick 11/11).
4. **Time 0 row.** One per patient who enters. Attending = the provider at the hour of the `criteria_met` gas (Nick 11/11). Credit if the patient is proned anywhere in [intubation, window end]; the credit goes to the provider at the first prone start. If a different attending proned the patient, that attending gets the row and the credit and the first attending is not dinged. A row whose credited attending is outside the base rule is dropped and counted. Covariates, hospital and ICU type are taken at the **first qualifying gas** (the 11/03 rule: nothing recorded after it).
5. **Shift phase.** Starts at the first 07:00 at or after the Time 0 window end. State "should be proned": ON at entry, OFF from the hour after a **supine gas with PF > 150**, ON again from the hour after any gas meeting the physiology; a prone gas with PF > 150 does not turn it off; it ends with vent episode 1, ECMO or a tracheostomy. (`PRONE_STATE_OFF_ON_LOW_FIO2`: FiO2 < 0.6 also ends it, a sensitivity.) A shift is an **opportunity** when a prone start happened in it while the state was ON (credit, to the provider at the start hour) or it holds >= 4 h of in-state, supine, not-yet-proned time (a ding). Hours covered by an episode that started in an earlier shift are inherited: not an opportunity for the inheriting attending (sensitivity: >= 4 inherited in-state hours count as credited).
6. **Late-onset entry.** A patient who fails the Time 0 gate but has two qualifying gases 12 to 48 h apart enters the shift phase at the second gas.
7. **Covariates of a shift row.** Latest arterial pH and pCO2 at or before the shift's first in-state hour within 24 h; SF ratio from the latest SpO2 within 1 h before and the FiO2 of that hour; latest weight at or before it for BMI; hospital and ICU type at that hour. LAPS2 and Elixhauser are not re-timed (limitation).

## 3. Wrangler outputs (columns on the shift table; one prone row per `(hospitalizations_joined_id, date)`, `date` = the local date on which the shift starts)

`prone_provider` (the model's attending), `prone_phase` (`time0` or `shift`), `prone_entry_path` (`sustained`, `nonsustained`, `late_onset`), `prone_opportunity`, `prone_credit`, `prone_opportunity_inherit`, `prone_credit_inherit`, `prone_exposure_hours`, `prone_inherited_hours`, `prone_in_state_hours`, `prone_hours_since_intubation`, `prone_arrived_prone`, `prone_credited_to_other`, `attending_a1`, and the covariates `prone_ph`, `prone_pco2`, `prone_sf_ratio`, `prone_bmi`, `prone_icu_type`, `prone_hospital_id`. Attrition (aggregate, small cells suppressed): `prone_drop_reason_counts.csv`, `prone_gas_criteria_counts.csv`, `prone_rule_ladder.csv` (S0 = the 11/04 rules to S4 = procedural exclusion dropped), `prone_flowchart_counts.csv`, `prone_attending_counts_by_min_rows.csv`.

## 4. Regression

Section "Prone model" of `vent_ebp_regressions.ipynb`. Samples (`build_prone_dataset`): **primary** = Time 0 + shift rows (`prone_phase` is a fixed effect, Time 0 the reference); **secondary** = Time 0 rows only, with the same attendings as the primary; **shift-only** is a sensitivity. Admissions from 2014 on (reference 2014); an attending needs >= 10 opportunity rows in the primary sample (each Time 0 row and each shift opportunity row counts as one; to be confirmed on the real counts, `ask_nick.md`). The attending is the credited attending (`prone_provider`). Adjustment set (all models): age, race, sex, admit year, Elixhauser, hospital, ICU type, BMI, SF ratio, pCO2, pH, LAPS2; PF is the entry gate only. The prone sample is imputed on its own (covariates exist only on opportunity rows).
Sensitivities (`run_sensitivities`, off by default): ARDS classifier (shifts on or after the local date of `t_enrollment`), shift phase only, inherited-credit, sustained only, nonsustained only, exclude arrived-prone, literal 4 h rule, attendings with >= 50 rows. Wrangler-level switches (rerun the wrangler): 11/09 +/- 2 h settings window, FiO2 < 0.6 ends the state, the 11/03 episode gap, Time 0 covariates at the criteria-met gas (`PRONE_TIME0_COVARIATE_ANCHOR`).

## 5. Statistical considerations

Attending variance and MOR with Rubin pooling over m imputations (m = 5), MOR = exp(sqrt(2 x variance) x 0.6745). Several shift rows per hospitalization are not independent; attending is the only random effect (hospitalization intercepts did not converge). Entry is conditioned on the outcome for the nonsustained path (proned within 24 h of the gas), as in Barker (review M10); the sustained-only refit shows how much that matters.

## 6. Validation

`python tests/run_all.py` runs the unit, SQL and R tests; the end-to-end dry runs (`tests/e2e/`) execute every wrangler and regression cell on a synthetic mini CLIF dataset and check that the known attending effects are recovered. Test files: `test_prone_phase1.py`, `test_prone_shifts.py`, `test_prone_audit.py`, `test_invariants.py`, `test_oracle_shift_rows.py`, `test_oracle_sbt.py`, `test_oracle_time0.py`, `test_oracle_glucose.py` (independent naive re-implementations compared with the production code on random cohorts), `test_shift_table.py`, `test_covariates_anchor.py`, `test_glucose_view.py`, `test_waterfall_ffill.py`, `test_nick_outputs.py` (the files for Nick are labeled), `test_regression_helpers.R`.

## 7. Decisions (newest wins when sources conflict)

- **11/09 meeting (Nick, Casey):** shifts for all models, starter-only credit with the rest of the episode removed, no 07:00-17:00 window or midnight cutoff, no earlier position record = supine, the drop-reason table, the waterfall check.
- **Nick after the meeting (email 11/10):** Barker's windows and outcome window for Time 0, settings window = draw hour and the 2 h before, state ends at a supine gas with PF > 150, late-onset entry, 4 h rule, 1 h episode merge, 24 h ventilation minimum for every model.
- **Casey 11/10-11/11:** primary = Time 0 + shift rows, secondary = Time 0 only (Barker replication); at least 10 opportunity shifts per attending; entry windows back to the paper; SF ratio imputed; real attending IDs and counts for Nick.
- **Nick 11/11:** Time 0 attribution at the criteria-met gas; procedural-location exclusion dropped (count only); the other answers in `plans/261110_questions_for_nick.md`.

## 8. Known limitations

- The Time 0 covariates stay at the first qualifying gas while the attribution moved to the criteria-met gas (Nick changed only the attribution); `PRONE_TIME0_COVARIATE_ANCHOR = 'criteria_met'` moves them. Raise with Nick once the results are in.
- Barker's other exclusions (tracheostomy within 48 h of intubation, laryngectomy, home ventilator, direct ventilated transfers, ECMO before meeting criteria, medical or surgical ICU only, first intubation, 2015 on) are not applied; ours: ICU only, first vent episode >= 24 h, 2014 on, all days from the first tracheostomy record on removed, ECMO removed from its shift on.
- Her covariates (COVID, code status, vasopressors, minimum PF) are not in the model; code status was her strongest non-COVID predictor, so omitting it is a likely reviewer comment.
- LAPS2 (joined by the shift start date) and Elixhauser (coded at discharge) are not re-timed to the gas.
- The shifted provider column is built upstream and assumed 7 AM to 7 AM; the wrangler prints the check (share of shifts with more than one provider, provider changes by hour of day).
- The upstream waterfall forward-fills ventilator settings with no hour limit and resets at every mode change, so a blank PEEP after a mode change fails PEEP >= 5.
- Day-level credit windows and the midnight cutoff of the 11/04 design are gone; nothing here compares with the 10/13 or 11/04 results row for row.
- The 11/04 intervals for MOR / ICC are delta-method Wald intervals (see `todo.md`).

## 9. Benchmark: Barker et al. (the paper this adapts)

Barker AK, Harlan EA, Kerlin MP, Valley TS, Sjoding MW. Role of attending practice variability in prone positioning initiation: a retrospective cohort study. *CHEST Crit Care*. 2025;3(3):100158. doi:10.1016/j.chstcc.2025.100158 (PDF in the repo: `nihms-2111186.pdf`).

**Design and results (for comparison with ours):**
- Single 1,100-bed academic center, 2 ICUs (78% medical, 22% surgical), intubated 2015-06/2024; 514 eligible patients, 48 attendings with >= 2 patients; 87 (17%) proned; median 8 opportunities per attending (IQR 4-14).
- Eligibility: see section 1. ARDS was not required. Exclusions (Fig 1): direct ICU transfer ventilated from another hospital, laryngectomy, chronic home ventilator, tracheostomy on presentation or within 48 h of intubation, ECMO before meeting criteria. **There is no procedural-location exclusion in her paper (text or Fig 1).**
- Outcome: proned within 72 h of intubation or within 24 h of meeting criteria, whichever later. Proning identified from flowsheet terms "prone"/"swim" (validated against notes, 100% match).
- Attending: from H&P/progress/death/discharge notes; critical-care-trained attendings only (pulm, surgery, anesthesia, EM). If a different attending proned the patient inside the window, the placement counts for that attending.
- Model: mixed-effects logistic, random attending intercept. Covariates: age, BMI, COVID-19 (positive / negative / before pandemic), code status, minimum PaO2:FiO2 between intubation and meeting criteria, vasopressor use, ICU type (medical vs surgical). No sex, race, admit year or hospital terms.
- Provider metrics: median OR 2.6 (95% CI 1.7-5.2); risk- and reliability-adjusted rates 14.9% to 74.2% for a typical patient.
- Fixed effects: PF (per 10 mm Hg decrease) OR 1.31; COVID-19 positive 4.50; pre-pandemic 0.42; DNAR/partial code 0.17; surgical ICU 0.18; vasopressors not significant.
- Sensitivity: ARDS documented in notes on the criteria day (n = 276, 40 attendings): MOR 2.4; alive through the window (n = 454): 2.5; attendings with >= 5 patients (33 attendings, n = 456): 2.5.
- Limitations she lists: one center, ARDS unreliable to identify, sustained-hypoxemia requirement, first-attending attribution, no nurse/RT data.

**Where this project differs (state in the Methods):** unit of analysis (primary adds shift rows); multi-hospital CLIF data and the shifted provider column instead of note-derived attendings; the 24 h ventilation minimum (Barker had none); covariates (section 8); exclusions (section 8); the ARDS classifier is a sensitivity only; intervals (delta-method Wald for MOR / ICC).
