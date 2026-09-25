# Questions for Nick

## Proning

1. **Prone episode gap threshold.** Currently no threshold: any supine (`not_prone`) position record between two prone records starts a new episode. Should a supine gap need a minimum duration (e.g. > 1 h, since patients who can't tolerate supine are re-proned within ~1 h) before it counts as a new episode? Affects `episode_start` and therefore who gets credit.

2. **No position record before an eligible hour.** Currently no trigger fires unless a `not_prone` position record exists before the hour (conservative). Should a patient with no position record yet be treated as supine and trigger? This could add many early triggers, since positioning is documented sparsely.

3. **Eligibility period.** Barker only counted proning opportunities in the first 72 h after intubation. Our design keeps triggering for the whole first vent episode (a patient with PF < 150 for 20 days generates many opportunities, and late-course proning is less clinically appropriate). Should triggers be capped at a maximum time after intubation (e.g. 72 h or 7 days)? The notebook has `PRONE_MAX_HOURS_POST_INTUBATION` (currently no cap).

4. **Proning after extubation (awake proning).** If a prone episode starts inside the 24 h window but after the patient was extubated, should the provider still get credit? Currently yes. The notebook prints how many credited triggers this affects.

5. **ARDS eligibility is hospitalization-level.** `ards_eligible` comes from the external classifier for the whole hospitalization, not the trigger time. Is that acceptable for trigger-level eligibility, or should ARDS be time-specific?

6. **How old can the "supine" position record be?** A trigger requires the latest earlier position record to be `not_prone`, regardless of its age (it could be days old). Do we want a maximum staleness (e.g. 24 h)?

7. **PaO2 outliers.** Should implausible PaO2 values be screened before computing PF (e.g. CLIF's outlier range for `po2_arterial`)? A spuriously low value creates a trigger. Also, the clock starts at the blood gas collection time rather than the result time; is that acceptable?

8. **Repeated opportunities per patient.** One patient can contribute several opportunities. The primary model has only a provider random intercept (as in Barker). Should we add a patient random effect, or keep first-opportunity-only and patient-random-effect models as sensitivity analyses? Table 1 trigger-level p-values ignore this clustering.

9. **Minimum opportunities per provider.** Set to 3 for now (Barker: 2 primary, 5 sensitivity). Confirm, and whether 5 should be the sensitivity threshold.

10. **Vasopressor equivalents.** Coefficients (norepinephrine 1, epinephrine 1, phenylephrine 0.1, dopamine 0.01, vasopressin 2.5 per U/min) are from memory of Kotani 2023 and need verifying; angiotensin II is excluded pending its coefficient. Also confirm the 12 h lookback for the latest infusion rate.

11. **SF ratio alongside PF ratio.** PF at the trigger is always observed (it defines the opportunity) and highly correlated with SF, which is missing for a large share of opportunities and therefore imputed. Should SF ratio stay in the model, or should the adjustment set use PF only?

12. **In-hospital mortality definition.** Table 1 uses the main wrangler's definition (death date on or before discharge date). Should discharge to hospice or `discharge_category` "Expired" also count?

13. **24 h ventilation requirement.** The starter cohort (inherited from the main wrangler) requires a first vent episode of at least 24 h, so patients extubated or dying earlier never appear. Barker had no such requirement. Keep it for the prone analysis?

14. **Re-proning after a protocolized supine rest.** Patients are turned supine for ~4 h, PF is rechecked, and they are re-proned per protocol. A re-prone inside the window after such a rest earns credit for the attending at the first qualifying blood gas after the rest, even though re-proning is protocol rather than a new decision. Related to question 1: should a supine interval shorter than some threshold (or a PF drawn within X hours of the last prone episode) not start a new opportunity?

15. **Small-cell suppression.** Table 1 and other outputs are written to `output_to_box`. Should counts below 10 be suppressed in those files, as the consortium's federated rule requires?

16. **Hospital covariate.** The hospital is the one where the blood gas happened (hourly table), not the encounter's first hospital. Confirm this is preferred for stitched encounters that span hospitals.

17. **Variance-component intervals for the manuscript.** The MOR and ICC intervals use the delta-method Wald approximation of the day-level notebook, and the provider AOR/rate intervals do not include uncertainty in the fixed effects. Is that acceptable for JAMA, or should we report profile-likelihood / bootstrap intervals for the provider SD (and MOR)?
