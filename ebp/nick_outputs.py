"""The files Casey sends to Nick: one folder (`output_to_box/for_nick/`), every count file self-describing, plus a generated manifest (`FOR_NICK.txt`).

Why: after the first real run Nick needs the attrition counts (where hospitalizations / rows are lost, how often each rule fires, the before/after attending table) to decide
the open questions on the methods (Casey's question list for Nick). Each count table carries a `meaning` column (plain English, one row per step) so the CSV can be read without this repository, and
`FOR_NICK.txt` says which question each file answers, which notebook cell wrote it, and which file holds real attending IDs.

Small-cell rule: every file here shows counts of 1 to 9 as '<10' (ebp_diagnostics._count) EXCEPT `base_rule_attending_before_after.csv`, which holds real attending IDs and exact counts
because Nick asked for it (11/11, Q16; the manifest says so in capitals), and the two attending-count files written by the R notebook (exact numbers of attendings, no identifiers). Used by the wrangler (cells that write the counts) and the regression notebook (attending counts via the R twin).
"""
import datetime as _dt
import os

FOLDER = 'for_nick'
MANIFEST = 'FOR_NICK.txt'
REAL_IDS_FILE = 'base_rule_attending_before_after.csv'

# ---------------------------------------------------------------------------------------------------------------- meanings (one per step)
PRONE_FLOW = {
    'hourly_imv_rows': 'Rows in the hourly respiratory table on invasive ventilation (device_category = imv) for the cohort.',
    'hourly_rows_with_fio2': 'Of those, hourly rows with a FiO2 value (after the forward fill). Compare with the row above to see how much is blank.',
    'hourly_rows_with_peep': 'Of those, hourly rows with a PEEP value (after the forward fill).',
    'gases_po2_inside_vent_episode_1': 'Arterial PaO2 results drawn between intubation and the end of ventilator episode 1.',
    'gases_paired_with_vent_hour': 'Of those, gases that could be paired with an hourly ventilator row (the draw hour, else the nearest row within 2 h that has a FiO2).',
    'gases_fallback_hour_used_draw_hour_blank': 'Of the paired gases, how many used the nearest row within 2 h because the draw hour had no FiO2 (the Q20 fallback).',
    'gases_inside_vent_episode_1': 'Paired gases inside ventilator episode 1.',
    'gases_no_fio2_within_2h_dropped': 'Gases drawn in episode 1 but DROPPED because no FiO2 was found within 2 h (the rule that used to drop them silently).',
    'gases_before_ecmo_trach': 'Gases remaining after removing those at or after the first ECMO or tracheostomy record.',
    'gases_meet_physiology': 'Gases with PaO2:FiO2 <= 150, FiO2 >= 0.6 and PEEP >= 5 (draw hour or the 2 h before), any position.',
    'gases_no_earlier_position_record': 'Gases with no earlier position record at all (treated as supine unless the first documented position is prone, rule of 11/09).',
    'gases_meet_physiology_no_earlier_position_record': 'Of the physiology gases, how many have no earlier position record.',
    'prone_episodes': 'Prone episodes built from the position table (held until the next not_prone record, at most 24 h after the last prone record; a supine stretch under 1 h merges).',
    'prone_episodes_arrived_prone': 'Episodes of patients whose very first position record is prone (arrived prone; never counted as a start).',
    'hosp_with_physiology_gas': 'Hospitalizations with at least one physiology gas after intubation (the denominator of the Barker gate).',
    'hosp_entry_sustained': 'Passed the gate as sustained hypoxemia: a physiology gas 0-36 h and another 36-72 h after intubation.',
    'hosp_entry_nonsustained_only': 'Passed only as nonsustained: one physiology gas 0-72 h with the patient proned within 24 h (not also sustained).',
    'hosp_entry_pass': 'Passed the Barker gate (sustained or nonsustained): these get a Time 0 row.',
    'hosp_procedural_flag_among_entry': 'Q22: of those passing, how many had a procedural-location stay in the 48 h before the first gas. FLAGGED ONLY, NOT excluded (this is how many the old exclusion would have removed).',
    'hosp_gate_failed': 'Had a physiology gas but did not pass the gate (neither sustained nor nonsustained).',
    'hosp_entry_pass_in_shift_table': 'Gate passers that are also in the shift table (attending base rule, ECMO, trach, age and hospital exclusions applied).',
    'time0_rows': 'Time 0 rows built (one per gate passer).',
    'time0_credited': 'Time 0 rows where the patient was proned in the window (credit).',
    'time0_credited_to_other_attending': 'Time 0 rows credited to a DIFFERENT attending than the one at the criteria-met gas (that attending owns the row and the credit).',
    'time0_arrived_prone': 'Time 0 rows of patients who arrived prone.',
    'time0_credited_proned_before_criteria': 'Nick 11/24: credited Time 0 rows whose first prone episode started BEFORE the criteria-met gas (the patient was proned before the criteria were met).',
    'time0_credited_proned_before_criteria_owned_by_a1': 'Of those, rows owned by the attending at the criteria-met gas (A1).',
    'time0_credited_proned_before_criteria_owned_by_other': 'Of those, rows owned by a different attending (the one at the first prone start).',
    'time0_credited_proned_before_criteria_arrived_or_carried_prone': 'Of those, rows of patients who arrived prone or were already prone at intubation (they stay with A1 by rule).',
    'hosp_late_onset_entry': 'Hospitalizations that missed the Time 0 gate but have two physiology gases 12-48 h apart: they enter the shift phase at the second gas.',
    'shift_rows': 'Shift-phase rows built (every shift in which the patient "should be proned" and has an opportunity, plus inherited-only shifts).',
    'shift_rows_opportunity': 'Shift rows that are an opportunity in the primary analysis (a prone start while due, or >= 4 h due and supine).',
    'shift_rows_credit': 'Shift rows credited (a prone episode started in the shift while the patient was due).',
    'shift_t48_opportunity_rows': 'Sensitivity, 48 h timeout (Nick 11/13): shift rows that are an opportunity when the state also turns OFF after 48 h with no gas meeting the physiology.',
    'shift_t48_credited_rows': 'Sensitivity, 48 h timeout: of those, credited shift rows.',
    'shift_t48_rows_provider_differs': 'Sensitivity, 48 h timeout: opportunity rows whose attending would differ from the primary row\'s (the variant reuses the primary attending; should be near 0).',
    'shift_t48_rows_first_in_state_hour_differs': 'Sensitivity, 48 h timeout: opportunity rows whose first in-state hour (the covariate anchor) differs from the primary row\'s (should be near 0).',
    'shift_lowfio2_opportunity_rows': 'Sensitivity, low FiO2 (Nick 11/13): shift rows that are an opportunity when the state also ends at the first supine hour with FiO2 < 0.6.',
    'shift_lowfio2_credited_rows': 'Sensitivity, low FiO2: of those, credited shift rows.',
    'shift_lowfio2_rows_provider_differs': 'Sensitivity, low FiO2: opportunity rows whose attending would differ from the primary row\'s (should be near 0).',
    'shift_lowfio2_rows_first_in_state_hour_differs': 'Sensitivity, low FiO2: opportunity rows whose first in-state hour differs from the primary row\'s (should be near 0).',
    'shift_t48_rows_covariates_at_own_anchor': 'Sensitivity, 48 h timeout: variant rows whose covariates are now measured at their own first in-state hour because it differs from the primary row\'s (11/24 fix).',
    'shift_lowfio2_rows_covariates_at_own_anchor': 'Sensitivity, low FiO2: variant rows whose covariates are now measured at their own first in-state hour (11/24 fix).',
    'shift_rows_inherited_only': 'Shift rows that are NOT an opportunity in the primary analysis because the hours are inherited from an earlier prone start (the sensitivity credits them).',
    'prone_rows_before_attending_filter': 'Time 0 + shift rows before the attending base rule (>= 25 first-shift encounters) is applied to the credited/attributed attending.',
    'time0_rows_dropped_credited_attending_not_valid': 'Q26: Time 0 rows DROPPED because the attending who owns the credit fails the base rule (count requested by Nick).',
    'time0_rows_dropped_attending_missing': 'Time 0 rows dropped because no attending is recorded at that hour.',
    'shift_rows_dropped_attending_not_valid_or_missing': 'Shift rows dropped because the attending fails the base rule or is missing.',
    'time0_rows_a1_owner_sample': 'Criteria-met-owner sensitivity (Nick 11/24): Time 0 rows whose criteria-met attending (A1) passes the base rule; A1 owns each row and its credit.',
    'time0_rows_valid_only_under_a1_owner': 'Time 0 rows in the criteria-met-owner sample but NOT in the primary (the attending at the first prone start fails the base rule; part of the Q26 drop).',
    'time0_rows_valid_only_under_primary_owner': 'Time 0 rows in the primary but NOT in the criteria-met-owner sample (A1 fails the base rule or is missing).',
    'prone_rows_without_a_shift_row': 'Rows whose own shift has no row in the shift table (11/20 review: 157). The rows below say why. Since plan 261214 A, Time 0 rows of the shift-attending, missing-attending and before-ICU reasons are moved to the next shift row (time0_rows_moved_to_the_next_shift_row); the rest are dropped.',
    'prone_rows_without_a_shift_row_time0_trach_shift_or_later': 'Of those, Time 0 rows whose shift is at or after the shift holding the first tracheostomy record (that shift is excluded).',
    'prone_rows_without_a_shift_row_time0_ecmo_shift_or_later': 'Of those, Time 0 rows whose shift is at or after the shift holding the first ECMO record (excluded).',
    'prone_rows_without_a_shift_row_time0_no_icu_imv_hour_in_shift': 'Of those, Time 0 rows whose shift has no ICU IMV hour, so the ICU-only shift table never had it (e.g. a gas drawn just before ICU arrival, paired with an ICU vent hour of the next shift within the 2 h window; plan 261125 A3).',
    'prone_rows_without_a_shift_row_time0_age_under_18': 'Of those, Time 0 rows whose shift was removed by the age >= 18 exclusion.',
    'prone_rows_without_a_shift_row_time0_hospital_unmapped_or_deleted': 'Of those, Time 0 rows whose shift was removed because its hospital is unmapped or mapped to delete.',
    'prone_rows_without_a_shift_row_time0_no_attending': 'Of those, Time 0 rows whose shift was removed because no attending (prov_npi_shifted) is recorded at its first IMV hour.',
    'time0_rows_moved_to_the_next_shift_row': 'Casey 12/01 (keep the 42 rows): Time 0 rows with no shift row because of the shift attending, a missing attending or a gas before the ICU hours, MOVED to the hospitalization\'s next shift row (as the SUP hour-48 rows) and kept in the models.',
    'time0_rows_not_moved_next_shift_taken': 'Of the Time 0 rows that could move, rows NOT moved because the next shift row already holds a prone row (dropped).',
    'time0_rows_not_moved_no_later_shift': 'Of the Time 0 rows that could move, rows NOT moved because the hospitalization has no later shift row (dropped).',
    'time0_rows_moved_more_than_one_day_ahead': 'Of the moved Time 0 rows, rows whose next shift row starts more than one day after the Time 0 shift (the shifts in between had no row either); the ICU type and LAPS2 come from that later shift.',
    'prone_rows_without_a_shift_row_time0_shift_attending_fails_base_rule': 'Of those, Time 0 rows whose shift has ICU IMV hours but its attending at the first IMV hour fails the base rule (>= 25 first-shift encounters) or is missing, so the shift table never kept it; the row itself belongs to a valid attending (plan 261214 A).',
    'prone_rows_without_a_shift_row_time0_other_shift_missing': 'Of those, Time 0 rows whose shift is missing for none of the reasons above. Should be 0.',
    'prone_rows_without_a_shift_row_shift_trach_shift_or_later': 'Of those, shift rows whose shift is at or after the shift holding the first tracheostomy record (that shift is excluded).',
    'prone_rows_without_a_shift_row_shift_ecmo_shift_or_later': 'Of those, shift rows whose shift is at or after the shift holding the first ECMO record (excluded).',
    'prone_rows_without_a_shift_row_shift_no_icu_imv_hour_in_shift': 'Of those, shift rows whose shift has no ICU IMV hour, so the ICU-only shift table never had it (e.g. a gas drawn just before ICU arrival, paired with an ICU vent hour of the next shift within the 2 h window; plan 261125 A3).',
    'prone_rows_without_a_shift_row_shift_age_under_18': 'Of those, shift rows whose shift was removed by the age >= 18 exclusion.',
    'prone_rows_without_a_shift_row_shift_hospital_unmapped_or_deleted': 'Of those, shift rows whose shift was removed because its hospital is unmapped or mapped to delete.',
    'prone_rows_without_a_shift_row_shift_no_attending': 'Of those, shift rows whose shift was removed because no attending (prov_npi_shifted) is recorded at its first IMV hour.',
    'prone_rows_without_a_shift_row_shift_shift_attending_fails_base_rule': 'Of those, shift rows whose shift has ICU IMV hours but its attending at the first IMV hour fails the base rule (>= 25 first-shift encounters) or is missing, so the shift table never kept it; the row itself belongs to a valid attending (plan 261214 A).',
    'prone_rows_without_a_shift_row_shift_other_shift_missing': 'Of those, shift rows whose shift is missing for none of the reasons above. Should be 0.',
    'time0_rows_without_a_shift_row_credited': 'Of the Time 0 rows without a shift row, credited ones.',
    'prone_rows_hospital_taken_from_shift_row': 'Opportunity rows whose gas / first in-state hour had no mapped hospital: the hospital is taken from the shift row (the admission) instead of imputed (11/20 review: 506).',
    'model_rows': 'Prone opportunity rows (Time 0 + shift), ALL admission years and before the regression notebook\'s exclusions; the model itself keeps 2014 on (see opportunity_rows_admit_2014_on).',
    'model_rows_credited': 'Of the opportunity rows (all years), credited rows (the outcome = 1).',
    'model_rows_time0': 'Opportunity rows (all years) that are Time 0 rows.',
    'model_rows_shift': 'Opportunity rows (all years) that are shift rows.',
    'model_hospitalizations': 'Distinct hospitalizations with a prone opportunity row (all years).',
    'opportunity_rows_admit_2014_on': 'Opportunity rows from admissions in 2014 or later: the rows the Prone model starts from (before the regression notebook drops rows missing an attending).',
    'opportunity_rows_admit_2014_on_credited': 'Of those (2014 on), credited rows.',
    'opportunity_rows_admit_2014_on_time0': 'Of those (2014 on), Time 0 rows: the Prone: Initial model (the primary prone model, Nick 11/24; Barker replication).',
    'opportunity_rows_admit_2014_on_shift': 'Of those (2014 on), shift rows: the Prone: Subsequent model. Prone: All = both.',
    'a1_owner_time0_rows_admit_2014_on': 'Criteria-met-owner sensitivity, 2014 on: its Time 0 rows (compare with opportunity_rows_admit_2014_on_time0).',
    'a1_owner_time0_rows_admit_2014_on_credited': 'Of those, credited rows (the credit is unchanged; only the owner changes).',
    'time0_rows_arrived_ventilated_transfer': 'Nick 11/13: Time 0 rows (all years) of transfers admitted already ventilated (outside-hospital or facility admission, first IMV record at most 2 h after admission).',
    'opportunity_rows_arrived_ventilated_transfer': 'Opportunity rows (Time 0 + shift, all years) of such transfers: the rows the no-transfer sensitivity removes.',
    'opportunity_rows_admit_2014_on_time0_arrived_ventilated_transfer': 'Time 0 rows from 2014 on that are such transfers.',
}
PRONE_PREFIX = {'cov_missing_': 'Model rows missing this covariate before imputation (the prone sample is imputed on its own): '}

