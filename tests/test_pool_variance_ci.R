# Tests for pool_variance_ci.R (plain Rscript + stopifnot, as in test_regression_helpers.R). Simulated data only; no patient data.
# Run: Rscript tests/test_pool_variance_ci.R
suppressPackageStartupMessages({library(jsonlite); library(lme4)})
args <- commandArgs(trailingOnly = FALSE)
here <- dirname(gsub("~+~", " ", sub("--file=", "", args[grep("--file=", args)]), fixed = TRUE))
if (length(here) == 0 || here == ".") here <- file.path(getwd(), "tests")
root <- normalizePath(file.path(here, ".."))
source(file.path(root, "pool_variance_ci.R"))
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

# ---- the boundary case (hypoglycemia): Wald gives NaN, the pooled profile gives an upper bound ---------------------------------------------------------------------------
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

# ---- real glmer fits: profile, Wald copy vs the notebook's cell, singular fit ---------------------------------------------------------------------------------------------
d <- sim_attending_data(k = 60, n_per = 25, sd = 0.5, seed = 11)
f <- fit_sim(d)
pr <- profile_sd_ci(f)
check(pr$ok && pr$lower > 0 && pr$lower < pr$sd && pr$sd < pr$upper, "profile interval brackets the fitted SD for a clearly positive SD")
check(pr$lower < 0.5 && pr$upper > 0.5, "profile interval covers the true SD in this seed (sanity, not a coverage claim)")
# imputed-like fits: jitter the covariate, refit
fits <- lapply(1:3, function(i) { dd <- d; set.seed(100 + i); dd$x <- dd$x + rnorm(nrow(dd), 0, 0.2); fit_sim(dd) })
pp <- profile_pool_fits(fits, tag = "t")
check(pp$n_used == 3 && pp$pooled$sd_lower < pp$pooled$sd && pp$pooled$sd < pp$pooled$sd_upper, "profile_pool_fits over three fits")
a <- sd_triple_to_mor_icc(pp$pooled)
check(a$mor_ci_lower < a$mor && a$mor < a$mor_ci_upper && a$icc_ci_lower < a$icc && a$icc < a$icc_ci_upper, "MOR and ICC intervals bracket their points")

# the Wald copy equals the notebook's own cell 25
nb <- fromJSON(file.path(root, "vent_ebp_regressions.ipynb"), simplifyVector = FALSE)
src <- vapply(nb$cells, function(c) if (c$cell_type == "code") paste(unlist(c$source), collapse = "") else "", "")
cell25 <- src[grepl("summarize_model <- function(model_list, data, outcome, model_name", src, fixed = TRUE)][1]
env <- new.env(); suppressPackageStartupMessages(eval(parse(text = "library(dplyr)"), envir = env)); eval(parse(text = cell25), envir = env)
dd <- d; dd$y_out <- dd$y
nbres <- suppressWarnings(env$summarize_model(fits, dd, "y_out", "toy"))
wc <- suppressWarnings(wald_pool_mor_icc(fits))
check(all(vapply(names(wc), function(n) near(wc[[n]], nbres[[ sub("^mor$", "mor", n) ]]), TRUE)), "wald_pool_mor_icc reproduces summarize_model (MOR, ICC and their intervals)")

# singular fit: Wald is NaN, the profile still gives an upper bound
d0 <- sim_attending_data(k = 40, n_per = 8, sd = 0, seed = 2)   # seed 2 is a singular fit (SD exactly 0)
f0 <- fit_sim(d0)
check(attending_sd(f0) <= BOUNDARY_TOL, "the boundary test fit is singular")
if (TRUE) {
  w0 <- suppressWarnings(wald_pool_mor_icc(list(f0, f0, f0)))
  check(is.nan(w0$mor_ci_lower) || is.na(w0$mor_ci_lower) || is.nan(w0$mor_ci_upper), "singular fit: the Wald interval is not usable")
  p0 <- profile_sd_ci(f0)
  check(p0$ok && p0$lower == 0 && p0$upper > 0, "singular fit: profile gives lower 0 and a finite positive upper bound")
  m0 <- pooled_mor_icc_profile(list(f0, f0, f0), tag = "t0")
  check(m0$ci_upper_only && m0$mor_ci_lower == 1 && m0$mor_ci_upper > 1 && is.finite(m0$mor_ci_upper), "pooled_mor_icc_profile at the boundary: MOR 1.00, finite upper bound, flagged upper-only")
} else message("note: the SD = 0 simulated fit was not singular for this seed; boundary test skipped")

# the parallel worker must not carry the caller's fits (it once shipped 837 MiB with every task and hit future's 500 MiB limit)
wk <- make_profile_worker("prov_npi_shifted", 0.95, list())
check(!("fits" %in% ls(environment(wk))) && length(serialize(wk, NULL)) < 2e5, "the profile worker is small and holds no fits")
check(near(wk(fits[[1]])$sd, attending_sd(fits[[1]])) && wk(fits[[1]])$ok, "the profile worker returns the same profile as profile_sd_ci")
# profile cache: reused for the same fits, recomputed when the fits change
cd <- file.path(tempdir(), "pcache")
c1 <- profile_pool_fits(fits, tag = "cache", cache_dir = cd); c2 <- profile_pool_fits(fits, tag = "cache", cache_dir = cd)
check(identical(c1$per_fit$secs, c2$per_fit$secs) && length(list.files(cd)) == 1, "profile cache is reused for the same fits")
c3 <- profile_pool_fits(list(fits[[1]], fits[[2]], f0), tag = "cache", cache_dir = cd)
check(!identical(c3$per_fit$sd, c1$per_fit$sd), "profile cache is not reused when the fits change")

# ---- pooling_check and the integration list -------------------------------------------------------------------------------------------------------------------------------
chk <- pooling_check(list("Toy A" = fits, "Toy B" = list(fits[[1]])), boot_nsim = 0)
check(nrow(chk$summary) == 2 && all(c("mor_wald", "mor_prof", "mor_prof_lo", "mor_prof_hi", "scale_gap_mor", "profile_secs_total") %in% names(chk$summary)), "pooling_check summary columns")
check(!is.null(chk$per_fit) && nrow(chk$per_fit) == 4, "pooling_check per-fit table has one row per fit")
ip <- pooled_mor_icc_profile(fits, tag = "ip")
check(all(c("mor", "mor_ci_lower", "mor_ci_upper", "icc", "icc_ci_lower", "icc_ci_upper") %in% names(ip)), "integration list uses the field names of summarize_model")

# bootstrap and coverage run (tiny sizes: structure only)
bt <- boot_pool_sd(list(fits[[1]]), nsim = 8)
check(bt$valid && bt$n_draws + bt$n_fail == 8 && bt$sd_lower <= bt$sd_upper, "bootstrap returns an interval and counts the draws")
cv <- coverage_sim(true_sd = 0.3, k = 30, n_per = 15, nrep = 3)
check(nrow(cv) == 1 && all(c("cover_profile", "cover_wald", "mean_upper_profile") %in% names(cv)), "coverage_sim returns one row per true SD")
cat(sprintf("test_pool_variance_ci.R: %d checks passed\n", n_pass))
