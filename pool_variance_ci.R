# Profile-likelihood (likelihood-ratio) intervals for the attending SD, and from it the MOR and ICC, pooled over the imputed datasets.
# Decided with Nick on 11/17 (plans/261116.md 1.2): every model and sensitivity uses fast_pool_ci(); the Wald interval is dropped. Sourced by vent_ebp_regressions.ipynb
# (summarize_model, cell 25) and by interval_benchmark.R.
#
#   fast_sd_ci()        one fit. glmer(..., nAGQ = 0, devFunOnly = TRUE) gives the deviance as a function of the attending SD alone (the fixed effects are re-solved
#                       at each SD inside lme4's PIRLS step). The interval is every SD whose deviance is within qchisq(level, 1) (3.84) of the minimum: one optimize()
#                       and one uniroot() per side; the lower bound is 0 when the deviance at SD 0 is inside the cutoff. Seconds per fit. The point SD stays the
#                       Laplace (nAGQ = 1) fit's; the two agreed to 0.0001-0.008 on three real models (11/16-11/17).
#   fast_pool_ci()      every fit of a model, then Rubin's rules on each side's half-width (pool_sd_profile, scale "sd"), then MOR and ICC (both monotone in the SD).
#   profile_sd_ci()     lme4's own confint(method = "profile") for one fit: the slow reference (311 min for one glucose fit), used only by the benchmark and the tests.
#   icc_logit_pooled()  the 11/12 ICC point (mean of logit ICC over the fits), reported next to the headline ICC for comparison (Casey 11/17).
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

# ---- 1. the fast likelihood-ratio interval for one fit (nAGQ = 0 deviance) ----------------------------------------------------------------------------------------------
# Returns sd (the Laplace fit's SD), curve_min_sd (where the nAGQ = 0 deviance is lowest), lower, upper, at_boundary (deviance at SD 0 inside the cutoff), ok,
# agree (curve minimum within max(0.01, 2% of the SD) of the Laplace SD and the SD inside [lower, upper]), secs, note. A failure is returned with ok = FALSE and a note,
# never an error and never a value from another method.
AGREE_ABS <- 0.01; AGREE_REL <- 0.02
fast_sd_ci <- function(fit, re = "prov_npi_shifted", level = 0.95, max_sd = 5) {
  t0 <- proc.time()[["elapsed"]]
  out <- list(sd = attending_sd(fit, re), curve_min_sd = NA_real_, lower = NA_real_, upper = NA_real_, at_boundary = NA, ok = FALSE, agree = NA,
              secs = NA_real_, note = "")
  done <- function(note) { out$note <- note; out$secs <- proc.time()[["elapsed"]] - t0; out }
  mf <- stats::model.frame(fit)
  if (nrow(mf) != stats::nobs(fit)) return(done(sprintf("model frame has %d rows, the fit %d", nrow(mf), stats::nobs(fit))))
  dfun <- tryCatch(suppressMessages(suppressWarnings(lme4::glmer(stats::formula(fit), data = mf, family = stats::family(fit), nAGQ = 0, devFunOnly = TRUE))),
                   error = function(e) e)
  if (inherits(dfun, "error")) return(done(paste("deviance function:", conditionMessage(dfun))))
  dev <- function(s) suppressWarnings(dfun(s))
  opt <- tryCatch(stats::optimize(dev, c(0, max_sd), tol = 1e-6), error = function(e) e)
  if (inherits(opt, "error")) return(done(paste("optimize:", conditionMessage(opt))))
  cut <- opt$objective + stats::qchisq(level, 1)
  d0 <- dev(0); dmax <- dev(max_sd)
  if (!is.finite(d0) || !is.finite(dmax)) return(done("deviance not finite at SD 0 or at max_sd"))
  if (dmax <= cut) return(done(sprintf("upper bound beyond max_sd = %g; raise max_sd", max_sd)))
  f <- function(s) dev(s) - cut
  hi <- tryCatch(stats::uniroot(f, c(opt$minimum, max_sd), tol = 1e-6)$root, error = function(e) NA_real_)
  at0 <- d0 <= cut
  lo <- if (at0) 0 else tryCatch(stats::uniroot(f, c(0, opt$minimum), tol = 1e-6)$root, error = function(e) NA_real_)
  out$curve_min_sd <- opt$minimum; out$lower <- lo; out$upper <- hi; out$at_boundary <- at0
  if (!is.finite(lo) || !is.finite(hi)) return(done("root finding failed on one side"))
  out$ok <- TRUE
  out$agree <- abs(opt$minimum - out$sd) <= max(AGREE_ABS, AGREE_REL * out$sd) && out$sd >= lo - 1e-8 && out$sd <= hi + 1e-8
  if (!out$agree) out$note <- sprintf("agreement warning: Laplace SD %.4f, nAGQ = 0 curve minimum %.4f, interval %.4f to %.4f", out$sd, opt$minimum, lo, hi)
  out$secs <- proc.time()[["elapsed"]] - t0
  out
}

