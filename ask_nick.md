# Questions for Nick

Status 11/11: the redesign questions (plan `plans/261110_plan.md`, questions `plans/261110_questions_for_nick.md`, both gitignored) were answered by Nick on 11/11; "anything I don't list, go with your default". The settled decisions are recorded in `proning_methods.md` section 7 and in the code constants. Older questions that the redesign replaced are removed (episode gap #1, no position record #2, the second-confirmatory-gas windows #9, credit for a second attending #10 now follows Barker's Time 0 attribution, the 14:00 attending #12, hospital covariate #8 and SF ratio #5 settled 11/03, minimum opportunities #4 now >= 10 opportunity rows per model).

**Where the numbers are:** `output_to_box/for_nick/` (manifest `FOR_NICK.txt` lists each file and the question it answers; the attending table there has real IDs, for Nick only).

## 12/17: Nick's email on the 261215 page (plan `plans/261217.md`, gitignored)

Settled: the full paper; Figure 1 cohort flow, Figure 2 MOR | ICC without the NNT, Figure 3 rates by year; the prone initial forest plot to Figure S1 A; one four-panel figure per primary model; sensitivity and hour-48 models in Table S1 only; race back pocket (in each model's OR table); dropped from the supplement but kept as files: the hour-48 MOR figure, the one-practice rates figures, the by-mortality tables, SUP by hospital and year, the per-practice flow counts; the methods blanks (his wording). Nick asked two things back, on Casey's list (`casey_to_do.md`): the IRB waiver wording against the approval letter, and whether the code repository will be public by submission.

## Nothing open after Casey's 12/01 comments on the 261130 page (plan `plans/261214.md`, gitignored)

Settled 12/01 (Casey): the SUP hour-48 credit window stays 48 h; the 42 Time 0 rows with no shift row are kept (moved to the next shift row); SUP framing as on the page; race table to the supplement; main-text figures = Figure 1 (MOR | ICC as in the ATS abstract, with a results table), Figure 2 (rates by year), Figure 3 (Prone: Initial fixed effects). Still being looked into: the SUP daily 2011-2021 fixed-effect intervals (pooling diagnostics in the next run).

Settled 11/25: Prone: Subsequent = every shift row after the Time 0 window (Nick); SUP = the daily model after hour 48 in two eras as the primary, the hour-48 models in the supplement (Casey); the criteria-met-owner sensitivity stays as built and a preemptive prone keeps its Time 0 credit (Casey); the row-type term stays in Prone: All; the 48 h timeout is the priority prone sensitivity, not the primary.

## Still open, to read off the first real run

1. **The shifted provider column.** *Casey confirmed 7 AM to 7 AM on 11/17.* Does `prov_npi_shifted` hold attendings only, have exactly one provider per hour and change at 07:00? The wrangler prints the check (share of shifts with more than one provider, provider changes by hour of day, rows per hour). If it is not 7 AM to 7 AM the attribution needs an event-hour fallback.
2. **The 10-row attending minimum.** Dropped (Nick 11/13): every model keeps the base rule only. `prone_attending_counts_by_min_rows.csv` and `for_nick/attending_counts_by_min_rows_other_models.csv` still list how many attendings would stay at 2, 3, 5, 10 and 25 rows, for reference.
3. **Time 0 covariate anchor.** *Settled 11/24 (Nick #6): keep the covariates at the first qualifying gas.* Nick moved only the attribution to the criteria-met gas (`PRONE_TIME0_COVARIATE_ANCHOR`).
4. **The procedural-location exclusion.** Dropped (it is not in Barker); `prone_flowchart_counts.csv` reports how many hospitalizations it would have removed.
5. **Comfort care source for SBT.** `SBT_COMFORT_CODE_STATUS` is a list of substrings of `code_status_category` (and a hospice discharge within 48 h, or an expired discharge within 12 h): verify against the code-status values the wrangler prints at the SBT cell.
6. **SBT credit for a patient resting on pressure support.** With the PS / PEEP limits dropped (Nick 11/10), a patient left on pressure support is credited every shift; `sbt_flowchart_counts.csv` reports how many credited shifts already had PS/CPAP running at the screen. No switch (Nick 11/11).
7. **Collect vs result time of the PaO2.** The gas time is the collection time; not discussed.
8. **LAPS2 and Elixhauser** are not re-timed to the gas or the shift (a limitation to state).

## Decided 11/13 to 11/17 (plans/261116.md; implemented, not yet run on real data)

- SBT non-PS screen hour: a shift whose screen window has under 1 h of non-PS/CPAP IMV is out of the SBT metric entirely (scope: Casey 11/17).
- SUP: a dose must be present (dose > 0). Casey still confirms which `mar_action_category` values count (the wrangler prints each value with its share carrying a dose).
- Transfers admitted already ventilated: outside hospital or facility admission, first IMV record within 2 h of admission (Casey 11/17).
- COVID: the existing SARS-CoV-2 flag (the LTVV project's), in every model.
- Intervals: the fast profile-likelihood interval on every imputed fit, pooled; the Wald interval dropped (Nick and Casey 11/17).
- Comfort-care codes: `and` and `cmo` now match the whole code-status category only (a substring `and` would also catch e.g. "DNR and DNI"); the wrangler prints which categories count. Casey checks the printout.

## From the code review (Nick, 11/10) not handled yet

SF-ratio imputation is done; the outcome is now in every imputation model and the attending is not (M8, Nick 11/13); the abstract-figure percentiles from shrunken estimates (m1), the structural handling of device spellings and stale doc references (m12-m18) are noted for after the first run.
