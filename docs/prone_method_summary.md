# Prone positioning provider variation: methods summary

Summary of what the code does (`vent_ebp_wrangler.ipynb` "Prone positioning on shifts", `ebp/prone_day.py`, `ebp/prone_shift.py`, `vent_ebp_regressions.ipynb` "Prone: Initial", "Prone: Subsequent" and "Prone: All"). Adapted from Barker et al., CHEST Crit Care 2025;3(3):100158 (benchmark and differences: `proning_methods.md`). Keep this file in sync with the code. First real-data runs 11/19 and 11/25 (`output_to_box/261119/`, `261125/`).

## Study design and data

Retrospective multicenter cohort in CLIF format. Each patient is followed on 7 AM to 7 AM shifts, attributed to the shifted provider column (`prov_npi_shifted`). Arterial blood gases (PaO2), hourly ventilator settings (a forward-filled hourly table), position documentation (prone / not prone), ADT, vitals, labs and medication administration come from the CLIF tables.

## Population

Adults in an ICU with a first invasive mechanical ventilation episode of at least 24 hours (all models share this cohort), admission year 2014 or later for the prone models. Excluded: age < 18, hospitals outside the study network, rows with no attending, every shift from the first tracheostomy record on, every shift from the first ECMO record on. Attendings need at least 25 first-shift encounters (the base rule); there is no further per-model minimum (each model keeps every such attending with at least one of its rows).

## Qualifying blood gas

An arterial PaO2 is paired with the hourly ventilator row of the draw hour: PaO2:FiO2 <= 150 (FiO2 of the draw hour; the nearest hourly row within 2 h when that hour has no FiO2), FiO2 >= 0.60 and PEEP >= 5 on the draw hour or the 2 hours before it. Position at the gas: supine unless the latest earlier record is prone, or there is no earlier record and the first documented position is prone.

## Time 0 (Barker's windows)

A patient enters with sustained hypoxemia (a qualifying gas 0-36 h and another 36-72 h after intubation) or nonsustained hypoxemia (one qualifying gas 0-72 h and proned within 24 h of it; any prone record in that window counts, including already prone). The Time 0 row is attributed to the attending at the hour of the gas where the criteria are met. Outcome: proned within 72 h of intubation or 24 h of meeting criteria, whichever is later; credit goes to the attending at the first prone start (a different attending who proned the patient owns the row and the credit, also when the prone session started before the criteria were met; a sensitivity gives every row and its credit to the criteria-met attending instead). A procedural location in the 48 h before the first gas is flagged and counted but does not exclude. A Time 0 row whose own shift was dropped from the shift table only because of who was on at the shift's first hour (an attending below the 25-encounter rule, or none recorded) or because the shift had no ICU ventilated hour is moved to the hospitalization's next shift row (42 rows in 261125), keeping its owner, credit and gas-time covariates.

## Shift phase

From the first 7 AM after the Time 0 window, a patient "should be proned" until a supine gas with PaO2:FiO2 > 150 (again after the next qualifying gas). A shift in which a prone episode started while the patient should be proned is an opportunity and a credit to the attending at the start hour; a shift without a start is an opportunity (a ding) only with at least 4 hours of in-state, supine time. The remaining hours of a prone episode belong to its starter and are not opportunities for the attending who inherits the patient. A supine stretch under 1 hour merges two prone episodes; a prone position is held until the next not-prone record but no longer than 24 hours after the last prone record. Patients who miss the Time 0 windows but have two qualifying gases 12-48 hours apart enter the shift phase at the second gas.

## Covariates

Age, race, sex, admission year, Elixhauser comorbidity (VW), hospital, ICU type, BMI, SpO2:FiO2 ratio, pCO2, pH, LAPS2, COVID-19 (SARS-CoV-2 detected within 14 days before the first shift). Measured at or before the Time 0 gas, or at the shift's first in-state hour (nothing recorded later is used); LAPS2 and Elixhauser are not re-timed. PaO2:FiO2 defines eligibility and is not in the model. The ARDS classifier is used only in a sensitivity analysis.

## Statistical analysis

Mixed-effects logistic regression with a random intercept for the attending (outcome: prone credit), in three models: Prone: Initial, the primary, uses the Time 0 rows (Barker replication; the first proning decision, before earlier proning can influence the next); Prone: Subsequent uses the shift rows; Prone: All pools both with a row-type fixed effect. Every attending passing the base rule (at least 25 first-shift encounters) is included. Missing covariates were imputed by chained equations (m = 5) on the prone sample alone, with the outcome in the imputation model and not the attending; estimates were pooled with Rubin's rules. Attending variation: median odds ratio and intraclass correlation from the pooled attending SD, with 95% profile-likelihood intervals pooled over the imputations; risk- and reliability-adjusted rates. Sensitivity analyses: for Prone: Initial, excluding transfers admitted already ventilated, and the attending at the criteria-met gas owning every Time 0 row and its credit; for Prone: All, the 'should be proned' state ending after 48 h without a qualifying gas, the state also ending at the first supine hour with FiO2 below 0.6 (covariates of these rows measured at their own first in-state hour), and excluding transfers admitted already ventilated.

## Limitations

Time 0 covariates are measured at the first qualifying gas while attribution is at the criteria-met gas; code status and vasopressor exposure (Barker's covariates) are not adjusted for (COVID is, as a SARS-CoV-2 test flag rather than her pandemic periods); LAPS2 and Elixhauser are not time-matched; the shifted provider column is assumed to be 7 AM to 7 AM; entry through the nonsustained path is conditioned on proning (as in Barker); the 24-hour ventilation minimum (Barker had none).
