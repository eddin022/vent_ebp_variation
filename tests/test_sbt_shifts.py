"""Ground truth for sbt_shifts (shift_models.py): the two-window SBT rule of 11/09-11/10. Plan section 4A, Phase 5. Expected values are worked
out by hand. Run: python tests/test_sbt_shifts.py (or pytest tests/). Covers D9, D10, N12, M4/Q29, Q9, Q10, m3.
Every case is its own hospitalization intubated 2020-03-01 00:00 with hourly low-support volume-control records; the shift under test is
D = 2020-03-03, S = 07:00 (screen 1 = 01:00-07:00, chance 1 = 07:00-13:00, chance 2 = 13:00-19:00)."""
import os, sys
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
import numpy as np
import pandas as pd
from ebp import shift_models as sm

H = 'hospitalizations_joined_id'
T0 = pd.Timestamp('2020-03-01 00:00')
D = pd.Timestamp('2020-03-03')
def at(h, m=0, day=D): return day + pd.Timedelta(hours=h, minutes=m)

def rec(ts, cat='assist control-volume control', name='ac/vc', ps=np.nan, peep=5., fio2=.4, pid=None):
    return dict(hospitalizations_joined_id=pid, ts=ts, mode_category=cat, mode_name=name, pressure_support_set=ps, peep_set=peep, fio2_set=fio2)

def build(cases):
    """cases: {name: dict(end=Timestamp of the last IMV record, minute=0, edits={ts: dict(field=value)}, add=[(ts, dict)], intub=Timestamp,
    para=[(ts, dose)], ph=[(ts, v)], spo2=[(ts, v)], extub=(time, excluded))}"""
    resp, para, ph, spo2, ext, intub, shifts = [], [], [], [], [], [], []
    for name, c in cases.items():
        start = c.get('intub', T0)
        end = c.get('end', at(23))
        m = c.get('minute', 0)
        for t in pd.date_range(start.floor('h') + pd.Timedelta(minutes=m), end, freq='h'):
            r = rec(t, pid=name)
            r.update(c.get('edits', {}).get(t, {}))
            resp.append(r)
        for ts, kw in c.get('add', []):
            r = rec(ts, pid=name); r.update(kw)
            resp = [x for x in resp if not (x[H] == name and x['ts'] == ts)] + [r]
        para += [dict(hospitalizations_joined_id=name, ts=ts, dose=d) for ts, d in c.get('para', [])]
        ph += [dict(hospitalizations_joined_id=name, ts=ts, value=v) for ts, v in c.get('ph', [])]
        spo2 += [dict(hospitalizations_joined_id=name, ts=ts, value=v) for ts, v in c.get('spo2', [])]
        if 'extub' in c:
            ext.append(dict(hospitalizations_joined_id=name, extubation_time=c['extub'][0], excluded=c['extub'][1]))
        intub.append(dict(hospitalizations_joined_id=name, intubation_local=start))
        shifts.append(dict(hospitalizations_joined_id=name, date=D))
    def frame(rows, cols, tcols):
        df = pd.DataFrame(rows, columns=cols)
        return df.astype({t: 'datetime64[ns]' for t in tcols})
    return (frame(shifts, [H, 'date'], ['date']), frame(resp, list(rec(T0).keys())[:0] + [H, 'ts', 'mode_category', 'mode_name', 'pressure_support_set', 'peep_set', 'fio2_set'], ['ts']),
            frame(intub, [H, 'intubation_local'], ['intubation_local']), frame(para, [H, 'ts', 'dose'], ['ts']),
            frame(ph, [H, 'ts', 'value'], ['ts']), frame(spo2, [H, 'ts', 'value'], ['ts']), frame(ext, [H, 'extubation_time', 'excluded'], ['extubation_time']))

def run(cases, **kw):
    sh, resp, intub, para, ph, spo2, ext = build(cases)
    out = sm.sbt_shifts(sh, resp, intub, para, ph, spo2, ext, **kw)
    return out.set_index(H)

def has(out, name): return name in out.index

PS = dict(cat='pressure support/cpap', name='ps/cpap', ps=5., peep=5.)

