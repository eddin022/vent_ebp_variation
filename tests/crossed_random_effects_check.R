# Does `(1 | prov_npi_shifted) + (1 | hospitalizations_joined_id)` fit crossed random effects, and does the pipeline's
# MOR / ICC code recover known variances? Simulated data in which attendings change across a hospitalization's days
# (so the two factors are genuinely crossed, as in the daily models).
#   Rscript tests/crossed_random_effects_check.R
suppressPackageStartupMessages({library(lme4); library(dplyr)})
cat("lme4", as.character(packageVersion("lme4")), " Matrix", as.character(packageVersion("Matrix")), "\n")
set.seed(2026)
n_prov <- 40; n_hosp <- 1200; days <- 4
sd_prov <- 0.7; sd_hosp <- 1.0
prov_eff <- rnorm(n_prov, 0, sd_prov); hosp_eff <- rnorm(n_hosp, 0, sd_hosp)
d <- expand.grid(hosp = seq_len(n_hosp), day = seq_len(days))
d$prov <- sample(n_prov, nrow(d), TRUE)                 # a different attending can own each day
d$y <- rbinom(nrow(d), 1, plogis(-0.5 + prov_eff[d$prov] + hosp_eff[d$hosp]))
d$prov_npi_shifted <- paste0("N", d$prov); d$hospitalizations_joined_id <- paste0("H", d$hosp)

ctrl <- glmerControl(optimizer = "bobyqa", optCtrl = list(maxfun = 2e5))
f_cross  <- glmer(y ~ 1 + (1 | prov_npi_shifted) + (1 | hospitalizations_joined_id), d, binomial, control = ctrl)
d$hosp_in_prov <- interaction(d$prov_npi_shifted, d$hospitalizations_joined_id, drop = TRUE)
f_nested <- glmer(y ~ 1 + (1 | prov_npi_shifted) + (1 | hosp_in_prov), d, binomial, control = ctrl)   # what (1 | prov/hosp) expands to
f_prov   <- glmer(y ~ 1 + (1 | prov_npi_shifted), d, binomial, control = ctrl)

cat("\n-- Structure of the grouping factors --\n")
fl <- getME(f_cross, "flist")
cat("levels: attending", nlevels(fl$prov_npi_shifted), " hospitalization", nlevels(fl$hospitalizations_joined_id), "\n")
cat("is the hospitalization factor nested in attending? ", isNested(fl$hospitalizations_joined_id, fl$prov_npi_shifted),
    " (FALSE = crossed)\n", sep = "")
cat("hospitalizations seen by >1 attending: ", mean(rowSums(table(d$hospitalizations_joined_id, d$prov_npi_shifted) > 0) > 1), "\n", sep = "")

vc <- function(f) { v <- as.data.frame(VarCorr(f)); setNames(round(v$vcov, 3), v$grp) }
cat("\n-- Estimated variances (true: attending", round(sd_prov^2, 3), ", hospitalization", round(sd_hosp^2, 3), ") --\n")
cat("crossed  :"); print(vc(f_cross))
cat("nested   :"); print(vc(f_nested))
cat("attending only:"); print(vc(f_prov))

mor <- function(v) round(exp(sqrt(2 * v) * 0.6745), 2)
v_cross <- as.data.frame(VarCorr(f_cross)); v_prov <- v_cross$vcov[v_cross$grp == "prov_npi_shifted"]
v_hosp <- v_cross$vcov[v_cross$grp == "hospitalizations_joined_id"]
cat("\nMOR attending (crossed model):", mor(v_prov), " | attending-only model:", mor(as.data.frame(VarCorr(f_prov))$vcov[1]), "| truth:", mor(sd_prov^2), "\n")
cat("ICC attending: with hospitalization variance in the denominator", round(v_prov / (v_prov + v_hosp + pi^2 / 3), 3),
    " vs attending-only denominator", round(v_prov / (v_prov + pi^2 / 3), 3), "\n")

# The pipeline's own summarize_model picks the provider variance by name, so it must agree with the crossed fit
stopifnot(!isNested(fl$hospitalizations_joined_id, fl$prov_npi_shifted), abs(v_prov - sd_prov^2) < 0.25, abs(v_hosp - sd_hosp^2) < 0.4)
cat("\nOK: the formula is crossed, and the variance components are recovered.\n")
