# Pooled profile-likelihood intervals for the attending variance (MOR and ICC) under Rubin's rules.
# Written 11/13 to answer the interval questions in meetings/261113.md before the notebook is changed. NOTHING in the notebook calls this file yet.
#
# Why: the interval in vent_ebp_regressions.ipynb (cell 25, summarize_model) pools a Wald variance that depends only on the SD and the number of
# attendings (se(SD) = SD / sqrt(2k)). It ignores rows and events per attending, and it is NaN when the fitted SD is 0 (hypoglycemia).
#
# What this file does:
#   1. profile_sd_ci()        profile-likelihood interval for the attending SD of ONE glmer fit (lme4 confint, parm = "theta_").
#   2. pool_sd_profile()      Rubin's rules over the m fits, using the profile endpoints as the within-fit uncertainty (split by side, so a skewed
#                             profile stays skewed). Scale "sd" (default; the pooled point equals the notebook's pooled MOR), "log" or "auto".
#   3. MOR and ICC are monotone in the SD (MOR = exp(0.6745 * sqrt(2) * SD), ICC = SD^2 / (SD^2 + pi^2/3)), so endpoints are transformed, not re-profiled.
#   4. wald_pool_mor_icc()    a faithful copy of cell 25, so before / after sit in one table (tests/test_pool_variance_ci.R checks the copy against the notebook).
#   5. boot_pool_sd()         parametric bootstrap, draws pooled over the m fits (validation only: INVALID when the fitted SD is 0, see the note there).
#   6. coverage_sim()         simulated coverage of the profile and Wald intervals for a chosen true SD, attending count and rows per attending.
#   7. pooling_check()        one table per model: between-imputation spread, Wald vs profile (both scales), boundary fits, run time, optional bootstrap.
#   8. pooled_mor_icc_profile()  the integration point: returns the same field names as summarize_model (mor, mor_ci_lower, ...) for a later notebook change.
#
# Usage, after the notebook has fit the models (each *_model is a list of m glmer fits):
#   source("pool_variance_ci.R")
#   fit_lists <- list("Prone Model" = prone_model, "Prone (Time 0)" = prone_time0_model, "SBT Model" = sbt_model,
#                     "SUP Model" = sup_model, "Hypoglycemia Model" = hypo_model, "Hyperglycemia Model" = hyper_model)
#   chk <- pooling_check(fit_lists, cache_dir = "intermediate_outputs/profile_cache")        # profiles; slow, cached per model
#   chk$summary                                                                              # one row per model
#   chk <- pooling_check(fit_lists["SUP Model"], boot_nsim = 200, boot_models = "SUP Model") # adds the bootstrap check on SUP
#   cov <- coverage_sim(true_sd = c(0, 0.15, 0.4), k = 100, n_per = 30, nrep = 200)         # coverage when attendings have few rows
# Everything here is aggregate (no patient rows). Fits are never modified.

suppressPackageStartupMessages(library(lme4))

MOR_CONST <- 0.6745 * sqrt(2)                       # log MOR = MOR_CONST * SD (the notebook's exp(sqrt(2 * var) * 0.6745))
sd_to_mor <- function(sd) exp(MOR_CONST * sd)
sd_to_icc <- function(sd) sd^2 / (sd^2 + pi^2 / 3)  # latent-scale ICC of a logistic model
BOUNDARY_TOL <- 1e-4                                # an SD (or a profile lower bound) at or under this is "at the boundary"

# ---- the attending SD of one fit ----------------------------------------------------------------------------------------------------------------------------------------
attending_sd <- function(fit, re = "prov_npi_shifted") {
  vc <- as.data.frame(lme4::VarCorr(fit))
  vc <- vc[vc$grp == re & vc$var1 == "(Intercept)" & is.na(vc$var2), , drop = FALSE]
  stopifnot(nrow(vc) == 1)
  vc$sdcor
}
n_attendings <- function(fit, re = "prov_npi_shifted") nrow(lme4::ranef(fit)[[re]])

