# Vent EBP provider variation

Measures attending-level variation in adherence to ventilator evidence-based practices (prone positioning, SBT, stress ulcer prophylaxis, glucose control) in CLIF 2.1 ICU data, using mixed-effects logistic regression (random provider intercept, MICE + Rubin's Rules; MOR, ICC, provider AORs).

## Pipelines (run in this order)

| Step | Notebook | Output |
|------|----------|--------|
| 1 | `vent_ebp_wrangler.ipynb` (Python/DuckDB) | `intermediate_outputs/LPV_final_data.parquet`, `ards_classifier_cohort.csv`, `laps2_data.parquet` |
| 2 | `vent_ebp_regressions.ipynb` (R) | day-level models: prone, SBT, SUP, hypo-/hyperglycemia avoidance |
| 3 | `vent_ebp_prone_wrangler.ipynb` (Python/DuckDB) | `intermediate_outputs/prone_opportunities.parquet` and `prone_opportunities_ards_sensitivity.parquet` (opportunities re-sequenced from the ARDS classifier's `t_enrollment`), Table 1 (needs step 1 outputs) |
| 4 | `vent_ebp_prone_regression.ipynb` (R) | event-triggered prone model, sensitivity analyses, figures in `output_to_box/` |

Run each notebook top to bottom. Step 1 calls external R scripts (`laps2_wrangler.R`, `ards_classifier.R`, via `run_laps2.bat` / `run_ards.bat` on Windows).

## Setup

1. Copy `config_template.json` to `config.json` and fill in site paths, time zone and the hospital ID map.
2. Python: `uv sync` (see `pyproject.toml`). R: `Rscript setup.R` (packages in `r_requirements.yaml`).
3. `config.json`, patient data, parquet/csv/duckdb files and `output*/` are gitignored; only aggregate results leave the site.

## Aggregate diagnostics for the daily EBPs

Troubleshooting files with no patient-level data (counts, rates, quantiles; counts of 1-9 shown as `<10`). They are written to `output_to_box/ebp_diagnostics/` by the last cells of `vent_ebp_wrangler.ipynb` (`ebp_diagnostics.py`) and by the cell before the final report in `vent_ebp_regressions.ipynb` (`ebp_model_diagnostics.R`). Each writer refuses to save a file that fails its own safety scan; `README.txt` in the output folder lists the files. Review the folder before sending it.

## Documentation

- `proning_methods.md`: design and plan for the prone pipeline; `prone_method_summary.md`: methods text as currently implemented.
- `ask_nick.md`: open methodological questions; `todo.md`: task log.
- `CLAUDE.md`: full project and CLIF reference (local only).
