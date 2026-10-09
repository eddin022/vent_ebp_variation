# Prone positioning provider variation: methods summary

Summary of what the code currently does (`vent_ebp_prone_wrangler.ipynb`, `vent_ebp_prone_regression.ipynb`). Adapted from Barker et al., CHEST Crit Care 2025;3(3):100158 (benchmark numbers and differences: `proning_methods.md` section 12). Bracketed items are placeholders.

## Study design and data

- Retrospective cohort study of mechanically ventilated adults in UMN health system, using CLIF 2.1 tables from 2014-2026.
- Encounters were stitched, so linked ICU stays count as one hospitalization.
- Timestamps were converted to local time.

## Population

- Adults (≥18 y) in an ICU on invasive mechanical ventilation (IMV), first IMV episode lasting ≥24 h.
- Eligibility on hypoxemia physiology alone (see below), as in Barker. ARDS status is a marker, not an exclusion: `ards_eligible` (an external PROSEVA-style classifier; "not eligible" when no classifier result exists for a hospitalization — only a classifier-confirmed eligible result is `True`) and the classifier's enrollment time `t_enrollment` (UTC in the classifier output, converted to local time) are carried on every opportunity, and every hospitalization stays in the primary analysis. The ARDS-classifier population (`ards_eligible == 1`, with the 24 h opportunity chain re-sequenced from `t_enrollment`, so only blood gases at or after enrollment can trigger) is a sensitivity analysis.
- Excluded:
  - hospitals outside the study network
  - blood gases at or after the first ECMO record or first tracheostomy record
  - opportunities with no attributable provider (dropped after the opportunity sequence was built)

## Prone-positioning opportunity (unit of analysis)

