"""Run EVERY code cell of vent_ebp_regressions.ipynb, in order, on the wrangler's own parquet (top to bottom, as the notebook is meant to run).

Substitutions (so it can run unattended on a laptop; nothing else is changed):
  * the library cell loads only what is installed (patchwork / broom.mixed are optional here) and the config cell uses a stub config;
  * m = 2 imputations instead of 5, sequential futures instead of multisession, output goes to a temp directory;
  * when patchwork is missing, plot-combining cells get stand-in plot objects (the real plot functions are exercised separately at the end).
After the notebook: the attending-effect recovery check (estimated effects must track the known truth from make_mini_clif.py).

    python tests/e2e/make_mini_clif.py && MPLBACKEND=Agg python tests/e2e/run_wrangler_dry_run.py
    python tests/e2e/run_regression_full_notebook.py        # ~10 minutes
"""
import json, os, subprocess, sys
HERE = os.path.dirname(os.path.abspath(__file__)); REPO = os.path.abspath(os.path.join(HERE, '..', '..'))
PARQUET = os.environ.get('LPV_PARQUET', os.path.join(HERE, '_work', 'wrangler_out', 'intermediate_outputs', 'LPV_final_data.parquet'))
TRUTH = os.path.join(HERE, '_work', 'clif', 'truth.json')
if not os.path.exists(PARQUET): sys.exit(f'{PARQUET} not found: run tests/e2e/run_wrangler_dry_run.py first')
cells = json.load(open(os.path.join(REPO, 'vent_ebp_regressions.ipynb')))['cells']
code = [(i, ''.join(c['source'])) for i, c in enumerate(cells) if c['cell_type'] == 'code']
fp = lambda p: p.replace('\\', '/')

have_patchwork = subprocess.run(['Rscript', '-e', 'quit(status = !requireNamespace("patchwork", quietly = TRUE))']).returncode == 0
LIBS = ['jsonlite', 'lme4', 'mice', 'arrow', 'gt', 'dplyr', 'gtsummary', 'arm', 'ggplot2', 'broom.mixed', 'data.table', 'lubridate', 'future.apply',
        'patchwork', 'rlang', 'forcats', 'performance', 'mitml', 'tidyr', 'tibble', 'scales', 'stringr']