# ------------------------------------------------------------------ row logic truth table (D10)
def test_row_and_performed_truth_table_over_all_16_combinations():
    for e1 in (0, 1):
        for s2 in (0, 1):
            for t1 in (0, 1):
                for t2 in (0, 1):
                    row, perf = sm.sbt_row_logic(e1, s2, t1, t2)
                    assert row == bool((e1 and t1) or s2), (e1, s2, t1, t2)
                    assert perf == bool(t1 or t2), (e1, s2, t1, t2)
    assert sm.sbt_row_logic(1, 0, 0, 0) == (False, False)          # ready 01-07, no trial, criteria lapsed: no row, no ding
    assert sm.sbt_row_logic(1, 1, 0, 0) == (True, False)           # still eligible, no trial: a ding
    assert sm.sbt_row_logic(0, 1, 0, 1) == (True, True)            # became ready on rounds, trial in chance 2
    assert sm.sbt_row_logic(1, 0, 1, 0) == (True, True)            # ready, trial in chance 1, criteria lapsed afterwards: still credited

# ------------------------------------------------------------------ the case list of the plan
def test_ready_overnight_and_ps_trial_at_09_00_is_credit_in_chance_1():
    o = run({'a': dict(edits={at(9): PS_REC()})})
    r = o.loc['a']
    assert r['sbt_e1'] and r['sbt_s2'] and r['sbt_t1_without_limits'] and not r['sbt_t2_without_limits'] and r['sbt_performed']
    assert r['sbt_trial_without_limits'] and not r['sbt_extubated']
    assert r['met_time'] == at(7) and r['sbt_eligible']

def PS_REC(**kw):
    d = dict(mode_category='pressure support/cpap', mode_name='ps/cpap', pressure_support_set=5., peep_set=5.)
    d.update(kw); return d

def test_ready_no_trial_until_15_00_is_credit_in_chance_2():
    r = run({'a': dict(edits={at(15): PS_REC()})}).loc['a']
    assert r['sbt_e1'] and not r['sbt_t1_without_limits'] and r['sbt_t2_without_limits'] and r['sbt_performed']

def test_ready_no_trial_still_eligible_is_a_ding_with_a_row():
    o = run({'a': dict()})
    r = o.loc['a']
    assert r['sbt_e1'] and r['sbt_s2'] and not r['sbt_performed']

def test_ready_then_criteria_lapse_and_no_trial_has_no_row():
    # records at :30. 06:30 passes screen 1 (PEEP 5); every record from 07:30 on has PEEP 12, so screen 2 never passes
    lapse = {at(h, 30): dict(peep_set=12.) for h in range(7, 24)}
    assert not has(run({'a': dict(minute=30, edits=lapse)}), 'a')
    # the same patient with no lapse HAS a row with screen 1 true, so the missing row above is the lapse and not a setup error
    base = run({'a': dict(minute=30)})
    assert has(base, 'a') and base.loc['a', 'sbt_e1'] and base.loc['a', 'sbt_s2']
    # and a trial in chance 1 before the criteria lapse keeps the row and the credit
    lapse_after_trial = dict(lapse); lapse_after_trial[at(8, 30)] = PS_REC(peep_set=12.)
    r = run({'a': dict(minute=30, edits=lapse_after_trial)}).loc['a']
    assert r['sbt_e1'] and not r['sbt_s2'] and r['sbt_t1_without_limits'] and r['sbt_performed']

def test_became_ready_on_rounds_trial_at_14_00_has_a_row_and_credit():
    # PEEP 12 until 09:59 (screen 1 fails), PEEP 5 from 10:00; PS trial at 14:00
    edits = {at(h): dict(peep_set=12.) for h in range(0, 10)}
    edits[at(14)] = PS_REC()
    r = run({'a': dict(edits=edits)}).loc['a']
    assert not r['sbt_e1'] and r['sbt_s2'] and r['sbt_t2_without_limits'] and r['sbt_performed']

def test_extubated_at_05_00_has_no_row():
    assert not has(run({'a': dict(end=at(4, 30), extub=(at(4, 59) + pd.Timedelta(seconds=59), False))}), 'a')