- An opportunity begins at the collection time of an arterial PaO2 (*t0*) when all of these hold:
  - PaO2:FiO2 ≤150 (inclusive, matching Barker's exact threshold), using the set FiO2 and PEEP from the hourly ventilator record for the hour containing the draw (FiO2 ≥0.6, PEEP ≥5 cm H2O)
  - the draw falls after the first IMV record and before the end of the first vent episode
  - the patient is supine: the latest earlier position record is "not prone" (no earlier position record means no opportunity)
- The provider's window is fixed at 24 h: [*t0*, *t0* + 24 h). Proning the patient, or a change in position, does not end or restart it. A qualifying gas inside the window is not a new opportunity.
- The next opportunity begins at the first qualifying supine blood gas at or after *t0* + 24 h, whether or not the patient was proned. Each opportunity must independently meet all criteria, so nothing carries over from an earlier one.

## Provider attribution

- Attribution is done separately for every opportunity, not once per patient.
  - For each opportunity, the attending is looked up in the hourly provider table (de-identified NPI) using the hospitalization, calendar date and hour of that opportunity's own *t0*.
  - A patient's successive opportunities can therefore be attributed to different attendings.
- Credit within an opportunity is not reassigned. If the attending changes during the 24 h window, a prone episode still counts for the attending who held that opportunity, even if it starts after the handoff. The incoming attending is credited only for an opportunity that begins on their own watch.
- An opportunity with no provider record for its hour is dropped. This happens after the sequence is built, so its 24 h clock still decides when the next opportunity can start.
- Providers with ≥10 opportunities are retained for modeling (`PRONE_MIN_OPPORTUNITIES` / `prone_filter$min_provider_opportunities`; raised from 3, then 20/25, then lowered to 10).

## Outcome

- Prone positioning initiated within 24 h: a new prone episode starts in [*t0*, *t0* + 24 h).
- A prone episode starts at a "prone" position record whose previous record is "not prone" (or the first record). There is no minimum supine gap, so a re-prone after any supine interval starts a new episode.
- No opportunity is dropped for an incompletely observed window (vent episode ended, ECMO started, death or discharge before 24 h). Non-proned opportunities count as non-adherent. A flag marks incomplete windows for sensitivity analysis.

## Covariates (as of *t0*)

- Age, sex, race (Native Hawaiian/Pacific Islander merged into Other), admission year, van Walraven-weighted Elixhauser score, and hospital where the blood gas occurred (anonymized).
- ICU type (medical, general, mixed specialty), from the ADT record at *t0*.
- BMI from the nearest recorded weight and height; LAPS2 for the date of *t0* (up to 1 day back).
- pH and PCO2 (arterial or venous, latest within 24 h); SpO2:FiO2 ratio (SpO2 within 1 h).
- SARS-CoV-2 positive within 14 days before *t0*.
- ARDS/persistent-hypoxemia classification (`ards_eligible`), from an external PROSEVA-style rule applied to the hospitalization; defaults to "not eligible" when no classifier result exists — only a classifier-confirmed eligible result is `True`. The wrangler carries it with `t_enrollment` and `on_or_after_enrollment` for everyone (`PRONE_REQUIRE_ARDS_ELIGIBLE` defaults `False`, no exclusion); the ARDS sensitivity opportunities are built from them in the wrangler (separate parquet) and fitted in the regression notebook. `prone_filter$require_ards_eligible` (default `FALSE`) would gate the primary analysis instead.
- Time from intubation to *t0*.
- **Not covariates:** PaO2:FiO2 at *t0* (redundant with the PF<=150 inclusion criterion), code status, and vasopressor exposure were all tried and then permanently removed. Code status was a significant predictor in Barker's own model (OR 0.17, 95% CI 0.06–0.48); vasopressor dose was not. Neither is computed by the wrangler any more.

## Statistical analysis

- Missing covariates (BMI, LAPS2, pH, PCO2, SF ratio) were imputed with multiple imputation by chained equations (m=5, 5 iterations, seeded). The imputation model included all analytic covariates and the outcome.
- Analytic sample: admissions from 2014 on and providers with ≥10 opportunities.
- Mixed-effects logistic regression (lme4, bobyqa optimizer) with a random intercept for provider. The fixed effects are the covariates above. Continuous covariates were rescaled (per decade of age, per 5 kg/m² BMI, per 10 PF/SF units, per 10 mm Hg PCO2, per 0.1 pH, per SD for LAPS2 and Elixhauser).
- Reference categories: White, female, 2014, medical ICU, reference hospital.
- Estimates were pooled with Rubin's Rules (mitml, Barnard-Rubin degrees of freedom). Fixed effects are reported as odds ratios with 95% CIs.
- Provider variation:
  - the median odds ratio (MOR = exp[√(2σ²) × 0.6745])
  - the latent-scale ICC (σ² / [σ² + π²/3])
  - risk- and reliability-adjusted rates: the shrunken provider effect plus the fixed-effect prediction for a reference patient (median continuous values, most common category)
  - all pooled across imputations; MOR and ICC intervals use the delta method
- Sensitivity analyses (each refit with the same model):
  - complete 24 h windows only
  - first opportunity per hospitalization
  - opportunities within 72 h of intubation
  - providers with ≥50 opportunities (stricter than the 10-opportunity primary filter)
  - ARDS-classifier eligible (`ards_eligible == 1`), opportunity chain re-sequenced from `t_enrollment`
  - an added hospitalization random intercept
- Table 1 describes the analytic sample of the regression (admissions from 2014 on, providers with ≥10 opportunities) and is stratified by in-hospital mortality (death on or before the discharge date, or discharge category "Expired"). It uses medians (IQR) and counts (%). P values come from the Wilcoxon rank-sum test and the χ² test, with Fisher exact or a Monte Carlo permutation test for sparse cells. They treat opportunities as independent.
- Software: Python 3 (pandas, DuckDB, SciPy) and R 4.3 (lme4, mice, mitml).

## Reminder

- **Re-proning after a protocolized supine rest counts as a new opportunity with credit.**
  - Patients are turned supine for about 4 h, PF is rechecked, and they are re-proned by protocol.
  - Such a re-prone earns credit for the attending at the first qualifying blood gas after the rest, even though it is protocol rather than a new decision.
  - Open question (question 7 in `ask_nick.md`): should a short supine interval, or a gas drawn soon after the last prone episode, not start a new opportunity?
- **A single qualifying blood gas triggers an opportunity; Barker required two.** She required qualifying PF/FiO2/PEEP measurements at both 0–36 h and 36–72 h after intubation ("sustained hypoxemia") before a patient counted as eligible, unless proned within 24 h of a single (0–72 h) qualifying measurement ("nonsustained" pathway). We trigger on one measurement with no second-measurement confirmation.
  - Open question (question 9 in `ask_nick.md`): should we add a similar second-measurement confirmation, either as the primary trigger definition or as a sensitivity analysis?