R = [f'''options(warn = 1)
for (p in c({', '.join(json.dumps(x) for x in LIBS)})) if (requireNamespace(p, quietly = TRUE)) suppressPackageStartupMessages(library(p, character.only = TRUE))
dir.create(file.path(tempdir(), "R"), showWarnings = FALSE); file.copy("{fp(os.path.join(REPO, 'R', 'ebp_model_diagnostics.R'))}", file.path(tempdir(), "R", "ebp_model_diagnostics.R"), overwrite = TRUE)   # the notebook sources it from its working directory
file.copy("{fp(os.path.join(REPO, 'R', 'pool_variance_ci.R'))}", file.path(tempdir(), "R", "pool_variance_ci.R"), overwrite = TRUE)           # sourced by summarize_model (the profile intervals)
setwd(file.path(tempdir())); output_box_path <- "output_to_box"; dir.create(output_box_path); dir.create("intermediate_outputs")
file.copy("{fp(os.path.join(os.path.dirname(os.path.dirname(PARQUET)), 'output_to_box', 'cohort_flow_counts.csv'))}", output_box_path)   # the wrangler's flow counts (the cohort flow figure)
file.copy("{fp(os.path.join(os.path.dirname(os.path.dirname(PARQUET)), 'output_to_box', 'table1_cohort.html'))}", output_box_path)   # the wrangler's Table 1 (copied into manuscript_output/main)
dir.create(file.path(output_box_path, "ebp_diagnostics")); file.copy("{fp(os.path.join(os.path.dirname(os.path.dirname(PARQUET)), 'output_to_box', 'ebp_diagnostics', '17_check_counts.csv'))}", file.path(output_box_path, "ebp_diagnostics"))   # the wrangler's check counts (the cross-checks)
config <- list(data = list(file = "{fp(PARQUET)}"), parallel = list(omp_num_threads = 1, mkl_num_threads = 1, openblas_num_threads = 1, veclib_maximum_threads = 1, numexpr_num_threads = 1))
Ops.stubplot <- function(e1, e2) e1                      # stand-in for patchwork's plot arithmetic
.ggsave_real <- ggplot2::ggsave                          # the plot checks below save with the real ggsave (with or without patchwork)
''']
if not have_patchwork:
    R.append('''.stub <- function(...) structure(list(), class = "stubplot")
plot_annotation <- .stub
ggsave <- function(filename, plot = NULL, ...) if (inherits(plot, "stubplot")) invisible(NULL) else .ggsave_real(filename, plot = plot, ...)
''')
n_run = 0; REAL_PLOT_FUNS = []
for i, s in code:
    if s.startswith('library(jsonlite)') or s.startswith('config <- jsonlite::fromJSON'): continue        # replaced above
    s = s.replace('m         <- 5', 'm         <- 2').replace('future::plan(multisession, workers = max_workers)', 'future::plan(future::sequential)')
    if os.environ.get('EBP_SENSITIVITIES') == '1': s = s.replace('run_sensitivity_analyses <- FALSE', 'run_sensitivity_analyses <- TRUE')   # full check; default follows the notebook
    if os.environ.get('EBP_SENSITIVITIES') == '0': s = s.replace('run_sensitivity_analyses <- TRUE', 'run_sensitivity_analyses <- FALSE')   # primary pass only
    R.append(f'cat("--- cell {i}\\n")\n' + s)
    if not have_patchwork and ('provider_proportion_plot <- function(' in s or 'random_effect_aor <- function(' in s or 'create_forest_plot <- function(' in s):
        name = 'provider_proportion_plot' if 'provider_proportion_plot <- function(' in s else 'random_effect_aor' if 'random_effect_aor <- function(' in s else 'create_forest_plot'
        REAL_PLOT_FUNS.append((name, s))
        R.append(f'.real_{name} <- {name}; {name} <- function(...) .stub()')
    n_run += 1
# the real plot functions, called once each on real model output (skipped where they need patchwork)
if REAL_PLOT_FUNS:
    for name, s in REAL_PLOT_FUNS: R.append(s)
