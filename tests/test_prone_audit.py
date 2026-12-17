"""Ground truth for prone_audit.py (drop reasons, per-gas criteria counts, rule ladder). Plan section 4A, Phases 0 and 1. Expected values are
worked out by hand beside each case. Run: python tests/test_prone_audit.py (or pytest tests/). Covers D5, D6, Q22."""
import os, sys
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
import numpy as np
import pandas as pd
from ebp import prone_audit as pa

H = 'hospitalizations_joined_id'
D0 = pd.Timestamp('2020-03-02 00:00')
def at(h): return D0 + pd.Timedelta(hours=h)

# ------------------------------------------------------------------ first_fail_step
def test_first_fail_step_is_the_first_false_column_in_order_and_in_model_when_all_pass():
    df = pd.DataFrame(dict(a=[True, True, False, True], b=[True, False, False, True], c=[True, True, True, np.nan]))
    out = pa.first_fail_step(df, [('step_a', 'a'), ('step_b', 'b'), ('step_c', 'c')])
    assert out.tolist() == ['in_model', 'step_b', 'step_a', 'step_c']                  # NaN counts as failing

# ------------------------------------------------------------------ per-gas criteria
def crit_gases():
    rows = [(100, .8, 8), (200, .8, 8), (100, .5, 8), (100, .8, 4), (100, .8, np.nan), (200, .5, 4)]
    return pd.DataFrame([dict(hospitalizations_joined_id='A', pf_ratio=a, fio2_set=b, peep_set=c) for a, b, c in rows])

def test_gas_criteria_alone_and_first_failing_and_blank_peep():
    t = pa.gas_criteria_table(crit_gases()).set_index('measure')['n'].to_dict()
    # gases 6; meets 1; PF fails: rows 2 and 6 = 2; FiO2 fails: rows 3 and 6 = 2; PEEP fails: rows 4, 5 (blank), 6 = 3; blank 1
    assert t['gases'] == 6 and t['meets_all'] == 1
    assert (t['fail_pf_alone'], t['fail_fio2_alone'], t['fail_peep_alone'], t['peep_blank']) == (2, 2, 3, 1)
    # first failing in order PF, FiO2, PEEP: PF rows 2, 6; FiO2 row 3; PEEP rows 4, 5
    assert (t['first_fail_pf'], t['first_fail_fio2'], t['first_fail_peep']) == (2, 1, 2)
    assert t['meets_all'] + t['first_fail_pf'] + t['first_fail_fio2'] + t['first_fail_peep'] == t['gases']

def test_gas_criteria_prefer_the_window_max_columns_when_present():
    g = crit_gases().assign(fio2_window_max=.9, peep_window_max=9)
    t = pa.gas_criteria_table(g).set_index('measure')['n'].to_dict()
    assert t['fail_fio2_alone'] == 0 and t['fail_peep_alone'] == 0 and t['peep_blank'] == 0

def test_closest_gas_reason_per_hospitalization():
    rows = [('A', 200, .5, 4), ('A', 100, .5, 8),                # closest = (100,.5,8): 2 criteria met, fails FiO2
            ('B', 200, .8, 8),                                   # fails PF only
            ('C', 100, .8, np.nan),                              # PEEP blank
            ('D', 100, .8, 4),                                   # PEEP below 5
            ('F', 100, .5, 8), ('F', 200, .8, 8),                # both 2 criteria met: lowest PF (100) decides -> FiO2
            ('G', 100, .8, 8)]                                   # meets everything: not returned
    g = pd.DataFrame([dict(hospitalizations_joined_id=a, pf_ratio=b, fio2_set=c, peep_set=d) for a, b, c, d in rows])
    r = pa.closest_gas_fail_reason(g).set_index(H)['gas_fail_reason'].to_dict()
    assert r == {'A': 'fio2_lt_0.6', 'B': 'pf_gt_150', 'C': 'peep_blank', 'D': 'peep_lt_5', 'F': 'fio2_lt_0.6'}