def test_extubated_at_10_00_is_credit_with_a_row():
    r = run({'a': dict(end=at(9, 30), minute=30, extub=(at(9, 59) + pd.Timedelta(seconds=59), False))}).loc['a']
    assert r['sbt_extubated'] and r['sbt_t1_without_limits'] and r['sbt_performed'] and r['sbt_e1']
    assert not r['sbt_trial_without_limits']                                       # credit from the extubation alone, no charted trial

def test_extubated_then_comfort_care_or_early_death_removes_the_shift_entirely():
    c = dict(end=at(9, 30), minute=30, extub=(at(9, 59) + pd.Timedelta(seconds=59), True))
    assert not has(run({'a': c}), 'a')

def test_comfort_extubation_in_another_shift_does_not_remove_this_one():
    c = dict(end=at(23), extub=(D + pd.Timedelta(days=1, hours=10), True))        # extubation the next day
    assert has(run({'a': c}), 'a')

def test_paralytic_in_the_screen_window_fails_screen_1_but_a_later_record_can_still_open_a_row_via_screen_2():
    # dose > 0 at 02:00 runs until 06:00 (4 h cap): overlaps 01:00-07:00 -> E1 false; at 07:00 nothing runs, so screen 2 passes
    r = run({'a': dict(para=[(at(2), 5.)])}).loc['a']
    assert not r['sbt_e1'] and r['sbt_s2']

def test_paralytic_running_through_the_whole_morning_leaves_no_row():
    o = run({'a': dict(para=[(at(2), 5.), (at(5), 5.), (at(8), 5.), (at(11), 5.), (at(14), 5.)])})   # each row runs to the next (3 h) , last 4 h
    assert not has(o, 'a')

def test_patient_resting_on_pressure_support_is_credited_and_flagged_when_the_non_ps_rule_is_off():
    base = {t: PS_REC() for t in pd.date_range(T0, at(23), freq='h')}
    r = run({'a': dict(edits=base)}, screen_min_non_ps_hours=0).loc['a']
    assert r['sbt_performed'] and r['sbt_ps_at_screen']
    assert not run({'a': dict()}).loc['a', 'sbt_ps_at_screen']

# ------------------------------------------------------------------ non-PS rule (Nick 11/13; whole shift out, Casey 11/17)
def _ps_hours(h0, h1, day=D):
    return {t: PS_REC() for t in pd.date_range(at(h0, day=day), at(h1, day=day), freq='h')}

def test_ps_the_whole_screen_window_takes_the_shift_out_even_though_screen_2_passes():
    edits = {t: PS_REC() for t in pd.date_range(T0, at(23), freq='h')}      # PS all night and all morning: screen 2 passes on the 08:00 PS record
    o = run({'a': dict(edits=edits)})
    assert not has(o, 'a')
    assert o.attrs['non_ps_rule'] == dict(shifts_removed=1, removed_credited_under_old_rule=1, removed_with_extubation_in_chances=0, removed_window_fully_charted=1, removed_window_partly_uncharted=0)

def test_ps_overnight_then_extubated_in_the_morning_is_removed_and_counted():
    edits = _ps_hours(-30, 7)
    o = run({'a': dict(edits=edits, end=at(8), extub=(at(9), False))})              # last IMV record 08:00, extubated 09:00 (chance 1)
    assert not has(o, 'a') and o.attrs['non_ps_rule']['removed_with_extubation_in_chances'] == 1

def test_ps_from_01_00_then_back_to_volume_control_at_08_00_is_still_out():
    edits = _ps_hours(-30, 7)                                               # PS from the previous evening to 07:00 (incl.), volume control from 08:00
    o = run({'a': dict(edits=edits)})
    assert not has(o, 'a')

def test_one_hour_of_volume_control_in_the_window_keeps_the_shift():
    edits = _ps_hours(-30, 7)
    edits.pop(at(1))                                                        # the 01:00 record stays volume control and holds until the 02:00 PS record: 60 min
    r = run({'a': dict(edits=edits)}).loc['a']
    assert r['sbt_eligible']

