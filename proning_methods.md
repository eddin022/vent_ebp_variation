# Proning: provider variation methods (day level)

Adapts Barker et al., *Role of attending practice variability in prone positioning initiation* (CHEST Crit Care 2025) to CLIF. Same question and model family (mixed-effects logistic, random intercept on attending, MOR, risk- and reliability-adjusted rates). The unit is the provider-hospitalization-day, as for the other daily EBPs. The earlier event-triggered design (one row per 24 h prone opportunity) was dropped at the 10/26 meeting and is archived in `archive/`.

Flowchart and decisions: `plans/261029_plan.md`. Logic: `prone_day.py` (unit tests in `tests/test_prone_day.py`). Wrangler cell: "Day-level prone opportunities" in `vent_ebp_wrangler.ipynb`.

## 1. What stays the same as Barker

| Element | Barker | This project |
|---|---|---|
| Question | Attending-level variability in prone initiation among eligible patients | Same |
| Physiology | PaO2:FiO2 <= 150, FiO2 >= 60%, PEEP >= 5 | Identical thresholds (PF inclusive of 150), taken from an individual arterial gas and the hourly vent row of the draw hour |
| Model | Mixed-effects logistic, random attending intercept | `glmer` binomial, random intercept `prov_npi_shifted`, MICE and Rubin's Rules |
| Provider metrics | Median OR, caterpillar plot of risk/reliability-adjusted rates | MOR, ICC, provider AORs, pooled risk- and reliability-adjusted rates and caterpillar plot |
| Eligibility | First qualifying gas within 36 h of intubation, then a second 12-24 h after the first; proned within 24 h of the first gas also qualifies. Excluded: tracheostomy at vent start, procedural location in the 48 h before meeting criteria | The same windows, applied once per patient as the day-one entry gate (settled 11/03, matched to Anna's paper) |

## 2. Definitions

1. **Qualifying gas.** An arterial PaO2 whose draw time is in the daytime window (07:00 to before 17:00 local; sensitivity 07:00-19:00), inside vent episode 1 and before the first ECMO / tracheostomy record, with PF <= 150, FiO2 >= 0.6, PEEP >= 5 (FiO2/PEEP from the hourly IMV row of the hour containing the draw, matched backward so settings charted after the gas are never used), **while the patient is supine**: the latest position record at or before the draw is `not_prone`. No earlier position record means no opportunity.
2. **Prone-opportunity day.** A local calendar date with at least one qualifying gas, that exists in the daily table (day 1 = 5 h after intubation, later days = first IMV record at or after 14:00). A day spent prone with no supine qualifying gas is not an opportunity (no row in the model).
3. **Provider.** The attending the daily table already attributes to the day (provider at the anchor record's hour; day one is the 5 h attending as for every daily EBP, later days the 14:00 attending, who owns the whole day, evening included; the night team is treated as pseudo-random).
4. **Credit and ding.** Credit: a new prone episode starts after the day's *first* qualifying supine gas and before midnight (so a patient proned in the morning, flipped supine, with a qualifying gas and proned again earns credit for that day's attending). Ding: no such episode. An episode starts at a `prone` record whose previous record is `not_prone`; any supine record splits episodes. `prone_n_gases_after_start` counts credited days that still have a supine qualifying gas after the prone start, so the first-gas rule can be audited.
5. **Day-one entry gate (patient level; Anna's windows, settled 11/03).** Using gases that meet the physiology alone (any hour, prone or supine) after intubation (first IMV record): the **first** such gas must be within 36 h of intubation (hours [0, 36)). Then *sustained* = a second such gas 12 to 24 h after the first (both ends inclusive), or *proned within 24 h* of the first gas. Both paths need the first gas inside 36 h. "Proned" is Q6, settled by Nick as option B (`PRONE_ENTRY_PRONE_RULE = 'any_record'`): any prone record in [gas, gas + 24 h], including a patient already prone at the gas; `new_start` (option A) remains only as a switch. Excluded at the gate: a procedural ADT stay (`location_category = 'procedural'`) overlapping the 48 h before the first qualifying gas (an interval touching the window start counts). A tracheostomy at vent start is excluded upstream: every day from the date of a hospitalization's first tracheostomy record on is removed from the daily table, so those hospitalizations never reach the gate. Patients who fail are dropped with all their days. The gate looks ahead (a second gas up to 24 h after the first), which follows Anna's definition and is stated in the Methods.
6. **Day one** (`prone_day_one`) is each hospitalization's first opportunity day; restricting to it is the Barker-style one-row-per-patient sensitivity.

## 3. Wrangler outputs (columns on the daily table)

`prone_opportunity`, `prone_credit`, `prone_hours_to_prone`, `prone_n_gases`, `prone_pf_ratio`, `prone_fio2`, `prone_peep`, `prone_hours_since_intubation`, `prone_n_gases_after_start`, `prone_day_one`, `prone_entry_first_in_window`, `prone_entry_procedural`, `prone_ph`, `prone_pco2`, `prone_sf_ratio`, `prone_icu_type`, `prone_hospital_id` (the last five at the day's first qualifying gas), `prone_day_complete` (rest of the local day observed: vent episode, ECMO, discharge and death did not cut it short; death is compared by date because CLIF `death_dttm` is 00:00 of the death day), `prone_opportunity_wide` / `prone_credit_wide` (07:00-19:00 window), `prone_entry_sustained`, `prone_entry_proned24`, `prone_cohort_entry`, and the descriptive `prone_position` (any prone record that day). Flow counts go to `output_to_box/prone_flowchart_counts.csv`.

## 4. Regression

Section "Prone model" of `vent_ebp_regressions.ipynb`. Sample: `prone_opportunity & prone_cohort_entry`, admissions from 2014 on (reference 2014), then attendings with at least 10 opportunity days (`MIN_PROVIDER_OPPORTUNITY_DAYS`, the same constant for every model), on top of the base rule in the wrangler that every attending has at least 25 day-one patients (this is Table 1B's sample). Outcome `prone_credit` (TRUE = adherent). Adjustment set: age, race, sex, admission year, Elixhauser, hospital, ICU type, BMI, SF ratio, pCO2, pH, LAPS2; hospital, ICU type, BMI, SF ratio, pCO2 and pH are measured at the day's first qualifying gas, using only values recorded at or before it (PF is the gate only, never a covariate). They exist only on opportunity days, so the prone sample is imputed on its own (second MICE run, same variables plus SF ratio). Random intercept on the attending; `ards_eligible` is not used anywhere in the primary model (not a filter, covariate or imputation variable).

Sensitivity analyses (one list, `run_sensitivities`): ARDS classifier (days on or after `t_enrollment`), day one only, gas window 07:00-19:00, complete days only, first 72 h after intubation, attendings with >= 50 days, and an added hospitalization random intercept crossed with the attending.

## 5. Statistical considerations

- Repeated days within a hospitalization violate independence; the primary model keeps the attending-only intercept. The crossed hospitalization sensitivity is checked in `tests/crossed_random_effects_check.R`. In the earlier event-level run it pulled the MOR down sharply and the printed ICC implied a hospitalization variance far above what clusters of about two opportunities can identify, so interpret it with care.
- The other four models share one imputation without an outcome in the imputation model, filters applied afterwards. Prone is imputed on its own sample because its covariates are measured at the gas.
- Provider AOR intervals use the conditional variance of the random effects and ignore uncertainty in the fixed effects and the variance component; the MOR CI is a delta-method Wald interval (todo.md).
- Covariates are measured at the first qualifying gas (settled 11/03), so a pH from after proning cannot enter. Arterial pH and pCO2 come from the same draw (the latest value at or before the gas, within 30 min; a value charted even one minute after the gas is never used). BMI uses the latest weight at or before the gas. LAPS2, Elixhauser and the other patient-level adjusters are not re-timed to the gas (see ask_nick.md); a value that is missing is imputed.

## 6. Validation

`tests/test_prone_day.py` runs hand-built cases against the real functions: supine gas then prone (credit), never proned (ding), prone start before the gas, morning prone / flip / re-prone, a day spent prone, 23:50 vs 00:10, window edges (06:59, 07:00, 16:59, 17:00; 19:00 for the wide window), PF 150 / 151, PEEP 4, FiO2 0.55, no earlier position record, several gases in a day, hour pairing (the hour containing the draw), ECMO/trach cut, sustained entry (hours 20 and 50; 35:59 and 36:00; both in the first window; outside 72 h), proned-within-24-h under each rule, already prone at the first gas, day-one marking, `day_complete` (extubated, discharged, ECMO, died that day, died later), hospitalizations not interacting. Use `SET TimeZone` explicitly when testing SQL (the machine default is Europe/Rome).

## 7. Decisions

Settled 11/02 (plan section 3): PF <= 150; gas window [07:00, 17:00); first-gas rule; credit to midnight; every IMV day after day one, no tidal-volume requirement; same adjustment set plus ICU type in all models; day-one sustained check uses any-hour gases (closest to Barker); ARDS is a sensitivity analysis only. Settled 11/03: Q6 option B; Anna's gate windows (first gas within 36 h, second 12-24 h later, proned within 24 h of the first), procedural exclusion, covariates and hospital at the gas, episode gap kept, SF ratio kept as adjuster with PF as gate only. **Open (Wednesday):** the credit window for afternoon gases (counts are printed by the wrangler).

## 8. Known limitations

- The starter cohort requires a first IMV episode of at least 24 h (ask_nick.md #6); Barker had no such requirement.
- The day-one gate uses future information (a second gas up to 24 h after the first decides whether day one counts); this follows Anna.
- Credit window: a 16:00 gas has about 8 h until midnight, an 08:00 gas about 16 h, and in a 16:00 gas / 00:10 prone case the next day's attending gets the credit. The rule is unchanged pending Wednesday; `prone_timing_counts.csv` gives the number of opportunity days with the first gas at or after noon, the credit rate by hour of the first gas and the number of pronings between midnight and 06:00.
- Supine relies on the latest earlier position record regardless of its age. PaO2 outliers are not screened. Awake proning after extubation counts if it starts the same day.
- The hospital covariate is the hospital where the gas was drawn (settled 11/03); the wrangler counts days on which it differs from the encounter's first hospital.
- Daylight saving: gas times are naive local wall-clock; the credit window (to midnight) is 23 or 25 elapsed hours on the two DST days.

## 9. Benchmark: Barker et al. (the paper this adapts)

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
- Unit of analysis: provider-hospitalization-day (a day with a qualifying supine daytime gas) instead of one row per patient. The day-one-only analysis is a built-in sensitivity that reduces to one row per patient, as Barker.
- Multi-hospital CLIF data, hourly provider table (the anchor-hour attending owns the day) instead of the attending from notes, no critical-care-training filter.
- Entry: Anna's windows are applied once per patient at day one (see section 2): first qualifying gas within 36 h of intubation, then a second 12-24 h later, or proned within 24 h of the first gas; procedural location in the prior 48 h excluded. Barker's 0-36 h / 36-72 h windows are not used.
- ARDS: Barker's sensitivity cohort uses *clinical-note documentation* on the criteria day; ours uses the external PROSEVA-style classifier (`ards_eligible`, days on or after `t_enrollment`) and the primary analysis does not use it at all.
- Credit: a new prone episode after the day's first qualifying supine gas and before midnight; there is no second-attending credit (she counts a placement by a different attending inside the window).
- Covariates: ours add sex, race, admit year, hospital, ICU type, Elixhauser, SF ratio, pCO2, pH, LAPS2; ours drop COVID, code status, vasopressor level and PF (PF is the inclusion criterion). Code status was her strongest non-COVID predictor, so omitting it is a likely reviewer comment.
- Exclusions: she also excludes tracheostomy within 48 h of intubation, laryngectomy, home vent and direct OSH ventilated transfers; ours drops gases after the first trach record and days with ECMO, and the others are still open.
- Intervals: her MOR CI comes from the model; ours is a delta-method Wald interval (see todo.md).
