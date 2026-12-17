# Aggregate-only diagnostics for the daily EBP regression models (companion to ebp_diagnostics.py).
#
# What it reports, per model:
#   * the analytic dataset after every model filter and imputation (rows, hospitalizations, providers, outcome rate,
#     provider-volume and provider-rate distribution, providers with zero / all events)
#   * whether the imputed datasets agree on size (they should; they differ only if a filter used an imputed column)
#   * fit health across imputations (convergence messages, singular fits, provider SD, gradient, extreme coefficients)
#   * missingness of the model variables before imputation
#
# Privacy: counts, rates and quantiles only. No identifiers, dates, provider-level rows, minimum or maximum values.
# Counts of 1 to (EBP_MIN_CELL - 1) are written as "<10"; rates are blanked when a numerator, denominator or
# complement is such a count; quantiles need EBP_MIN_PROVIDERS providers. The writer stops if an output has a
# forbidden column name.

EBP_MIN_CELL      <- 10
EBP_MIN_PROVIDERS <- 20
EBP_FORBIDDEN_COLS <- c("hospitalizations_joined_id", "mdm_link_id", "prov_npi_shifted", "patient_id", "date",
                        "recorded_date", "recorded_dttm", "admission_dttm", "discharge_dttm", "death_dttm")

.ebp_small <- function(n) !is.na(n) & n > 0 & n < EBP_MIN_CELL
.ebp_count <- function(n) ifelse(.ebp_small(n), paste0("<", EBP_MIN_CELL), as.character(n))
.ebp_pct <- function(num, den, digits = 2) {
  ok <- den >= EBP_MIN_CELL & !.ebp_small(num) & !.ebp_small(den - num)
  ifelse(ok, round(100 * num / den, digits), NA_real_)
}
.ebp_quantiles <- function(x, prefix, min_n = EBP_MIN_PROVIDERS) {
  probs <- c(0.10, 0.25, 0.50, 0.75, 0.90)
  nm <- paste0(prefix, sprintf("p%02d", round(probs * 100)))
  x <- x[!is.na(x)]
  if (length(x) >= min_n) setNames(round(unname(stats::quantile(x, probs, names = FALSE)), 4), nm)
  else setNames(rep(NA_real_, length(probs)), nm)
}
.ebp_as_logical <- function(x) as.character(x) %in% c("TRUE", "1")

# One row per model: size and outcome structure of the analytic dataset (first imputed dataset; imputations compared)
summarize_model_dataset <- function(label, data_list, outcome, provider = "prov_npi_shifted",
                                    hospitalization = "hospitalizations_joined_id", min_provider_days = 10) {
  d <- data_list[[1]]
  y <- .ebp_as_logical(d[[outcome]])
  sizes <- vapply(data_list, nrow, numeric(1))
  per <- stats::aggregate(y, by = list(p = as.character(d[[provider]])), FUN = function(v) c(n = length(v), m = mean(v)))
  per <- data.frame(n = per$x[, "n"], m = per$x[, "m"])
  ge  <- per[per$n >= min_provider_days, , drop = FALSE]
  row <- data.frame(
    label = label, outcome = outcome,
    imputed_datasets = length(data_list),
    n_days_min_across_imputations = .ebp_count(min(sizes)), n_days_max_across_imputations = .ebp_count(max(sizes)),
    imputations_same_size = min(sizes) == max(sizes),
    n_days = .ebp_count(nrow(d)),
    n_hospitalizations = .ebp_count(length(unique(d[[hospitalization]]))),
    n_providers = .ebp_count(nrow(per)),
    n_outcome_true = .ebp_count(sum(y)),
    outcome_pct = .ebp_pct(sum(y), length(y)),
    n_providers_ge_min_days = .ebp_count(nrow(ge)),
    n_providers_lt_min_days = .ebp_count(sum(per$n < min_provider_days)),
    n_ge_min_providers_zero_outcome = .ebp_count(sum(ge$m == 0)),
    n_ge_min_providers_all_outcome  = .ebp_count(sum(ge$m == 1)),
    min_provider_days = min_provider_days,
    stringsAsFactors = FALSE
  )
  # providers partition: if one side is small the total would reveal it
  if (.ebp_small(sum(per$n < min_provider_days)) || .ebp_small(nrow(ge))) {
    for (cn in c("n_providers_ge_min_days", "n_providers_lt_min_days"))
      if (!startsWith(row[[cn]], "<")) row[[cn]] <- "suppressed"
  }
  q <- c(.ebp_quantiles(per$n, "days_per_provider_"),
         .ebp_quantiles(100 * ge$m, "outcome_pct_per_provider_ge_min_"))
  cbind(row, as.data.frame(as.list(q)))
}