SBT_FLOW = {
    'shifts_considered': 'Shifts examined (every shift with ventilation in the shift table).',
    'rows': 'Shifts that get an SBT row: (screen 1 passed AND a trial in chance 1) OR screen 2 passed.',
    'screen1_true': 'Rows where screen 1 (the 6 h before 07:00 plus the readings at 07:00) was passed.',
    'screen2_only_rows': 'Rows that exist only because screen 2 (a passing IMV record in 07:00-13:00) was passed.',
    'trial_chance1_without_limits': 'Rows with an SBT trial in chance 1 (07:00-13:00): PS/CPAP or T-piece with no paralytic in the prior 2 h, or an extubation (PS <= 8 / PEEP <= 8 limits OFF).',
    'trial_chance2_only_without_limits': 'Rows with a trial only in chance 2 (13:00-19:00).',
    'extubated_in_chances': 'Rows where an extubation in either chance counted as the trial.',
    'credit_from_extubation_only': 'Rows credited ONLY by an extubation (no charted PS/CPAP/T-piece trial).',
    'performed_with_limits': 'Rows performed if the PS <= 8 / PEEP <= 8 limits were applied (the sensitivity).',
    'performed_without_limits': 'Rows performed without the limits (the primary definition).',
    'flip_if_limits_dropped': 'Rows that are credited without the limits but would NOT be with them.',
    'performed_primary': 'Rows credited in the primary model (sbt_performed).',
    'credited_with_ps_at_screen': 'Q29: credited rows where the patient was ALREADY on PS/CPAP at the screen (a patient resting on pressure support; no switch applied, count requested by Nick).',
    'comfort_or_death_extubations_excluded': 'Q: shifts REMOVED because the extubation was followed by comfort care (code status or hospice within 48 h) or death within 12 h.',
    'limits_applied_in_primary': '0 = the PS/PEEP limits are OFF in the primary model; 1 = ON.',
    'model_sample_rows': 'SBT rows left after the trach, ECMO, age, hospital and attending exclusions: the rows the SBT model starts from (the counts above are before those exclusions).',
    'model_sample_credited': 'Of the model-sample rows, credited (sbt_performed).',
    'model_sample_credited_with_ps_at_screen': 'Q29 on the model sample: credited rows where the patient was already on PS/CPAP at the screen (after the non-PS rule, these had >= 1 h of non-PS time earlier in the window).',
    'non_ps_rule_shifts_removed': 'Shifts REMOVED by the non-PS rule (Nick 11/13): under 1 h of IMV on a mode other than PS/CPAP in the screen window (01:00-07:00), so the whole shift has no SBT row (not counted in `rows`).',
    'non_ps_rule_removed_credited_under_old_rule': 'Of the removed shifts, how many were credited under the old rule (mostly a patient resting on pressure support).',
    'non_ps_rule_removed_with_extubation': 'Of the removed shifts, those with an extubation in 07:00-19:00 (weaned on PS/CPAP overnight and extubated): removed too under the whole-shift rule, a consequence to know.',
    'non_ps_rule_removed_window_fully_charted': 'Of the removed shifts, those whose screen window was fully charted (PS/CPAP throughout, or under 1 h of other modes).',
    'non_ps_rule_removed_window_partly_uncharted': 'Of the removed shifts, those whose screen window had uncharted time (records more than 4 h apart) and no non-PS hour; removed although not charted as PS the whole window.',
    'nonps4_sensitivity_rows': 'Sensitivity (Nick 11/24): model-sample rows with at least 4 of the 6 screen hours (01:00-07:00) charted on a non-PS mode.',
    'nonps4_rows_removed': 'Model-sample rows the 4-of-6 sensitivity removes (1 to under 4 h of non-PS time).',
    'nonps4_rows_removed_credited': 'Of those, credited rows.',
    'nonps4_rows_removed_window_under_4h_charted': 'Of those, rows whose screen window had under 4 charted hours in total (they cannot pass the 4 h rule whatever the mode).',
}

