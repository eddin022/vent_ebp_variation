# R tests (plain Rscript + stopifnot; testthat is not installed). The notebook's OWN cells are extracted by marker and evaluated, so the notebook is what is tested.
# Plan section 4A, Phase 8. Covers D13 (the Prone vs the Time 0 only sample), Q15 and Q23 (attending minimum, same attendings), Q19 (prone_phase in the Prone model formula only),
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
quiet(eval(parse(text = cell_with("MIN_PROVIDER_OPPORTUNITY_DAYS <- 1")), envir = env))     # the variable lists and constants

# ---- variable lists (M2, Q19) ------------------------------------------------------------------------------------------------------------------------------------------------
check("sf_ratio" %in% env$vars_for_impute, "sf_ratio is imputed in the shared imputation (Casey 11/11)")
check(all(c("prone_phase", "sup_daily", "sup", "prone_credit", "sbt_performed") %in% env$factor_vars), "the outcome / phase columns are factors")
check(env$MIN_PROVIDER_OPPORTUNITY_DAYS == 1, "the per-model attending minimum is dropped (Nick 11/13): 1 row of the model's own opportunity")
check("covid" %in% env$factor_vars, "covid is a factor (term covidTRUE)")
check(env$PRONE_PRIMARY_SAMPLE == "time0", "the primary prone model is Prone: Initial, the Time 0 rows (Nick 11/24)")

# ---- model formulas: three prone models (Nick 11/24); the row type only in Prone: All (Q19) -------------------------------------------------------------------------------
spec_env <- function(name) { e <- new.env(); e$output_box_path <- "out"; eval(parse(text = cell_with(sprintf('model_name                <- "%s"', name))), envir = e); e }
pi_ <- spec_env("Prone: Initial"); ps_ <- spec_env("Prone: Subsequent"); pa_ <- spec_env("Prone: All")
check("prone_phase" %in% pa_$explanatory_vars && !("prone_phase" %in% pi_$explanatory_vars) && !("prone_phase" %in% ps_$explanatory_vars),
      "prone_phase is a fixed effect in Prone: All only (Initial and Subsequent have one row type each)")
check(all(vapply(list(pi_, ps_, pa_), function(e) "sf_ratio" %in% e$explanatory_vars && e$outcome == "prone_credit" && e$random_effect == "prov_npi_shifted", TRUE)),
      "SF ratio, outcome and random effect in all three prone models")
check(length(unique(c(pi_$fe_table_file, ps_$fe_table_file, pa_$fe_table_file))) == 3 && grepl("prone_initial", pi_$fe_table_file) && grepl("prone_subsequent", ps_$fe_table_file) &&
      grepl("prone_all", pa_$fe_table_file), "each prone model writes its own files")
check("Row type: Time 0" %in% pa_$prone_reference_rows && !("Row type: Time 0" %in% pi_$prone_reference_rows), "reference row of the row type factor")
check(identical(setdiff(pa_$explanatory_vars, "prone_phase"), pi_$explanatory_vars) && identical(pi_$explanatory_vars, ps_$explanatory_vars), "the same adjustment set otherwise")

# ---- prone samples (D13, Q15, Q23) ----------------------------------------------------------------------------------------------------------------------------------------
quiet(eval(parse(text = sub("# PRONE: INITIAL \\(the primary\\).*$", "", cell_with("build_prone_dataset <- function"))), envir = env))
mk <- function(provider, phase, n, year = 2015, credit = FALSE) {
  data.frame(hospitalizations_joined_id = paste0(provider, phase, seq_len(n)), mdm_link_id = paste0("pt", provider, phase, seq_len(n)),
             prone_provider = provider, prone_phase = phase, prone_opportunity = TRUE, prone_opportunity_inherit = TRUE,
             prone_credit = credit, prone_credit_inherit = credit, admit_year = year, stringsAsFactors = FALSE)
}
toy <- bind_rows(mk("A", "time0", 6), mk("A", "shift", 4),            # A: 10 rows: kept
                 mk("B", "time0", 5), mk("B", "shift", 4),            # B: 9 rows: dropped by the minimum
                 mk("C", "time0", 2), mk("C", "shift", 9),            # C: 11 rows: kept in the Prone model; only 2 Time 0 rows but the SAME attendings in the Time 0 only model
                 mk("A", "time0", 3, year = 2013),                    # before the 2014 year floor
                 mutate(mk("D", "time0", 12), prone_opportunity = FALSE))   # not an opportunity
toy$prone_credit <- factor(toy$prone_credit, levels = c(FALSE, TRUE)); toy$prone_phase <- factor(toy$prone_phase); toy$admit_year <- factor(toy$admit_year)
check(env$prone_filter$min_provider_days == 1, "the prone filter reads the minimum of 1")
p1 <- env$build_prone_dataset(toy, "pooled")
check(setequal(unique(as.character(p1$prov_npi_shifted)), c("A", "B", "C")) && nrow(p1) == 30, "minimum 1: every attending stays (B with 9 rows too); year floor and opportunities still apply")
e1 <- mk("E", "shift", 1); e1$prone_credit <- factor(e1$prone_credit, levels = c(FALSE, TRUE)); e1$prone_phase <- factor(e1$prone_phase, levels = levels(toy$prone_phase)); e1$admit_year <- factor(e1$admit_year, levels = levels(toy$admit_year))
one <- bind_rows(toy, e1)
check("E" %in% as.character(env$build_prone_dataset(one, "pooled")$prov_npi_shifted), "an attending with a single opportunity row stays")
env$prone_filter$min_provider_days <- 10   # the 11/12 rule: the code path is kept
pooled <- env$build_prone_dataset(toy, "pooled")
check(setequal(unique(as.character(pooled$prov_npi_shifted)), c("A", "C")) && nrow(pooled) == 21, "minimum 10 (the kept code path): attendings with >= 10 rows (Time 0 and shift rows each count), year floor, opportunities only")
check(levels(pooled$prone_phase)[1] == "time0", "Time 0 is the reference level of the row type")
t0 <- env$build_prone_dataset(toy, "time0")
check(nrow(t0) == 0, "minimum 10: no attending has 10 Time 0 rows (A 6, B 5, C 2): Prone: Initial counts its OWN rows (Nick 11/24), not the pooled sample's")
env$prone_filter$min_provider_days <- 5
t0 <- env$build_prone_dataset(toy, "time0")
check(setequal(unique(as.character(t0$prov_npi_shifted)), c("A", "B")) && nrow(t0) == 11 && all(t0$prone_phase == "time0"), "Prone: Initial: Time 0 rows only, attendings with >= 5 of their own Time 0 rows")
sh <- env$build_prone_dataset(toy, "shift")
check(setequal(unique(as.character(sh$prov_npi_shifted)), "C") && all(sh$prone_phase == "shift") && nrow(sh) == 9, "Prone: Subsequent: shift rows only, its own attendings (C has 9)")
env$prone_filter$min_provider_days <- 1
a1 <- toy; a1$prone_provider_a1 <- ifelse(a1$prone_phase == "time0", "Z", a1$prone_provider); a1$prone_opportunity_a1 <- a1$prone_opportunity
a1d <- env$build_prone_dataset(a1, "time0", opportunity_col = "prone_opportunity_a1", provider_col = "prone_provider_a1")
check(nrow(a1d) == 13 && all(as.character(a1d$prov_npi_shifted) == "Z"), "criteria-met-owner sample: the random effect is prone_provider_a1")
env$prone_filter$min_provider_days <- 10
check(length(env$.attendings_with_min_rows(env$.prone_rows(toy, "prone_opportunity"), 10)) == 2, "attending counting helper")
env$prone_filter$min_provider_days <- 9
check(setequal(unique(as.character(env$build_prone_dataset(toy, "pooled")$prov_npi_shifted)), c("A", "B", "C")), "9 rows is enough at a minimum of 9 (and B has exactly 9)")
env$prone_filter$min_provider_days <- 10
inh <- env$build_prone_dataset(toy, "pooled", opportunity_col = "prone_opportunity_inherit", credit_col = "prone_credit_inherit")
check(is.factor(inh$prone_credit), "the inherited-credit sensitivity swaps the credit column")