# ------------------------------------------------------------------ rule ladder
def ladder_inputs():
    hours = pd.date_range(D0, D0 + pd.Timedelta(days=4), freq='h')
    hourly, po, pos_rows = [], [], []
    for pid in ['H1', 'H2', 'H4', 'H5']:
        hourly += [dict(hospitalizations_joined_id=pid, hour_ts=h, fio2_set=.8, peep_set=8., hospital_id='h') for h in hours]
    for hh, f, p in [(8, .8, 8.), (9, .4, 5.), (10, .4, 5.), (11, .4, 5.)]:                      # H3: FiO2 .4 at the draw hour, .8 two hours before
        hourly.append(dict(hospitalizations_joined_id='H3', hour_ts=at(hh), fio2_set=f, peep_set=p, hospital_id='h'))
    gas_times = {'H1': [10, 25], 'H2': [10, 23], 'H3': [10], 'H4': [10, 58], 'H5': [10, 23]}
    for pid, hs in gas_times.items():
        for h in hs:
            po.append(dict(hospitalizations_joined_id=pid, abg_dttm=at(h), po2_arterial=80. if pid != 'H3' else 50.))
    for pid in ['H1', 'H3', 'H4', 'H5']:                              # H2 has NO position record at all
        pos_rows.append(dict(hospitalizations_joined_id=pid, pos_dttm=at(-1), position_category='not_prone'))
    pos_rows += [dict(hospitalizations_joined_id='H1', pos_dttm=at(12), position_category='prone'),
                 dict(hospitalizations_joined_id='H3', pos_dttm=at(12), position_category='prone'),
                 dict(hospitalizations_joined_id='H5', pos_dttm=at(14), position_category='prone')]
    cast = lambda d, c: pd.DataFrame(d).astype({c: 'datetime64[ns]'})
    vent = pd.DataFrame([dict(hospitalizations_joined_id=p, intubation_local=D0, ep1_end_local=D0 + pd.Timedelta(days=5)) for p in ['H1', 'H2', 'H3', 'H4', 'H5']]) \
        .astype({'intubation_local': 'datetime64[ns]', 'ep1_end_local': 'datetime64[ns]'})
    empty = lambda c: pd.DataFrame({H: pd.Series(dtype='str'), c: pd.Series(dtype='datetime64[ns]')})
    proc = pd.DataFrame([dict(hospitalizations_joined_id='H5', in_dttm=at(-30), out_dttm=at(-20))]).astype({'in_dttm': 'datetime64[ns]', 'out_dttm': 'datetime64[ns]'})
    return cast(po, 'abg_dttm'), cast(hourly, 'hour_ts'), cast(pos_rows, 'pos_dttm'), vent, empty('ecmo_first_dttm'), empty('trach_first_dttm'), proc

def test_rule_ladder_counts_each_step_changes_one_rule():
    po, hourly, position, vent, ecmo, trach, proc = ladder_inputs()
    lad = pa.rule_ladder(po, hourly, position, vent, ecmo, trach, procedural=proc).set_index('scenario')
    # S0 (legacy): paired 9; meeting the physiology 8 (H3 FiO2 .4 at the draw hour); hospitalizations with such a gas 4 (H1,H2,H4,H5).
    #   Gate (36 h, 12-24 h, proned 24 h, procedural out): H1 yes (second gas +15 h), H2 yes (+13 h), H4 no (+48 h), H5 excluded -> 2.
    #   Days (strict position, 07:00-17:00): H1 1 day credited (prone 12:00); H2 none (no position record) -> 1 day, 1 credit.
    assert tuple(lad.loc['S0', ['gases_paired', 'gases_meet_physiology', 'hosp_with_physiology_gas', 'hosp_passing_gate', 'opportunity_days', 'credited_days']]) == (9, 8, 4, 2, 1, 1)
    # S1: H2 becomes supine -> a ding day: 2 days, 1 credit
    assert tuple(lad.loc['S1', ['gases_meet_physiology', 'hosp_passing_gate', 'opportunity_days', 'credited_days']]) == (8, 2, 2, 1)
    # S2: H3 meets via the hour-8 FiO2 (.8) -> 9 gases, 5 hospitalizations; H3 enters (proned 12:00) -> gate 3; days 3, credits 2 (H1, H3)
    assert tuple(lad.loc['S2', ['gases_meet_physiology', 'hosp_with_physiology_gas', 'hosp_passing_gate', 'opportunity_days', 'credited_days']]) == (9, 5, 3, 3, 2)
    # S3 (Barker gate, procedural still out): H1 nonsustained, H2 fails, H3 nonsustained, H4 sustained (10 h and 58 h), H5 procedural -> 3 hospitalizations
    #   days: H1 1 + H3 1 + H4 2 (gases at 10:00 on day 0 and day 2, supine) = 4; credits 2
    assert tuple(lad.loc['S3', ['hosp_passing_gate', 'opportunity_days', 'credited_days']]) == (3, 4, 2)
    # S4: procedural dropped -> H5 enters (proned 14:00): 4 hospitalizations, 5 days, 3 credits
    assert tuple(lad.loc['S4', ['hosp_passing_gate', 'opportunity_days', 'credited_days']]) == (4, 5, 3)
    assert lad['attendings_with_min_days'].isna().all()
    assert list(lad.index) == ['S0', 'S1', 'S2', 'S3', 'S4']