SUP_FLOW = {
    'hosp_on_imv_at_hour_48': 'Hospitalizations still on IMV at hour 48 after intubation: one SUP row each (the SUP by hour 48 models, supplement since 11/25).',
    'rows_credited_under_old_rule_not_under_dose_rule': 'SUP rows credited under the 11/12 rule (a missing dose counted as given) that are NOT credited now that a dose > 0 is required (Nick 11/13).',
    'hosp_with_a_given_dose_before_hour_48_credit': 'Of those, a GIVEN stress-ulcer dose after intubation and before hour 48 (credit to the provider at the dose hour).',
    'hosp_without_a_given_dose_ding': 'Of those, no given dose (ding to the provider at hour 48).',
    'hosp_without_intubation_time_excluded': 'Cohort hospitalizations with no raw IMV record in the respiratory table (no intubation time), so no SUP row can be built; excluded.',
    'hosp_not_on_imv_at_hour_48_excluded': 'Ventilated hospitalizations that left IMV before hour 48 (no SUP row).',
    'hosp_with_only_pre_intubation_doses': 'Hospitalizations whose only doses were before intubation (they count as no dose).',
    'reconcile_vs_vent_episode_duration_48h_hosp': 'Cross-check, NOT a count of hospitalizations: the absolute difference between the first row and the number of hospitalizations whose ventilator episode lasted >= 48 h by duration (two definitions of on IMV at hour 48; near 0 expected).',
    'rows_dropped_attending_not_valid_or_missing': 'SUP rows dropped because the attributed provider fails the base rule or is missing.',
    'rows_moved_to_the_next_shift_row': 'SUP rows whose attribution shift had no shift row, moved to the next shift row of the hospitalization.',
    'rows_without_any_later_shift_row': 'SUP rows with no later shift row either (dropped).',
    'daily_after_48_rows': 'PRIMARY SUP model (11/25): shifts starting at or after hour 48 of ventilation, all years (outcome: any given dose in the shift; the shift attending).',
    'daily_rows_2011_2021': 'Of those, shifts of admissions 2011-2021 (the SUP daily: 2011-2021 model, before the attending minimum).',
    'daily_rows_2011_2021_credited': 'Of the 2011-2021 shifts, shifts with a given dose (credit).',
    'daily_hosp_2011_2021': 'Hospitalizations with at least one 2011-2021 daily shift.',
    'daily_rows_2022_2025': 'Of those, shifts of admissions 2022-2025 (the SUP daily: 2022-2025 model, before the attending minimum).',
    'daily_rows_2022_2025_credited': 'Of the 2022-2025 shifts, shifts with a given dose (credit).',
    'daily_hosp_2022_2025': 'Hospitalizations with at least one 2022-2025 daily shift.',
}