# ---- 1. profile interval for one fit ------------------------------------------------------------------------------------------------------------------------------------
# Returns sd, lower, upper (SD scale), ok, seconds, note. A lower bound that the profile cannot place (NA) at an SD of 0 is the boundary: lower = 0.
# Failures (non-monotone profile, too few points) are returned with ok = FALSE and the message; they are never silent and never imputed.
profile_sd_ci <- function(fit, re = "prov_npi_shifted", level = 0.95, ...) {
  t0 <- proc.time()[["elapsed"]]
  out <- list(sd = attending_sd(fit, re), lower = NA_real_, upper = NA_real_, ok = FALSE, secs = NA_real_, note = "")
  ci <- tryCatch(suppressMessages(suppressWarnings(
    confint(fit, parm = "theta_", method = "profile", level = level, oldNames = FALSE, quiet = TRUE, ...))),
    error = function(e) { out$note <<- conditionMessage(e); NULL })
  if (!is.null(ci)) {
    rn  <- rownames(ci)
    row <- which(grepl("^sd_", rn) & grepl(re, rn, fixed = TRUE))
    if (length(row) != 1) row <- which(grepl("^sd_", rn))
    if (length(row) == 1) {
      out$lower <- unname(ci[row, 1]); out$upper <- unname(ci[row, 2])
      if (is.na(out$lower) && out$sd <= BOUNDARY_TOL) out$lower <- 0
      out$ok <- is.finite(out$lower) && is.finite(out$upper)
      if (!out$ok) out$note <- "profile returned NA endpoint(s)"
    } else out$note <- "SD row not found in the profile result"
  }
  out$secs <- proc.time()[["elapsed"]] - t0
  out
}

# ---- 2. Rubin's rules ---------------------------------------------------------------------------------------------------------------------------------------------------
# Same small-sample degrees of freedom as cell 25. B = 0 gives df = Inf (normal).
rubin_df <- function(W, B, m) if (m > 1 && B > 0) (m - 1) * (1 + W / ((1 + 1 / m) * B))^2 else Inf

# Split Rubin: Q = per-fit estimate, se_lo / se_hi = per-fit standard errors of the lower and upper side (from the profile endpoints).
# W is averaged per side, B is the between-fit variance of Q, T_side = W_side + (1 + 1/m) B. With B = 0 and m = 1 the profile endpoints come back exactly.
rubin_split <- function(Q, se_lo, se_hi, level = 0.95) {
  m <- length(Q); Qb <- mean(Q); B <- if (m > 1) stats::var(Q) else 0
  Wl <- mean(se_lo^2); Wh <- mean(se_hi^2)
  Tl <- Wl + (1 + 1 / m) * B; Th <- Wh + (1 + 1 / m) * B
  a  <- 1 - (1 - level) / 2
  list(Q = Qb, lo = Qb - stats::qt(a, rubin_df(Wl, B, m)) * sqrt(Tl), hi = Qb + stats::qt(a, rubin_df(Wh, B, m)) * sqrt(Th),
       B = B, W_lo = Wl, W_hi = Wh, between_share_hi = if (Th > 0) (1 + 1 / m) * B / Th else NA_real_, m = m)
}

# sd, lower, upper: vectors over the m fits (SD scale). scale "sd" pools the SD itself (the pooled MOR then equals the notebook's pooled MOR);
# "log" pools log SD and needs sd > 0 and lower > 0 in every fit (otherwise NA); "auto" = "log" when feasible, else "sd".
# Returned lower is clipped at 0. upper_only = TRUE when any fit has its lower bound at the boundary (the lower side is then not informative).
pool_sd_profile <- function(sd, lower, upper, level = 0.95, scale = c("sd", "log", "auto")) {
  scale <- match.arg(scale)
  stopifnot(length(sd) == length(lower), length(sd) == length(upper), all(upper >= sd - 1e-8), all(lower <= sd + 1e-8))
  z <- stats::qnorm(1 - (1 - level) / 2)
  boundary <- lower <= BOUNDARY_TOL | sd <= BOUNDARY_TOL
  log_ok <- !any(boundary)
  use <- if (scale == "auto") (if (log_ok) "log" else "sd") else scale
  if (use == "log" && !log_ok) return(list(scale = "log", feasible = FALSE, sd = NA_real_, sd_lower = NA_real_, sd_upper = NA_real_, upper_only = TRUE, upper_max = max(upper)))
  if (use == "sd") {
    r <- rubin_split(sd, pmax(sd - lower, 0) / z, pmax(upper - sd, 0) / z, level)
    est <- r$Q; lo <- max(r$lo, 0); hi <- r$hi
  } else {
    r <- rubin_split(log(sd), (log(sd) - log(lower)) / z, (log(upper) - log(sd)) / z, level)
    est <- exp(r$Q); lo <- exp(r$lo); hi <- exp(r$hi)
  }
  list(scale = use, feasible = TRUE, sd = est, sd_lower = lo, sd_upper = hi, upper_only = any(boundary), upper_max = max(upper),
       n_boundary = sum(boundary), between_share = r$between_share_hi, m = r$m, sd_arith = mean(sd))
}

