# Tests for pool_variance_ci.R (plain Rscript + stopifnot, as in test_regression_helpers.R). Simulated data only; no patient data.
# Run: Rscript tests/test_pool_variance_ci.R
suppressPackageStartupMessages({library(jsonlite); library(lme4)})
args <- commandArgs(trailingOnly = FALSE)
here <- dirname(gsub("~+~", " ", sub("--file=", "", args[grep("--file=", args)]), fixed = TRUE))
if (length(here) == 0 || here == ".") here <- file.path(getwd(), "tests")
root <- normalizePath(file.path(here, ".."))
source(file.path(root, "R", "pool_variance_ci.R"))
n_pass <- 0
check <- function(cond, msg) { if (!isTRUE(cond)) stop("FAILED: ", msg, call. = FALSE); n_pass <<- n_pass + 1; invisible(TRUE) }
near <- function(a, b, tol = 1e-8) isTRUE(all(abs(a - b) <= tol))

# ---- Rubin's rules, by hand -----------------------------------------------------------------------------------------------------------------------------------------
r <- rubin_split(Q = c(1, 2, 3), se_lo = rep(sqrt(0.1), 3), se_hi = rep(sqrt(0.1), 3))
Tt <- 0.1 + (4 / 3) * 1; df <- 2 * (1 + 0.1 / ((4 / 3) * 1))^2
check(near(r$Q, 2) && near(r$B, 1) && near(r$hi, 2 + qt(0.975, df) * sqrt(Tt)) && near(r$lo, 2 - qt(0.975, df) * sqrt(Tt)), "Rubin: pooled estimate, between variance, total variance and t quantile")
check(is.infinite(rubin_df(0.1, 0, 5)) && near(rubin_df(0, 1, 5), 4), "df is Inf with no between variance, m - 1 with no within variance")

# ---- with one fit (or identical fits) the profile endpoints come back exactly -----------------------------------------------------------------------------------------------
for (sc in c("sd", "log")) {
  p <- pool_sd_profile(0.5, 0.4, 0.65, scale = sc)
  check(near(p$sd, 0.5) && near(p$sd_lower, 0.4) && near(p$sd_upper, 0.65), paste("m = 1 reproduces the profile endpoints on the", sc, "scale"))
  p3 <- pool_sd_profile(rep(0.5, 3), rep(0.4, 3), rep(0.65, 3), scale = sc)
  check(near(p3$sd_lower, 0.4) && near(p3$sd_upper, 0.65), paste("three identical fits reproduce the endpoints on the", sc, "scale"))
}
# between-fit spread widens both sides and never narrows
pb <- pool_sd_profile(c(0.45, 0.5, 0.55), c(0.35, 0.4, 0.45), c(0.6, 0.65, 0.7))
check(pb$sd_lower < 0.4 && pb$sd_upper > 0.65 && near(pb$sd, 0.5), "between-imputation spread widens the interval around the mean SD")

# ---- the boundary case (hypoglycemia): the pooled profile gives an upper bound ---------------------------------------------------------------------------
pz <- pool_sd_profile(c(0, 0, 0), c(0, 0, 0), c(0.20, 0.22, 0.18))
check(pz$upper_only && near(pz$sd, 0) && near(pz$sd_lower, 0) && near(pz$sd_upper, sqrt(mean(c(0.20, 0.22, 0.18)^2))), "boundary fits: lower 0, upper = root mean square of the profile upper bounds")
check(pz$sd_upper >= 0.18 && pz$sd_upper <= 0.22 && near(pz$upper_max, 0.22), "pooled upper lies within the per-fit range; the max is reported separately")
check(near(sd_to_mor(0), 1) && sd_to_mor(pz$sd_upper) > 1 && sd_to_icc(0) == 0, "MOR = 1 and ICC = 0 at SD 0; the upper bound maps to an MOR above 1")
check(isFALSE(pool_sd_profile(c(0, 0), c(0, 0), c(0.2, 0.2), scale = "log")$feasible), "log scale is refused when any fit is at the boundary")
check(pool_sd_profile(c(0, 0.3), c(0, 0.2), c(0.2, 0.45), scale = "auto")$scale == "sd", "auto falls back to the SD scale when one fit is at the boundary")
check(pool_sd_profile(c(0.3, 0.32), c(0.2, 0.21), c(0.45, 0.47), scale = "auto")$scale == "log", "auto uses the log scale when every fit is interior")