# ---- 2. every fit of a model, pooled ------------------------------------------------------------------------------------------------------------------------------------
# Runs fast_sd_ci on each fit (sequentially: seconds each), drops failed fits (counted and printed), clamps each bound to include its own Laplace SD (the point and the
# curve come from two approximations; a clamp is counted), pools with pool_sd_profile(scale = "sd") and converts to MOR and ICC. If every fit fails, the bounds are NA.
fast_pool_ci <- function(fits, re = "prov_npi_shifted", level = 0.95, max_sd = 5, label = "model") {
  t0 <- proc.time()[["elapsed"]]
  res <- lapply(fits, fast_sd_ci, re = re, level = level, max_sd = max_sd)
  per <- data.frame(fit = seq_along(res), sd = vapply(res, `[[`, 0, "sd"), curve_min_sd = vapply(res, `[[`, 0, "curve_min_sd"),
                    lower = vapply(res, `[[`, 0, "lower"), upper = vapply(res, `[[`, 0, "upper"), at_boundary = vapply(res, function(r) isTRUE(r$at_boundary), TRUE),
                    ok = vapply(res, `[[`, TRUE, "ok"), agree = vapply(res, function(r) isTRUE(r$agree), TRUE), secs = vapply(res, `[[`, 0, "secs"),
                    note = vapply(res, `[[`, "", "note"), stringsAsFactors = FALSE)
  per$clamped <- per$ok & (per$lower > per$sd | per$upper < per$sd)
  for (i in which(!per$ok)) message(sprintf("%s: interval for imputed fit %d FAILED: %s", label, i, per$note[i]))
  for (i in which(per$ok & !per$agree)) message(sprintf("%s: imputed fit %d: %s", label, i, per$note[i]))
  na <- list(sd = NA_real_, sd_lower = NA_real_, sd_upper = NA_real_, mor_ci_lower = NA_real_, mor_ci_upper = NA_real_, icc_ci_lower = NA_real_, icc_ci_upper = NA_real_,
             upper_only = NA, n_boundary = sum(per$at_boundary), between_share = NA_real_, n_failed = sum(!per$ok), n_clamped = sum(per$clamped),
             n_disagree = sum(per$ok & !per$agree), secs = proc.time()[["elapsed"]] - t0, per_fit = per)
  good <- per[per$ok, , drop = FALSE]
  if (nrow(good) == 0) { message(sprintf("%s: EVERY interval failed; the interval is NA", label)); return(na) }
  lo <- pmin(good$lower, good$sd); hi <- pmax(good$upper, good$sd)
  p <- pool_sd_profile(good$sd, lo, hi, level = level, scale = "sd")
  modifyList(na, list(sd = p$sd, sd_lower = p$sd_lower, sd_upper = p$sd_upper,
                      mor_ci_lower = sd_to_mor(p$sd_lower), mor_ci_upper = sd_to_mor(p$sd_upper),
                      icc_ci_lower = sd_to_icc(p$sd_lower), icc_ci_upper = sd_to_icc(p$sd_upper),
                      upper_only = isTRUE(p$sd_lower <= BOUNDARY_TOL), between_share = p$between_share, secs = proc.time()[["elapsed"]] - t0))
}

# The 11/12 ICC point: logit ICC of each fit, averaged, back-transformed. An SD of 0 gives logit(0) = -Inf, so one singular fit makes it 0 (kept for comparison only).
icc_logit_pooled <- function(sd) stats::plogis(mean(stats::qlogis(sd_to_icc(sd))))

# ---- 3. lme4's full profile for one fit (the slow reference: benchmark and tests only) ------------------------------------------------------------------------------------------------------------------------------------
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

# ---- 4. Rubin's rules ---------------------------------------------------------------------------------------------------------------------------------------------------
# Small-sample degrees of freedom of Rubin's rules. B = 0 gives df = Inf (normal).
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

# ---- 5. simulated data for the tests ----------------------------------------------------------------------------------------------------------------------------------
sim_attending_data <- function(k = 100, n_per = 30, sd = 0.4, beta0 = -0.5, beta_x = 0.3, seed = 1L, vary_n = TRUE) {
  set.seed(seed)
  n <- if (vary_n) pmax(2L, stats::rpois(k, n_per)) else rep(as.integer(n_per), k)
  id <- rep(seq_len(k), times = n); u <- stats::rnorm(k, 0, sd); x <- stats::rnorm(length(id))
  y <- stats::rbinom(length(id), 1, stats::plogis(beta0 + beta_x * x + u[id]))
  data.frame(prov_npi_shifted = factor(id), x = x, y = y, hospitalizations_joined_id = paste0("h", seq_along(id)), mdm_link_id = paste0("p", seq_along(id)))
}
fit_sim <- function(d) suppressWarnings(suppressMessages(glmer(y ~ x + (1 | prov_npi_shifted), data = d, family = binomial("logit"),
                                                                 control = glmerControl(optimizer = "bobyqa", optCtrl = list(maxfun = 2e5)))))