# MOR and ICC from a pooled SD triple (point, lower, upper).
sd_triple_to_mor_icc <- function(p) list(
  mor = sd_to_mor(p$sd), mor_ci_lower = sd_to_mor(p$sd_lower), mor_ci_upper = sd_to_mor(p$sd_upper),
  icc = sd_to_icc(p$sd), icc_ci_lower = sd_to_icc(p$sd_lower), icc_ci_upper = sd_to_icc(p$sd_upper))

# The function handed to a parallel backend. It is built in its own small environment (parent = global) on purpose: an anonymous function written inside
# profile_pool_fits would carry that call's frame, which holds the whole list of fits, and the backend would ship all of them with every task
# (837 MiB for the SBT model on the real data, over future's 500 MiB limit). Only re, level and the extra arguments travel with this one.
make_profile_worker <- function(re, level, extra) {
  fn <- function(f) do.call(profile_sd_ci, c(list(f, re, level), extra))
  environment(fn) <- list2env(list(re = re, level = level, extra = extra), parent = globalenv())
  fn
}

# ---- profile every fit of a model and pool -------------------------------------------------------------------------------------------------------------------------------
# lapplyfun: lapply, or function(X, FUN) future.apply::future_lapply(X, FUN, future.seed = TRUE) to profile the m fits in parallel.
# cache_dir + tag: per-fit profiles are saved as <tag>_profile_<level>.rds and reused when the fits' SDs match (delete the file to force a recompute). The cache holds SDs and bounds only.
profile_pool_fits <- function(fits, re = "prov_npi_shifted", level = 0.95, scale = "sd", lapplyfun = lapply, cache_dir = NULL, tag = "model", ...) {
  cache_file <- if (!is.null(cache_dir)) file.path(cache_dir, paste0(gsub("[^A-Za-z0-9]+", "_", tag), "_profile_", format(level), ".rds")) else NULL
  per <- if (!is.null(cache_file) && file.exists(cache_file)) readRDS(cache_file) else NULL
  # A cache is reused only when it belongs to these fits (same attending SDs); otherwise it is stale and recomputed.
  if (!is.null(per) && !isTRUE(all.equal(per$sd, vapply(fits, attending_sd, 0, re = re), tolerance = 1e-6))) per <- NULL
  if (is.null(per)) {
    res <- lapplyfun(fits, make_profile_worker(re, level, list(...)))
    per <- data.frame(fit = seq_along(res), sd = vapply(res, `[[`, 0, "sd"), lower = vapply(res, `[[`, 0, "lower"), upper = vapply(res, `[[`, 0, "upper"),
                      ok = vapply(res, `[[`, TRUE, "ok"), secs = vapply(res, `[[`, 0, "secs"), note = vapply(res, `[[`, "", "note"), stringsAsFactors = FALSE)
    if (!is.null(cache_file)) { dir.create(cache_dir, showWarnings = FALSE, recursive = TRUE); saveRDS(per, cache_file) }
  }
  good <- per[per$ok, , drop = FALSE]
  if (nrow(good) == 0) return(list(per_fit = per, pooled = NULL, n_used = 0L))
  if (nrow(good) < nrow(per)) warning(sprintf("%s: %d of %d profiles failed; pooled over the rest (see per_fit$note)", tag, nrow(per) - nrow(good), nrow(per)))
  list(per_fit = per, n_used = nrow(good),
       pooled = pool_sd_profile(good$sd, good$lower, good$upper, level, scale = scale))
}

