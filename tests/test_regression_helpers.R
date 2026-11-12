# R tests (plain Rscript + stopifnot; testthat is not installed). The notebook's OWN cells are extracted by marker and evaluated, so the notebook is what is tested.
# Plan section 4A, Phase 8. Covers D13 (primary vs secondary prone sample), Q15 and Q23 (attending minimum, same attendings), Q19 (prone_phase in the primary formula only),
# M2 (SF ratio imputed, loud row-count check), M6 (prone BMI cap and /5), Q11 (SUP covariates), Q28 (glucose eligibility), the parquet contract (required_cols).
# Run: Rscript tests/test_regression_helpers.R
suppressPackageStartupMessages({library(jsonlite); library(dplyr); library(lme4); library(future); library(future.apply); library(mitml)})
args <- commandArgs(trailingOnly = FALSE)
here <- dirname(gsub("~+~", " ", sub("--file=", "", args[grep("--file=", args)]), fixed = TRUE))   # Rscript encodes a space in the path as ~+~
if (length(here) == 0 || here == ".") here <- file.path(getwd(), "tests")
root <- normalizePath(file.path(here, ".."))
nb <- fromJSON(file.path(root, "vent_ebp_regressions.ipynb"), simplifyVector = FALSE)
cells <- lapply(nb$cells, function(c) list(type = c$cell_type, src = paste(unlist(c$source), collapse = "")))
cell_with <- function(marker, nth = 1) {
  hits <- which(vapply(cells, function(c) c$type == "code" && grepl(marker, c$src, fixed = TRUE), logical(1)))
  stopifnot(length(hits) >= nth)
  cells[[hits[nth]]]$src
}
n_pass <- 0
check <- function(cond, msg) { if (!isTRUE(cond)) stop("FAILED: ", msg, call. = FALSE); n_pass <<- n_pass + 1; invisible(TRUE) }
quiet <- function(expr) invisible(capture.output(suppressMessages(suppressWarnings(force(expr)))))
env <- new.env()
quiet(eval(parse(text = cell_with("MIN_PROVIDER_OPPORTUNITY_DAYS <- 10")), envir = env))     # the variable lists and constants

# ---- variable lists (M2, Q19) ------------------------------------------------------------------------------------------------------------------------------------------------
check("sf_ratio" %in% env$vars_for_impute, "sf_ratio is imputed in the shared imputation (Casey 11/11)")
check(all(c("prone_phase", "sup_daily", "sup", "prone_credit", "sbt_performed") %in% env$factor_vars), "the outcome / phase columns are factors")
check(env$MIN_PROVIDER_OPPORTUNITY_DAYS == 10, "attending minimum is 10 opportunity rows")
check(env$PRONE_PRIMARY_SAMPLE == "pooled", "the primary prone sample is the pooled Time 0 + shift sample")

# ---- model formulas: row type only in the primary prone model (Q19) ---------------------------------------------------------------------------------------------------------
prim <- cell_with('model_name                <- "Prone Model"')
sec  <- cell_with('model_name                <- "Prone Model (Time 0 only, Barker replication)"')
pe <- new.env(); pe$output_box_path <- "out"; eval(parse(text = prim), envir = pe)
se <- new.env(); se$output_box_path <- "out"; eval(parse(text = sec),  envir = se)
check("prone_phase" %in% pe$explanatory_vars && !("prone_phase" %in% se$explanatory_vars), "prone_phase is a fixed effect in the primary prone model only")
check("sf_ratio" %in% pe$explanatory_vars && "sf_ratio" %in% se$explanatory_vars, "SF ratio is a covariate in both prone models")
check(pe$outcome == "prone_credit" && se$outcome == "prone_credit" && pe$random_effect == "prov_npi_shifted", "outcome and random effect")
check(grepl("prone_time0", se$fe_table_file) && !grepl("prone_time0", pe$fe_table_file), "the secondary model writes its own files")
check("Row type: Time 0" %in% pe$prone_reference_rows && !("Row type: Time 0" %in% se$prone_reference_rows), "reference row of the row type factor")

