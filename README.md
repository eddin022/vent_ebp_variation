# Vent EBP provider variation

Measures attending-level variation in adherence to ventilator evidence-based practices (prone positioning, SBT, stress ulcer prophylaxis, glucose control) in CLIF 2.1 ICU data, using mixed-effects logistic regression (random provider intercept, MICE + Rubin's Rules; MOR, ICC, provider AORs).

## Pipelines (run in this order)

| Step | Notebook | Output |
|------|----------|--------|
| 1 | `vent_ebp_wrangler.ipynb` (Python/DuckDB) | `intermediate_outputs/LPV_final_data.parquet` (one row per hospitalization-shift, `date` = the local date on which the 7 AM shift starts), `ards_classifier_cohort.csv`, `laps2_data.parquet`, Table 1 HTML and the aggregate diagnostics in `output_to_box/` |
| 2 | `vent_ebp_regressions.ipynb` (R) | shift-level models (7 AM to 7 AM): Prone: Initial (Time 0 rows, the primary), Prone: Subsequent (shift rows) and Prone: All (both), SBT, SUP as the daily model after hour 48 in two eras, 2011-2021 and 2022-2025 (the one-row-per-patient model at hour 48, by era and all years, in the supplement), hypoglycemia and hyperglycemia avoidance, with sensitivity analyses (off by default; `run_sensitivity_analyses <- TRUE` turns them on), the MOR summary figure, rates by admission year and `comprehensive_model_summary.html` in `output_to_box/` |

Run each notebook top to bottom, or run both with `python run_pipeline.py` (`--steps wrangler|regressions` for one, `--run-tests` for the unit tests first (or `python tests/run_all.py` for all of them), `--check` for a preflight of config, Rscript, the `ir` kernel and inputs; it needs `pip install nbclient nbformat`). The runner executes the notebooks in the repository root, leaves them unmodified, and saves the executed copies, outputs included and so local-only, to `intermediate_outputs/executed_notebooks/`; a failing cell stops the run with the error and the copy up to that cell. Step 1 calls external R scripts (`laps2_wrangler.R`, `ards_classifier.R`, via `run_laps2.bat` / `run_ards.bat` on Windows). The prone logic is in `prone_day.py` (gas level, Time 0 gate), `prone_shift.py` (Time 0 and shift rows) and `prone_audit.py` (attrition); the SBT and SUP rules are in `shift_models.py`, the shift helpers in `shift_logic.py` and the JAMA-style Table 1 formatting in `table1.py`; all are imported by the wrangler. The earlier event-triggered prone notebooks are in `archive/`.

Tests (no patient data needed): `python tests/run_all.py` runs every Python and R test (prone gate, episodes and shift rows, the SBT and SUP rules, the shift table and glucose SQL executed from the notebook, covariates before the anchor, the waterfall forward-fill, invariants on random cohorts, docs consistency, the decision-coverage check). `Rscript compare_lme4_fits.R <rds>` refits a saved dataset to compare lme4 versions.

End-to-end dry runs on a synthetic mini CLIF dataset (attendings with known tendencies; only the LAPS2 and ARDS-classifier R subprocesses are stubbed): `python tests/e2e/make_mini_clif.py`, then `MPLBACKEND=Agg python tests/e2e/run_wrangler_dry_run.py` (runs every wrangler cell) and `python tests/e2e/run_regression_full_notebook.py` (runs every code cell of the regression notebook top to bottom on the wrangler's own parquet, and checks that the estimated attending effects track the truth). Several minutes each; output goes to the gitignored `tests/e2e/_work/`.

## Setup

1. Copy `config_template.json` to `config.json` and fill in site paths, time zone and the hospital ID map.
2. Python: `uv sync` (see `pyproject.toml`). R: `Rscript setup.R` (packages in `r_requirements.yaml`).
3. `config.json`, patient data, parquet/csv/duckdb files and `output*/` are gitignored; only aggregate results leave the site.

## Aggregate diagnostics for the daily EBPs

Troubleshooting files with no patient-level data (counts, rates, quantiles; counts of 1-9 shown as `<10`). They are written to `output_to_box/ebp_diagnostics/` by the last cells of `vent_ebp_wrangler.ipynb` (`ebp_diagnostics.py`) and by the cell before the final report in `vent_ebp_regressions.ipynb` (`ebp_model_diagnostics.R`). Each writer refuses to save a file that fails its own safety scan; `README.txt` in the output folder lists the files. Review the folder before sending it.

**Files for Nick:** everything Nick needs for the open questions (`ask_nick.md`) is collected in `output_to_box/for_nick/` by `nick_outputs.py`: the attrition and flow counts (prone, SBT, SUP, glucose; each row has a `meaning` column), the before/after attending table (`base_rule_attending_before_after.csv`: REAL attending IDs and exact counts, for Nick only) and `FOR_NICK.txt`, which lists every file, the question it answers and what to check first. The regression notebook adds the two attending-count files and the race odds ratios of every primary model (`race_odds_ratios_all_models.csv`); `run_pipeline.py` rebuilds `FOR_NICK.txt` after it, so the manifest lists them (by hand: `python nick_outputs.py output_to_box`). Send that folder, not the rest of `output_to_box/`.

## Documentation

- `proning_methods.md`: design of the prone analysis (Time 0 + shifts); `prone_method_summary.md`: the JAMA-style methods summary (keep in sync with the code); `methods_draft.md`: the working Methods and limitations text for the paper (all practices); `ask_nick.md` / `todo.md`: open questions and the task log. The plans (`plans/`) and meeting notes (`meetings/`) are gitignored.
- `ask_nick.md`: open methodological questions; `todo.md`: task log.
- `CLAUDE.md`: full project and CLIF reference (local only).