# ---- MOR and ICC are monotone in the SD, so endpoints transform ---------------------------------------------------------------------------------------------------------
s <- c(0.1, 0.5, 1.2)
check(all(diff(sd_to_mor(s)) > 0) && all(diff(sd_to_icc(s)) > 0), "MOR and ICC increase with the SD")
check(near(sd_to_mor(0.5), exp(sqrt(2 * 0.25) * 0.6745)), "MOR constant matches the notebook formula")

# ---- real glmer fits: the fast interval against lme4's full profile -------------------------------------------------------------------------------------------------------
d <- sim_attending_data(k = 60, n_per = 25, sd = 0.5, seed = 11)
f <- fit_sim(d)
pr <- profile_sd_ci(f)
fa <- fast_sd_ci(f)
check(pr$ok && pr$lower > 0 && pr$lower < pr$sd && pr$sd < pr$upper, "lme4 profile brackets the fitted SD for a clearly positive SD")
check(fa$ok && fa$agree && !fa$at_boundary, "fast interval: ok, agrees with the Laplace SD, not at the boundary")
check(abs(fa$lower - pr$lower) < 0.005 && abs(fa$upper - pr$upper) < 0.005, sprintf("fast interval matches lme4's profile to 0.005 (fast %.4f-%.4f, profile %.4f-%.4f)", fa$lower, fa$upper, pr$lower, pr$upper))
check(abs(fa$curve_min_sd - fa$sd) < 0.01, "the nAGQ = 0 curve minimum sits at the Laplace SD")
fa90 <- fast_sd_ci(f, level = 0.90)
check(fa90$lower > fa$lower && fa90$upper < fa$upper, "a 90% interval is inside the 95% interval")

# a sparse design (few rows per attending, like Time 0) still agrees closely
ds <- sim_attending_data(k = 80, n_per = 8, sd = 0.8, seed = 21)
fs <- fit_sim(ds); ps <- profile_sd_ci(fs); fss <- fast_sd_ci(fs)
check(ps$ok && fss$ok && abs(fss$lower - ps$lower) < 0.03 && abs(fss$upper - ps$upper) < 0.03, sprintf("sparse design: fast %.3f-%.3f vs profile %.3f-%.3f", fss$lower, fss$upper, ps$lower, ps$upper))

# singular fit (seed 2, SD exactly 0): lower 0 and a finite upper bound, in both methods
d0 <- sim_attending_data(k = 40, n_per = 8, sd = 0, seed = 2)
f0 <- fit_sim(d0)
check(attending_sd(f0) <= BOUNDARY_TOL, "the boundary test fit is singular")
p0 <- profile_sd_ci(f0); a0 <- fast_sd_ci(f0)
check(p0$ok && p0$lower == 0 && p0$upper > 0, "singular fit: lme4 profile gives lower 0 and a finite positive upper bound")
check(a0$ok && a0$at_boundary && a0$lower == 0 && is.finite(a0$upper) && a0$upper > 0 && abs(a0$upper - p0$upper) < 0.01,
      sprintf("singular fit: fast interval lower 0, upper %.4f vs profile %.4f", a0$upper, p0$upper))

# max_sd too small: ok = FALSE with a note, no error
fm <- fast_sd_ci(f, max_sd = 0.4)
check(!fm$ok && grepl("max_sd", fm$note), "an upper bound beyond max_sd returns ok = FALSE and says so")

# the agreement warning fires when the Laplace SD and the curve disagree (forced: a fit whose SD is moved by hand)
fx <- f; fx@theta <- fx@theta * 1.5
check(isFALSE(fast_sd_ci(fx)$agree) && grepl("agreement warning", fast_sd_ci(fx)$note), "the agreement warning fires on a forced mismatch")