# ---- SUP sample (Q11): one row per hospitalization, attending = sup_provider ------------------------------------------------------------------------------------------------
sup_env <- new.env(); sup_env$MIN_PROVIDER_OPPORTUNITY_DAYS <- 10   # the kept code path; the notebook uses 1
mks <- function(prov, n, row = TRUE) data.frame(hospitalizations_joined_id = paste0(prov, row, seq_len(n)), mdm_link_id = paste0("p", prov, row, seq_len(n)), sup_row = row, sup_provider = prov,
                                                prov_npi_shifted = "SHIFT_PROVIDER", sup = TRUE, admit_year = factor(2015), stringsAsFactors = FALSE)
sup_env$completed_sup_list <- list(bind_rows(mks("A", 10), mks("B", 9), mks("A", 5, row = FALSE)))
helpers_src <- sub("# Complementary small-cell suppression.*$", "", sub("^.*(subset_datasets <- function)", "\\1", cell_with("pool_sparse_levels <- function(")))
mkd <- function(prov, n, year) data.frame(hospitalizations_joined_id = paste0("d", prov, year, seq_len(n)), prov_npi_shifted = prov, sup_daily = TRUE, admit_year = year,
                                          stringsAsFactors = FALSE)
sup_env$completed_sup_daily_list <- list(bind_rows(mkd("X", 3, 2015), mkd("Y", 2, 2023)))
eval(parse(text = helpers_src), envir = sup_env)
quiet(eval(parse(text = cell_with("sup_filter <- list(")), envir = sup_env))
sd1 <- sup_env$sup_data[[1]]
check(setequal(as.character(unique(sd1$prov_npi_shifted)), "A") && nrow(sd1) == 10, "SUP: sup_row rows only, the attending is sup_provider (not the shift provider), >= 10 rows")
# the two eras (Nick 11/24): split at SUP_ERA_SPLIT_YEAR, each with its own attendings
sup_env2 <- new.env(); sup_env2$MIN_PROVIDER_OPPORTUNITY_DAYS <- 3
.y <- function(d, y) { d$admit_year <- y; d }
sup_env2$completed_sup_list <- list(bind_rows(.y(mks("A", 4), 2015), .y(mks("B", 2), 2015), .y(mks("B", 3), 2023), .y(mks("C", 5), 2021)))
sup_env2$completed_sup_list[[1]]$admit_year <- factor(sup_env2$completed_sup_list[[1]]$admit_year)
sup_env2$completed_sup_daily_list <- list(bind_rows(mkd("X", 4, 2015), mkd("Y", 2, 2015), mkd("Y", 3, 2022), mkd("Z", 6, 2025)))
sup_env2$completed_sup_daily_list[[1]]$admit_year <- factor(sup_env2$completed_sup_daily_list[[1]]$admit_year)
eval(parse(text = helpers_src), envir = sup_env2)
quiet(eval(parse(text = cell_with("sup_filter <- list(")), envir = sup_env2))
de1 <- sup_env2$sup_daily_early_data[[1]]; dl1 <- sup_env2$sup_daily_late_data[[1]]
check(setequal(as.character(unique(de1$prov_npi_shifted)), "X") && setequal(as.character(unique(dl1$prov_npi_shifted)), c("Y", "Z")) &&
      all(as.integer(as.character(dl1$admit_year)) >= 2022) && levels(dl1$admit_year)[1] == "2022",
      "SUP daily (primary, 11/25): the shift attending, eras split at 2022, each era with its own attending minimum (Y: 2 early shifts dropped, 3 late kept)")
e1 <- sup_env2$sup_early_data[[1]]; l1 <- sup_env2$sup_late_data[[1]]
check(sup_env2$SUP_ERA_SPLIT_YEAR == 2022 && all(as.integer(as.character(e1$admit_year)) < 2022) && all(as.integer(as.character(l1$admit_year)) >= 2022), "SUP eras split at 2022")
check(setequal(as.character(unique(e1$prov_npi_shifted)), c("A", "C")) && setequal(as.character(unique(l1$prov_npi_shifted)), "B") && nrow(sup_env2$sup_data[[1]]) == 14,
      "each era counts its own rows for the attending minimum (B: 2 early rows dropped there, 3 late rows kept); all years keeps B (5 rows)")
check(levels(l1$admit_year)[1] == "2023" && !("2015" %in% levels(l1$admit_year)), "the late era's year factor holds only its own years")

