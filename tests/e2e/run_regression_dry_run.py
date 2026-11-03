"""End-to-end dry run of vent_ebp_regressions.ipynb on the wrangler's own output parquet (from run_wrangler_dry_run.py).

Builds one R script from the notebook's own cells (so the notebook is what is tested, not a copy), runs it with Rscript and reports.
Covers: required columns present in the parquet, scaling and MICE (m = 2), the prone sample, all five models with ICU type, pooled
provider effects, MOR / ICC / NNT, every sensitivity analysis, fixed-effects table, forest plot, provider plots and the summary report.
The forest plot is skipped when patchwork is not installed; the combined two-panel plot cells are not run (they need patchwork).

    python tests/e2e/make_mini_clif.py && MPLBACKEND=Agg python tests/e2e/run_wrangler_dry_run.py
    python tests/e2e/run_regression_dry_run.py              # several minutes
"""
import json, os, subprocess, sys
HERE = os.path.dirname(os.path.abspath(__file__)); REPO = os.path.abspath(os.path.join(HERE, '..', '..'))
PARQUET = os.environ.get('LPV_PARQUET', os.path.join(HERE, '_work', 'wrangler_out', 'intermediate_outputs', 'LPV_final_data.parquet'))
if not os.path.exists(PARQUET):
    sys.exit(f'{PARQUET} not found: run tests/e2e/run_wrangler_dry_run.py first')
cells = json.load(open(os.path.join(REPO, 'vent_ebp_regressions.ipynb')))['cells']
src = lambda c: ''.join(c['source'])
def S(marker):
    hits = [src(c) for c in cells if c['cell_type'] == 'code' and marker in src(c)]
    if len(hits) != 1: sys.exit(f'{len(hits)} cells contain {marker!r}')
    return hits[0]

R = ['''suppressPackageStartupMessages({library(lme4); library(mice); library(dplyr); library(tidyr); library(mitml); library(future); library(future.apply)
  library(rlang); library(tibble); library(ggplot2); library(arrow); library(gt); library(scales); library(forcats); library(stringr)})
plan(sequential)
output_box_path <- tempdir()
config <- list(data = list(file = "%s"), parallel = list(omp_num_threads = 1, mkl_num_threads = 1, openblas_num_threads = 1, veclib_maximum_threads = 1, numexpr_num_threads = 1))
''' % PARQUET.replace('\\', '/')]
for m in ["prepare_data <- function(df, scale_vars", "pool_fixed_effects <- function(model_obj", "extract_random_effects <- function(model)",
          "reference_patient <- function(d, vars)", "fit_glmer_model <- function(data_list, explanatory_vars, outcome,",
          "summarize_model <- function(model_list, data, outcome, model_name,", "create_model_summary_html <- function(model_summaries",
          "provider_median_iqr <- function(", "create_fe_table <- function(fe_df", "create_forest_plot <- function(data",
          "provider_proportion_plot <- function(", "random_effect_aor <- function(", "rename_terms <- c(",
          "scale_vars <- c(", "required_cols <- c(", "data <- read_parquet(config$data$file)", "data$bmi <- pmin(pmax(data$bmi, 10), 80)",
          "data_preimpute <- data"]:
    R.append(S(m))
R.append(S("m         <- 5").replace("m         <- 5", "m         <- 2"))      # fewer imputations for speed
for m in ["prone_filter <- list(", "sbt_filter <- list(", "sup_filter <- list(", "hypo_filter <- list(", "hyper_filter <- list("]:
    R.append(S(m))
R.append(S("model_summaries = list()"))
for p in ['prone', 'sbt', 'sup', 'hypo', 'hyper']:
    for marker in [f'{p}_reference_rows <- c(', f'{p}_model <- fit_glmer_model(', f'{p}_re <- pool_provider_effects(',
                   f'list(summarize_model({p}_model, {p}_data[[1]], outcome, model_name))\n)']:
        R.append(S(marker))
    R.append(f'{p}_fe <- pool_fixed_effects({p}_model)')
    if p == 'hypo':    # the cell that exports the imputed datasets for compare_lme4_fits.R (writes under ./intermediate_outputs)
        R.append('owd <- setwd(tempdir()); dir.create("intermediate_outputs", showWarnings = FALSE)')
        R.append(S('saveRDS(list(data = lapply(hypo_data'))
        R.append('stopifnot(file.exists("intermediate_outputs/hypo_data_for_refit.rds")); file.copy("intermediate_outputs/hypo_data_for_refit.rds", "%s", overwrite = TRUE); setwd(owd); cat("refit export ok\\n")' % os.path.join(HERE, '_work', 'hypo_data_for_refit.rds').replace('\\', '/'))
    R.append(S({'prone': 'prone_wide_data <- as.mitml.list(', 'sbt': '# SBT sensitivity: added hospitalization',
                'sup': '# SUP sensitivities.', 'hypo': '# Hypoglycemia sensitivity: added hospitalization',
                'hyper': '# Hyperglycemia sensitivities.'}[p]))
