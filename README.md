# Vent EBP provider variation

Measures attending-level variation in adherence to ventilator evidence-based practices (prone positioning, SBT, stress ulcer prophylaxis, glucose control) in CLIF 2.1 ICU data, using mixed-effects logistic regression (random provider intercept, MICE + Rubin's Rules; MOR, ICC, provider AORs).

## Pipelines (run in this order)

| Step | Notebook | Output |
|------|----------|--------|
| 1 | `vent_ebp_wrangler.ipynb` (Python/DuckDB) | `intermediate_outputs/LPV_final_data.parquet` (one row per hospitalization-shift, `date` = the local date on which the 7 AM shift starts), `ards_classifier_cohort.csv`, `laps2_data.parquet`, Table 1 HTML and the aggregate diagnostics in `output_to_box/` |
| 2 | `vent_ebp_regressions.ipynb` (R) | shift-level models (7 AM to 7 AM): Prone: Initial (Time 0 rows, the primary), Prone: Subsequent (shift rows) and Prone: All (both), SBT, SUP as the daily model after hour 48 in two eras, 2011-2021 and 2022-2025 (the one-row-per-patient model at hour 48, by era and all years, in the supplement), hypoglycemia and hyperglycemia avoidance, with sensitivity analyses (`run_sensitivity_analyses` gates them), the paper's figures and tables (numbered, in `output_to_box/manuscript_output/main/` and `supplement/` with `MANIFEST.txt`) and `comprehensive_model_summary.html` in `output_to_box/` |

Run each notebook top to bottom, or run both with `python run_pipeline.py` (`--steps wrangler|regressions` for one, `--run-tests` for the unit tests first (or `python tests/run_all.py` for all of them), `--check` for a preflight of config, Rscript, the `ir` kernel and inputs; ). The runner executes the notebooks in the repository root, leaves them unmodified, and saves the executed copies, outputs included and so local-only, to `intermediate_outputs/executed_notebooks/`; a failing cell stops the run with the error and the copy up to that cell. Step 1 calls external R scripts (`laps2_wrangler.R`, `ards_classifier.R`, via `run_laps2.bat` / `run_ards.bat` on Windows). The prone logic is in `ebp/prone_day.py` (gas level, Time 0 gate), `ebp/prone_shift.py` (Time 0 and shift rows) and `ebp/prone_audit.py` (attrition); the SBT and SUP rules are in `ebp/shift_models.py`, the shift helpers in `ebp/shift_logic.py` and the JAMA-style Table 1 formatting in `ebp/table1.py`; the wrangler imports them as `from ebp import ...`. The regression notebook sources `R/pool_variance_ci.R` and `R/ebp_model_diagnostics.R`.

Tests (no patient data needed): `python tests/run_all.py` runs every Python and R test (prone gate, episodes and shift rows, the SBT and SUP rules, the shift table and glucose SQL executed from the notebook, covariates before the anchor, the waterfall forward-fill, invariants on random cohorts, docs consistency, the decision-coverage check). `Rscript R/compare_lme4_fits.R <rds>` (from the repository root) refits a saved dataset to compare lme4 versions.

End-to-end dry runs on a synthetic mini CLIF dataset (attendings with known tendencies; only the LAPS2 and ARDS-classifier R subprocesses are stubbed): `python tests/e2e/make_mini_clif.py`, then `MPLBACKEND=Agg python tests/e2e/run_wrangler_dry_run.py` (runs every wrangler cell) and `python tests/e2e/run_regression_full_notebook.py` (runs every code cell of the regression notebook top to bottom on the wrangler's own parquet, and checks that the estimated attending effects track the truth). Several minutes each; output goes to the gitignored `tests/e2e/_work/`.

## Layout

| Path | What |
|------|------|
| `vent_ebp_wrangler.ipynb`, `vent_ebp_regressions.ipynb` | the two notebooks (run from the repository root) |
| `run_pipeline.py`, `raw_table_profile.py` | the runner (tests, wrangler, regressions) and the aggregate profile of the raw CLIF tables |
| `ebp/` | Python package imported by the wrangler: shift helpers, prone (gas level, Time 0 and shift rows, attrition), SBT and SUP rules, Table 1, aggregate diagnostics, the files for Nick |
| `R/` | R helpers sourced by the regression notebook (profile intervals, model diagnostics), the interval benchmark and the lme4 comparison script |
| `laps2_wrangler.R`, `laps2_date.R`, `ards_classifier.R`, `run_laps2.bat`, `run_ards.bat` | external R steps of the wrangler (LAPS2, ARDS classifier), run from the root |
| `docs/` | methods documents (prone design, methods summary) |
| `reference_data/` | DXCCSR diagnosis maps (no patient data) |
| `tests/` | unit tests (`tests/run_all.py`) and the synthetic end-to-end dry runs (`tests/e2e/`) |
| `config_template.json`, `pyproject.toml`, `uv.lock`, `r_requirements.yaml` | setup |

## Setup

1. Copy `config_template.json` to `config.json` and fill in site paths, time zone and the hospital ID map.
2. Python: `uv sync` (see `pyproject.toml`). R: `conda env create -f r_requirements.yaml`, then `conda activate vent_ebp_r` before running (never install into that environment from CRAN).
3. `config.json`, patient data, parquet/csv/duckdb files and `output*/` are gitignored; only aggregate results leave the site.

## Aggregate diagnostics for the daily EBPs

Troubleshooting files with no patient-level data (counts, rates, quantiles; counts of 1-9 shown as `<10`). They are written to `output_to_box/ebp_diagnostics/` by the last cells of `vent_ebp_wrangler.ipynb` (`ebp/ebp_diagnostics.py`) and by the cell before the final report in `vent_ebp_regressions.ipynb` (`R/ebp_model_diagnostics.R`). Each writer refuses to save a file that fails its own safety scan; `README.txt` in the output folder lists the files. Review the folder before sending it.

**Files for Nick:** everything Nick needs for the open questions is collected in `output_to_box/for_nick/` by `ebp/nick_outputs.py`: the attrition and flow counts (prone, SBT, SUP, glucose; each row has a `meaning` column), the before/after attending table (`base_rule_attending_before_after.csv`: REAL attending IDs and exact counts, for Nick only) and `FOR_NICK.txt`, which lists every file, the question it answers and what to check first. The regression notebook adds the two attending-count files and the race odds ratios of every primary model (`race_odds_ratios_all_models.csv`); `run_pipeline.py` rebuilds `FOR_NICK.txt` after it, so the manifest lists them (by hand: `python -m ebp.nick_outputs output_to_box`). Send that folder, not the rest of `output_to_box/`.

## Documentation

- `docs/proning_methods.md`: design of the prone analysis (Time 0 + shifts); `docs/prone_method_summary.md`: the JAMA-style methods summary (keep in sync with the code).
- Working notes (task log, open questions, the methods draft, plans, meeting notes) are kept locally in the gitignored `no_push/` folder.
- `CLAUDE.md`: full project and CLIF reference (local only).

## License

Apache License 2.0 (see `LICENSE`), the same license as CLIF. The DXCCSR maps in `reference_data/` are from AHRQ's Healthcare Cost and Utilization Project (HCUP).
