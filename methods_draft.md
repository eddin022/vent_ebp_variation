# Methods and limitations: working draft

Draft text for the paper (target: the full paper, main figures plus supplement, Nick 12/17; a Perspective can be cut from it later). It collects the Methods and limitation points Nick asked for (11/13 comments, 11/24 reply) in one tracked file. The design itself is in `proning_methods.md` and CLAUDE.md, and the code is the reference. Numbers in [brackets] come from the next real-data run. Numbers marked 261119 come from the first run and must be checked after the rerun.

Items marked **(provisional)** are Casey's 11/24 calls, waiting on Nick's confirmation (next summary page).

## Study design, approval and reporting (Nick 12/17)

We conducted a retrospective cohort study of adults receiving invasive mechanical ventilation in the ICUs of M Health Fairview, a nine-hospital health system, 2011-2025, using data in the Common Longitudinal ICU data Format (CLIF). The University of Minnesota Institutional Review Board approved the study (STUDY00014815) and waived informed consent. *(Casey: check the waiver wording against the approval letter; `casey_to_do.md`.)* We followed the Strengthening the Reporting of Observational Studies in Epidemiology (STROBE) reporting guideline. Code is available at https://github.com/eddin022/vent_ebp_variation. *(The repository is private as of 12/17; `casey_to_do.md`.)*

## Cohort and attribution

Adults in an ICU on invasive mechanical ventilation, first ventilator episode of at least 24 hours. Each hospitalization is followed on 7 AM to 7 AM shifts and attributed to the shifted attending column. A shift row belongs to the attending at the shift's first ventilated hour. An event-attributed row (a prone start, a Time 0 row, a SUP dose) belongs to the attending at the event hour. Attendings need at least 25 first-shift encounters; no further per-model minimum is applied.

Excluded:
- every shift from the shift holding the first tracheostomy record onward;
- every shift from the first ECMO record onward;
- age under 18;
- hospitals outside the study network;
- shifts with no attending.