def test_59_minutes_of_volume_control_is_not_enough():
    edits = _ps_hours(-30, 7)
    edits.pop(at(1))
    o = run({'a': dict(edits=edits, add=[(at(1, 59), PS_REC())])})        # volume control 01:00-01:59, PS again from 01:59
    assert not has(o, 'a')
    assert run({'a': dict(edits=edits, add=[(at(2), PS_REC())])}).shape[0] == 1   # the same with PS back at 02:00 (60 min) keeps it

def test_ps_at_the_screen_with_earlier_non_ps_time_keeps_the_shift():
    edits = _ps_hours(3, 7)                                                 # volume control 01:00-03:00, PS 03:00-07:00 and at S
    r = run({'a': dict(edits=edits)}).loc['a']
    assert r['sbt_eligible'] and r['sbt_ps_at_screen']

def test_a_t_piece_record_counts_as_non_ps_time():
    edits = _ps_hours(-30, 7)
    edits[at(3)] = PS_REC(mode_name='t-piece')                              # category PS/CPAP but named T-piece: 03:00-04:00 counts as non-PS
    assert has(run({'a': dict(edits=edits)}), 'a')

def test_minimum_0_restores_the_old_behaviour_and_the_limits_columns_are_unchanged_by_the_rule():
    edits = {t: PS_REC() for t in pd.date_range(T0, at(23), freq='h')}
    assert has(run({'a': dict(edits=edits)}, screen_min_non_ps_hours=0), 'a')
    plain = run({'a': dict()}); off = run({'a': dict()}, screen_min_non_ps_hours=0)
    cols = ['sbt_t1_with_limits', 'sbt_t2_with_limits', 'sbt_performed_with_limits', 'sbt_performed_without_limits', 'sbt_performed']
    assert plain[cols].equals(off[cols])

def test_an_uncharted_gap_in_the_window_is_counted_separately():
    # PS at 22:00 the night before (holds 4 h, to 02:00), nothing charted 02:00-05:00, PS from 05:00
    cases = {'a': dict(edits=_ps_hours(-30, 7), add=[])}
    sh, resp, intub, para, ph, spo2, ext = build(cases)
    resp = resp[~((resp['ts'] > at(-2)) & (resp['ts'] < at(5)))]
    o = sm.sbt_shifts(sh, resp, intub, para, ph, spo2, ext)
    assert o.empty and o.attrs['non_ps_rule']['removed_window_partly_uncharted'] == 1 and o.attrs['non_ps_rule']['removed_window_fully_charted'] == 0

# ------------------------------------------------------------------ the 4-of-6 non-PS sensitivity (Nick 11/24): the non-PS hours stored on every row
def test_non_ps_hours_are_stored_on_each_row_for_the_4_of_6_sensitivity():
    assert abs(run({'a': dict()}).loc['a', 'sbt_screen_non_ps_hours'] - 6.0) < 1e-9          # volume control all night: 6 of 6
    assert abs(run({'a': dict()}).loc['a', 'sbt_screen_charted_hours'] - 6.0) < 1e-9
    r = run({'a': dict(edits=_ps_hours(3, 7))}).loc['a']                                         # volume control 01:00-03:00 only: 2 h
    assert abs(r['sbt_screen_non_ps_hours'] - 2.0) < 1e-9 and not (r['sbt_screen_non_ps_hours'] >= 4)
    r = run({'a': dict(edits=_ps_hours(5, 7))}).loc['a']                                         # 01:00-05:00: exactly 4 h, passes the sensitivity
    assert abs(r['sbt_screen_non_ps_hours'] - 4.0) < 1e-9 and r['sbt_screen_non_ps_hours'] >= 4
    edits = _ps_hours(-30, 7); edits.pop(at(1))                                                  # 1 h (01:00-02:00): in the primary, out of the sensitivity
    r = run({'a': dict(edits=edits)}).loc['a']
    assert abs(r['sbt_screen_non_ps_hours'] - 1.0) < 1e-9
    o = run({'a': dict(edits=edits, add=[(at(4, 54), dict(mode_category='assist control-volume control', mode_name='ac/vc', pressure_support_set=np.nan))])})
    assert abs(o.loc['a', 'sbt_screen_non_ps_hours'] - (1.0 + 6 / 60)) < 1e-9 and not (o.loc['a', 'sbt_screen_non_ps_hours'] >= 4)   # + a VC record 04:54-05:00: 1 h 6 min