# ---- pooling the fast intervals ------------------------------------------------------------------------------------------------------------------------------------------
p1 <- fast_pool_ci(list(f, f, f))
check(near(p1$sd_lower, fa$lower, 1e-6) && near(p1$sd_upper, fa$upper, 1e-6) && near(p1$sd, attending_sd(f), 1e-8), "identical fits pool to the single-fit interval")
check(near(p1$mor_ci_lower, sd_to_mor(fa$lower), 1e-8) && near(p1$icc_ci_upper, sd_to_icc(fa$upper), 1e-8) && p1$n_failed == 0 && p1$n_clamped == 0, "MOR / ICC bounds are the SD bounds transformed")
fits <- lapply(1:3, function(i) { dd <- d; set.seed(100 + i); dd$x <- dd$x + rnorm(nrow(dd), 0, 0.2); fit_sim(dd) })   # imputed-like fits
pp <- fast_pool_ci(fits)
check(pp$sd_lower < pp$sd && pp$sd < pp$sd_upper && near(pp$sd, mean(vapply(fits, attending_sd, 0))), "three imputed-like fits: the pooled SD is their mean and the interval brackets it")
check(nrow(pp$per_fit) == 3 && all(pp$per_fit$ok) && is.finite(pp$between_share), "per-fit table and between-imputation share")
pz0 <- fast_pool_ci(list(f0, f0, f0))
check(isTRUE(pz0$upper_only) && pz0$mor_ci_lower == 1 && pz0$mor_ci_upper > 1 && is.finite(pz0$mor_ci_upper) && pz0$icc_ci_lower == 0, "all fits singular: MOR interval 1.00 to a finite upper bound, flagged upper-only")
pmix <- fast_pool_ci(list(f0, fits[[1]]))
check(pmix$n_failed == 0 && pmix$n_boundary == 1 && near(pmix$sd, mean(c(0, attending_sd(fits[[1]])))) && pmix$sd_lower <= pmix$sd && pmix$sd <= pmix$sd_upper && is.finite(pmix$sd_upper),
      "a mixed singular / interior pair: pooled SD is the mean, the interval brackets it, one fit counted at the boundary")
pfail <- suppressMessages(fast_pool_ci(list(f, f), max_sd = 0.4))
check(pfail$n_failed == 2 && is.na(pfail$mor_ci_lower) && is.na(pfail$mor_ci_upper), "every interval failing gives NA bounds (never a value from another method)")
phalf <- suppressMessages(fast_pool_ci(list(f, f0), max_sd = 0.45))   # f (upper 0.53) fails, f0 (upper 0.40) does not
check(phalf$n_failed == 1 && near(phalf$sd, attending_sd(f0)), "one failed fit is dropped from the interval and counted")

# ---- the 11/12 ICC pooling (kept for comparison) ----------------------------------------------------------------------------------------------------------------------------
check(near(icc_logit_pooled(c(0.3, 0.3)), sd_to_icc(0.3)) && icc_logit_pooled(c(0, 0.3, 0.3)) == 0, "logit-pooled ICC: equal SDs give that ICC; one SD of 0 gives 0 (the bug the pooled-SD ICC fixes)")
check(abs(icc_logit_pooled(c(0.32, 0.33, 0.325)) - sd_to_icc(mean(c(0.32, 0.33, 0.325)))) < 1e-4, "with close SDs the two ICC poolings agree to the 4th decimal")

# ---- the supplement benchmark (interval_benchmark.R): lme4's profile in a child process that is killed on timeout -------------------------------------------------------------
old_wd <- setwd(root); source(file.path(root, "R", "interval_benchmark.R")); setwd(old_wd)
bf <- tempfile(fileext = ".csv")
bm <- NULL; old_wd <- setwd(root); invisible(capture.output(suppressMessages(bm <- run_interval_benchmark(list("toy" = fits), out_file = bf)))); setwd(old_wd)
check(file.exists(bf) && nrow(bm) == 1 && bm$profile_ok && bm$max_abs_diff_sd < 0.005 && !("wald" %in% tolower(names(bm))),
      sprintf("benchmark: lme4's profile from the child process agrees with the fast interval (max diff %.5f); no Wald column", bm$max_abs_diff_sd))
old_wd <- setwd(root); invisible(capture.output(suppressMessages(bt <- run_interval_benchmark(list("toy" = fits), out_file = bf, timeout_min = 1 / 60, child_pre = "Sys.sleep(10)")))); setwd(old_wd)
check(!bt$profile_ok && grepl("timed out", bt$note) && is.na(bt$profile_sd_lower), "benchmark: a slow profile is killed at the timeout and the row says so")

# ---- nothing of the dropped Wald or slow-profile machinery is left ----------------------------------------------------------------------------------------------------------
check(!any(c("wald_pool_mor_icc", "boot_pool_sd", "coverage_sim", "pooling_check", "profile_pool_fits", "make_profile_worker", "pooled_mor_icc_profile") %in% ls()),
      "the Wald, bootstrap and cached slow-profile helpers are gone (Nick and Casey, 11/17)")
cat(sprintf("test_pool_variance_ci.R: %d checks passed\n", n_pass))