# ---- 4. the notebook's Wald pooling, copied from cell 25 -----------------------------------------------------------------------------------------------------------
wald_pool_mor_icc <- function(model_list, random_effect_var = "prov_npi_shifted") {
  log_mor_vec <- c(); var_log_mor_vec <- c()
  for (model in model_list) {
    vc_df <- as.data.frame(lme4::VarCorr(model)); prov <- vc_df[vc_df$grp == random_effect_var, ]
    variance_random_intercepts <- prov$vcov[1]; sd_random_intercepts <- prov$sdcor[1]
    n_clusters <- nrow(lme4::ranef(model)[[random_effect_var]])
    sem_sd  <- sd_random_intercepts / sqrt(n_clusters)
    var_sem <- 2 * variance_random_intercepts * (sem_sd^2)
    mor     <- exp(sqrt(2 * variance_random_intercepts) * 0.6745)
    log_mor <- log(mor)
    deriv_log_mor <- 0.6745 / sqrt(2 * variance_random_intercepts)
    var_log_mor   <- (deriv_log_mor^2) * var_sem
    log_mor_vec <- c(log_mor_vec, log_mor); var_log_mor_vec <- c(var_log_mor_vec, var_log_mor)
  }
  m <- length(log_mor_vec); Q_bar <- mean(log_mor_vec); W <- mean(var_log_mor_vec); B <- var(log_mor_vec)
  Tval <- W + (1 + 1/m) * B; df <- (m - 1) * (1 + (W / ((1 + 1/m) * B)))^2; crit <- qt(0.975, df)
  out <- list(mor = exp(Q_bar), mor_ci_lower = exp(Q_bar - crit * sqrt(Tval)), mor_ci_upper = exp(Q_bar + crit * sqrt(Tval)))
  logit_icc_vec <- c(); var_logit_icc_vec <- c()
  for (model in model_list) {
    vc_df <- as.data.frame(lme4::VarCorr(model)); var_re <- vc_df$vcov[vc_df$grp == random_effect_var][1]; var_res <- pi^2 / 3
    icc <- var_re / (var_re + var_res); n_clusters <- nrow(lme4::ranef(model)[[random_effect_var]])
    se_icc <- sqrt((2 * icc^2 * (1 - icc)^2) / (n_clusters - 1))
    logit_icc_vec <- c(logit_icc_vec, log(icc / (1 - icc))); var_logit_icc_vec <- c(var_logit_icc_vec, se_icc^2 / (icc * (1 - icc))^2)
  }
  m_i <- length(logit_icc_vec); Qb_i <- mean(logit_icc_vec); W_i <- mean(var_logit_icc_vec); B_i <- var(logit_icc_vec)
  T_i <- W_i + (1 + 1/m_i) * B_i; df_i <- (m_i - 1) * (1 + (W_i / ((1 + 1/m_i) * B_i)))^2; crit_i <- qt(0.975, df_i)
  ex <- function(x) exp(x) / (1 + exp(x))
  c(out, list(icc = ex(Qb_i), icc_ci_lower = ex(Qb_i - crit_i * sqrt(T_i)), icc_ci_upper = ex(Qb_i + crit_i * sqrt(T_i))))
}

# ---- 5. parametric bootstrap (validation only) --------------------------------------------------------------------------------------------------------------------------
# bootMer(type = "parametric", use.u = FALSE) simulates new attending effects from the FITTED variance. If the fitted SD is 0 it simulates no attending
# effect at all, so the percentile upper bound is just the noise level under the null, not an upper confidence bound. Use it on models with a clearly
# positive SD (SUP at hour 48, prone, SBT); for hypoglycemia the profile bound is the tool, and coverage_sim() is the check.
# Draws from the m fits are pooled (equal weight), so between-imputation variability is in the percentile interval automatically.
boot_pool_sd <- function(fits, re = "prov_npi_shifted", nsim = 200, level = 0.95, seed = 42L, parallel = "no", ncpus = 1L) {
  t0 <- proc.time()[["elapsed"]]
  draws <- unlist(lapply(seq_along(fits), function(i) {
    b <- suppressWarnings(suppressMessages(lme4::bootMer(fits[[i]], FUN = function(f) attending_sd(f, re), nsim = nsim, seed = seed + i,
                                                         type = "parametric", use.u = FALSE, parallel = parallel, ncpus = ncpus)))
    as.numeric(b$t)
  }))
  n_fail <- sum(is.na(draws)); draws <- draws[!is.na(draws)]
  q <- stats::quantile(draws, c((1 - level) / 2, 1 - (1 - level) / 2), names = FALSE)
  list(sd_lower = q[1], sd_upper = q[2], n_draws = length(draws), n_fail = n_fail,
       valid = mean(vapply(fits, attending_sd, 0, re = re)) > BOUNDARY_TOL, secs = proc.time()[["elapsed"]] - t0)
}