GLUCOSE_FLOW = {
    'shifts_in_cohort': 'All shifts of the final data (after the exclusions).',
    'shifts_with_a_glucose_reading': 'Shifts with at least one valid glucose reading (0 < value <= 2000) charted in a ventilated hour.',
    'shifts_under_4_vent_hours': 'Q28: shifts with fewer than 4 hours on the ventilator (not eligible for the glucose models).',
    'shifts_under_4_vent_hours_with_a_reading': 'Q28: of those, shifts that HAVE a reading (these are the rows the 4 h minimum removes from the models).',
    'model_rows': 'Rows in each glucose model: >= 1 reading AND >= 4 ventilated hours.',
    'model_rows_hypoglycemia': 'Model rows with hypoglycemia (a valid reading <= 50 mg/dL in a ventilated hour).',
    'model_rows_hyperglycemia': 'Model rows with hyperglycemia (time-weighted average over the ventilated hours > 180 mg/dL).',
}

GAS_CRITERIA = {
    'gases': 'All gases paired with a ventilator hour in episode 1 (before ECMO/trach).',
    'meets_all': 'Gases meeting PF <= 150, FiO2 >= 0.6 and PEEP >= 5.',
    'fail_pf_alone': 'Gases failing the PaO2:FiO2 <= 150 criterion (other criteria not considered).',
    'fail_fio2_alone': 'Gases failing FiO2 >= 0.6.',
    'fail_peep_alone': 'Gases failing PEEP >= 5 (blank PEEP included).',
    'peep_blank': 'Gases with no PEEP value at all.',
    'first_fail_pf': 'Gases whose FIRST failing criterion (order PF, FiO2, PEEP) is PF.',
    'first_fail_fio2': 'Gases whose first failing criterion is FiO2.',
    'first_fail_peep': 'Gases whose first failing criterion is PEEP.',
}

