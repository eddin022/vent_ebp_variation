"""The files Casey sends to Nick: one folder (`output_to_box/for_nick/`), every count file self-describing, plus a generated manifest (`FOR_NICK.txt`).

Why: after the first real run Nick needs the attrition counts (where hospitalizations / rows are lost, how often each rule fires, the before/after attending table) to decide
the open questions in ask_nick.md. Each count table carries a `meaning` column (plain English, one row per step) so the CSV can be read without this repository, and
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
    'hosp_late_onset_entry': 'Hospitalizations that missed the Time 0 gate but have two physiology gases 12-48 h apart: they enter the shift phase at the second gas.',
    'shift_rows': 'Shift-phase rows built (every shift in which the patient "should be proned" and has an opportunity, plus inherited-only shifts).',
    'shift_rows_opportunity': 'Shift rows that are an opportunity in the primary analysis (a prone start while due, or >= 4 h due and supine).',
    'shift_rows_credit': 'Shift rows credited (a prone episode started in the shift while the patient was due).',
    'shift_rows_inherited_only': 'Shift rows that are NOT an opportunity in the primary analysis because the hours are inherited from an earlier prone start (the sensitivity credits them).',
    'prone_rows_before_attending_filter': 'Time 0 + shift rows before the attending base rule (>= 25 first-shift encounters) is applied to the credited/attributed attending.',
    'time0_rows_dropped_credited_attending_not_valid': 'Q26: Time 0 rows DROPPED because the attending who owns the credit fails the base rule (count requested by Nick).',
    'time0_rows_dropped_attending_missing': 'Time 0 rows dropped because no attending is recorded at that hour.',
    'shift_rows_dropped_attending_not_valid_or_missing': 'Shift rows dropped because the attending fails the base rule or is missing.',
    'prone_rows_without_a_shift_row': 'Rows that could not be linked to a shift row of the shift table (should be near 0).',
    'model_rows': 'Rows in the primary prone model (Time 0 + shift opportunity rows, admission year 2014 or later).',
    'model_rows_credited': 'Of those, credited rows (the outcome = 1).',
    'model_rows_time0': 'Primary model rows that are Time 0 rows.',
    'model_rows_shift': 'Primary model rows that are shift rows.',
    'model_hospitalizations': 'Distinct hospitalizations in the primary prone model.',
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
}

SUP_FLOW = {
    'hosp_on_imv_at_hour_48': 'Hospitalizations still on IMV at hour 48 after intubation: one SUP row each.',
    'hosp_with_a_given_dose_before_hour_48_credit': 'Of those, a GIVEN stress-ulcer dose after intubation and before hour 48 (credit to the provider at the dose hour).',
    'hosp_without_a_given_dose_ding': 'Of those, no given dose (ding to the provider at hour 48).',
    'hosp_not_on_imv_at_hour_48_excluded': 'Ventilated hospitalizations that left IMV before hour 48 (no SUP row).',
    'hosp_with_only_pre_intubation_doses': 'Hospitalizations whose only doses were before intubation (they count as no dose).',
    'reconcile_vs_vent_episode_duration_48h_hosp': 'Cross-check: hospitalizations whose ventilator episode lasted >= 48 h by duration (should match the first row up to the shift-table exclusions).',
    'rows_dropped_attending_not_valid_or_missing': 'SUP rows dropped because the attributed provider fails the base rule or is missing.',
    'rows_moved_to_the_next_shift_row': 'SUP rows whose attribution shift had no shift row, moved to the next shift row of the hospitalization.',
    'rows_without_any_later_shift_row': 'SUP rows with no later shift row either (dropped).',
    'daily_after_48_rows': 'Rows of the sensitivity: shifts starting at or after hour 48 (any given dose in the shift).',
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
    'failed_entry_gate_(not_sustained_and_not_proned)': 'Has a physiology gas but fails the Barker gate.',
    'no_prone_row_after_attending_filter': 'Passed the gate but the Time 0 row was dropped by the attending filter.',
    'in_model': 'In the primary prone model.',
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
    return 'NO MEANING WRITTEN: see proning_methods.md'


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
     'One row per attending (REAL prov_npi_shifted IDs, exact counts). status = kept under both / moves OUT / moves IN / cut under both.'),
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
     'Open item 2 in ask_nick.md (the 10-row attending minimum): attendings left at 2, 3, 5, 10 and 25 rows for the pooled, Time 0-only and shift-only prone samples.',
     'Counts of attendings by minimum; written only when the regression notebook has run.'),
    ('attending_counts_by_min_rows_other_models.csv', 'regression notebook (R)', 'The same table for the SBT, SUP and glucose models.', 'Written only when the regression notebook has run.'),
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
        status = 'present' if f in present else ('not here: written by the regression notebook (run it, then it appears)' if 'regression' in by else 'NOT WRITTEN: that section did not run')
        lines += [f'{f}   [{status}]', f'    written by: {by}', f'    answers:    {answers}', f'    reading it: {how}', '']
    lines += ['PRINTED CHECKS (in the wrangler output, not files)',
              '  * Is prov_npi_shifted 7 AM to 7 AM? (share of shifts with more than one provider; provider changes by hour of day) - ask_nick.md item 1',
              '  * Code-status values behind SBT_COMFORT_CODE_STATUS - ask_nick.md item 5',
              '  * SUP not-given action values (SUP_NOT_GIVEN_ACTIONS)',
              '  * Which clifpy version built clif_hourly_resp_support.parquet (forward-fill waterfall)', '',
              'Open questions and where each file feeds them: ask_nick.md. Rules: proning_methods.md.']
    return '\n'.join(lines) + '\n'


def write_manifest(output_box_path, run_label=None):
    p = folder(output_box_path)
    with open(os.path.join(p, MANIFEST), 'w', encoding='utf-8') as fh:
        fh.write(manifest_text(p, run_label))
    return os.path.join(p, MANIFEST)