# ---- 6. simulated coverage -----------------------------------------------------------------------------------------------------------------------------------------------
sim_attending_data <- function(k = 100, n_per = 30, sd = 0.4, beta0 = -0.5, beta_x = 0.3, seed = 1L, vary_n = TRUE) {
  set.seed(seed)
  n <- if (vary_n) pmax(2L, stats::rpois(k, n_per)) else rep(as.integer(n_per), k)
  id <- rep(seq_len(k), times = n); u <- stats::rnorm(k, 0, sd); x <- stats::rnorm(length(id))
  y <- stats::rbinom(length(id), 1, stats::plogis(beta0 + beta_x * x + u[id]))
  data.frame(prov_npi_shifted = factor(id), x = x, y = y, hospitalizations_joined_id = paste0("h", seq_along(id)), mdm_link_id = paste0("p", seq_along(id)))
}
fit_sim <- function(d) suppressWarnings(suppressMessages(glmer(y ~ x + (1 | prov_npi_shifted), data = d, family = binomial("logit"),
                                                                 control = glmerControl(optimizer = "bobyqa", optCtrl = list(maxfun = 2e5)))))
# Coverage of the 95% interval for the true SD and what the upper bound looks like, profile vs the notebook's Wald, for one design.
# For true_sd = 0 the useful number is mean_upper (and how often the upper bound is still 0): does the interval say how much variation the data cannot rule out.
# beta0 is the intercept on the logit scale: use qlogis(observed outcome rate) to mimic a rare-event model such as hypoglycemia.
coverage_sim <- function(true_sd = c(0, 0.15, 0.4), k = 100, n_per = 30, nrep = 100, level = 0.95, seed = 100L, beta0 = -0.5) {
  z <- stats::qnorm(1 - (1 - level) / 2)
  do.call(rbind, lapply(true_sd, function(s) {
    r <- do.call(rbind, lapply(seq_len(nrep), function(i) {
      fit <- fit_sim(sim_attending_data(k, n_per, s, beta0 = beta0, seed = seed + i)); p <- profile_sd_ci(fit, level = level); sd <- attending_sd(fit)
      data.frame(sd = sd, p_lo = p$lower, p_hi = p$upper, p_ok = p$ok, w_lo = max(sd - z * sd / sqrt(2 * k), 0), w_hi = sd + z * sd / sqrt(2 * k))
    }))
    ok <- r[r$p_ok, ]
    data.frame(true_sd = s, k = k, n_per = n_per, baseline_rate = stats::plogis(beta0), nrep = nrep, profile_failed = sum(!r$p_ok),
               cover_profile = mean(ok$p_lo <= s + 1e-8 & ok$p_hi >= s), cover_wald = mean(r$w_lo <= s + 1e-8 & r$w_hi >= s),
               mean_upper_profile = mean(ok$p_hi), mean_upper_wald = mean(r$w_hi), share_sd_at_zero = mean(r$sd <= BOUNDARY_TOL))
  }))
}