DROP_STEPS = {
    'not_in_shift_table_(attending<25_or_an_exclusion)': 'Cohort hospitalizations absent from the shift table (the attending base rule, ECMO/trach at the start, age, hospital, no attending).',
    'no_arterial_po2': 'No arterial PaO2 result at all.',
    'no_po2_in_vent_episode_1': 'PaO2 results exist but none inside ventilator episode 1.',
    'no_gas_paired_with_a_vent_hour': 'No gas could be paired with an hourly ventilator row (no FiO2 within 2 h).',
    'no_gas_meeting_physiology': 'Paired gases exist but none meets PF <= 150, FiO2 >= 0.6, PEEP >= 5 (gas_fail_reason says why the closest gas failed).',
    'failed_entry_gate_(not_sustained_and_not_proned)': 'Has a physiology gas but fails the Barker gate (older runs; late-onset entries were counted here).',
    'failed_entry_gate_and_no_late_onset_entry': 'Has a physiology gas but neither passes the Barker gate nor enters the shift phase late (two qualifying gases 12-48 h apart).',
    'no_prone_row_after_attending_filter': 'Passed the gate or entered late, but no prone opportunity row is left after the attending filter (its rows were attributed to attendings outside the base rule, or none was an opportunity).',
    'in_model': 'Has at least one prone opportunity row (Time 0 or shift, including late-onset entries) after the attending filter, all admission years (the model keeps 2014 on).',
}
DROP_REASONS = {
    'pf_gt_150': 'closest gas: PaO2:FiO2 above 150', 'fio2_lt_0.6': 'closest gas: FiO2 below 0.6', 'peep_blank': 'closest gas: PEEP not charted', 'peep_lt_5': 'closest gas: PEEP below 5',
}