def test_rule_ladder_attendings_with_min_days():
    po, hourly, position, vent, ecmo, trach, proc = ladder_inputs()
    first = pa.rule_ladder(po, hourly, position, vent, ecmo, trach, procedural=proc)
    # give every opportunity day of the S4 set to one provider P: 5 days -> 1 attending with >= 5 days, 0 with >= 6
    days = pd.DataFrame([(h, d) for h, ds in {'H1': [D0], 'H3': [D0], 'H4': [D0, D0 + pd.Timedelta(days=2)], 'H5': [D0], 'H2': [D0]}.items() for d in ds],
                        columns=[H, 'date']).assign(provider='P')
    lad = pa.rule_ladder(po, hourly, position, vent, ecmo, trach, procedural=proc, day_attending=days, min_days=5).set_index('scenario')
    assert lad.loc['S4', 'attendings_with_min_days'] == 1 and lad.loc['S0', 'attendings_with_min_days'] == 0
    lad6 = pa.rule_ladder(po, hourly, position, vent, ecmo, trach, procedural=proc, day_attending=days, min_days=6).set_index('scenario')
    assert lad6.loc['S4', 'attendings_with_min_days'] == 0


# ------------------------------------------------------------------ Phase 0 checks on the upstream tables
def test_provider_table_checks_flag_changes_away_from_07_00_and_multi_provider_shifts():
    rows = []
    # hospitalization A: provider X from 03-02 00:00 to 03-03 06:59, Y from 03-03 07:00 on (a clean 7a-7a column, one admission-block change at 07:00)
    for i in range(48):
        ts = pd.Timestamp('2020-03-02 00:00') + pd.Timedelta(hours=i)
        rows.append(dict(hospitalizations_joined_id='A', hour_ts=ts, provider='X' if ts < pd.Timestamp('2020-03-03 07:00') else 'Y'))
    # hospitalization B: provider changes at 15:00 (not 7a-7a)
    for i in range(30):
        ts = pd.Timestamp('2020-03-02 00:00') + pd.Timedelta(hours=i)
        rows.append(dict(hospitalizations_joined_id='B', hour_ts=ts, provider='P' if ts < pd.Timestamp('2020-03-02 15:00') else 'Q'))
    df = pd.DataFrame(rows).astype({'hour_ts': 'datetime64[ns]'})
    r = pa.provider_table_checks(df)
    assert r['change_hour_counts'] == {7: 1, 15: 1} and r['share_changes_at_start_hour'] == 0.5
    # shifts: A has shifts 03-01 (hours 00:00-06:59 of 03-02), 03-02 (07:00 on) -> the 03-02 shift (07:00 03-02 to 06:59 03-03) is all X; 03-03 shift all Y.
    # B: the 03-01 shift (00:00-06:59 on 03-02) is all P; the 03-02 shift holds P (07:00-14:59) and Q (15:00 on) -> 1 shift with two providers.
    assert r['shifts'] == 5 and abs(r['share_shifts_with_more_than_one_provider'] - 0.2) < 1e-9
    assert r['duplicate_hours'] == 0 and r['rows_with_provider'] == 78

def test_provider_table_checks_count_duplicates_and_missing_providers():
    df = pd.DataFrame([dict(hospitalizations_joined_id='A', hour_ts=pd.Timestamp('2020-03-02 08:00'), provider='X'),
                       dict(hospitalizations_joined_id='A', hour_ts=pd.Timestamp('2020-03-02 08:00'), provider='X'),
                       dict(hospitalizations_joined_id='A', hour_ts=pd.Timestamp('2020-03-02 09:00'), provider=None)]).astype({'hour_ts': 'datetime64[ns]'})
    r = pa.provider_table_checks(df)
    assert r['duplicate_hours'] == 1 and r['rows'] == 2 and r['rows_with_provider'] == 1

def test_fio2_unit_check_flags_percent():
    assert pa.fio2_unit_check([0.4, 0.5, 0.6])[0] and not pa.fio2_unit_check([40, 50, 60])[0]
    assert pa.fio2_unit_check([1.5, 1.5])[0] and not pa.fio2_unit_check([1.51, 1.6])[0]
    assert pa.fio2_unit_check([])[0]

