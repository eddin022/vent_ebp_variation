# Vent EBP provider variation

Measures attending-level variation in adherence to ventilator evidence-based practices (prone positioning, SBT, stress ulcer prophylaxis, glucose control) in CLIF 2.1 ICU data, using mixed-effects logistic regression (random provider intercept, MICE + Rubin's Rules; MOR, ICC, provider AORs).

## Pipelines (run in this order)

| Step | Notebook | Output |
|------|----------|--------|
| 1 | `vent_ebp_wrangler.ipynb` (Python/DuckDB) | `intermediate_outputs/LPV_final_data.parquet` (one row per hospitalization-day), `ards_classifier_cohort.csv`, `laps2_data.parquet`, Table 1 HTML and the aggregate diagnostics in `output_to_box/` |
| 2 | `vent_ebp_regressions.ipynb` (R) | day-level models: prone, SBT, SUP, hypoglycemia and hyperglycemia avoidance, with sensitivity analyses, figures and `comprehensive_model_summary.html` in `output_to_box/` |

Run each notebook top to bottom, or run both with `python run_pipeline.py` (`--steps wrangler|regressions` for one, `--run-tests` for the unit tests first, `--check` for a preflight of config, Rscript, the `ir` kernel and inputs; it needs `pip install nbclient nbformat`). The runner executes the notebooks in the repository root, leaves them unmodified, and saves the executed copies, outputs included and so local-only, to `intermediate_outputs/executed_notebooks/`; a failing cell stops the run with the error and the copy up to that cell. Step 1 calls external R scripts (`laps2_wrangler.R`, `ards_classifier.R`, via `run_laps2.bat` / `run_ards.bat` on Windows). The day-level prone logic is in `prone_day.py` and the JAMA-style Table 1 formatting in `table1.py`; both are imported by the wrangler. The earlier event-triggered prone notebooks are in `archive/`.

Tests (no patient data needed): `python tests/test_prone_day.py` (prone logic on hand-built cases), `python tests/test_sbt_view.py` (runs the wrangler's own SBT SQL on small hand-built cases). `Rscript compare_lme4_fits.R <rds>` refits a saved dataset to compare lme4 versions.

End-to-end dry runs on a synthetic mini CLIF dataset (attendings with known tendencies; only the LAPS2 and ARDS-classifier R subprocesses are stubbed): `python tests/e2e/make_mini_clif.py`, then `MPLBACKEND=Agg python tests/e2e/run_wrangler_dry_run.py` (runs every wrangler cell) and `python tests/e2e/run_regression_full_notebook.py` (runs every code cell of the regression notebook top to bottom on the wrangler's own parquet, and checks that the estimated attending effects track the truth; the older `run_regression_dry_run.py` does not build the prone sample's separate imputation and is out of date). Several minutes each; output goes to the gitignored `tests/e2e/_work/`.

## Setup

1. Copy `config_template.json` to `config.json` and fill in site paths, time zone and the hospital ID map.
2. Python: `uv sync` (see `pyproject.toml`). R: `Rscript setup.R` (packages in `r_requirements.yaml`).
3. `config.json`, patient data, parquet/csv/duckdb files and `output*/` are gitignored; only aggregate results leave the site.

## Aggregate diagnostics for the daily EBPs

Troubleshooting files with no patient-level data (counts, rates, quantiles; counts of 1-9 shown as `<10`). They are written to `output_to_box/ebp_diagnostics/` by the last cells of `vent_ebp_wrangler.ipynb` (`ebp_diagnostics.py`) and by the cell before the final report in `vent_ebp_regressions.ipynb` (`ebp_model_diagnostics.R`). Each writer refuses to save a file that fails its own safety scan; `README.txt` in the output folder lists the files. Review the folder before sending it.

## Documentation

- `plans/261029_plan.md`: plan for the changes from the 10/26 meeting (flowcharts, decisions, workstreams); `proning_methods.md`: design of the day-level prone analysis; `prone_method_summary.md`: methods text as currently implemented.
- `ask_nick.md`: open methodological questions; `todo.md`: task log.
- `CLAUDE.md`: full project and CLIF reference (local only).
