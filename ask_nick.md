# Questions for Nick

Status 11/11: the redesign questions (plan `plans/261110_plan.md`, questions `plans/261110_questions_for_nick.md`, both gitignored) were answered by Nick on 11/11; "anything I don't list, go with your default". The settled decisions are recorded in `proning_methods.md` section 7 and in the code constants. Older questions that the redesign replaced are removed (episode gap #1, no position record #2, the second-confirmatory-gas windows #9, credit for a second attending #10 now follows Barker's Time 0 attribution, the 14:00 attending #12, hospital covariate #8 and SF ratio #5 settled 11/03, minimum opportunities #4 now >= 10 opportunity rows per model).

**Where the numbers are:** `output_to_box/for_nick/` (manifest `FOR_NICK.txt` lists each file and the question it answers; the attending table there has real IDs, for Nick only).

## Still open, to read off the first real run

1. **The shifted provider column.** Does `prov_npi_shifted` hold attendings only, have exactly one provider per hour and change at 07:00? The wrangler prints the check (share of shifts with more than one provider, provider changes by hour of day, rows per hour). If it is not 7 AM to 7 AM the attribution needs an event-hour fallback.
2. **The 10-row attending minimum.** Agreed as the default; decide on the real counts: `prone_attending_counts_by_min_rows.csv` lists how many attendings stay at 2, 3, 5, 10 and 25 rows for the pooled, Time 0-only and shift-only prone samples; the other models' counts are in `ebp_diagnostics/`.
3. **Time 0 covariate anchor.** Nick moved only the attribution to the criteria-met gas; the covariates, hospital and ICU type stay at the first qualifying gas (`PRONE_TIME0_COVARIATE_ANCHOR`). Raise it once the results are in.
4. **The procedural-location exclusion.** Dropped (it is not in Barker); `prone_flowchart_counts.csv` reports how many hospitalizations it would have removed.
5. **Comfort care source for SBT.** `SBT_COMFORT_CODE_STATUS` is a list of substrings of `code_status_category` (and a hospice discharge within 48 h, or an expired discharge within 12 h): verify against the code-status values the wrangler prints at the SBT cell.
6. **SBT credit for a patient resting on pressure support.** With the PS / PEEP limits dropped (Nick 11/10), a patient left on pressure support is credited every shift; `sbt_flowchart_counts.csv` reports how many credited shifts already had PS/CPAP running at the screen. No switch (Nick 11/11).
7. **Collect vs result time of the PaO2.** The gas time is the collection time; not discussed.
8. **LAPS2 and Elixhauser** are not re-timed to the gas or the shift (a limitation to state).

## From the code review (Nick, 11/10) not handled yet

SF-ratio imputation is done; imputation without the outcome or the attending (M8), the abstract-figure percentiles from shrunken estimates (m1), the structural handling of device spellings and stale doc references (m12-m18) are noted for after the first run.