# ------------------------------------------------------------------ prone rows with no shift row (plan 261125 A3)
def test_unlinked_reasons_one_case_per_bucket():
    T = lambda s: pd.Timestamp(s)
    # each hospitalization has one unlinked Time 0 row, keyed to the shift starting 2020-03-03 07:00 (date 03-03)
    ids = ['tr', 'ec', 'ed', 'age', 'hosp', 'prov', 'early', 'other']
    unl = pd.DataFrame(dict(hospitalizations_joined_id=ids, date=T('2020-03-03')))
    trach = pd.DataFrame(dict(hospitalizations_joined_id=['tr', 'other'], trach_first_dttm=[T('2020-03-03 06:30'), T('2020-03-05 08:00')]))
    # 'tr': first trach 03-03 06:30 belongs to the 03-02 shift, which is at or before 03-03 -> trach; 'other': trach two shifts later -> not trach
    ecmo = pd.DataFrame(dict(hospitalizations_joined_id=['ec'], ecmo_first_dttm=[T('2020-03-03 07:00')]))
    # every id except 'ed' has an ICU IMV hour in the 03-03 shift; 'ed' has one only at 03-04 07:00 (the next shift): the gas was paired across 07:00
    icu = pd.DataFrame(dict(hospitalizations_joined_id=[i for i in ids if i != 'ed'] + ['ed'],
                            hour_ts=[T('2020-03-03 10:00')] * 7 + [T('2020-03-04 07:00')]))
    pre = pd.DataFrame(dict(hospitalizations_joined_id=['age', 'hosp', 'prov', 'other', 'tr', 'ec'], date=T('2020-03-03'),
                            age=[17, 50, 50, 50, 50, 50], hospital_id=['H1', 'delete', 'H1', 'H1', 'H1', 'H1'], prov_npi_shifted=['A', 'A', 'None', 'A', 'A', 'A']))
    # 'early' is not in the pre-exclusion table although it has an ICU IMV hour -> its first-hour attending failed the base rule (cell 9); 'other' passes every filter -> other (should not happen)
    out = pa.unlinked_reasons(unl, trach, ecmo, pre, icu, start_hour=7)
    assert dict(zip(ids, out)) == {'tr': 'trach_shift_or_later', 'ec': 'ecmo_shift_or_later', 'ed': 'no_icu_imv_hour_in_shift', 'age': 'age_under_18',
                                   'hosp': 'hospital_unmapped_or_deleted', 'prov': 'no_attending', 'early': 'shift_attending_fails_base_rule', 'other': 'other_shift_missing'}
    assert set(out) <= set(pa.UNLINKED_REASONS)
    empty = pa.unlinked_reasons(unl.iloc[:0], trach, ecmo, pre, icu)
    assert len(empty) == 0

def test_relink_time0_moves_only_time0_rows_cut_by_the_shift_attending_to_the_next_free_shift():
    # plan 261214 A (Casey 12/01: keep the 42 rows), the rule the SUP hour-48 rows already follow
    T = lambda s: pd.Timestamp(s)
    unl = pd.DataFrame(dict(hospitalizations_joined_id=['mv', 'taken', 'none', 'trach', 'shiftrow', 'icu'],
                            date=T('2020-03-03'), prone_phase=['time0', 'time0', 'time0', 'time0', 'shift', 'time0']))
    reasons = np.array(['shift_attending_fails_base_rule', 'shift_attending_fails_base_rule', 'no_attending', 'trach_shift_or_later',
                        'shift_attending_fails_base_rule', 'no_icu_imv_hour_in_shift'], dtype=object)
    keys = pd.DataFrame(dict(hospitalizations_joined_id=['mv', 'mv', 'mv', 'taken', 'trach', 'shiftrow', 'icu', 'none'],
                             date=[T('2020-03-02'), T('2020-03-05'), T('2020-03-04'), T('2020-03-04'), T('2020-03-04'), T('2020-03-04'), T('2020-03-04'), T('2020-03-03')]))
    # 'mv': its earlier shift (03-02) is ignored and the NEXT one is 03-04, not 03-05; 'none': its only shift row is the same date (a row never stays put)
    occupied = pd.DataFrame(dict(hospitalizations_joined_id=['taken'], date=[T('2020-03-04')]))
    new_date, status = pa.relink_time0_to_next_shift(unl, reasons, keys, occupied)
    assert dict(zip(unl['hospitalizations_joined_id'], status)) == {'mv': 'moved', 'taken': 'next_shift_taken', 'none': 'no_later_shift', 'trach': 'not_moved',
                                                                   'shiftrow': 'not_moved', 'icu': 'moved'}
    assert new_date.iloc[0] == T('2020-03-04') and new_date.iloc[5] == T('2020-03-04') and new_date.iloc[[1, 2, 3, 4]].isna().all()
    assert set(pa.RELINK_REASONS) < set(pa.UNLINKED_REASONS)
    nd, st = pa.relink_time0_to_next_shift(unl.iloc[:0], reasons[:0], keys, occupied)
    assert len(nd) == 0 and len(st) == 0

if __name__ == '__main__':
    fns = [v for k, v in sorted(globals().items()) if k.startswith('test_') and callable(v)]
    for f in fns:
        f()
    print(f'{len(fns)} prone audit tests passed')
