# Interval benchmark for the supplement (plans/261116.md Phase 3 and Phase 8 step 5): the fast profile interval used by every model (nAGQ = 0 deviance,
# pool_variance_ci.R: fast_sd_ci) next to lme4's full Laplace profile (confint(method = "profile"), profile_sd_ci) on one imputed fit per model, the fit whose
# attending SD is closest to the median of the m fits. NOT part of the pipeline: run it by hand in the regression notebook's session, after the models are fit:
#
#   source("interval_benchmark.R")
#   run_interval_benchmark(list("Prone, Time 0 only" = prone_time0_model, "Prone, primary" = prone_model))      # about 75 minutes on the 11/12 data
#   run_interval_benchmark(list("Hyperglycemia" = hyper_model), timeout_min = 420)                              # about 5 hours (overnight, optional)
#
# lme4's profile cannot be capped from inside R (setTimeLimit is caught by lme4's own loop), so each slow profile runs in a separate Rscript process that
# system2() kills after timeout_min minutes (a timed-out row says so). Output: output_to_box/interval_benchmark.csv, aggregate only (SDs, bounds, sizes, seconds).
# No Wald column (Casey 11/17).
source("pool_variance_ci.R")

.slow_profile_in_child <- function(fit, level, timeout_min, child_pre = character()) {   # child_pre: extra first lines (the test makes the child slow)
  fit_file <- tempfile(fileext = ".rds"); out_file <- tempfile(fileext = ".rds"); script <- tempfile(fileext = ".R")
  saveRDS(fit, fit_file)
  writeLines(c(child_pre, "suppressPackageStartupMessages(library(lme4))",
               sprintf('source("%s")', normalizePath("pool_variance_ci.R", winslash = "/")),
               sprintf('fit <- readRDS("%s")', normalizePath(fit_file, winslash = "/")),
               sprintf('saveRDS(profile_sd_ci(fit, level = %s), "%s")', format(level), gsub("\\\\", "/", out_file))), script)
  t0 <- proc.time()[["elapsed"]]
  status <- suppressWarnings(system2(file.path(R.home("bin"), "Rscript"), shQuote(script), stdout = FALSE, stderr = FALSE,
                                    timeout = max(1, ceiling(60 * timeout_min))))   # system2 takes whole seconds
  secs <- proc.time()[["elapsed"]] - t0
  res <- if (file.exists(out_file)) readRDS(out_file) else
    list(lower = NA_real_, upper = NA_real_, ok = FALSE, secs = secs,
         note = if (identical(as.integer(status), 124L)) sprintf("timed out after %g min", timeout_min) else sprintf("child process failed (status %s)", status))
  unlink(c(fit_file, out_file, script))
  res
}

run_interval_benchmark <- function(models, level = 0.95, timeout_min = 180, out_file = file.path(output_box_path, "interval_benchmark.csv"),
                                   re = "prov_npi_shifted", child_pre = character()) {
  rows <- lapply(names(models), function(nm) {
    fits <- models[[nm]]
    sds  <- vapply(fits, attending_sd, numeric(1), re = re)
    i    <- which.min(abs(sds - stats::median(sds)))
    f    <- fits[[i]]
    fast <- fast_sd_ci(f, re = re, level = level)
    message(sprintf("%s (fit %d): fast %.4f to %.4f in %.1f s; running lme4's profile (up to %g min) ...", nm, i, fast$lower, fast$upper, fast$secs, timeout_min))
    slow <- .slow_profile_in_child(f, level, timeout_min, child_pre)
    data.frame(model = nm, imputed_fit = i, rows = stats::nobs(f), attendings = n_attendings(f, re), rows_per_attending = round(stats::nobs(f) / n_attendings(f, re), 1),
               laplace_sd = sds[i], fast_curve_min_sd = fast$curve_min_sd,
               fast_sd_lower = fast$lower, fast_sd_upper = fast$upper, profile_sd_lower = slow$lower, profile_sd_upper = slow$upper,
               fast_mor_lower = sd_to_mor(fast$lower), fast_mor_upper = sd_to_mor(fast$upper),
               profile_mor_lower = sd_to_mor(slow$lower), profile_mor_upper = sd_to_mor(slow$upper),
               max_abs_diff_sd = max(abs(c(fast$lower - slow$lower, fast$upper - slow$upper))),
               fast_secs = round(fast$secs, 1), profile_secs = round(slow$secs, 1), profile_ok = isTRUE(slow$ok), note = paste(fast$note, slow$note),
               stringsAsFactors = FALSE)
  })
  out <- do.call(rbind, rows)
  dir.create(dirname(out_file), showWarnings = FALSE, recursive = TRUE)
  utils::write.csv(out, out_file, row.names = FALSE)
  print(out[, c("model", "rows_per_attending", "fast_mor_lower", "fast_mor_upper", "profile_mor_lower", "profile_mor_upper", "max_abs_diff_sd", "fast_secs", "profile_secs")])
  invisible(out)
}