R.append(f'''
cat("=== post-notebook checks ===\\n")
cat_plot <- provider_rate_plot(prone_all_re, "x"); .ggsave_real(file.path(tempdir(), "c.png"), plot = cat_plot, width = 6, height = 3); cat("caterpillar plot ok\\n")
pa <- provider_proportion_plot(data = prone_all_data[[1]], outcome = !!sym("prone_credit"), plot_title = "t", fill_name = "f"); cat("proportion plot ok\\n")
pb <- random_effect_aor(data = prone_all_re, re_group_name = "prov_npi_shifted", aor_col_name = "AOR", aor_ci_low_name = "CI_lower", aor_ci_up_name = "CI_upper", plot_title = "t", x_axis_name = "Provider", figure_name = file.path(tempdir(), "a.tiff")); cat("AOR plot ok\\n")
res <- do.call(rbind, lapply(model_summaries, function(s) data.frame(model = substr(s$model_name, 1, 70), MOR = round(s$mor, 2), ICC = round(s$icc, 3), adherence = round(s$baseline_prob, 2), days = s$n_observations, providers = s$n_providers, singular = s$singular_fits)))
print(res, row.names = FALSE)
stopifnot(nrow(res) >= {15 if os.environ.get('EBP_SENSITIVITIES') == '1' else 9}, all(is.finite(res$MOR)), all(res$providers >= 2), file.exists(file.path(output_box_path, "comprehensive_model_summary.html")))
# the profile intervals (plans/261116.md Phase 3): every summary carries the method and finite bounds around its point, or a printed failure
for (s in model_summaries) {{
  stopifnot(grepl("profile likelihood", s$interval_method), !is.null(s$icc_logit_pooled), !is.null(s$ci_n_failed))
  if (s$ci_n_failed < s$n_imputations) stopifnot(is.finite(s$mor_ci_lower), is.finite(s$mor_ci_upper), s$mor_ci_lower <= s$mor + 1e-9, s$mor <= s$mor_ci_upper + 1e-9,
                                                  s$icc_ci_lower <= s$icc + 1e-12, s$icc <= s$icc_ci_upper + 1e-12)
  else cat("interval failed for", s$model_name, "\n")
}}
fv <- read.csv(file.path(output_box_path, "summary_figure_attending_variation_values.csv"))
stopifnot(all(c("interval_method", "upper_only") %in% names(fv)), file.exists(file.path(output_box_path, "ebp_diagnostics", "14_profile_intervals.csv")))
cat(sprintf("intervals ok: %d summaries, %d per-fit rows\n", length(model_summaries), nrow(read.csv(file.path(output_box_path, "ebp_diagnostics", "14_profile_intervals.csv")))))
stopifnot(file.exists(file.path(output_box_path, "summary_figure_attending_variation.png")), file.exists(file.path(output_box_path, "summary_figure_attending_variation_values.csv")),
          file.exists(file.path(output_box_path, "for_nick", "prone_attending_counts_by_min_rows.csv")), file.exists(file.path(output_box_path, "for_nick", "attending_counts_by_min_rows_other_models.csv")),
          file.exists(file.path(output_box_path, "for_nick", "race_odds_ratios_all_models.csv")), file.exists(file.path(output_box_path, "rates_by_year_all.png")),
          file.exists(file.path(output_box_path, "rates_by_year_values.csv")))
# Nick 11/24: the eight primary models are on the MOR figure; the race table covers them
stopifnot(nrow(fv) == 8, setequal(unique(read.csv(file.path(output_box_path, "for_nick", "race_odds_ratios_all_models.csv"))$model), fv$model_name))
for (nm in c("Prone: Initial", "Prone: Subsequent", "Prone: All", "SUP daily: 2011-2021", "SUP daily: 2022-2025", "SUP by hour 48: 2011-2021 (supplement)",
             "SUP by hour 48: 2022-2025 (supplement)", "SUP by hour 48: all years (supplement)")) stopifnot(nm %in% res$model)
# 11/25 (plan 261125): SUP daily is the primary SUP model (on the MOR figure); the supplement figure adds the hour-48 models; the daily by-hospital table
stopifnot(all(c("SUP daily: 2011-2021", "SUP daily: 2022-2025") %in% fv$model_name), !any(grepl("hour 48", fv$model_name)),
          nrow(read.csv(file.path(output_box_path, "summary_figure_attending_variation_supplement_values.csv"))) == 11,
          file.exists(file.path(output_box_path, "sup_daily_by_hospital_year.csv")), file.exists(file.path(output_box_path, "sup_daily_early_model.html")))
if (sens_on("sup_pooled_levels")) stopifnot(file.exists(file.path(output_box_path, "for_nick", "sup_pooled_levels_merged.csv")),
                                            sum(grepl("sensitivity: sparse race", res$model)) == 2)
# plan 261214: Figure 2 (was Figure 1) values carry the table columns and the NNT; the SUP pooling diagnostics and the no-ICU-type sensitivity
stopifnot(all(c("icc_lo", "icc_hi", "adherence", "nnt", "rows") %in% names(fv)),
          file.exists(file.path(output_box_path, "ebp_diagnostics", "15_sup_daily_fe_by_imputation.csv")),
          file.exists(file.path(output_box_path, "ebp_diagnostics", "16_sup_daily_level_counts.csv")))
.lc <- read.csv(file.path(output_box_path, "ebp_diagnostics", "16_sup_daily_level_counts.csv"))
stopifnot(!any(grepl("^[1-9]$", as.character(.lc$rows))), !any(grepl("^[1-9]$", as.character(.lc$credited))))
if (sens_on("sup_no_icu_type")) stopifnot(sum(grepl("sensitivity: no ICU-type term", res$model)) == 1,
                                          any(grepl("no ICU-type term", read.csv(file.path(output_box_path, "ebp_diagnostics", "15_sup_daily_fe_by_imputation.csv"))$model)))
.fl <- read.csv(file.path(output_box_path, "figure_cohort_flow_values.csv"), colClasses = "character")
stopifnot(file.exists(file.path(output_box_path, "figure_cohort_flow.png")), nrow(.fl) >= 6, !any(grepl("^[1-9]$", unlist(.fl[, -1]))),
          as.numeric(.fl$rows[.fl$model == "Prone: Initial"]) == nrow(prone_initial_data[[1]]))
.xc <- read.csv(file.path(output_box_path, "ebp_diagnostics", "18_cross_checks.csv"), stringsAsFactors = FALSE)
if (any(.xc$status == "FAIL")) {{ print(.xc[.xc$status == "FAIL", ]); stop("cross-checks failed on the mini CLIF") }}
stopifnot(sum(.xc$status == "PASS") >= 50, file.exists(file.path(output_box_path, "ebp_diagnostics", "19_covariate_units.csv")),
          file.exists(file.path(output_box_path, "ebp_diagnostics", "20_forest_plot_axes.csv")))
cat(sprintf("cross-checks: %d PASS, %d NOT_CHECKABLE, 0 FAIL\n", sum(.xc$status == "PASS"), sum(.xc$status == "NOT_CHECKABLE")))
cat("12/14 outputs ok: Figure 2 table columns, SUP pooling diagnostics, cohort flow figure, cross-checks\n")
# plan 261217 (Nick 12/17): manuscript_output/main and supplement, numbered, every figure in PNG, PDF and TIFF; Table S1 covers every summarized model
.ms <- file.path(output_box_path, "manuscript_output")
.mf <- c(file.path("main", c("Table1_cohort.html", paste0(rep(c("Figure1_flow", "Figure2_attending_variation", "Figure3_rates_by_year"), each = 3), c(".png", ".pdf", ".tiff")))),
         file.path("supplement", c(paste0(rep(sprintf("FigureS%d_%s", 1:8, c("prone_initial", "prone_subsequent", "prone_all", "sbt", "sup_daily_2011_2021", "sup_daily_2022_2025",
                                                                              "hyperglycemia", "hypoglycemia")), each = 3), c(".png", ".pdf", ".tiff")),
                                   "TableS1_attending_variation_all_models.csv", "TableS1_attending_variation_all_models.html",
                                   sprintf("TableS%d_%s_fixed_effects.csv", 2:9, c("prone_initial", "prone_subsequent", "prone_all", "sbt", "sup_daily_2011_2021", "sup_daily_2022_2025",
                                                                                  "hyperglycemia", "hypoglycemia")))), "MANIFEST.txt")
.miss <- .mf[!file.exists(file.path(.ms, .mf))]
if (length(.miss)) stop("manuscript_output is missing: ", paste(.miss, collapse = ", "))
.s1 <- read.csv(file.path(.ms, "supplement", "TableS1_attending_variation_all_models.csv"), stringsAsFactors = FALSE)
stopifnot(nrow(.s1) == length(unique(vapply(model_summaries, function(s) s$model_name, ""))), sum(.s1$analysis == "Primary") == 8, "nnt" %in% names(.s1),
          !any(grepl("^[1-9]$", c(.s1$rows, .s1$stays, .s1$attendings))), !file.exists(file.path(output_box_path, "figure3_prone_initial_fixed_effects.png")))
stopifnot(nrow(read.csv(file.path(.ms, "supplement", "TableS3_prone_subsequent_fixed_effects.csv"))) > 5)
for (.t in list.files(file.path(.ms, "supplement"), pattern = "^TableS[2-9]_.*_fixed_effects[.]csv$", full.names = TRUE))   # race lives in these tables (Nick 12/17)
  if (!(any(grepl("^Race: White$", read.csv(.t)$Term)) && sum(grepl("^Race: ", read.csv(.t)$Term)) >= 2)) stop("no race rows in ", basename(.t))
stopifnot(length(list.files(file.path(.ms, "supplement"), pattern = "^TableS[2-9]_.*_fixed_effects[.]csv$")) == 8,
          !any(grepl("supplement[.]png|race_odds|by_mortality|by_hospital_year|flowchart_counts|rates_by_year_(prone|spont|stress|hyper|hypo)", list.files(.ms, recursive = TRUE))))
cat(readLines(file.path(.ms, "supplement", "TableS1_attending_variation_all_models.csv"), n = 1), "\n")
cat("12/17 outputs ok: manuscript_output (main, supplement, MANIFEST), Table S1, Figures S1-S8, Tables S2-S9\n")
cat("11/25 outputs ok: SUP daily primary, supplement figure, daily by-hospital table\n")
rv <- read.csv(file.path(output_box_path, "rates_by_year_values.csv"))
stopifnot(all(rv$adjusted >= 0 & rv$adjusted <= 1, na.rm = TRUE), !any(grepl("^[1-9]$", as.character(rv$rows))), !any(grepl("^[1-9]$", as.character(rv$credited))))
cat("11/24 outputs ok: race table, rates by year, eight rows on the MOR figure\n")
file.copy(file.path(output_box_path, "summary_figure_attending_variation.png"), "{fp(os.path.join(HERE, '_work', 'summary_figure_sim.png'))}", overwrite = TRUE)
for (.f in c("summary_figure_attending_variation_supplement.png", "rates_by_year_all.png", "manuscript_output/supplement/FigureS1_prone_initial.png", "manuscript_output/supplement/FigureS5_sup_daily_2011_2021.png", "manuscript_output/main/Figure2_attending_variation.png", "manuscript_output/supplement/TableS1_attending_variation_all_models.html", "manuscript_output/MANIFEST.txt", "figure_cohort_flow.png", "ebp_diagnostics/18_cross_checks.csv", "ebp_diagnostics/19_covariate_units.csv", "ebp_diagnostics/20_forest_plot_axes.csv", "ebp_diagnostics/15_sup_daily_fe_by_imputation.csv", "ebp_diagnostics/16_sup_daily_level_counts.csv", "for_nick/sup_pooled_levels_merged.csv", "sup_daily_late_model.html", "sup_late_model.html"))
  if (file.exists(file.path(output_box_path, .f))) file.copy(file.path(output_box_path, .f), file.path("{fp(os.path.join(HERE, '_work'))}", paste0("sim_", basename(.f))), overwrite = TRUE)
truth <- jsonlite::fromJSON("{fp(TRUTH)}")
recovery <- function(re, eff, label, expect_sign) {{
  idx <- as.integer(sub("Q", "", re$prov_npi_shifted)); r <- cor(log(re$AOR), eff[idx + 1])
  cat(sprintf("  %-14s correlation of estimated attending effect with the truth: %+.2f (expected sign %+d)\\n", label, r, expect_sign)); stopifnot(expect_sign * r > 0.4)
}}
recovery(prone_all_re, truth$prone, "prone (All)", 1); recovery(sup_re, truth$sup, "SUP", 1); recovery(sbt_re, truth$sbt, "SBT", 1); recovery(hyper_re, truth$glucose, "hyperglycemia", -1)
cat("FULL NOTEBOOK RUN PASSED\\n")
''')
script = os.path.join(HERE, '_work', 'regression_full_notebook.R'); os.makedirs(os.path.dirname(script), exist_ok=True)
open(script, 'w').write('\n\n'.join(R))
print(f'{n_run} code cells, patchwork {"installed" if have_patchwork else "missing (plot-combining cells use stand-ins)"}; running ...', flush=True)
r = subprocess.run(['Rscript', script], capture_output=True, text=True)
open(os.path.join(HERE, '_work', 'regression_full_notebook.log'), 'w').write(r.stdout + '\n=== stderr ===\n' + r.stderr)
print(r.stdout[-3500:]); print(r.stderr[-2500:] if r.returncode else '')
sys.exit(r.returncode)