# One row per model: health of the glmer fits across imputations
summarize_model_fits <- function(label, model_list, provider = "prov_npi_shifted") {
  per <- lapply(model_list, function(fit) {
    vc  <- as.data.frame(lme4::VarCorr(fit))
    v   <- vc$vcov[vc$grp == provider & is.na(vc$var2)][1]
    fe  <- lme4::fixef(fit)
    se  <- sqrt(diag(as.matrix(stats::vcov(fit))))
    grad <- tryCatch(max(abs(fit@optinfo$derivs$gradient)), error = function(e) NA_real_)
    data.frame(
      conv_messages = length(fit@optinfo$conv$lme4$messages),
      singular = isTRUE(lme4::isSingular(fit)),
      provider_sd = sqrt(v), max_abs_grad = grad,
      max_abs_fixef = max(abs(fe)), max_se = max(se),
      n_obs = stats::nobs(fit), n_providers = lme4::ngrps(fit)[[provider]]
    )
  })
  per <- do.call(rbind, per)
  data.frame(
    label = label, fits = nrow(per),
    fits_with_convergence_messages = sum(per$conv_messages > 0),
    fits_singular = sum(per$singular),
    provider_sd_min = round(min(per$provider_sd), 4), provider_sd_median = round(stats::median(per$provider_sd), 4),
    provider_sd_max = round(max(per$provider_sd), 4),
    max_abs_gradient_max = if (all(is.na(per$max_abs_grad))) NA_real_ else signif(max(per$max_abs_grad, na.rm = TRUE), 3),
    max_abs_coefficient_max = round(max(per$max_abs_fixef), 3),   # very large => separation / sparse category
    max_std_error_max = round(max(per$max_se), 3),
    n_obs_first_fit = .ebp_count(per$n_obs[1]),
    n_providers_first_fit = .ebp_count(per$n_providers[1]),
    stringsAsFactors = FALSE
  )
}

# Missingness of the model variables before imputation
summarize_missingness <- function(data, vars, label = "all_days") {
  vars <- intersect(vars, names(data))
  n <- nrow(data)
  miss <- vapply(vars, function(v) sum(is.na(data[[v]])), numeric(1))
  data.frame(population = label, variable = vars, n_days = .ebp_count(n), n_missing = .ebp_count(miss),
             pct_missing = .ebp_pct(miss, n), row.names = NULL, stringsAsFactors = FALSE)
}

.ebp_assert_safe <- function(df, name) {
  bad <- intersect(tolower(names(df)), EBP_FORBIDDEN_COLS)
  if (length(bad) > 0) stop(sprintf("%s: forbidden column(s) in output: %s", name, paste(bad, collapse = ", ")))
  for (cn in grep("^n_", names(df), value = TRUE)) {            # unsuppressed counts of 1..(EBP_MIN_CELL - 1)
    v <- suppressWarnings(as.numeric(as.character(df[[cn]])))
    if (any(!is.na(v) & v > 0 & v < EBP_MIN_CELL))
      stop(sprintf("%s: column %s has an unsuppressed count between 1 and %d", name, cn, EBP_MIN_CELL - 1))
  }
  invisible(TRUE)
}

# models: list of list(label, data = <list of imputed datasets>, model = <list of glmer fits> (optional), outcome)
write_model_diagnostics <- function(models, out_dir, preimpute_data = NULL, preimpute_vars = NULL,
                                    min_provider_days = 10) {
  dir.create(out_dir, showWarnings = FALSE, recursive = TRUE)
  ds <- list(); fits <- list()
  for (m in models) {
    if (is.null(m$data) || length(m$data) == 0) next
    ds[[length(ds) + 1]] <- tryCatch(
      summarize_model_dataset(m$label, m$data, m$outcome, min_provider_days = min_provider_days),
      error = function(e) data.frame(label = m$label, note = paste("not computed:", conditionMessage(e)),
                                     stringsAsFactors = FALSE))
    if (!is.null(m$model) && length(m$model) > 0) {
      fits[[length(fits) + 1]] <- tryCatch(summarize_model_fits(m$label, m$model),
        error = function(e) data.frame(label = m$label, note = paste("not computed:", conditionMessage(e))))
    }
  }
  outputs <- list()
  if (length(ds))   outputs[["10_model_datasets.csv"]] <- dplyr::bind_rows(ds)
  if (length(fits)) outputs[["11_model_fits.csv"]] <- dplyr::bind_rows(fits)
  if (!is.null(preimpute_data) && !is.null(preimpute_vars))
    outputs[["12_preimputation_missingness.csv"]] <- summarize_missingness(preimpute_data, preimpute_vars)
  for (nm in names(outputs)) .ebp_assert_safe(outputs[[nm]], nm)
  for (nm in names(outputs)) utils::write.csv(outputs[[nm]], file.path(out_dir, nm), row.names = FALSE, na = "")
  message(sprintf("[ebp_model_diagnostics] wrote %d files to %s", length(outputs), out_dir))
  invisible(outputs)
}