# ---- 7. one table per model ----------------------------------------------------------------------------------------------------------------------------------------------
# fit_lists: named list, each element a list of m glmer fits. Returns $summary (one row per model) and $per_fit (long, one row per fit).
pooling_check <- function(fit_lists, re = "prov_npi_shifted", level = 0.95, cache_dir = NULL, lapplyfun = lapply, profile = TRUE,
                          boot_nsim = 0L, boot_models = names(fit_lists), ...) {
  rows <- list(); per_all <- list()
  for (nm in names(fit_lists)) {
    fits <- fit_lists[[nm]]; m <- length(fits)
    sds <- vapply(fits, attending_sd, 0, re = re); ks <- vapply(fits, n_attendings, 0L, re = re)
    singular <- sum(vapply(fits, function(f) isTRUE(lme4::isSingular(f)), TRUE))
    w <- tryCatch(suppressWarnings(wald_pool_mor_icc(fits, re)), error = function(e) NULL)
    row <- data.frame(model = nm, m = m, attendings = ks[1], sd_mean = mean(sds), sd_min = min(sds), sd_max = max(sds),
                      sd_cv_across_fits = if (mean(sds) > 0) stats::sd(sds) / mean(sds) else NA_real_, singular_fits = singular,
                      mor_wald = w$mor %||% NA, mor_wald_lo = w$mor_ci_lower %||% NA, mor_wald_hi = w$mor_ci_upper %||% NA,
                      icc_wald = w$icc %||% NA, icc_wald_lo = w$icc_ci_lower %||% NA, icc_wald_hi = w$icc_ci_upper %||% NA, stringsAsFactors = FALSE)
    if (profile) {
      pp <- profile_pool_fits(fits, re, level, "sd", lapplyfun, cache_dir, nm, ...)
      per_all[[nm]] <- cbind(model = nm, pp$per_fit)
      row$profile_fits_ok <- pp$n_used; row$profile_secs_total <- sum(pp$per_fit$secs, na.rm = TRUE)
      if (!is.null(pp$pooled)) {
        good <- pp$per_fit[pp$per_fit$ok, ]
        a <- sd_triple_to_mor_icc(pp$pooled)
        row <- cbind(row, data.frame(mor_prof = a$mor, mor_prof_lo = a$mor_ci_lower, mor_prof_hi = a$mor_ci_upper,
                                     icc_prof = a$icc, icc_prof_lo = a$icc_ci_lower, icc_prof_hi = a$icc_ci_upper,
                                     mor_prof_hi_max_over_fits = sd_to_mor(pp$pooled$upper_max), upper_only = pp$pooled$upper_only,
                                     fits_at_boundary = pp$pooled$n_boundary, between_share_of_upper_var = pp$pooled$between_share,
                                     profile_asymmetry = mean(ifelse(good$sd > BOUNDARY_TOL & good$lower > BOUNDARY_TOL, (good$upper - good$sd) / (good$sd - good$lower), NA), na.rm = TRUE)))
        lg <- pool_sd_profile(good$sd, good$lower, good$upper, level, "log")
        if (isTRUE(lg$feasible)) {
          b <- sd_triple_to_mor_icc(lg)
          row$mor_proflog_lo <- b$mor_ci_lower; row$mor_proflog_hi <- b$mor_ci_upper
          row$scale_gap_mor <- max(abs(c(b$mor_ci_lower - a$mor_ci_lower, b$mor_ci_upper - a$mor_ci_upper)))
        } else { row$mor_proflog_lo <- NA; row$mor_proflog_hi <- NA; row$scale_gap_mor <- NA }
      }
    }
    if (boot_nsim > 0 && nm %in% boot_models) {
      bb <- boot_pool_sd(fits, re, boot_nsim, level)
      row$boot_valid <- bb$valid; row$boot_draws <- bb$n_draws; row$boot_secs <- bb$secs
      row$mor_boot_lo <- sd_to_mor(bb$sd_lower); row$mor_boot_hi <- sd_to_mor(bb$sd_upper)
      row$icc_boot_lo <- sd_to_icc(bb$sd_lower); row$icc_boot_hi <- sd_to_icc(bb$sd_upper)
    }
    rows[[nm]] <- row
  }
  all_cols <- unique(unlist(lapply(rows, names)))
  summary <- do.call(rbind, lapply(rows, function(r) { r[setdiff(all_cols, names(r))] <- NA; r[all_cols] }))
  rownames(summary) <- NULL
  list(summary = summary, per_fit = if (length(per_all)) do.call(rbind, per_all) else NULL)
}
`%||%` <- function(a, b) if (is.null(a)) b else a

# ---- 8. the integration point --------------------------------------------------------------------------------------------------------------------------------------------
# Same field names as the list summarize_model() returns, so a later notebook edit is: replace the Wald block with this call and keep the rest.
pooled_mor_icc_profile <- function(model_list, random_effect_var = "prov_npi_shifted", level = 0.95, scale = "sd", lapplyfun = lapply, cache_dir = NULL, tag = "model", ...) {
  pp <- profile_pool_fits(model_list, random_effect_var, level, scale, lapplyfun, cache_dir, tag, ...)
  if (is.null(pp$pooled) || !isTRUE(pp$pooled$feasible)) stop("No usable profile for ", tag, ": ", paste(unique(pp$per_fit$note[nzchar(pp$per_fit$note)]), collapse = "; "))
  c(sd_triple_to_mor_icc(pp$pooled), list(ci_method = "profile likelihood, Rubin-pooled", ci_scale = pp$pooled$scale, ci_upper_only = pp$pooled$upper_only,
                                         mor_ci_upper_max_over_fits = sd_to_mor(pp$pooled$upper_max), profiles_used = pp$n_used))
}
