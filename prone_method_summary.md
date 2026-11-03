# Prone positioning provider variation: methods summary

Summary of what the code does (`vent_ebp_wrangler.ipynb` "Day-level prone opportunities", `prone_day.py`, `vent_ebp_regressions.ipynb` "Prone model"). Adapted from Barker et al., CHEST Crit Care 2025;3(3):100158 (benchmark and differences: `proning_methods.md` section 9). Bracketed items are placeholders.

## Study design and data

- Retrospective cohort study of mechanically ventilated adults in the UMN health system, using CLIF 2.1 tables from 2014-2026 [confirm range].
- Encounters were stitched, so linked ICU stays count as one hospitalization. Timestamps were converted to local time.
- Unit of analysis: one row per hospitalization-day.

## Population

- Adults (>=18 y) in an ICU on invasive mechanical ventilation (IMV), first IMV episode lasting >=24 h. No tidal-volume or ideal-body-weight requirement, so pressure modes, APRV and pressure-support days are kept.
- Excluded: hospitals outside the study network, tracheostomy rows, ECMO days, blood gases at or after the first ECMO or tracheostomy record, days with no attributable attending.
- Each day is anchored on one ventilator record: 5 h after intubation on day 1 and the first IMV record at or after 14:00 on later days. Days with no such record have no row.

## Prone-opportunity day

- A day is an opportunity when an arterial blood gas drawn from 07:00 to before 17:00 local meets PaO2:FiO2 <=150 (inclusive), FiO2 >=0.6 and PEEP >=5, using FiO2 and PEEP from the hourly ventilator row of the hour containing the draw (never settings charted after the gas), while the patient is supine (the latest earlier position record is "not prone"; no record means no opportunity).
- A day spent prone, with no supine qualifying gas, is not an opportunity.
- Sensitivity: gas window 07:00-19:00.

## Cohort entry (Anna's windows, once per patient)

- A hospitalization enters when its first qualifying measurement (PF/FiO2/PEEP criteria, any hour, prone or supine) is within 36 h of intubation and either a second qualifying measurement follows 12 to 24 h after the first, or the patient was proned within 24 h of the first measurement (because the attending had then already judged the patient to have severe hypoxemic respiratory failure). "Proned" means any prone record in that 24 h, including a patient already prone when the gas was drawn.
- Excluded: a procedural hospital location (ADT) in the 48 h before the first qualifying measurement, and tracheostomy at the start of ventilation (every day from a patient's first tracheostomy record on is removed from the analysis).
- Hospitalizations that fail are excluded with all of their days. Day one is each hospitalization's first opportunity day.

## Provider attribution and outcome

- Attribution: the attending recorded at the day's anchor hour (day one: the attending 5 h after intubation, as for every daily EBP; later days: the 14:00 attending), who owns the whole day including the evening; the night team is treated as pseudo-random.
- Credit: a new prone episode starts after the day's first qualifying supine gas and before midnight. Ding: no such episode. An episode starts at a "prone" position record whose previous record is "not prone"; a patient proned in the morning, turned supine, with a qualifying gas and proned again earns credit for that day's attending.
- No second-attending credit. Days whose remainder was not observed (ventilation ended, ECMO, death or discharge) are kept as dings and flagged for a complete-days sensitivity analysis.

## Covariates

- Age, sex, race (Native Hawaiian/Pacific Islander merged into Other), admission year, van Walraven-weighted Elixhauser score, hospital, ICU type (medical, general, mixed specialty), BMI, SpO2:FiO2 ratio, pCO2, pH, LAPS2. Hospital, ICU type, SpO2:FiO2 ratio, pCO2 and pH were measured at the day's first qualifying blood gas (arterial pH and pCO2 from the same draw), not as daily values, so a value from after proning cannot enter; BMI, Elixhauser and LAPS2 are patient or daily values.
- Not covariates: PaO2:FiO2 (it defines eligibility and is never in the model; SF ratio is the oxygenation adjuster), COVID, code status, vasopressor exposure. ARDS classification is not used in the primary analysis in any way.

## Statistical analysis

- Missing covariates (BMI, LAPS2, pH, PCO2, SF ratio, hospital, ICU type and others) were imputed with multiple imputation by chained equations (m=5, seeded) on the prone sample alone, because the at-gas covariates exist only on opportunity days.
- Analytic sample: admissions from 2014 on and attendings with >=10 prone opportunity days (the minimum is applied to each model's own opportunity days; there is no separate day-one patient rule).
- Mixed-effects logistic regression (lme4, bobyqa optimizer) with a random intercept for the attending. Continuous covariates were rescaled (per decade of age, per 5 kg/m2 BMI, per 10 SF units, per SD for LAPS2 and Elixhauser).
- Reference categories: White, female, 2014, medical ICU, reference hospital. Estimates were pooled with Rubin's Rules (mitml, Barnard-Rubin degrees of freedom); fixed effects are odds ratios with 95% CIs.
- Provider variation: median odds ratio (MOR = exp[sqrt(2 sigma^2) x 0.6745]), latent-scale ICC (sigma^2 / [sigma^2 + pi^2/3]), pooled attending adjusted odds ratios, and risk- and reliability-adjusted rates for a reference patient (median continuous values, most common category). MOR and ICC intervals use the delta method.
- Number needed to treat: NNT = 1/(p1 - p0), odds1 = MOR x p0/(1 - p0), p1 = odds1/(1 + odds1), p0 the observed adherence in the sample: the number of eligible days managed by the more adherent attending of a typical pair, instead of the less adherent one, to obtain one additional adherent day.
- Sensitivity analyses (each refit with the same model): ARDS-classifier eligible (days on or after the classifier's enrollment time), day one only (one row per patient, as Barker), gas window 07:00-19:00, complete days only, first 72 h after intubation, attendings with >=50 days, and an added hospitalization random intercept crossed with the attending.
- Table 1 (JAMA style) describes the analytic sample by in-hospital mortality (death on or before the discharge date, or discharge category "Expired"), with medians (IQR), counts (%), Wilcoxon / chi-square / Fisher / Monte Carlo P values that treat days as independent.
- Software: Python 3 (pandas, DuckDB, SciPy) and R 4.3 (lme4, mice, mitml).

## Reminder

- The day-one gate looks ahead (a second gas up to 24 h after the first), as Anna's definition does.
- Open: the credit window for afternoon gases (a 16:00 gas has about 8 h to midnight; a pronings at 00:10 is credited to the next day's attending). Counts are produced by the wrangler; the rule is unchanged for now.
- A re-prone after a protocolized supine rest earns credit; there is no minimum supine interval (ask_nick.md #1 and #7 settled by the meeting).