# ---- glucose samples (Q28) --------------------------------------------------------------------------------------------------------------------------------------------------
for (mk_name in c("hypo", "hyper")) {
  ge <- new.env(); ge$MIN_PROVIDER_OPPORTUNITY_DAYS <- 1
  ge[[paste0("completed_", mk_name, "_list")]] <- list(data.frame(hospitalizations_joined_id = "h", mdm_link_id = "p", prov_npi_shifted = "A", glucose_n_readings = c(1, 1, 0, 3), glucose_shift_eligible = c(TRUE, FALSE, TRUE, TRUE),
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

# ---- every model sample is imputed with its own outcome, never with the attending (Nick 11/13) -------------------------------------------------------------------------------
suppressPackageStartupMessages(library(mice))
ie <- new.env()
quiet(eval(parse(text = cell_with("MIN_PROVIDER_OPPORTUNITY_DAYS <- 1")), envir = ie))
quiet(eval(parse(text = cell_with("prepare_data <- function(df, scale_vars")), envir = ie))
src40 <- cell_with("impute_sample <- function(")
quiet(eval(parse(text = sub("# SBT sample: shifts with an SBT row.*$", "", src40)), envir = ie))     # the helper and m / mice_seed, not the real runs
set.seed(5); n <- 300
toyi <- data.frame(age = rnorm(n, 6, 1), sex_category = sample(c("Female", "Male"), n, TRUE), bmi = rnorm(n, 5, 1), elix_vw = rnorm(n), pco2 = rnorm(n, 40, 5),
                   hospital_id = sample(c("Hospital Ref", "H2"), n, TRUE), icu_type = sample(c("medical_icu", "surgical_icu"), n, TRUE), ph = rnorm(n, 7.35, 0.05),
                   laps2 = rnorm(n), sf_ratio = rnorm(n, 25, 4), race_category = "White", admit_year = sample(c(2011, 2015), n, TRUE), prov_npi_shifted = sample(letters[1:6], n, TRUE),
                   mdm_link_id = paste0("p", seq_len(n)), sbt_performed = rbinom(n, 1, 0.5) == 1, prone_credit = FALSE, sup = FALSE, sup_daily = FALSE, prone_phase = "time0",
                   hypoglycemia_avoided = TRUE, hyperglycemia_avoided = TRUE, covid = FALSE, stringsAsFactors = FALSE)
toyi$ph[sample(n, 40)] <- NA; toyi$sf_ratio[sample(n, 30)] <- NA
ie$original_means <- sapply(toyi[ie$scale_vars], mean, na.rm = TRUE); ie$original_sds <- sapply(toyi[ie$scale_vars], sd, na.rm = TRUE)
ie$m <- 2
out <- NULL; quiet(out <- ie$impute_sample(toyi, ie$vars_for_impute, "sbt_performed", "toy"))
check(length(out) == 2 && all(vapply(out, nrow, 0) == n) && !anyNA(out[[1]]$ph) && !anyNA(out[[1]]$sf_ratio), "impute_sample: m completed datasets, every row kept, the covariates complete")
check(identical(as.character(out[[1]]$prov_npi_shifted), toyi$prov_npi_shifted) && is.factor(out[[1]]$sbt_performed), "the attending passes through untouched; the outcome is a factor")
check(isTRUE(all.equal(as.logical(as.character(out[[2]]$sbt_performed)), toyi$sbt_performed)), "the outcome itself is not changed by the imputation")
bad <- toyi; bad$sbt_performed[1] <- NA
check(inherits(tryCatch(quiet(ie$impute_sample(bad, ie$vars_for_impute, "sbt_performed", "toy")), error = function(e) e), "error"), "a missing outcome stops the imputation")
check(inherits(tryCatch(ie$impute_sample(toyi, c(ie$vars_for_impute, "prov_npi_shifted"), "sbt_performed", "toy"), error = function(e) e), "error"), "the attending can never be an imputation variable")
# the outcome is a predictor in the imputation model: with an outcome that determines ph, the imputed ph follows it
toyo <- toyi; toyo$sbt_performed <- toyo$ph > 7.35; toyo$sbt_performed[is.na(toyo$ph)] <- c(TRUE, FALSE)[(seq_len(sum(is.na(toyo$ph))) %% 2) + 1]
quiet(o2 <- ie$impute_sample(toyo, ie$vars_for_impute, "sbt_performed", "toy"))
miss <- is.na(toyo$ph); ph_imp <- o2[[1]]$ph[miss] * ie$original_sds[["ph"]] + ie$original_means[["ph"]]
check(mean(ph_imp[toyo$sbt_performed[miss]]) > mean(ph_imp[!toyo$sbt_performed[miss]]), "the outcome informs the imputed covariate (it is in the imputation model)")
src_all <- paste(vapply(cells, function(c) if (c$type == "code") c$src else "", ""), collapse = "\n")
check(!grepl("completed_data_list", src_all, fixed = TRUE), "the shared imputation is gone from the notebook")
for (smp in c("completed_sbt_list <- impute_sample(sbt_pre, vars_for_impute, \"sbt_performed\"", "impute_sample(glucose_pre, vars_for_impute, \"hypoglycemia_avoided\"",
              "impute_sample(glucose_pre, vars_for_impute, \"hyperglycemia_avoided\"", "impute_sample(prone_pre, prone_vars_for_impute, \"prone_credit\"",
              "impute_sample(sup_pre, sup_vars_for_impute, \"sup\"", "\"sup_daily\", \"SUP daily sample\")"))
  check(grepl(smp, src_all, fixed = TRUE), paste("each sample is imputed with its own outcome:", smp))

# ---- summarize_model: pooled-SD point, profile interval, NNT as computed (plans/261116.md Phase 3) --------------------------------------------------------------------------------
old_wd <- setwd(root)
se5 <- new.env(); suppressPackageStartupMessages(eval(parse(text = "library(dplyr)"), envir = se5))
quiet(eval(parse(text = cell_with("summarize_model <- function(model_list, data, outcome, model_name")), envir = se5))
setwd(old_wd)
sd_of <- function(f) attending_sd(f)
fits3 <- lapply(1:3, function(i) { d <- sim_attending_data(k = 50, n_per = 30, sd = 0.5, seed = 30 + i); fit_sim(d) })
dd <- sim_attending_data(k = 50, n_per = 30, sd = 0.5, seed = 31); dd$y_out <- dd$y
r <- NULL; quiet(r <- se5$summarize_model(fits3, dd, "y_out", "toy"))
sds <- vapply(fits3, sd_of, 0)
old_mor <- exp(mean(log(exp(sqrt(2 * sds^2) * 0.6745))))
old_icc <- plogis(mean(qlogis(sds^2 / (sds^2 + pi^2 / 3))))
check(abs(r$mor - old_mor) < 1e-12, "the MOR point is unchanged against the 11/12 formula (exp of the mean log MOR)")
check(abs(r$icc - sd_to_icc(mean(sds))) < 1e-12 && abs(r$icc_logit_pooled - old_icc) < 1e-12, "ICC point from the pooled SD; the 11/12 logit-pooled ICC reported next to it")
check(r$mor_ci_lower < r$mor && r$mor < r$mor_ci_upper && r$icc_ci_lower < r$icc && r$icc < r$icc_ci_upper && r$ci_n_failed == 0, "profile interval brackets the points")
check(grepl("profile likelihood", r$interval_method) && is.finite(r$ci_between_share) && "toy" %in% names(se5$interval_tables), "interval method recorded; the per-fit table kept for the diagnostics file")
f0 <- fit_sim(sim_attending_data(k = 40, n_per = 8, sd = 0, seed = 2))                 # singular (SD exactly 0)
quiet(r0 <- se5$summarize_model(list(f0, f0, f0), dd, "y_out", "toy0"))
check(r0$mor == 1 && r0$icc == 0 && r0$mor_ci_lower == 1 && is.finite(r0$mor_ci_upper) && r0$mor_ci_upper > 1 && isTRUE(r0$ci_upper_only), "all fits singular: MOR 1 with a finite profile upper bound")
check(is.infinite(r0$nnt), "all fits singular: NNT is 1 / 0 = infinite (no override)")
quiet(rm <- se5$summarize_model(list(f0, fits3[[1]], fits3[[2]]), dd, "y_out", "toymix"))
check(rm$icc > 0 && rm$icc_logit_pooled == 0 && rm$icc_n_singular_fits == 1, "one singular fit of three: the pooled-SD ICC is above 0, the 11/12 logit pooling gives 0")
check(is.finite(rm$nnt) && rm$nnt > 0, "NNT printed as computed when the pooled SD is above 0")
check(!grepl("var_log_mor", cell_with("summarize_model <- function(model_list, data, outcome, model_name"), fixed = TRUE), "the Wald code is gone from summarize_model")

# ---- the HTML summary prints the pooled point with the profile interval, a failed interval says so, NNT with separators ------------------------------------------------------------
he <- new.env(); quiet(eval(parse(text = cell_with("create_model_summary_html <- function(")), envir = he))
tmp <- tempfile(fileext = ".html")
rf <- r; rf$mor_ci_lower <- NA_real_; rf$model_name <- "failed"
rb <- r; rb$nnt <- 2336887039.2; rb$model_name <- "big"
ri <- r; ri$nnt <- Inf; ri$model_name <- "inf"
quiet(he$create_model_summary_html(list(r, r0, rf, rb, ri), tmp))
h <- paste(readLines(tmp), collapse = "\n")
check(grepl(sprintf("%.3f (%.3f - %.3f)", r0$mor, r0$mor_ci_lower, r0$mor_ci_upper), h, fixed = TRUE), "a singular model prints 1.000 (1.000 - upper)")
check(grepl("interval failed", h, fixed = TRUE) && grepl("2,336,887,039.2", h, fixed = TRUE) && grepl("&infin;", h, fixed = TRUE), "failed interval, big NNT with separators, infinite NNT")
check(grepl("not meaningful (attending SD &asymp; 0)", h, fixed = TRUE), "MOR rounding to 1.00: the NNT is shown as not meaningful (Nick 11/24 #5)")
check(is.infinite(r0$nnt), "the NNT itself is kept as computed in the summary (only the display changes)")
check(grepl("profile-likelihood", h, fixed = TRUE) && !grepl("Wald", h, fixed = TRUE), "the footnote names the profile method; no Wald")

# ---- sensitivity switches (Nick 11/13 named ON; everything else OFF, Casey 11/17) ------------------------------------------------------------------------------------------------
sw <- new.env(); quiet(eval(parse(text = cell_with("run_sensitivity_analyses <- ")), envir = sw))
on <- names(sw$SENS)[sw$SENS]
check(setequal(on, c("prone_t48", "prone_lowfio2", "prone_no_transfers", "sup_by_hospital", "sup_pooled_levels", "sup_no_icu_type", "prone_a1_owner", "sbt_nonps4", "hyper_first_controlled")),
      paste("switches ON (Nick 11/13, 11/24 and 11/25):", paste(on, collapse = ", ")))
check(!any(c("sup_from_2022", "prone_shift_only", "sup_daily") %in% names(sw$SENS)),
      "retired: from 2022 (11/24, the 2022-2025 era), shift only (11/24, Prone: Subsequent), SUP daily (11/25, now the primary SUP model)")
sw$run_sensitivity_analyses <- FALSE
check(!sw$sens_on("prone_t48"), "with the gate off nothing runs (Stage A)")
sw$run_sensitivity_analyses <- TRUE
check(sw$sens_on("prone_t48") && !sw$sens_on("prone_ards") && inherits(tryCatch(sw$sens_on("nope"), error = function(e) e), "error"), "gate on: only the switched-on ones run; an unknown name stops")
for (k in names(sw$SENS)) check(grepl(sprintf('sens_on("%s")', k), src_all, fixed = TRUE), paste("switch", k, "guards its sensitivity block"))
check(!grepl("if (run_sensitivity_analyses)", src_all, fixed = TRUE), "no block bypasses its switch")

# ---- covid is in every model's adjustment set ---------------------------------------------------------------------------------------------------------------------------------
for (mn in c("Prone: Initial", "Prone: Subsequent", "Prone: All", "SBT Model", "SUP daily: 2011-2021", "SUP daily: 2022-2025", "SUP by hour 48: 2011-2021 (supplement)",
            "SUP by hour 48: 2022-2025 (supplement)", "SUP by hour 48: all years (supplement)",
            "Hypoglycemia Avoidance Model", "Hyperglycemia Avoidance Model")) {
  ce <- new.env(); ce$output_box_path <- "out"; quiet(eval(parse(text = cell_with(sprintf('model_name                <- "%s"', mn))), envir = ce))
  check("covid" %in% ce$explanatory_vars, paste("covid is a covariate in", mn))
}

# ---- MOR and ICC formulas (hand values) ----------------------------------------------------------------------------------------------------------------------------------------
src <- paste(vapply(cells, function(c) if (c$type == "code") c$src else "", ""), collapse = "\n")
check(grepl("sd_to_mor(sd_pooled)", src, fixed = TRUE) && grepl("0.6745 * sqrt(2)", paste(readLines(file.path(root, "R", "pool_variance_ci.R")), collapse = "\n"), fixed = TRUE), "MOR = exp(0.6745 * sqrt(2) * SD) is what the notebook computes (from the pooled SD)")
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

# ---- sensitivities never skip quietly (Casey 11/17) ------------------------------------------------------------------------------------------------------------------------
rs <- new.env()
quiet(eval(parse(text = cell_with("run_sensitivities <- function(")), envir = rs))
rs$model_summaries <- list()
rs$fit_glmer_model <- function(data_list, vars, outcome, re, seed) { rs$last_vars <- vars; if (isTRUE(rs$fail)) stop("boom"); "fit" }
rs$summarize_model <- function(fit, data, outcome, label) list(model_name = label)
mkd <- function(h = c("H1", "H2")) { set.seed(3); d <- data.frame(y = factor(rbinom(60, 1, .5) == 1), age = rnorm(60), hospital_id = factor(sample(h, 60, TRUE)),
                                                         prov_npi_shifted = factor(rep(letters[1:6], 10)), hospitalizations_joined_id = paste0("h", 1:60)); as.mitml.list(list(d, d)) }
err_of <- function(expr) tryCatch({ quiet(expr); "no error" }, error = function(e) conditionMessage(e))
check(grepl("fewer than 2 attendings", err_of(rs$run_sensitivities(list(list(label = "empty", data = as.mitml.list(list(mkd()[[1]][0, ])), re = "prov_npi_shifted")), c("age"), "y"))),
      "an empty sensitivity sample stops")
check(grepl("single level", err_of(rs$run_sensitivities(list(list(label = "one hosp", data = mkd("H1"), re = "prov_npi_shifted")), c("age", "hospital_id"), "y"))),
      "a covariate left with one level stops unless the def allows dropping it")
rs$fail <- TRUE
check(grepl("boom", err_of(rs$run_sensitivities(list(list(label = "fails", data = mkd(), re = "prov_npi_shifted")), c("age", "hospital_id"), "y"))), "a failed sensitivity fit stops the notebook")
rs$fail <- FALSE
quiet(rs$run_sensitivities(list(list(label = "SUP sensitivity: hospital H1 only", data = mkd("H1"), re = "prov_npi_shifted", drop_single_level = TRUE)), c("age", "hospital_id"), "y"))
check(identical(rs$last_vars, "age") && grepl("not adjusted for: hospital_id", rs$model_summaries[[1]]$model_name), "drop_single_level: hospital_id dropped and named in the label")
# report_failure (Casey 11/19, the per-hospital SUP fits only): a failed fit is LISTED and the loop goes on; without the flag it still stops
rs$fail <- TRUE; rs$model_summaries <- list(); rs$sensitivity_failures <- data.frame(model = character(), error = character())
quiet(rs$run_sensitivities(list(list(label = "SUP sensitivity: hospital H1 only", data = mkd("H1"), re = "prov_npi_shifted", drop_single_level = TRUE, report_failure = TRUE)), c("age", "hospital_id"), "y"))
check(nrow(rs$sensitivity_failures) == 1 && grepl("hospital H1 only", rs$sensitivity_failures$model) && rs$sensitivity_failures$error == "boom" && length(rs$model_summaries) == 0,
      "report_failure: a failed per-hospital fit is listed in sensitivity_failures, not in the summaries, and does not stop")
check(grepl("boom", err_of(rs$run_sensitivities(list(list(label = "fails", data = mkd(), re = "prov_npi_shifted")), c("age", "hospital_id"), "y"))), "without report_failure a failed fit still stops")
rs$fail <- FALSE
quiet(rs$run_sensitivities(list(list(label = "SUP sensitivity: hospital H2 only", data = mkd("H2"), re = "prov_npi_shifted", drop_single_level = TRUE, report_failure = TRUE)), c("age", "hospital_id"), "y"))
check(length(rs$model_summaries) == 1 && nrow(rs$sensitivity_failures) == 1, "report_failure: a fit that works is summarized as usual")
# ---- SUP by hospital (Nick 11/24): the table with rate bands only, no per-hospital fits --------------------------------------------------------------------------------------
sup_cell <- cell_with("# SUP by hour 48 tables. Since 11/25")
check(!grepl("SUP_HOSPITAL_MIN", sup_cell, fixed = TRUE) && !grepl("report_failure = TRUE", sup_cell, fixed = TRUE) && !grepl("hospital %s only", sup_cell, fixed = TRUE),
      "no per-hospital SUP fits")
rb_env <- new.env()
for (ex in parse(text = sup_cell)) if (grepl("^rate_band <-", paste(deparse(ex), collapse = ""))) eval(ex, envir = rb_env)
band <- rb_env$rate_band(n = c(250, 250, 5, 250, 200, 0 + 40), k = c(245, 3, 5, 120, 200, 0))
check(identical(band$rate_display, c("> 96%", "< 4%", NA, "48.0%", "100.0%", "0.0%")), paste("rate bands:", paste(band$rate_display, collapse = " | ")))
check(is.na(band$credited[1]) && is.na(band$credited[2]) && is.na(band$rows[3]) && band$credited[4] == 120 && band$credited[5] == 200 && band$credited[6] == 0,
      "a credited or uncredited count of 1-9 hides the credited count; under 10 rows blanks the cell; 0 is shown")
check(all(band$rows[c(1, 2, 4)] == 250), "the row count stays when it is 10 or more")
# complementary suppression (review 11/24): a group with a single hidden cell hides one more, so the small one is not the published total minus the rest
for (ex in parse(text = cell_with("complementary_hide <- function("))) if (grepl("^complementary_hide <-", paste(deparse(ex), collapse = ""))) eval(ex, envir = rb_env)
environment(rb_env$rate_band) <- rb_env
ch <- rb_env$complementary_hide(n = c(300, 250, 40, 120), k = c(150, 3, 20, 60))
check(identical(ch$hide_k, c(FALSE, TRUE, TRUE, FALSE)) && identical(ch$derived, c(FALSE, FALSE, TRUE, FALSE)) && !any(ch$hide_all),
      "one banded cell: the smallest other cell is hidden too (derived), the rest stay")
ch2 <- rb_env$complementary_hide(n = c(300, 250, 40, 120), k = c(150, 3, 5, 60))
check(identical(ch2$hide_k, c(FALSE, TRUE, TRUE, FALSE)) && !any(ch2$derived), "two small cells already protect each other: nothing more is hidden")
ch3 <- rb_env$complementary_hide(n = c(300, 5, 40, 120))
check(identical(ch3$hide_all, c(FALSE, TRUE, TRUE, FALSE)) && identical(ch3$derived, c(FALSE, FALSE, TRUE, FALSE)), "one row count of 1-9: one more row count is hidden")
ch4 <- rb_env$complementary_hide(n = c(300, 250, 40, 120, 200), k = c(150, 3, 20, 60, 100), group = c("a", "a", "a", "b", "b"))
check(identical(ch4$hide_k, c(FALSE, TRUE, TRUE, FALSE, FALSE)), "complementary works within each group")
bg <- rb_env$rate_band(n = c(250, 250, 40, 120, 20, 300), k = c(245, 120, 20, 60, 10, 4), group = c("y1", "y1", "y1", "y2", "y2", "y2"))
check(identical(bg$rate_display, c("> 96%", "48.0%", "suppressed", "50.0%", "suppressed", "< 4%")) && is.na(bg$credited[3]) && bg$rows[3] == 40,
      paste("grouped rate bands:", paste(bg$rate_display, collapse = " | ")))
bh <- rb_env$rate_band(n = c(5, 20, 300), k = c(2, 3, 150), group = c("y", "y", "y"))
check(is.na(bh$rows[1]) && is.na(bh$rows[2]) && identical(bh$rate_display[2], "suppressed") && identical(bh$rate_display[3], "50.0%"),
      "a cell whose row count is hidden for another cell shows no band (it would give n back)")
check(grepl("complementary_hide(.n)", src_all, fixed = TRUE) && grepl("complementary_hide(out$n, out$k)", src_all, fixed = TRUE) &&
      grepl("rate_band(.hy$n, .hy$k, group = .hy$admit_year)", src_all, fixed = TRUE), "the race table, rates by year and SUP by hospital use complementary suppression")

# ---- 11/24 cells: SBT 4-of-6, the criteria-met-owner sample, race table, rates by year -------------------------------------------------------------------------------------
check(grepl('sens_on("sbt_nonps4")', src_all, fixed = TRUE) && grepl("sbt_screen_non_ps_hours >= SBT_SENS_MIN_NON_PS_HOURS", src_all, fixed = TRUE), "the SBT 4-of-6 sensitivity subsets on the stored non-PS hours")
check(grepl('impute_sample(prone_a1_pre, prone_vars_for_impute, "prone_credit"', src_all, fixed = TRUE) && grepl('provider_col = "prone_provider_a1"', src_all, fixed = TRUE),
      "the criteria-met-owner sample is imputed on its own and owned by prone_provider_a1")
check(grepl('.prone_state_variant("t48")', src_all, fixed = TRUE) && grepl('.prone_state_variant("lowfio2")', src_all, fixed = TRUE), "the state variants use their own covariates and imputation")
check(grepl("race_odds_ratios_all_models.csv", src_all, fixed = TRUE) && grepl('file.path(output_box_path, "rates_by_year_all")', src_all, fixed = TRUE), "the race table and the rates-by-year figures are written")
fig_cell <- cell_with("summary_figure_labels <- list(")
fig_lab <- new.env(); fig_lab$prone_initial_re <- fig_lab$prone_subsequent_re <- fig_lab$prone_all_re <- fig_lab$sbt_re <- fig_lab$sup_daily_early_re <- fig_lab$sup_daily_late_re <- 1
fig_lab$hypo_re <- fig_lab$hyper_re <- 1
eval(parse(text = sub("summary_figure <- create_summary_figure\\(.*$", "", sub("^.*(summary_figure_labels <- list\\()", "\\1", fig_cell))), envir = fig_lab)
check(identical(names(fig_lab$summary_figure_labels), c("Prone: Initial", "Prone: Subsequent", "Prone: All", "SBT Model", "SUP daily: 2011-2021", "SUP daily: 2022-2025",
                                                         "Hyperglycemia Avoidance Model", "Hypoglycemia Avoidance Model")),
      paste("the MOR figure has the eight primary models, grouped by practice (11/25):", paste(names(fig_lab$summary_figure_labels), collapse = " | ")))
check(identical(names(fig_lab$summary_figure_labels), names(fig_lab$summary_figure_effects)), "labels and attending effects name the same models")
check(!grepl('"SUP by hour 48[^"]*" *= *"Stress', fig_cell) && grepl("summary_figure_attending_variation_supplement.png", fig_cell, fixed = TRUE),
      "the hour-48 SUP models are on the supplement figure only")
check(grepl("d <- d[rev(seq_len(nrow(d))), ]", fig_cell, fixed = TRUE) && !grepl("d[order(d$mor), ]", fig_cell, fixed = TRUE), "rows follow the label order, not the MOR")
pm_cell <- cell_with("primary_models <- list(")
check(grepl('"SUP daily: 2011-2021" *= list\\(fe = sup_daily_early_fe', pm_cell) && grepl('"SUP daily: 2022-2025" *= list\\(fe = sup_daily_late_fe', pm_cell) &&
      !grepl("sup_early_fe|sup_late_fe", pm_cell), "the race table and rates by year use the daily SUP models (11/25)")
check(sum(vapply(cells, function(c) c$type == "code" && !grepl("run_sensitivities <- function(", c$src, fixed = TRUE) && grepl("report_failure = TRUE", c$src, fixed = TRUE), logical(1))) == 0,
      "no def uses report_failure since the per-hospital SUP fits were dropped (Nick 11/24): every failed fit stops")
check(sum(vapply(cells, function(c) c$type == "code" && !grepl("run_sensitivities <- function(", c$src, fixed = TRUE) && grepl("drop_single_level = TRUE", c$src, fixed = TRUE), logical(1))) == 0,
      "no def drops a one-level covariate (Prone: Subsequent is fitted without prone_phase)")
src_all2 <- paste(vapply(cells, function(c) if (c$type == "code") c$src else "", ""), collapse = "\n")
check(!grepl("row skipped", src_all2, fixed = TRUE) && !grepl("FAILED, skipped", src_all2, fixed = TRUE), "no skip-and-continue paths left in the regression notebook")

# ---- HTML tables are written as UTF-8 whatever the session encoding (the 261119 run on Windows wrote "kg/m" + superscript 2 as cp1252 byte B2 in a page with no charset) ----------------
if (requireNamespace("gt", quietly = TRUE) && requireNamespace("gtsummary", quietly = TRUE)) {
  ft <- new.env(); suppressPackageStartupMessages({ library(gt); library(dplyr) })
  quiet(eval(parse(text = cell_with("create_fe_table <- function(")), envir = ft))
  # "\u00b2" (superscript 2) as an escape, never a literal: Rscript reads this file in the native code page, and on a cp1252 Windows session a literal "²" in
  # the source becomes two characters, so the search below could never match (11/24 Windows run)
  sq <- "\u00b2"
  lab <- iconv(paste0("BMI (per 5 kg/m", sq, ")"), "UTF-8", "latin1")          # how a non-UTF-8 Windows session holds the label
  out <- tempfile(fileext = ".html")
  quiet(ft$create_fe_table(data.frame(Term = "bmi", OR = 1.1, Lower_CI = 1, Upper_CI = 1.2, P_value = 0.04), "t", output_file = out, term_map = c(bmi = lab)))
  raw <- readBin(out, "raw", file.size(out))
  txt <- rawToChar(raw); Encoding(txt) <- "UTF-8"
  check(validUTF8(txt) && grepl(paste0("kg/m", sq), txt, fixed = TRUE) && grepl('<meta charset="utf-8">', txt, fixed = TRUE),
        "create_fe_table writes UTF-8 bytes and declares the charset")
  check(grepl("enc2utf8(html_content), output_file, useBytes = TRUE", cell_with("HTML summary saved to"), fixed = TRUE), "the comprehensive summary is written as UTF-8 bytes too")
} else cat("(UTF-8 table check skipped: gt not installed)\n")

# ---- SUP daily is the primary SUP model (plan 261125 B1) ------------------------------------------------------------------------------------------------------------------------
de <- spec_env("SUP daily: 2011-2021"); dl <- spec_env("SUP daily: 2022-2025"); he48 <- spec_env("SUP by hour 48: 2011-2021 (supplement)")
check(de$outcome == "sup_daily" && dl$outcome == "sup_daily" && he48$outcome == "sup", "the daily SUP models use sup_daily; the hour-48 models sup")
check(identical(de$explanatory_vars, he48$explanatory_vars) && identical(dl$explanatory_vars, he48$explanatory_vars), "the same adjustment set in every SUP model")
check(grepl("sup_daily_early_model.html", de$fe_table_file, fixed = TRUE) && grepl("sup_daily_late_model.html", dl$fe_table_file, fixed = TRUE), "the daily models write their own files")
check(grepl("subset_datasets(completed_sup_daily_list, function(d) d[.yr(d) < SUP_ERA_SPLIT_YEAR, ]", src_all, fixed = TRUE) &&
      grepl("subset_datasets(completed_sup_daily_list, function(d) d[.yr(d) >= SUP_ERA_SPLIT_YEAR, ]", src_all, fixed = TRUE), "the two daily eras split at SUP_ERA_SPLIT_YEAR")
pos <- function(m) which(vapply(cells, function(c) c$type == "code" && grepl(m, c$src, fixed = TRUE), logical(1)))[1]
check(pos('model_name                <- "SUP daily: 2011-2021"') < pos('model_name                <- "SUP by hour 48: 2011-2021 (supplement)"'),
      "the primary SUP sections come before the supplement ones")
check(grepl("sup_daily_by_hospital_year.csv", src_all, fixed = TRUE) && grepl("rate_band(.dy$n, .dy$k, group = .dy$admit_year)", src_all, fixed = TRUE),
      "the daily SUP by-hospital table uses the complementary rate bands")

# ---- quasi-separation: "cannot calculate" (plan 261125 B2) -----------------------------------------------------------------------------------------------------------------------
pf <- new.env(); quiet(eval(parse(text = cell_with("pool_fixed_effects <- function(model_obj,")), envir = pf))
check(isTRUE(all.equal(pf$SEPARATION_LOG_OR_MAX, log(1000))) && pf$SEPARATION_SE_MAX == 10, "separation thresholds: |log OR| > log(1000) or SE > 10")
check(identical(pf$flag_separation(c(log(1e6), 0.2, 0.1, NA, -log(2000)), c(1, 864, 0.3, NA, 1)), c(TRUE, TRUE, FALSE, FALSE, TRUE)),
      "OR 1e6 flagged, SE 864 flagged, a normal term not, NA not, OR 1/2000 flagged")

# ---- pooling BY TERM NAME (plan 261215: mitml pooled by position and scrambled SUP daily 2011-2021) --------------------------------------------------------------------------------
set.seed(11)
mk_fit <- function(with_rare) {
  n <- 600; d <- data.frame(g = factor(sample(1:20, n, TRUE)), x = rnorm(n), z = rnorm(n), icu = factor(sample(c("a", "b"), n, TRUE), levels = c("a", "b", "rare")))
  if (with_rare) d$icu[1:5] <- "rare"                       # the level exists in some imputations only; glmer drops its empty column in the others
  d$y <- rbinom(n, 1, plogis(0.3 * d$x - 0.5 * d$z + 0.5 * as.integer(d$g) / 20))
  suppressMessages(glmer(y ~ x + icu + z + (1 | g), data = d, family = binomial))
}
same  <- lapply(c(TRUE, TRUE, TRUE), mk_fit)
mixed <- lapply(c(TRUE, FALSE, FALSE, FALSE, TRUE), mk_fit)
ref <- mitml::testEstimates(model = same, extra.pars = FALSE)$estimates
mine <- pf$pool_by_name(same)
check(isTRUE(all.equal(unname(mine$estimate), unname(ref[, "Estimate"]), tolerance = 1e-10)) && isTRUE(all.equal(unname(mine$se), unname(ref[, "Std.Error"]), tolerance = 1e-10)) &&
      isTRUE(all.equal(unname(mine$df), unname(ref[, "df"]), tolerance = 1e-8)) && identical(mine$term, rownames(ref)),
      "with the same terms in every fit, pooling by name equals mitml::testEstimates (estimate, SE, df)")
po <- pf$pool_fixed_effects(same, sds = NULL, vars_to_bt = NULL)
check(isTRUE(all.equal(po$P_value, unname(ref[, "P(>|t|)"]), tolerance = 1e-8)), "and the same p values")
pm <- pf$pool_fixed_effects(mixed, sds = NULL, vars_to_bt = NULL)
z_mean <- mean(vapply(mixed, function(f) lme4::fixef(f)[["z"]], numeric(1)))
check(isTRUE(all.equal(log(pm$OR[pm$Term == "z"]), z_mean, tolerance = 1e-10)), "a fit that dropped a term no longer shifts the later terms: z = the mean of the fits' z")
old <- suppressWarnings(mitml::testEstimates(model = mixed, extra.pars = FALSE)$estimates)
check(abs(old["z", "Estimate"] - z_mean) > 0.1, "(the old position-based mitml pooling got z wrong on the same fits)")
r <- pm[pm$Term == "icurare", ]
check(nrow(r) == 1 && is.na(r$OR) && r$separation_flag && r$not_in_every_imputation && r$n_fits_estimated == 2,
      "the term estimated in 2 of 5 fits is NA, flagged 'cannot calculate' and counted")
pb <- pf$pool_fixed_effects(same, sds = c(x = 2), vars_to_bt = "x")
check(isTRUE(all.equal(log(pb$OR[pb$Term == "x"]), unname(ref["x", "Estimate"]) / 2)) && isTRUE(all.equal(pb$P_value, po$P_value)),
      "scaled terms are back-transformed per original unit; the p value does not change")
.xc_src <- cell_with("# 6. pooled fixed effects (plan 261215)")
check(grepl('"SUP daily: 2011-2021" = c("sup_daily_early_model", "sup_daily_early_fe")', .xc_src, fixed = TRUE) && grepl("matched by term name", .xc_src, fixed = TRUE),
      "the cross-checks recompute every pooled table from its own fits by name")
if (requireNamespace("gt", quietly = TRUE) && requireNamespace("gtsummary", quietly = TRUE)) {
  ft2 <- new.env(); suppressPackageStartupMessages({ library(gt); library(dplyr) })
  quiet(eval(parse(text = cell_with("create_fe_table <- function(")), envir = ft2))
  fe_toy <- data.frame(Term = c("hospital_idH4", "covidTRUE", "age"), OR = c(2.4e6, 3.1, 1.02), Lower_CI = c(0, 0.001, 1.01), Upper_CI = c(Inf, 9000, 1.03),
                       P_value = c(0.99, 0.6, 0.01), SE_log = c(864, 64, 0.004), separation_flag = c(TRUE, TRUE, FALSE))
  out2 <- tempfile(fileext = ".html")
  quiet(ft2$create_fe_table(fe_toy, "t", output_file = out2, term_map = c(hospital_idH4 = "Hospital: H4", covidTRUE = "COVID", age = "Age")))
  h2 <- paste(readLines(out2, encoding = "UTF-8"), collapse = "\n")
  check(lengths(regmatches(h2, gregexpr("cannot calculate", h2, fixed = TRUE))) >= 2 && grepl("1.02 (1.01, 1.03)", h2, fixed = TRUE) && !grepl("2400000", h2, fixed = TRUE) &&
        grepl("quasi-separation", h2, fixed = TRUE), "flagged terms print 'cannot calculate' with a footnote; the normal term prints its OR")
  quiet(ft2$create_fe_table(fe_toy[3, 1:5], "t", output_file = out2))
  check(!grepl("quasi-separation", paste(readLines(out2, encoding = "UTF-8"), collapse = "\n"), fixed = TRUE), "no footnote and no error without the flag column")
}
if (exists("ft2") && exists("pm")) {
  quiet(ft2$create_fe_table(pm, "t", output_file = out2, term_map = c(icurare = "ICU: Rare")))
  h3 <- paste(readLines(out2, encoding = "UTF-8"), collapse = "\n")
  check(grepl("cannot calculate", h3, fixed = TRUE) && grepl("not estimated in every imputation", h3, fixed = TRUE) && grepl("ICU: Rare", h3, fixed = TRUE) &&
        !grepl("quasi-separation", h3, fixed = TRUE), "the OR table names the term and says why (not every imputation), without the quasi-separation note")
}

# ---- pooled sparse levels (plan 261125 B3) ----------------------------------------------------------------------------------------------------------------------------------------
pe <- new.env(); quiet(eval(parse(text = sub("# Complementary small-cell suppression.*$", "", sub("^.*(subset_datasets <- function)", "\\1", cell_with("pool_sparse_levels <- function(")))), envir = pe))
set.seed(5)
mkp <- function() {
  race <- factor(c(rep("White", 300), rep("Black", 200), rep("Asian", 5), rep("AIAN", 60)), levels = c("White", "Black", "Asian", "AIAN"))
  hosp <- factor(c(rep("H1", 280), rep("H2", 200), rep("H3", 85)), levels = c("H1", "H2", "H3"))
  y <- rbinom(565, 1, 0.6) == 1
  y[race == "AIAN"] <- TRUE                                       # all credited: no outcome variation
  y[hosp == "H1"][1:5] <- c(TRUE, FALSE, TRUE, FALSE, TRUE)
  data.frame(race_category = race, hospital_id = hosp, icu_type = factor("Medical ICU"), covid = factor(ifelse(seq_len(565) <= 40, "TRUE", "FALSE")),
             sup_daily = factor(y, levels = c(FALSE, TRUE)), prov_npi_shifted = factor(sample(letters, 565, TRUE)))
}
d1 <- mkp(); d1$sup_daily[d1$covid == "TRUE"] <- "TRUE"                 # COVID: every COVID row credited
d2 <- d1; d2$sup_daily <- factor(sample(c(FALSE, TRUE), 565, TRUE), levels = c(FALSE, TRUE))   # another imputation (the decision is made on the first)
pl <- pe$pool_sparse_levels(list(d1, d2), outcome = "sup_daily")
check(identical(sort(pl$merged$level[pl$merged$variable == "race_category"]), c("AIAN", "Asian")) && !("White" %in% pl$merged$level),
      "the 5-row and the all-credited race levels are pooled; the reference (White) is never pooled")
check(identical(levels(pl$data[[1]]$race_category), c("White", "Black", "Pooled: sparse race levels")) && identical(levels(pl$data[[2]]$race_category), levels(pl$data[[1]]$race_category)),
      "the reference stays first and the same mapping is applied to every imputed dataset")
check(identical(pl$dropped_vars, "covid"), "COVID is dropped when one of its levels has no outcome variation")
check(nrow(pl$merged[pl$merged$variable == "hospital_id", ]) == 0 && !("icu_type" %in% pl$merged$variable), "levels with enough rows and variation are kept; a one-level factor is left alone")
check(all(pl$merged$reason[pl$merged$level == "Asian"] == "fewer than 50 rows") && all(pl$merged$reason[pl$merged$level == "AIAN"] == "no uncredited rows"), "the reason is recorded")
check(grepl('sens_on("sup_pooled_levels")', src_all, fixed = TRUE) && grepl("sup_pooled_levels_merged.csv", src_all, fixed = TRUE), "the pooled sensitivity runs on its switch and writes the merged levels")

# ---- plan 261214 B1: a LONE sparse level merges with the smallest other non-reference level (261130 only renamed it) ------------------------------------------------------------------
mkl <- function() {
  hosp <- factor(c(rep("H1", 280), rep("H2", 200), rep("H3", 85), rep("H4", 30)), levels = c("H1", "H2", "H3", "H4"))
  icu  <- factor(c(rep("medical", 575), rep("mixed", 20)), levels = c("medical", "mixed"))
  data.frame(race_category = factor("White"), hospital_id = hosp, icu_type = icu, covid = factor(rep(c("TRUE", "FALSE"), length.out = 595)),
             sup_daily = factor(rep(c(TRUE, FALSE, TRUE), length.out = 595), levels = c(FALSE, TRUE)), prov_npi_shifted = factor(sample(letters, 595, TRUE)))
}
l1 <- mkl(); pl1 <- pe$pool_sparse_levels(list(l1, l1), outcome = "sup_daily")
check(identical(levels(pl1$data[[1]]$hospital_id), c("H1", "H2", "Pooled: H3 + H4")) && sum(pl1$data[[1]]$hospital_id == "Pooled: H3 + H4") == 115,
      "a lone sparse hospital (H4, 30 rows) merges with the smallest other non-reference hospital (H3), not with the reference")
check(all(pl1$merged$merged_into[pl1$merged$variable == "hospital_id"] == "Pooled: H3 + H4") && setequal(pl1$merged$level[pl1$merged$variable == "hospital_id"], c("H3", "H4")),
      "both merged levels are listed with the level they went into")
check("icu_type" %in% pl1$dropped_vars && identical(levels(pl1$data[[1]]$icu_type), c("medical", "mixed")),
      "a lone sparse level with no other non-reference level drops the variable from the fit (the data are left as they are)")
check(identical(levels(pl$data[[1]]$race_category), c("White", "Black", "Pooled: sparse race levels")) && all(pl$merged$merged_into[pl$merged$variable == "race_category"] == "Pooled: sparse race levels"),
      "two or more sparse levels still form one pooled level")

# ---- plan 261214 B2: terms per imputed fit ----------------------------------------------------------------------------------------------------------------------------------------
suppressPackageStartupMessages(library(lme4))
set.seed(9)
fx <- data.frame(g = factor(rep(1:20, each = 15)), x = rnorm(300)); fx$y <- rbinom(300, 1, plogis(0.3 * fx$x + rnorm(20, 0, 0.5)[fx$g]))
fits <- lapply(1:2, function(i) suppressMessages(glmer(y ~ x + (1 | g), data = fx, family = binomial)))
fbi <- pe$fe_by_imputation(fits, "toy")
check(nrow(fbi) == 4 && identical(names(fbi), c("model", "fit", "term", "log_or", "se", "convergence_messages", "singular")) && all(fbi$se > 0),
      "fe_by_imputation gives each term's log OR and SE in each fit, with the convergence and singular flags")
check(grepl('sens_on("sup_no_icu_type")', src_all, fixed = TRUE) && grepl('setdiff(explanatory_vars, "icu_type")', src_all, fixed = TRUE) &&
      grepl("15_sup_daily_fe_by_imputation.csv", src_all, fixed = TRUE) && grepl("16_sup_daily_level_counts.csv", src_all, fixed = TRUE),
      "the no-ICU-type sensitivity drops only the ICU term; the two SUP daily diagnostics are written")
check(!grepl("figure3_prone_initial_fixed_effects", src_all, fixed = TRUE) && grepl('stem <- sprintf("FigureS%d_%s", fig_no, sm$stem)', src_all, fixed = TRUE),
      "plan 261217: the Prone: Initial forest plot is no longer Figure 3; it is panel A of Figure S1 (one four-panel figure per primary model)")
check(grepl('"SUP daily: 2011-2021"          = "Stress ulcer prophylaxis (daily), 2011-2021"', src_all, fixed = TRUE) && !grepl('<- "Main model"', src_all, fixed = TRUE),
      "the daily SUP rows say daily in the figures; the rates legend has plain names")

# Plan 261214 (Figure 3): the forest plot never drops a value silently. Made-up ORs of the size seen in the real Prone: Initial fit (pH 8 with CI to 30, COVID 6.6).
suppressPackageStartupMessages({library(ggplot2); library(patchwork)})
fpe <- new.env(); quiet(eval(parse(text = cell_with("create_forest_plot <- function")), envir = fpe))
fe_toy <- data.frame(Term = c("(Intercept)", "Age (per decade)", "pH Min (per 0.1)", "SARS-CoV-2", "Hospital 4", "Year: 2020"),
                     OR = c(0.5, 0.9, 8, 6.6, 2.5, 2.5), Lower_CI = c(0.3, 0.8, 2.2, 4.2, 0.67, 1.3), Upper_CI = c(0.9, 1.0, 30, 10.3, 9.6, 4.6))
fp_msgs <- function(...) { m <- character(0); withCallingHandlers(invisible(fpe$create_forest_plot(fe_toy, filename = tempfile(fileext = ".png"), ...)),
                                                                   message = function(e) { m <<- c(m, conditionMessage(e)); invokeRestart("muffleMessage") },
                                                                   warning = function(w) stop("forest plot warning: ", conditionMessage(w))); m }
m_lin <- fp_msgs(main_breaks = c(0, 2.5, 5), main_limits = c(0, 5), year_breaks = c(0, 5), year_limits = c(0, 25))
check(any(grepl("drawn at the axis edge: .*pH Min.*SARS-CoV-2.*Hospital 4", m_lin)), "on a fixed linear axis the values beyond it are drawn at the edge and named, not dropped")
m_log <- fp_msgs(log_x = TRUE)
check(!any(grepl("axis edge", m_log)) && any(grepl("Plot saved", m_log)), "on the log axis fitted to the data (Figure 3) nothing is cut and there is no ggplot warning")
check(grepl("log_x = TRUE, save = FALSE", src_all, fixed = TRUE), "the supplement forest panels (Figure S1-S8 A) use the log axis")
check(length(fpe$forest_axis_log) == 2 && fpe$forest_axis_log[[1]]$terms_at_edge[1] != "" && all(fpe$forest_axis_log[[2]]$terms_at_edge == "") &&
      fpe$forest_axis_log[[2]]$axis[1] == "log10, fitted to the data", "every forest plot records its axis and the terms at its edge (20_forest_plot_axes.csv)")

# Plan 261217 (Nick 12/17): save_figure writes PNG, PDF and TIFF; create_forest_plot(save = FALSE) writes nothing and hands its parts to the four-panel figure
.sf_stem <- file.path(tempdir(), "sf_test", "FigureX")
.sf <- fpe$save_figure(ggplot(data.frame(x = 1:3, y = 1:3), aes(x, y)) + geom_point(), .sf_stem, width = 3, height = 2)
check(all(file.exists(.sf)) && identical(tools::file_ext(.sf), c("png", "pdf", "tiff")) && all(file.size(.sf) > 0), "save_figure writes PNG, PDF and TIFF")
.nf <- tempfile(fileext = ".tiff")
.fp <- suppressMessages(fpe$create_forest_plot(fe_toy, filename = .nf, log_x = TRUE, save = FALSE))
.parts <- attr(.fp, "forest_parts")
check(!file.exists(.nf) && inherits(.parts$main, "ggplot") && inherits(.parts$years, "ggplot"), "create_forest_plot(save = FALSE) saves nothing and returns its two panels")
.four <- patchwork::wrap_elements(full = .parts$main + .parts$years) / (.parts$main | .parts$main | .parts$years) + patchwork::plot_annotation(tag_levels = "A")
.ff <- fpe$save_figure(.four, file.path(tempdir(), "sf_test", "four"), width = 10, height = 8)
check(all(file.exists(.ff)), "the forest pair wrapped as one panel composes with three more panels (Figure S layout) and saves")
# Casey 12/17 (261217 review): notes wrap to the figure's width, one line per note, instead of at a fixed 140-150 characters
.n1 <- "Right: MOR = median odds ratio, the typical factor by which the odds of adherence differ between two randomly chosen attendings (1 = no variation); ICC = share of outcome variance between attendings."
.n2 <- "95% profile-likelihood intervals pooled over the imputations."
check(identical(fpe$wrap_note(c(.n1, .n2), 15.5, 8.5), paste(.n1, .n2, sep = "\n")), "wrap_note: a 15.5-inch figure keeps each note on one line")
check(length(strsplit(fpe$wrap_note(.n1, 6, 8.8), "\n")[[1]]) >= 2 && is.null(fpe$wrap_note(character(0), 8)), "wrap_note: a long note wraps on a narrow figure; no notes, no caption")
check(!is.null(.parts$caption_notes) && grepl("wrap_note(parts$caption_notes, 15, 9)", src_all, fixed = TRUE) && !grepl("strwrap(paste(cap, collapse", src_all, fixed = TRUE) &&
      !grepl("), 150)", src_all, fixed = TRUE), "the forest, Figure 1, Figure 2 and supplement notes go through wrap_note (no fixed-width wrap left)")
# Casey 12/17: panel C (attending AORs) has no per-attending vertical gridlines, and its axis spans 0.5-2 at least, so an SD-0 model does not print '1' at every tick
.ae <- new.env(); quiet(eval(parse(text = cell_with("random_effect_aor <- function(")), envir = .ae))
.flat <- data.frame(prov = paste0("p", 1:20), AOR = 1, lo = 1 - 1e-7, hi = 1 + 1e-7)
.pc <- .ae$random_effect_aor(.flat, "prov", "AOR", "lo", "hi", plot_title = NULL, x_axis_name = "Attending", figure_name = NULL)
.yr <- ggplot_build(.pc)$layout$panel_params[[1]]$y.range
check(.yr[1] <= 0.5 && .yr[2] >= 2 && inherits(.pc$theme$panel.grid.major.x, "element_blank"), "AOR plot: axis covers 0.5-2 when every AOR is 1; no vertical gridlines")
.cx <- cell_with(".show <- function(v")
check(grepl("count = FALSE)", strsplit(.cx, "REFERENCE_RUN <-", fixed = TRUE)[[1]][2], fixed = TRUE) && grepl("count && x > 0 && x < 10", .cx, fixed = TRUE),
      "cross-checks: the MORs of check 8 are not counts and are never shown as <10")
.fig2 <- cell_with("create_summary_figure <- function")
check(grepl('tab_cols <- c("MOR (95% CI)", "ICC (95% CI)", "Adherence", "Rows")', .fig2, fixed = TRUE) && grepl("adherence = s$baseline_prob, nnt = s$nnt", .fig2, fixed = TRUE),
      "Figure 2: no NNT column in the table panel, the NNT still in the values (Table S1)")
.rates <- cell_with("rates_plot <- function")
check(grepl("practice_order <- unique(vapply(names(summary_figure_labels)", .rates, fixed = TRUE) && grepl('axes = "all_x"', .rates, fixed = TRUE) &&
      grepl('linetype = "Model", shape = "Model"', .rates, fixed = TRUE) && grepl("guide_legend(nrow = 1)", .rates, fixed = TRUE),
      "Figure 3: panels in the Figure 2 order, every panel with its year axis, one merged legend on one line")
.ms <- cell_with("manuscript_dir <- file.path(output_box_path")
check(grepl("identical(names(supplement_models), names(summary_figure_labels))", .ms, fixed = TRUE) && grepl('"Figure1_flow.", ext', .ms, fixed = TRUE) &&
      grepl('"Figure2_attending_variation.", ext', .ms, fixed = TRUE) && grepl('"Figure3_rates_by_year.", ext', .ms, fixed = TRUE) &&
      !grepl("summary_figure_attending_variation_supplement", .ms, fixed = TRUE) && !grepl("race_odds_ratios", .ms, fixed = TRUE) && !grepl("by_mortality", .ms, fixed = TRUE),
      "manuscript_output: the numbered main figures, the supplement figures in the Figure 2 order; the dropped items are not copied")
check(sum(gregexpr("reference_rows_by_model[[model_name]] <-", src_all, fixed = TRUE)[[1]] > 0) == 11, "every model's fixed-effects cell records its reference rows")

# Plan 261214 (Casey 12/14): pH is per 0.1 unit in every model (the notebook's own scaling cell on toy data); the reference hospital is shown in every model's
# OR table and forest plot; the cohort flow figure reads the wrangler's counts and stops when they are missing.
pe <- new.env(); pe$data <- data.frame(age = 60, bmi = 25, sf_ratio = 300, prone_sf_ratio = 200, prone_bmi = 30, sup_bmi = 28, sup_sf_ratio = 250, laps2 = c(50, 90),
                                       elix_vw = c(3, 9), ph = 7.30, prone_ph = 7.20, prone_ph_t48 = 7.25, sup_ph = 7.35)
quiet(eval(parse(text = cell_with("# Cap BMI to plausible clinical range before MICE")), envir = pe))
check(all.equal(pe$data$ph, c(73, 73)) && all.equal(pe$data$prone_ph, c(72, 72)) && all.equal(pe$data$prone_ph_t48, c(72.5, 72.5)) && all.equal(pe$data$sup_ph, c(73.5, 73.5)),
      "every pH column a model uses is multiplied by 10 before scaling (OR per 0.1 pH unit)")
pu <- new.env(); set.seed(3)
pu$data <- data.frame(age = runif(40, 20, 90), bmi = 27, sf_ratio = 250, prone_sf_ratio = 200, prone_bmi = 30, sup_bmi = 28, sup_sf_ratio = 250, laps2 = runif(40, 40, 120),
                      elix_vw = runif(40, 0, 20), ph = c(rep(73, 39), NA), pco2 = 45, prone_ph = 7.2, sup_ph = 7.35)      # shift pH stored x10 (73): must FAIL
quiet(eval(parse(text = cell_with("# Cap BMI to plausible clinical range before MICE")), envir = pu))
.cu <- setNames(pu$covariate_units$status, pu$covariate_units$variable)
check(.cu[["ph"]] == "FAIL" && .cu[["sup_ph"]] == "PASS" && .cu[["age"]] == "PASS" && .cu[["prone_pco2"]] == "NOT_IN_DATA" &&
      isTRUE(all.equal(pu$covariate_units$model_median[pu$covariate_units$variable == "sup_ph"], 73.5)),
      "19_covariate_units: a pH stored in other units fails the plausibility check; the model values are the raw x 10")
check(grepl('"ph"                                                     = "pH Min (per 0.1)"', src_all, fixed = TRUE) && !grepl("pH Min (per unit)", src_all, fixed = TRUE),
      "the pH term is labeled per 0.1")
.ref_lines <- regmatches(src_all, gregexpr("[a-z_]+_reference_rows <- c\\([^)]*\\)", src_all))[[1]]
check(length(.ref_lines) == 11 && all(grepl('"Hospital Ref"', .ref_lines, fixed = TRUE)), "all 11 models list the reference hospital among their reference rows")
.flow <- cell_with("# Cohort flow figure (plan 261214")
check(grepl('stop("cohort flow: ", flow_file, " not found', .flow, fixed = TRUE) && grepl("primary_models[[key]]$data[[1]]", .flow, fixed = TRUE),
      "the cohort flow figure stops without the wrangler's counts and counts each model box from its own analytic sample")

cat(sprintf("%d R checks passed\n", n_pass))