def test_a_t_piece_hour_counts_toward_the_4_hours_and_uncharted_time_never_does():
    edits = _ps_hours(5, 7)
    edits[at(1)] = PS_REC(mode_name='t-piece')                                                   # T-piece 01:00-02:00 + volume control 02:00-05:00 = 4 h
    assert abs(run({'a': dict(edits=edits)}).loc['a', 'sbt_screen_non_ps_hours'] - 4.0) < 1e-9
    sh, resp, intub, para, ph, spo2, ext = build({'a': dict()})
    resp = resp[~((resp['ts'] >= at(2)) & (resp['ts'] < at(5)))]                                # nothing charted 02:00-05:00; a record holds at most 1 h here
    o = sm.sbt_shifts(sh, resp, intub, para, ph, spo2, ext, gap_cap_hours=1)                     # (screen 1 fails on coverage; screen 2 may still give a row)
    if len(o):
        r = o.set_index(H).loc['a']
        assert r['sbt_screen_non_ps_hours'] <= r['sbt_screen_charted_hours'] + 1e-9 and r['sbt_screen_charted_hours'] < 6

def test_removed_shifts_are_listed_for_the_race_counts():
    o = run({'a': dict(edits={t: PS_REC() for t in pd.date_range(T0, at(23), freq='h')}), 'b': dict()})
    k = o.attrs['non_ps_removed_keys']
    assert k[H].tolist() == ['a'] and k['date'].tolist() == [D] and k['removed_credited_under_old_rule'].tolist() == [True]
    assert run({'b': dict()}).attrs['non_ps_removed_keys'].empty

# ------------------------------------------------------------------ screen thresholds (strict, Nick's email)
def e1(edits=None, **kw):
    o = run({'a': dict(edits=edits or {}, **kw)})
    return bool(o.loc['a', 'sbt_e1']) if has(o, 'a') else False

def test_fio2_exactly_0_50_fails_and_0_49_passes_screen_1():
    # only the 07:00 record carries the value, the other hours stay low, so screen 2 passes either way and the row exists
    assert not e1({at(7): dict(fio2_set=.5)}) and e1({at(7): dict(fio2_set=.49)})

def test_peep_exactly_10_fails_and_9_passes_screen_1():
    assert not e1({at(7): dict(peep_set=10.)}) and e1({at(7): dict(peep_set=9.)})

def test_missing_peep_or_fio2_passes():
    assert e1({at(7): dict(peep_set=np.nan, fio2_set=np.nan)})

def test_ph_and_spo2_only_count_when_charted_in_the_prior_6_hours():
    assert not e1(ph=[(at(3), 7.19)]) and e1(ph=[(at(3), 7.2)]) and e1(ph=[(at(0, 59), 7.0)])             # 6 h 1 min before 07:00: stale, passes
    assert not e1(ph=[(at(1), 7.0)])                                                                         # exactly 6 h old: still counts
    assert not e1(spo2=[(at(5), 87.)]) and e1(spo2=[(at(5), 88.)])
    assert e1(ph=[(at(8), 6.9)])                                                                             # charted after the screen time: not used

def test_24_hours_since_intubation_edge():
    assert e1(intub=at(7, day=D - pd.Timedelta(days=1)))                                                      # exactly 24 h before 07:00
    assert not e1(intub=at(7, 1, day=D - pd.Timedelta(days=1)))                                               # 23 h 59 min

def test_whole_screen_window_must_be_on_imv_and_a_gap_beyond_the_cap_fails():
    sh, resp, intub, para, ph, spo2, ext = build({'a': dict(end=at(23))})
    full = sm.sbt_shifts(sh, resp, intub, para, ph, spo2, ext).set_index(H)
    assert full.loc['a', 'sbt_e1']
    gap = resp[~((resp['ts'] > at(-2)) & (resp['ts'] < at(6, 30)))]          # no record between 22:00 and 06:30: a gap of 8.5 h (cap 4 h)
    out = sm.sbt_shifts(sh, gap, intub, para, ph, spo2, ext).set_index(H)
    assert has(out, 'a') and not out.loc['a', 'sbt_e1'] and out.loc['a', 'sbt_s2']      # screen 1 fails, screen 2 still opens the row