**Arterial blood gas funnel (Nick's gas check, 11/13).** Of about 1,900 stays with no arterial PaO2, only 53 had any raw arterial PO2 row. 51 of those were 2025 gases present in the November data build but not the January one; the remaining stays were followed on venous gases. Stays whose only PaO2 falls outside ventilator episode 1 remain excluded.

## Prone positioning: three models (Nick 11/24)

Prone models included admissions from 2014 onward, the first full year after the PROSEVA trial showed lower mortality with prone positioning in severe ARDS (Guérin C, et al. N Engl J Med 2013;368:2159-68).

- **Prone: Initial (primary).** One row per patient who met Barker's criteria:
  - sustained hypoxemia: a qualifying gas at 0-36 h and another at 36-72 h after intubation; or
  - nonsustained hypoxemia: one qualifying gas at 0-72 h and proned within 24 h of it.

  The outcome is proning within 72 h of intubation or within 24 h of meeting the criteria, whichever is later. This is the first proning decision, made before any earlier proning can influence the next, which makes it the cleanest measure of attending practice. It replicates Barker et al.
- **Prone: Subsequent.** Every later 7 AM to 7 AM shift in which the patient still met the criteria and was supine, counted when at least 4 in-state supine hours had accrued or a prone session started. A prone start is credited to the attending at the start hour. This includes patients never proned in the Time 0 window (Nick 11/25).
- **Prone: All.** Both row types, with the row type as a fixed effect.

**Time 0 attribution.** The row belongs to the attending at the gas where the criteria were met. If a different attending proned the patient, that attending owns the row and the credit, and the first attending is not penalized.

- A Time 0 row whose owning attending fails the 25-encounter rule is excluded: 204 rows in 261119 (Nick accepted this, 11/13).
- A Time 0 row whose own shift has no row in the shift table because that shift's attending (at its first ventilated hour) fails the 25-encounter rule, no attending is recorded, or the gas was drawn before the ICU hours is moved to the hospitalization's next shift row (42 rows in 261125; Casey 12/01: keep them). Its owner, credit and gas-time covariates are unchanged; the shift-level fields (ICU type, LAPS2) come from the shift it lands on. A row is dropped and counted when that next shift already holds a prone row or the stay has no later shift.
- In 261125, 316 of the 1,042 Time 0 credits went to a different attending, and 537 credited rows (52%) were proned before the criteria-met gas. A prone session started before the criteria were met still counts as credit, given to the attending who proned (Casey 11/25: an attending who proned early, likely knowing the patient had ARDS, made the decision).
- A sensitivity analysis gives every Time 0 row and its credit to the attending at the criteria-met gas, also when the patient was proned before the gas.

**Covariates.** Time 0 covariates are measured at the first qualifying gas (Nick 11/24). Shift-row covariates are measured at the shift's first in-state hour. COVID-19 is a patient-level flag (SARS-CoV-2 detected within 14 days before the first shift); its odds ratio is reported, and no pandemic-period terms are used (Nick 11/24).

**Sensitivity analyses.**
- *Prone: Initial:*
  - excluding transfers admitted already ventilated;
  - the criteria-met attending as owner.
- *Prone: All:*
  - the "should be proned" state ending after 48 h with no qualifying gas;
  - the state ending at the first supine hour with FiO2 below 0.6;
  - excluding transfers admitted already ventilated.

  For the two state analyses, covariates are measured at each row's own first in-state hour, and each sample was imputed separately. The model without the timeout is the main version of Prone: All (MOR 1.71 in 261119).

## Spontaneous breathing trial

Screen: the 6 hours before 7 AM, at least 24 hours after intubation, no paralytic, PEEP below 10, FiO2 below 0.5, pH at least 7.2 and SpO2 at least 88. A trial is a PS/CPAP or T-piece record, or an extubation, between 7 AM and 7 PM.

The screen window needs at least 1 hour on a mode other than PS/CPAP (Nick 11/13); otherwise the shift has no SBT row. In 261119 this removed 2,563 shifts. Of these:
- 2,284 had been credited under the old rule;
- 439 (17%) had a partly uncharted window.

A sensitivity analysis requires at least 4 of the 6 screen hours on a non-PS mode (Nick 11/24). It counts charted time only, so a window with fewer than 4 charted hours cannot pass.

**Race (supplement, Casey 12/01).** The race odds ratios from all eight models and the SBT counts by race (screen passed, trial given) go to the supplement, not the main text.

## Stress ulcer prophylaxis

**Primary: the daily model after hour 48 (Casey 11/25).** One row per 7 AM to 7 AM shift that starts at or after hour 48 of ventilation. The shift is adherent when a given dose (with a dose recorded) is charted in it, and it belongs to the shift's attending. Covariates are the shift's own, measured over the 24 hours before the shift's anchor. SUP was added to an order set in 2022 (Nick 11/24), so the model is fitted separately for 2011-2021 and 2022-2025. The 2022-2025 model is reported like hypoglycemia: its MOR with the profile upper bound.

**Supplement: one row per hospitalization at hour 48.** One row per hospitalization still ventilated at hour 48. A given dose after intubation and before hour 48 is credited to the attending at the dose hour; no dose is attributed to the attending at hour 48. Fitted for 2011-2021, 2022-2025 and all years (MOR 1.33 in 261119). The credit window is 48 hours (confirmed by Casey 12/01; the 11/25 meeting summary had said 24).

The hospital-by-year tables (daily and hour-48) show SUP rates as bands where a count is 1-9; there are no separate per-hospital models. SUP is presented as a ceiling outcome. The pre-2022 variation may partly reflect charting, not practice.

**Convergence (Nick 11/25).** Where a fixed-effect level has no or almost no outcome variation (quasi-separation: pooled |log OR| > log 1000 or SE > 10), its odds ratio is reported as "cannot calculate". A sensitivity analysis refits both daily SUP models with sparse levels of race, hospital and ICU type (fewer than 50 rows, or no adherent or no non-adherent rows) pooled into one level per variable (a lone sparse level is merged with the smallest other non-reference level, and the variable is dropped when there is none), and COVID-19 left out when one of its levels has no outcome variation; its MOR is reported next to the primary. A second sensitivity refits SUP daily 2011-2021 without the ICU-type term (Casey 12/01: look into the pooling more). The per-imputation fixed effects and the row and adherent counts per race, hospital and ICU level are written as diagnostics to show where the wide fixed-effect intervals come from; the attending SD was stable across imputations in 261130 (0.481-0.483).

## Glucose

- **Hypoglycemia:** a valid reading of 50 mg/dL or less during a ventilated hour of the shift.
- **Hyperglycemia:** a time-weighted average above 180 mg/dL over the shift's ventilated hours.

Both require at least one reading and at least 4 ventilated hours in the shift; the models use avoidance, so TRUE means adherent. A sensitivity analysis starts each hospitalization at its first glucose of 180 or below (Nick 10/26 and 11/24).

**Hypoglycemia wording (Nick 11/24):** "no detectable between-attending variation"; MOR 1.00 with the profile upper bound 1.20 in 261119.

**NNT:** shown as "not meaningful" when the MOR rounds to 1.00.

## Statistical analysis

Each practice uses a mixed-effects logistic regression with a random intercept for the attending. The adjustment set is:
- age, race, sex, admission year;
- Elixhauser comorbidity (van Walraven), hospital, ICU type;
- BMI (per 5 kg/m2), SpO2:FiO2 ratio (per 10), pCO2 (per mm Hg), pH (per 0.1 unit), LAPS2 and Elixhauser (per SD);
- COVID-19.

Missing covariates were imputed by chained equations (m = 5) separately for each model sample, with the model's outcome in the imputation model and the attending left out. Estimates were pooled with Rubin's rules.

**Intervals (decided with Nick 11/17):** Between-attending variation was summarized by the median odds ratio (MOR) and the intraclass correlation coefficient (ICC), both functions of the standard deviation (SD) of the attending random intercept. The SD was pooled across the imputed datasets with Rubin's rules, and the MOR and ICC were computed from the pooled SD. 95% confidence intervals were likelihood-ratio (profile) intervals for the attending SD. In each imputed dataset the interval was the set of SD values at which the deviance, with the fixed effects re-estimated at each value (the lme4 deviance function with nAGQ = 0), was within 3.84 of its minimum. The bounds were pooled across imputations by applying Rubin's rules separately to the lower and upper half-widths, then transformed to the MOR and ICC scales, which increase monotonically with the SD. When the deviance at SD 0 was within the cutoff, the lower bound was 0 (MOR 1, ICC 0); at this boundary the 3.84 cutoff is conservative. In three models these intervals agreed with the full Laplace profile likelihood to within 0.003 on the MOR scale for the two larger models and 0.02 for the smallest (Supplementary Table X).

**Figures and tables (Nick 12/17; files in `output_to_box/manuscript_output/`, named by their number).** Main text: **Table 1**, who is in the study (one Overall column of the analytic cohort's hospitalizations, then how many stays contribute at least one row to each model); **Figure 1**, the cohort flow, from all ventilated hospitalizations through the inclusion criteria, the attending rule and the exclusions to the analytic cohort, then each model's analytic sample (rows, stays, attendings); **Figure 2**, the eight primary models grouped by practice, the adherence of the 10th and 90th percentile attending and "MOR | ICC", with a results table beside it (MOR and ICC with 95% CI, adherence, rows; no NNT); **Figure 3**, raw and adjusted adherence by admission year, one panel per practice in the Figure 2 order. Supplement: **Table S1**, every model (the eight primary models, SUP by hour 48 in three samples, and every sensitivity analysis) with MOR, ICC, adherence, NNT, rows, stays, attendings and fit health; **Figures S1-S8**, one per primary model in the Figure 2 order: (A) fixed-effect odds ratios on a log axis (S1 A is the Prone: Initial plot that was Figure 3), (B) observed adherence by attending, (C) attending adjusted odds ratios, (D) risk- and reliability-adjusted adherence by attending for a typical patient; **Tables S2-S9**, the same models' odds ratios (race is reported here, not in a separate table). Kept for reviewers, not in the supplement: the Figure 2 version with the hour-48 SUP models, the one-practice rates figures, the race table, the Table 1s by in-hospital mortality, SUP by hospital and year (in case a reviewer asks about the 2022 order set), and the per-practice flow counts. There is no site section.

**Fit health (Table S1 footnote, from 261215).** SUP daily 2022-2025 and hypoglycemia avoidance were singular in all five imputed fits (attending variance estimated at zero; no detectable between-attending variation). SUP daily 2011-2021 carried convergence warnings in 2 of 5 imputed fits, from a sparse ICU-type level that existed only through imputed rows; the attending SD was the same in all five fits (0.483-0.487), and the sensitivity analysis that merges sparse levels converged without warnings and gave the same MOR (1.59).

## Limitations

- Attending-only random intercept, with no patient or hospitalization term (Nick's call). Fits with a hospitalization intercept did not converge. In the glucose, SBT, SUP daily and Prone: Subsequent models, an attending covers runs of shifts for the same patient, so unmodeled patient persistence can appear as attending variance.
- The nAGQ = 0 deviance used for the intervals is an approximation (benchmarked against the full profile in the supplement).
- SUP is close to a ceiling, and it entered an order set in 2022.
- Hypoglycemia events are sparse.
- COVID-19 is a patient-level test flag, not a pandemic-period effect; attendings who worked the surges carry more of those rows.
- LAPS2 and Elixhauser are not re-timed to the row.
- Time 0 covariates are measured at the first qualifying gas, while attribution is at the criteria-met gas.
- Barker's covariates code status and vasopressors are not adjusted for.
- Entry through the nonsustained path is conditioned on proning, as in Barker.
- The shifted attending column is assumed to run 7 AM to 7 AM.
- The 24-hour ventilation minimum (Barker had none).
