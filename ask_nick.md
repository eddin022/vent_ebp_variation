# Questions for Nick

## Proning

1. **Prone episode gap threshold.** Currently no threshold: any supine (`not_prone`) position record between two prone records starts a new episode. Should a supine gap need a minimum duration (e.g. > 1 h, since patients who can't tolerate supine are re-proned within ~1 h) before it counts as a new episode? Affects `episode_start` and therefore who gets credit.

2. **No position record before an eligible hour.** Currently no trigger fires unless a `not_prone` position record exists before the hour (conservative). Should a patient with no position record yet be treated as supine and trigger? This could add many early triggers, since positioning is documented sparsely.

3. **PaO2 collect vs result.** The clock starts at the blood gas collection time rather than the result time; is that acceptable?

4. ~~**Minimum opportunities per provider.**~~ **Resolved:** currently 10 (raised from 3, then 20/25, then lowered to 10; Barker used 2 primary, 5 sensitivity). The "providers with >= X opportunities" sensitivity threshold was correspondingly raised from 5 to 50, since 5 is below the primary filter and would otherwise be a no-op (it subsets data the primary filter has already restricted to >=10). Open sub-question: the primary filter runs *before* MICE imputation, so testing a *looser* threshold (below 10) as a sensitivity analysis isn't a simple constant change — it would need the filter moved to after imputation, which was built and then deliberately reverted earlier in this project. Ask before re-adding it if a lower-bound sensitivity check is wanted.

5. **SF ratio alongside PF ratio.** Should SF ratio stay in the model, or should the adjustment set use PF only?

6. **24 h ventilation requirement.** The starter cohort (inherited from the main wrangler) requires a first vent episode of at least 24 h, so patients extubated or dying earlier never appear. Barker had no such requirement. Keep it for the prone analysis?

7. **Re-proning after a protocolized supine rest.** Patients are turned supine for ~4 h, PF is rechecked, and they are re-proned per protocol. A re-prone inside the window after such a rest earns credit for the attending at the first qualifying blood gas after the rest, even though re-proning is protocol rather than a new decision. Related to question 1: should a supine interval shorter than some threshold (or a PF drawn within X hours of the last prone episode) not start a new opportunity?

8. **Hospital covariate.** The hospital is the one where the blood gas happened (hourly table), not the encounter's first hospital. Confirm this is preferred for stitched encounters that span hospitals.

9. **Second confirmatory measurement (sustained hypoxemia).** Barker required two qualifying PF/FiO2/PEEP measurements — one 0–36 h and one 36–72 h after intubation — before counting a patient as eligible, unless proned within 24 h of the first ("nonsustained" pathway). We currently trigger on a single qualifying blood gas, with no confirmation and no 72 h cap (question 6 covers the cap). Should we require a second confirmatory measurement, either as the primary trigger definition or as a sensitivity analysis alongside the current single-measurement design?

10. **Credit for a second attending.** Barker counts a placement made by a *different* attending inside the eligibility window for that second attending (15% of non-proned patients had one; 1 was proned). We credit only the attending at the trigger hour and never reassign within the 24 h window; the incoming attending is judged only on their own later opportunity. Keep this, or add Barker-style second-attending credit as a sensitivity analysis?