# ------------------------------------------------------------------ chance window edges
def test_a_ps_record_exactly_at_13_00_is_chance_2_and_at_12_59_is_chance_1():
    r = run({'a': dict(edits={at(13): PS_REC()})}).loc['a']
    assert not r['sbt_t1_without_limits'] and r['sbt_t2_without_limits']
    r = run({'a': dict(add=[(at(12, 59), PS_REC())])}).loc['a']
    assert r['sbt_t1_without_limits'] and not r['sbt_t2_without_limits']

def test_19_00_is_outside_both_chances_and_18_59_is_chance_2():
    r = run({'a': dict(edits={at(19): PS_REC()})}).loc['a']
    assert not r['sbt_performed']
    r = run({'a': dict(add=[(at(18, 59), PS_REC())])}).loc['a']
    assert r['sbt_t2_without_limits']

def test_paralytic_two_hour_lookback_edge_for_a_trial():
    # dose at 07:00, stop (dose 0) at 08:00 -> runs [07:00, 08:00). PS at 10:00: 08:00 > 10:00 - 2 h is false -> clear. Stop at 08:01 blocks it.
    c1 = dict(edits={at(10): PS_REC()}, para=[(at(7), 5.), (at(8), 0.)])
    assert run({'a': c1}).loc['a', 'sbt_t1_without_limits']
    c2 = dict(edits={at(10): PS_REC()}, para=[(at(7), 5.), (at(8, 1), 0.)])
    assert not run({'a': c2}).loc['a', 'sbt_t1_without_limits']

def test_t_piece_patterns_and_limits():
    for nm in ['t-piece', 'tpiece', 't piece']:
        r = run({'a': dict(edits={at(9): dict(mode_category='other', mode_name=nm, peep_set=np.nan)})}).loc['a']
        assert r['sbt_t1_without_limits'] and r['sbt_t1_with_limits'], nm                                   # T-piece is exempt from the limits
    r = run({'a': dict(edits={at(9): PS_REC(pressure_support_set=12.)})}).loc['a']
    assert r['sbt_t1_without_limits'] and not r['sbt_t1_with_limits'] and r['sbt_performed'] and not r['sbt_performed_with_limits']
    r = run({'a': dict(edits={at(9): PS_REC(pressure_support_set=12.)})}, apply_limits=True).loc['a']
    assert not r['sbt_performed'] and r['sbt_performed_without_limits']                                      # the sensitivity switch
    r = run({'a': dict(edits={at(9): PS_REC(pressure_support_set=np.nan)})}).loc['a']
    assert r['sbt_t1_without_limits'] and not r['sbt_t1_with_limits']                                       # blank PS fails the limits only

def test_hospitalizations_do_not_interact_and_empty_input_is_well_formed():
    o = run({'a': dict(edits={at(9): PS_REC()}), 'b': dict()})
    assert o.loc['a', 'sbt_performed'] and not o.loc['b', 'sbt_performed']
    sh, resp, intub, para, ph, spo2, ext = build({'a': dict()})
    out = sm.sbt_shifts(sh.iloc[0:0], resp, intub, para, ph, spo2, ext)
    assert out.empty and 'sbt_performed' in out.columns

def test_shift_start_hour_changes_the_windows():
    # with a calendar-day shift (start hour 0), the screen window is 18:00-00:00 of the previous day
    sh, resp, intub, para, ph, spo2, ext = build({'a': dict(edits={at(3): PS_REC()})})
    out = sm.sbt_shifts(sh, resp, intub, para, ph, spo2, ext, start_hour=0).set_index(H)
    assert out.loc['a', 'met_time'] == D and out.loc['a', 'sbt_t1_without_limits']

if __name__ == '__main__':
    fns = [v for k, v in sorted(globals().items()) if k.startswith('test_') and callable(v)]
    for f in fns:
        f()
    print(f'{len(fns)} sbt shift tests passed')