# ---- prone samples (D13, Q15, Q23) ----------------------------------------------------------------------------------------------------------------------------------------
quiet(eval(parse(text = sub("# PRIMARY: Time 0 \\+ shift rows.*$", "", cell_with("build_prone_dataset <- function"))), envir = env))
mk <- function(provider, phase, n, year = 2015, credit = FALSE) {
  data.frame(hospitalizations_joined_id = paste0(provider, phase, seq_len(n)), mdm_link_id = paste0("pt", provider, phase, seq_len(n)),
             prone_provider = provider, prone_phase = phase, prone_opportunity = TRUE, prone_opportunity_inherit = TRUE,
             prone_credit = credit, prone_credit_inherit = credit, admit_year = year, stringsAsFactors = FALSE)
}
toy <- bind_rows(mk("A", "time0", 6), mk("A", "shift", 4),            # A: 10 rows: kept
                 mk("B", "time0", 5), mk("B", "shift", 4),            # B: 9 rows: dropped by the minimum
                 mk("C", "time0", 2), mk("C", "shift", 9),            # C: 11 rows: kept in the primary; only 2 Time 0 rows but the SAME attendings in the secondary
                 mk("A", "time0", 3, year = 2013),                    # before the 2014 year floor
                 mutate(mk("D", "time0", 12), prone_opportunity = FALSE))   # not an opportunity
toy$prone_credit <- factor(toy$prone_credit, levels = c(FALSE, TRUE)); toy$prone_phase <- factor(toy$prone_phase); toy$admit_year <- factor(toy$admit_year)
pooled <- env$build_prone_dataset(toy, "pooled")
check(setequal(unique(as.character(pooled$prov_npi_shifted)), c("A", "C")) && nrow(pooled) == 21, "primary: attendings with >= 10 rows (Time 0 and shift rows each count), year floor, opportunities only")
check(levels(pooled$prone_phase)[1] == "time0", "Time 0 is the reference level of the row type")
t0 <- env$build_prone_dataset(toy, "time0")
check(setequal(unique(as.character(t0$prov_npi_shifted)), c("A", "C")) && nrow(t0) == 8 && all(t0$prone_phase == "time0"), "secondary: Time 0 rows only, the SAME attendings as the primary (C has only 2 Time 0 rows)")
sh <- env$build_prone_dataset(toy, "shift")
check(nrow(sh) == 0 || all(sh$prone_phase == "shift"), "shift sample holds shift rows only")
check(length(env$.attendings_with_min_rows(env$.prone_rows(toy, "prone_opportunity"), 10)) == 2, "attending counting helper")
env$prone_filter$min_provider_days <- 9
check(setequal(unique(as.character(env$build_prone_dataset(toy, "pooled")$prov_npi_shifted)), c("A", "B", "C")), "9 rows is enough at a minimum of 9 (and B has exactly 9)")
env$prone_filter$min_provider_days <- 10
inh <- env$build_prone_dataset(toy, "pooled", opportunity_col = "prone_opportunity_inherit", credit_col = "prone_credit_inherit")
check(is.factor(inh$prone_credit), "the inherited-credit sensitivity swaps the credit column")

# ---- SUP sample (Q11): one row per hospitalization, attending = sup_provider ------------------------------------------------------------------------------------------------
sup_env <- new.env(); sup_env$MIN_PROVIDER_OPPORTUNITY_DAYS <- 10
mks <- function(prov, n, row = TRUE) data.frame(hospitalizations_joined_id = paste0(prov, row, seq_len(n)), mdm_link_id = paste0("p", prov, row, seq_len(n)), sup_row = row, sup_provider = prov,
                                                prov_npi_shifted = "SHIFT_PROVIDER", sup = TRUE, admit_year = factor(2015), stringsAsFactors = FALSE)
sup_env$completed_sup_list <- list(bind_rows(mks("A", 10), mks("B", 9), mks("A", 5, row = FALSE)))
quiet(eval(parse(text = cell_with("sup_filter <- list(")), envir = sup_env))
sd1 <- sup_env$sup_data[[1]]
check(setequal(as.character(unique(sd1$prov_npi_shifted)), "A") && nrow(sd1) == 10, "SUP: sup_row rows only, the attending is sup_provider (not the shift provider), >= 10 rows")

# ---- glucose samples (Q28) --------------------------------------------------------------------------------------------------------------------------------------------------
for (mk_name in c("hypo", "hyper")) {
  ge <- new.env(); ge$MIN_PROVIDER_OPPORTUNITY_DAYS <- 1
  ge$completed_data_list <- list(data.frame(hospitalizations_joined_id = "h", mdm_link_id = "p", prov_npi_shifted = "A", glucose_n_readings = c(1, 1, 0, 3), glucose_shift_eligible = c(TRUE, FALSE, TRUE, TRUE),
                                            admit_year = factor(2015), stringsAsFactors = FALSE))
  marker <- if (mk_name == "hypo") "hypo_filter <- list(" else "hyper_filter <- list("
  quiet(eval(parse(text = cell_with(marker)), envir = ge))
  d <- ge[[paste0(mk_name, "_data")]][[1]]
  check(nrow(d) == 2 && all(d$glucose_shift_eligible) && all(d$glucose_n_readings >= 1), paste(mk_name, ": >= 1 reading AND >= 4 h on the ventilator (glucose_shift_eligible)"))
}