LADDER_NOTE = 'description column: what rule changed at this step; S0 = the 11/04 rules ... S4 = the final rules (procedural exclusion dropped). Day-level counts, kept to show what each rule change costs.'


def meaning_for(step, table, prefixes=None):
    if step in table:
        return table[step]
    for p, text in (prefixes or {}).items():
        if str(step).startswith(p):
            return text + str(step)[len(p):]
    return 'NO MEANING WRITTEN: see docs/proning_methods.md'


def label_steps(df, table, step_col='step', prefixes=None):
    """Adds a `meaning` column (right after step_col) to a step/n table."""
    out = df.copy()
    out.insert(list(out.columns).index(step_col) + 1, 'meaning', [meaning_for(s, table, prefixes) for s in out[step_col]])
    return out


def label_drop_reasons(df):
    out = df.copy()
    out['step_meaning'] = [meaning_for(s, DROP_STEPS) for s in out['first_fail_step']]
    out['reason_meaning'] = [DROP_REASONS.get(r, '') if isinstance(r, str) else '' for r in out['gas_fail_reason']]
    return out


def label_gas_criteria(df):
    return label_steps(df, GAS_CRITERIA, step_col='measure')


def folder(output_box_path):
    p = os.path.join(output_box_path, FOLDER)
    os.makedirs(p, exist_ok=True)
    return p


