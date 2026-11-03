# Refit the saved hypoglycemia-avoidance dataset and print what depends on the lme4 version / optimizer, so a change in the
# attending variance (MOR 1.077 on 10/13 vs about 1.02 after) can be traced to the package or to the data.
#
# Run once in each R environment you want to compare (e.g. the old and the new lme4 / Matrix), then diff the printed blocks:
#   Rscript compare_lme4_fits.R intermediate_outputs/hypo_data_for_refit.rds
# The RDS is written by the hypoglycemia section of vent_ebp_regressions.ipynb.
suppressPackageStartupMessages(library(lme4))
args <- commandArgs(trailingOnly = TRUE)
path <- if (length(args) >= 1) args[1] else file.path("intermediate_outputs", "hypo_data_for_refit.rds")
obj <- readRDS(path)
d <- obj$data[[1]]                                   # first imputed dataset
form <- as.formula(paste(obj$outcome, "~", paste(obj$formula_vars, collapse = " + "), "+ (1 |", obj$random_effect, ")"))
cat("lme4", as.character(packageVersion("lme4")), "| Matrix", as.character(packageVersion("Matrix")), "|", R.version.string, "\n")
cat("rows", nrow(d), "| providers", length(unique(d[[obj$random_effect]])), "| outcome TRUE", round(mean(as.logical(d[[obj$outcome]])), 4), "\n\n")

mor <- function(v) exp(sqrt(2 * v) * 0.6745)
report <- function(label, fit) {
  v <- as.data.frame(VarCorr(fit))$vcov[1]
  msgs <- fit@optinfo$conv$lme4$messages
  cat(sprintf("%-34s var %.5f  MOR %.3f  singular %-5s  messages %d  logLik %.3f\n", label, v, mor(v),
              isSingular(fit), length(msgs), as.numeric(logLik(fit))))
  if (length(msgs)) cat("   ", paste(msgs, collapse = " | "), "\n")
  invisible(fit)
}
fit_with <- function(control, ...) glmer(form, data = d, family = binomial("logit"), control = control, ...)

f1 <- report("bobyqa (pipeline default)", fit_with(glmerControl(optimizer = "bobyqa", optCtrl = list(maxfun = 2e6))))
ss <- getME(f1, c("theta", "fixef"))
f2 <- report("bobyqa restarted (pipeline step 2)", update(f1, start = ss, control = glmerControl(optimizer = "bobyqa", optCtrl = list(maxfun = 2e7))))
f3 <- report("nloptwrap (lme4 default optimizer)", fit_with(glmerControl()))
f4 <- report("bobyqa, nAGQ = 0 (fast, approximate)", fit_with(glmerControl(optimizer = "bobyqa", optCtrl = list(maxfun = 2e6)), nAGQ = 0))
cat("\nThe pipeline keeps the restarted fit only when it has fewer convergence messages than the first. If the lines above\n",
    "disagree on the variance, the attending effect is near the boundary and the MOR depends on the optimizer path, not only\n",
    "on the package version.\n", sep = "")
