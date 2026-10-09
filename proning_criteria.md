> **Superseded.** Earlier window-based draft kept for history. The current design (event-triggered opportunities, fixed 24 h clock, as-of-trigger covariates) is in [proning_methods.md](proning_methods.md); see its section 9 ("Reconciliation"). Do not implement from this file.

# Vent EBP Provider-Attribution Criteria — Proning Credit

## Structure
Patient-dttm_window table, one row per patient per ~1-day (date is ambiguous with our timing setup - change to dttm window but effectively remains '1 day') segment (Window 1 = intubation+5hr → 7am next day; Window 2+ = 7am → 7am next day):
- `hospitalizations_joined_id`
- `window_start` (dttm)
- `window_end` (dttm)
- `provider_id`
- outcome/covariate columns (prone_credit, PF ratio, LTVV adherence, etc.)

## Window Boundaries

**Window 1 (Day 1):**
- Starts at `intubation_dttm + 5 hr` and ends at **7:00 am the next calendar day**.
- `intubation_dttm` = timestamp of first IMV record.
- `window_start = intubation_dttm + 5 hr`; `window_end = 07:00 on the next calendar day` (so Window 1 is usually shorter than 24 hours, and its length depends on intubation time).
- Ascertainment/eligibility within Day 1 begins ≥5 hours post-intubation, consistent with LTVV's rationale (time for vent settings to stabilize).


**Window 2+ (Day 2, Day 3, …):**
- Each window starts at **7:00 am** and ends at **7:00 am the next day** (fixed 24-hour segments).
- Window 2 starts at the `window_end` of Window 1 (7:00 am), Window 3 starts at the `window_end` of Window 2, and so on.

Example (intubated 2:00 pm Mon):

| Window | `window_start` | `window_end` |
|--------|----------------|--------------|
| 1 (Day 1) | Mon 7:00 pm (intubation + 5 hr) | Tue 7:00 am |
| 2 (Day 2) | Tue 7:00 am | Wed 7:00 am |
| 3 (Day 3) | Wed 7:00 am | Thu 7:00 am |

Edge case: if `intubation_dttm + 5 hr` falls after midnight but before 7:00 am, Window 1 ends at 7:00 am *that same* calendar day (the next 7:00 am after `window_start`).

## Covariates Follow the Same Windows
All covariates are aggregated over `[window_start, window_end)`, **not** the local calendar date. Every place the wrangler currently joins on `hospitalizations_joined_id` + `date` becomes a join on `hospitalizations_joined_id` + `window_start`/`window_end` (assign each timestamped record to the window containing its timestamp).
- Applies to: daily min/max FiO2 and PEEP, vent hours, PF ratio (daily minimum), pH, pCO2, SpO2 minimum, paralytics, SUP, SBT eligibility/delivery, hypoglycemia, hyperglycemia (time-weighted glucose), and any other daily flag or aggregate.
- Window 1 is shorter than 24 hours, so covariates for Day 1 only reflect data from `intubation_dttm + 5 hr` onward; data before `window_start` is excluded from every covariate.
- Time-weighted quantities (e.g. glucose TWA, vent hours) are computed over the window's actual length, not 24 hours.
- Static covariates (demographics, age, Elixhauser, height, etc.) are unchanged and are attached to every window row by `hospitalizations_joined_id`.
- Exception: proning eligibility/outcome is event-anchored (see Eligibility Trigger).


## Proning Episodes (separate table, merged in)
- Identify distinct proning episodes per patient: `episode_start` (dttm), `episode_end` (dttm).
- **Gap-based:** segment on gaps in proned time (a supine gap followed by reproning = new episode). Gap threshold is an open item (see Check with Nick).
- Clinical context: proning usually lasts 12–16 h+ and successors almost never undo it. Patients are turned supine for ~4 h (skin, tests), PF is rechecked, and they are re-proned if <150 (protocol). Patients who can't tolerate supine are re-proned within ~1 h.
- Merge `episode_start` onto the patient-dttm_window table by patient.

## Credit Rule
- **The initiating provider gets credit**, once per episode: the provider attributed at `episode_start` (the decision-maker).
- A window row gets `prone_credit = TRUE` if `window_start ≤ episode_start < window_end`.
- Credit goes only to that window/provider — even if the episode continues past `window_end` (episodes typically run ~16 hours and often span into the next window/shift).
- No re-crediting mid-episode: a later provider only gets credit if a *new* episode starts during their window. We must not see "proned at 7:01" and credit the new attending.
- Edge case (accepted as-is): an episode starting shortly before a window boundary (e.g., 6:30am, ~30 min before cutoff) still credits that window's provider in full. The next attending will likely get their own chance within 24 h.
- *Fallback (only if episode logic proves too complicated, per Nick):* credit whoever is on when the patient is proned, assuming random schedules give all attendings equal exposure to a strong predecessor.

## Eligibility Trigger (forward-looking)
Proning eligibility differs from other EBPs: once criteria are met we look **forward** for the action, instead of judging the whole window retroactively (a supine PF<150 at 11 pm must not imply the prior 23 h should have been proned).
- Trigger at time *t*: a **supine (non-proned)** PF < 150 with PEEP ≥ 5, FiO2 ≥ 0.6, and `ards_eligible`.
- Outcome: did a new prone episode start in `[t, t+24 h)`?
- A new supine PF < 150 after an episode ends (e.g., after the ~4 h rest) starts a new 24 h clock.
- Supine PFs: as-of join each timestamped PF pair (`pf_ratio_df`, wrangler cell 61) to the latest prior `position` record and keep `position_category = 'not_prone'`.
- Exception to "Covariates Follow the Same Windows": this eligibility/outcome is event-anchored, not window-aggregated.

## Check with Nick
- Gap threshold for a new episode vs. the same course (any gap at all = a new prone segment OR does it need to meet a time criteria to be considered a new prone segment?).