# ---------------------------------------------------------------------------------------------------------------- manifest
FILES = [
    # (file, written by, ask_nick item / decision it informs, how to read it)
    ('base_rule_attending_before_after.csv', 'wrangler, "Q16" cell',
     'Q16 (keep the base rule of >= 25 first-shift encounters?). Which attendings move IN or OUT now that the first-encounter count is taken at the shift\'s first IMV hour instead of day one.',
     'One row per attending with at least one first encounter under EITHER rule (REAL prov_npi_shifted IDs, exact counts), so it lists more attendings than the pool in task20_provider_dropoff.txt, '
     'which counts the new rule only (261119: 1,972 vs 1,923; the 49 had a first encounter only under the old day-one rule). status = kept under both / moves OUT / moves IN / cut under both.'),
    ('prone_flowchart_counts.csv', 'wrangler, prone cell',
     'Q22 (procedural exclusion dropped: hosp_procedural_flag_among_entry), Q26 (Time 0 rows dropped for an invalid credited attending), the Time 0 gate and shift row counts, hourly FiO2/PEEP completeness, covariate missingness.',
     'step / n / meaning, in pipeline order from the hourly table down to the model rows.'),
    ('prone_drop_reason_counts.csv', 'wrangler, prone cell',
     'Why hospitalizations are not in the prone model (first failing step; the closest gas\'s failing criterion when no gas meets physiology).',
     'One row per (step, reason); n_hospitalizations sums to the cohort. in_model = kept.'),
    ('prone_gas_criteria_counts.csv', 'wrangler, prone cell', 'Which of PF <= 150, FiO2 >= 0.6, PEEP >= 5 the gases fail (alone and first-failing).', 'measure / n / meaning.'),
    ('prone_rule_ladder.csv', 'wrangler, prone cell',
     'What each rule change since 11/04 costs: gases, gate passers, opportunity and credited days at S0 (11/04 rules) through S4 (final rules).', 'One row per scenario; description says what changed.'),
    ('sbt_flowchart_counts.csv', 'wrangler, SBT cell',
     'Q29 (credited_with_ps_at_screen: patients resting on pressure support), the comfort-care/death exclusions, and how many credits flip if the PS <= 8 / PEEP <= 8 limits are applied.', 'step / n / meaning.'),
    ('sup_flowchart_counts.csv', 'wrangler, SUP cell', 'The one-row-per-patient SUP population at hour 48: credit vs ding, exclusions, rows moved or dropped.', 'step / n / meaning.'),
    ('glucose_flowchart_counts.csv', 'wrangler, final "Files for Nick" cell',
     'Q28 (4 h on the ventilator per shift): how many shifts the minimum removes, and how many of those had a reading.', 'step / n / meaning.'),
    ('prone_attending_counts_by_min_rows.csv', 'regression notebook (R)',
     'The 10-row attending minimum (dropped 11/13, kept for reference): attendings left at 2, 3, 5, 10 and 25 rows for the pooled, Time 0-only and shift-only prone samples.',
     'Counts of attendings by minimum; written only when the regression notebook has run.'),
    ('attending_counts_by_min_rows_other_models.csv', 'regression notebook (R)', 'The same table for the SBT, SUP and glucose models.', 'Written only when the regression notebook has run.'),
    ('sbt_race_counts.csv', 'wrangler, SUP cell (SBT model counts)',
     'Nick 11/24 (race, before any write-up): by race, shifts past the 24 h mark, shifts removed by the non-PS rule, shifts that passed a screen, shifts with a trial, and the same at the hospitalization level.',
     'One row per race category; counts of 1 to 9 as "<10" (and a second cell hidden where one is); percentages blank when a count is suppressed.'),
    ('race_odds_ratios_all_models.csv', 'regression notebook (R)',
     'Nick 11/24: the race odds ratios (White = reference) from every primary model: Prone: Initial, Subsequent and All; SBT; SUP 2011-2021 and 2022-2025; hypoglycemia; hyperglycemia.',
     'One row per model and race level: pooled OR, 95% CI, p, and the model rows in that level (1 to 9 as "<10"). Written only when the regression notebook has run.'),
]