# ---- rescaling (M6): the prone BMI is capped to 10-80 and divided by 5 like the daily BMI ----------------------------------------------------------------------------------------
re <- new.env()
re$data <- data.frame(bmi = c(400, 5, 25), age = c(60, 70, 80), sf_ratio = c(100, 200, 300), prone_sf_ratio = c(100, 200, 300), prone_bmi = c(400, 5, 25),
                      sup_bmi = c(400, 5, 25), sup_sf_ratio = c(100, 200, 300), laps2 = c(1, 2, 3), elix_vw = c(1, 2, 3))
quiet(eval(parse(text = cell_with("# Cap BMI to plausible clinical range before MICE")), envir = re))
check(all(abs(re$data$prone_bmi - c(16, 2, 5)) < 1e-9) && all(abs(re$data$sup_bmi - c(16, 2, 5)) < 1e-9), "prone and SUP BMI: capped to 10-80 then divided by 5")
check(all(abs(re$data$bmi - c(16, 2, 5)) < 1e-9) && all(abs(re$data$sup_sf_ratio - c(10, 20, 30)) < 1e-9) && all(abs(re$data$prone_sf_ratio - c(10, 20, 30)) < 1e-9), "daily BMI and the SF ratios rescaled")

# ---- the loud row-count check after each fit (M2) ---------------------------------------------------------------------------------------------------------------------------
quiet(eval(parse(text = cell_with("fit_glmer_model <- function(")), envir = env))
plan(sequential)
set.seed(1)
dd <- data.frame(y = rbinom(400, 1, .5), x = rnorm(400), prov_npi_shifted = factor(rep(1:10, each = 40)))
ok <- tryCatch({ quiet(env$fit_glmer_model(list(dd), "x", "y", "prov_npi_shifted")); TRUE }, error = function(e) FALSE)
check(ok, "a complete dataset fits")
dd2 <- dd; dd2$x[5] <- NA
msg <- tryCatch({ quiet(env$fit_glmer_model(list(dd2), "x", "y", "prov_npi_shifted")); "no error" }, error = function(e) conditionMessage(e))
check(grepl("dropped silently", msg), "a row dropped for a missing covariate stops the run instead of passing silently")

# ---- MOR and ICC formulas (hand values) ----------------------------------------------------------------------------------------------------------------------------------------
src <- paste(vapply(cells, function(c) if (c$type == "code") c$src else "", ""), collapse = "\n")
check(grepl("exp(sqrt(2 * ", src, fixed = TRUE) && grepl("0.6745", src, fixed = TRUE), "MOR = exp(sqrt(2 * variance) * 0.6745) is what the notebook computes")
mor <- function(v) exp(sqrt(2 * v) * 0.6745); icc <- function(v) v / (v + pi^2 / 3)
check(mor(0) == 1 && abs(mor(1) - 2.5957) < 1e-3 && icc(0) == 0 && abs(icc(1) - 0.2330) < 1e-3, "hand values: MOR(0) = 1, MOR(1) = 2.5957, ICC(1) = 0.2330")

# ---- the parquet contract: every required column exists in the wrangler's output (when an e2e parquet is present) --------------------------------------------------------------------
pq <- file.path(root, "tests", "e2e", "_work", "wrangler_out", "intermediate_outputs", "LPV_final_data.parquet")
if (file.exists(pq) && requireNamespace("arrow", quietly = TRUE)) {
  quiet(eval(parse(text = cell_with("required_cols <- c(")), envir = env))
  have <- names(arrow::read_parquet(pq, as_data_frame = FALSE)$schema$names)
  have <- arrow::read_parquet(pq)
  missing <- setdiff(env$required_cols, names(have))
  check(length(missing) == 0, paste("required_cols missing from the parquet:", paste(missing, collapse = ", ")))
  check(!any(c("prone_cohort_entry", "prone_day_one", "prone_day_complete", "sup72_eligible") %in% names(have)), "retired columns are gone from the parquet")
} else cat("(parquet contract skipped: run tests/e2e/run_wrangler_dry_run.py first)\n")

cat(sprintf("%d R checks passed\n", n_pass))