R.append('''
prone_tab <- create_fe_table(fe_df = prone_fe, title = "x", output_file = file.path(tempdir(), "t.html"), reference_rows = prone_reference_rows); cat("FE table ok\\n")
if (requireNamespace("patchwork", quietly = TRUE)) { library(patchwork); prone_plot <- create_forest_plot(data = prone_fe, main_breaks = c(0, 2.5, 5), main_limits = c(0, 5), year_breaks = c(0, 5, 10), year_limits = c(0, 25), filename = file.path(tempdir(), "f.tiff"), reference_rows = prone_reference_rows); cat("forest plot ok\\n") } else cat("forest plot skipped: patchwork not installed\\n")
cat_plot <- provider_rate_plot(prone_re, "x"); ggplot2::ggsave(file.path(tempdir(), "c.png"), plot = cat_plot, width = 6, height = 3); cat("caterpillar plot ok\\n")
pa <- provider_proportion_plot(data = prone_data[[1]], outcome = !!sym("prone_credit"), plot_title = "t", fill_name = "f"); cat("proportion plot ok\\n")
pb <- random_effect_aor(data = prone_re, re_group_name = "prov_npi_shifted", aor_col_name = "AOR", aor_ci_low_name = "CI_lower", aor_ci_up_name = "CI_upper", plot_title = "t", x_axis_name = "Provider", figure_name = file.path(tempdir(), "a.tiff")); cat("AOR plot ok\\n")
create_model_summary_html(model_summaries, file.path(tempdir(), "summary.html")); cat("summary report ok\\n")
res <- do.call(rbind, lapply(model_summaries, function(s) data.frame(model = substr(s$model_name, 1, 70), MOR = round(s$mor, 2), ICC = round(s$icc, 3), adherence = round(s$baseline_prob, 2), days = s$n_observations, providers = s$n_providers, singular = s$singular_fits, other_re_var = round(s$other_re_variance, 2))))
print(res, row.names = FALSE)
stopifnot(nrow(res) >= 15, all(is.finite(res$MOR)), all(res$providers >= 2))

# Ground truth: the generator gave the 10 afternoon attendings (Q0-Q9) known prone / SUP / SBT / glucose tendencies. If the 14:00
# attribution, the credit rules and the models are wired correctly, the estimated attending effects must track them.
truth <- jsonlite::fromJSON("__TRUTH__")
recovery <- function(re, eff, label, expect_sign) {
  idx <- as.integer(sub("Q", "", re$prov_npi_shifted)); r <- cor(log(re$AOR), eff[idx + 1])
  cat(sprintf("  %-14s correlation of estimated attending effect with the truth: %+.2f (expected sign %+d)\\n", label, r, expect_sign))
  stopifnot(expect_sign * r > 0.4)
}
cat("Attending-effect recovery:\\n")
recovery(prone_re, truth$prone, "prone", 1); recovery(sup_re, truth$sup, "SUP", 1); recovery(sbt_re, truth$sbt, "SBT", 1)
recovery(hyper_re, truth$glucose, "hyperglycemia", -1)    # a higher glucose tendency lowers the chance of avoiding hyperglycemia
cat("REGRESSION DRY RUN PASSED\\n")
''')
R.append('setwd("%s")\n' % REPO.replace('\\', '/') + S('source("ebp_model_diagnostics.R")'))
R.append('print(ebp_diag[["11_model_fits.csv"]]); cat("MODEL DIAGNOSTICS OK\\n")')
R = [x.replace('__TRUTH__', os.path.join(os.path.dirname(PARQUET), '..', '..', 'clif', 'truth.json').replace('\\', '/')) for x in R]
script = os.path.join(HERE, '_work', 'regression_dry_run.R'); os.makedirs(os.path.dirname(script), exist_ok=True)
open(script, 'w').write('\n\n'.join(R))
r = subprocess.run(['Rscript', script], capture_output=True, text=True)
print(r.stdout[-5000:]); print(r.stderr[-1500:] if r.returncode else '')
if r.returncode: sys.exit(r.returncode)
rds = os.path.join(HERE, '_work', 'hypo_data_for_refit.rds')
r2 = subprocess.run(['Rscript', os.path.join(REPO, 'compare_lme4_fits.R'), rds], capture_output=True, text=True)
print(r2.stdout[-2500:]); print(r2.stderr[-800:] if r2.returncode else '')
sys.exit(r2.returncode)