def manifest_text(folder_path, run_label=None):
    present = set(os.listdir(folder_path)) if os.path.isdir(folder_path) else set()
    lines = ['FILES FOR NICK', '=' * 14, '',
             f'Generated {run_label or _dt.date.today().isoformat()} by the Vent EBP wrangler (nick_outputs.py). Every file is in this folder; nothing patient-level is in it.', '',
             'READ THIS FIRST',
             f'  * {REAL_IDS_FILE} contains REAL attending IDs and EXACT counts (Nick asked for them, 11/11, Q16). It is for Nick ONLY: do not forward it or post it.',
             '  * The two attending-count files (written by the regression notebook) show EXACT numbers of attendings (no identifiers); they are for Nick as well.',
             '  * Every other file shows counts of 1 to 9 as "<10" (CLIF rule) and has no attending, patient or hospitalization identifiers.',
             '  * Count files carry a `meaning` column that says what each row counts, so they can be read without the code.',
             '  * Nothing here has been checked against real data before this run: the first thing to look at is the "Printed checks" list at the end.', '',
             'FILES', '-----']
    for f, by, answers, how in FILES:
        status = 'present' if f in present else ('not here: written by the regression notebook (run it, then rebuild this manifest: python -m ebp.nick_outputs <output_to_box path>)' if 'regression' in by else 'NOT WRITTEN: that section did not run')
        lines += [f'{f}   [{status}]', f'    written by: {by}', f'    answers:    {answers}', f'    reading it: {how}', '']
    lines += ['PRINTED CHECKS (in the wrangler output, not files)',
              '  * Is prov_npi_shifted 7 AM to 7 AM? (share of shifts with more than one provider; provider changes by hour of day)',
              '  * Code-status values behind SBT_COMFORT_CODE_STATUS (which ones count as comfort care)',
              '  * SUP not-given action values (SUP_NOT_GIVEN_ACTIONS)',
              '  * Which clifpy version built clif_hourly_resp_support.parquet (forward-fill waterfall)', '',
              'Rules: docs/proning_methods.md in the code repository.']
    return '\n'.join(lines) + '\n'


def write_manifest(output_box_path, run_label=None):
    p = folder(output_box_path)
    with open(os.path.join(p, MANIFEST), 'w', encoding='utf-8') as fh:
        fh.write(manifest_text(p, run_label))
    return os.path.join(p, MANIFEST)


if __name__ == '__main__':
    # Rebuild the manifest after the regression notebook has written its files (run_pipeline.py does this; 11/20 review: the manifest listed them as missing)
    import sys
    if len(sys.argv) != 2:
        sys.exit('usage: python -m ebp.nick_outputs <output_to_box path>')
    print(write_manifest(sys.argv[1]))
