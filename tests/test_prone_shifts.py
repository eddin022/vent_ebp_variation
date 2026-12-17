"""Ground truth for prone_shift.py and shift_logic.py (plans/261110_plan.md section 4A, Phases 2 and 4). Expected values are worked out by hand.
Run: python tests/test_prone_shifts.py (or pytest tests/).
Decision IDs covered (11/24: Nick's proned-before-the-gas count, the criteria-met-owner sensitivity, variant covariates): D1, D2, D3, N3, N4, N5, N6, N7, N8, N9, Q3, Q4, Q5, Q6, Q7, Q8, Q25, Q26, M7 (the hold cap expires a stale prone record)."""
import os, sys
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
import numpy as np
import pandas as pd
from ebp import prone_shift as ps
from ebp import shift_logic as sl

H = 'hospitalizations_joined_id'
D0 = pd.Timestamp('2020-03-02 00:00')       # intubation; D0 + 3 d = 2020-03-05 00:00 ends a 72 h Time 0 window; Time 1 = 2020-03-05 07:00
S1 = pd.Timestamp('2020-03-05 07:00')        # first shift of the shift phase (S2 = 03-06 07:00, S3 = 03-07 07:00)
def at(h, base=D0): return base + pd.Timedelta(hours=h)

# ------------------------------------------------------------------ shift backbone (Phase 2)
def test_shift_boundaries_06_59_and_07_00():
    assert sl.shift_start(pd.Timestamp('2020-03-05 06:59')) == pd.Timestamp('2020-03-04 07:00')
    assert sl.shift_start(pd.Timestamp('2020-03-05 07:00')) == pd.Timestamp('2020-03-05 07:00')
    assert sl.shift_date(pd.Timestamp('2020-03-05 06:59')) == pd.Timestamp('2020-03-04')
    assert sl.shift_date(pd.Timestamp('2020-03-05 07:00')) == pd.Timestamp('2020-03-05')

def test_intubation_at_23_00_belongs_to_that_dates_shift_and_the_next_shift_starts_at_07_00():
    t = pd.Timestamp('2020-03-02 23:00')
    assert sl.shift_start(t) == pd.Timestamp('2020-03-02 07:00')
    assert sl.next_shift_start(t) == pd.Timestamp('2020-03-03 07:00')

def test_admission_at_05_00_belongs_to_the_shift_that_started_the_previous_07_00():
    assert sl.shift_start(pd.Timestamp('2020-03-02 05:00')) == pd.Timestamp('2020-03-01 07:00')

def test_next_shift_start_is_at_or_after():
    assert sl.next_shift_start(pd.Timestamp('2020-03-05 00:00')) == pd.Timestamp('2020-03-05 07:00')
    assert sl.next_shift_start(pd.Timestamp('2020-03-05 07:00')) == pd.Timestamp('2020-03-05 07:00')
    assert sl.next_shift_start(pd.Timestamp('2020-03-05 07:01')) == pd.Timestamp('2020-03-06 07:00')

def test_series_forms_match_the_scalar_forms():
    s = pd.Series(pd.to_datetime(['2020-03-05 06:59', '2020-03-05 07:00', '2020-03-05 23:59']))
    assert sl.shift_start(s).tolist() == [pd.Timestamp('2020-03-04 07:00'), pd.Timestamp('2020-03-05 07:00'), pd.Timestamp('2020-03-05 07:00')]
    assert sl.shift_date(s).dt.day.tolist() == [4, 5, 5]
    assert sl.next_shift_start(s).tolist() == [pd.Timestamp('2020-03-05 07:00'), pd.Timestamp('2020-03-05 07:00'), pd.Timestamp('2020-03-06 07:00')]

def test_shift_start_hour_zero_reproduces_calendar_days():
    t = pd.Series(pd.to_datetime(['2020-03-05 00:00', '2020-03-05 06:59', '2020-03-05 23:59']))
    assert (sl.shift_start(t, 0) == t.dt.normalize()).all()
    assert (sl.shift_date(t, 0) == t.dt.normalize()).all()

def test_dst_days_wall_clock_membership():
    # 2023-03-12 (clocks forward) and 2023-11-05 (clocks back): naive local wall-clock times, so the shift is still 07:00 to 07:00 on the wall clock
    for d in ['2023-03-12', '2023-11-05']:
        assert sl.shift_start(pd.Timestamp(f'{d} 06:59')) == pd.Timestamp(d) - pd.Timedelta(hours=17)
        assert sl.shift_start(pd.Timestamp(f'{d} 07:00')) == pd.Timestamp(f'{d} 07:00')

# ------------------------------------------------------------------ position episodes (N9, Q3, Q7)
def pos(rows, pid='A'):
    return pd.DataFrame([dict(hospitalizations_joined_id=pid, pos_dttm=ts, position_category=c) for ts, c in rows]).astype({'pos_dttm': 'datetime64[ns]'})

def eps_of(rows, **kw):
    return ps.build_prone_episodes_v2(pos(rows), **kw)

def test_episode_runs_from_prone_to_the_next_not_prone_record():
    e = eps_of([(at(8), 'not_prone'), (at(10), 'prone'), (at(14), 'not_prone')])
    assert len(e) == 1 and e.loc[0, 'episode_start'] == at(10) and e.loc[0, 'episode_end'] == at(14) and not e.loc[0, 'arrived_prone']

def test_hold_cap_24_h_after_the_last_prone_record():
    e = eps_of([(at(10), 'prone'), (at(12), 'prone')])
    assert len(e) == 1 and e.loc[0, 'episode_end'] == at(36)                       # 12:00 + 24 h
    e = eps_of([(at(10), 'prone'), (at(100), 'not_prone')])
    assert e.loc[0, 'episode_end'] == at(34)                                       # not_prone is 90 h later: the cap (10 + 24) decides
    e = eps_of([(at(10), 'prone'), (at(20), 'not_prone')])
    assert e.loc[0, 'episode_end'] == at(20)                                       # not_prone first

def test_prone_records_more_than_the_cap_apart_are_separate_episodes():
    e = eps_of([(at(0), 'prone'), (at(30), 'prone')])
    assert len(e) == 2 and e.loc[0, 'episode_end'] == at(24) and e.loc[1, 'episode_start'] == at(30)

def test_supine_gap_under_one_hour_merges_and_one_hour_does_not():
    base = [(at(8), 'prone'), (at(10), 'not_prone')]
    e = eps_of(base + [(at(10) + pd.Timedelta(minutes=59), 'prone'), (at(14), 'not_prone')])
    assert len(e) == 1 and e.loc[0, 'episode_start'] == at(8) and e.loc[0, 'episode_end'] == at(14)
    e = eps_of(base + [(at(11), 'prone'), (at(14), 'not_prone')])
    assert len(e) == 2
    e = eps_of(base + [(at(10) + pd.Timedelta(minutes=59), 'prone'), (at(14), 'not_prone')], merge_gap_hours=0)
    assert len(e) == 2                                                             # the 11/03 rule: any not_prone record splits

def test_one_minute_supine_record_merges_under_n9_and_splits_under_the_old_rule():
    rows = [(at(8), 'prone'), (at(8) + pd.Timedelta(minutes=5), 'not_prone'), (at(8) + pd.Timedelta(minutes=6), 'prone')]
    assert len(eps_of(rows)) == 1
    assert len(eps_of(rows, merge_gap_hours=0)) == 2

def test_arrived_prone_marks_only_the_first_episode_of_a_hospitalization_whose_first_record_is_prone():
    e = eps_of([(at(2), 'prone'), (at(5), 'not_prone'), (at(20), 'prone'), (at(22), 'not_prone')])
    assert e['arrived_prone'].tolist() == [True, False]
    e = eps_of([(at(1), 'not_prone'), (at(2), 'prone'), (at(5), 'not_prone')])
    assert e['arrived_prone'].tolist() == [False]

def test_same_timestamp_not_prone_and_prone_is_deterministic_prone_wins():
    e = eps_of([(at(10), 'not_prone'), (at(10), 'prone'), (at(12), 'not_prone')])
    assert len(e) == 1 and e.loc[0, 'episode_start'] == at(10)

def test_episodes_per_hospitalization_and_empty_input():
    e = ps.build_prone_episodes_v2(pd.concat([pos([(at(2), 'prone')], 'A'), pos([(at(3), 'not_prone')], 'B')]))
    assert e[H].tolist() == ['A']
    e = ps.build_prone_episodes_v2(pos([(at(3), 'not_prone')]))
    assert e.empty and list(e.columns) == [H, 'episode_start', 'episode_end', 'arrived_prone']

# ------------------------------------------------------------------ state events (N3, Q6)
def gases(rows, pid='A'):
    """rows: (timestamp, pf, meets_physiology, supine)"""
    return pd.DataFrame([dict(hospitalizations_joined_id=pid, abg_dttm=ts, pf_ratio=pf, meets_physiology=m, supine=s) for ts, pf, m, s in rows]) \
        .astype({'abg_dttm': 'datetime64[ns]'})

def test_gas_events_change_state_from_the_next_whole_hour():
    ev = ps.gas_events(gases([(at(10.5), 100, True, True), (at(12.2), 200, False, True)]), at(0))
    assert ev == [(at(11), True), (at(13), False)]

def test_prone_gas_with_pf_above_150_does_not_turn_the_state_off():
    assert ps.gas_events(gases([(at(10.5), 200, False, False)]), at(0)) == []

def test_pf_exactly_150_that_meets_the_physiology_turns_on_not_off():
    assert ps.gas_events(gases([(at(10), 150, True, True)]), at(0)) == [(at(11), True)]

def test_pf_exactly_150_that_does_not_meet_the_physiology_does_not_turn_the_state_off():
    # PF 150 is not > 150: a supine gas at exactly 150 with FiO2 below 0.6 (so it does not 'meet') changes nothing; 150.01 turns it off
    assert ps.gas_events(gases([(at(10), 150, False, True)]), at(0)) == []
    assert ps.gas_events(gases([(at(10), 150.01, False, True)]), at(0)) == [(at(11), False)]

def test_supine_gas_with_pf_above_150_but_low_fio2_still_turns_the_state_off():
    assert ps.gas_events(gases([(at(10), 151, False, True)]), at(0)) == [(at(11), False)]

def test_gases_before_entry_are_not_events_and_gas_at_entry_is():
    ev = ps.gas_events(gases([(at(5), 200, False, True), (at(40), 100, True, True)]), at(40))
    assert ev == [(at(41), True)]

def test_supine_gas_that_does_not_meet_and_has_pf_at_most_150_changes_nothing():
    assert ps.gas_events(gases([(at(10), 120, False, True)]), at(0)) == []        # e.g. FiO2 below 0.6 or PEEP below 5

# ------------------------------------------------------------------ shift rows (D2, D3, N5, N8, Q5, Q25)
def make_grid(n_hours=72, start=S1, pid='A', fio2=0.8, providers=('A', 'B', 'C'), hosp='h1'):
    rows = []
    for i in range(n_hours):
        ts = start + pd.Timedelta(hours=i)
        rows.append(dict(hospitalizations_joined_id=pid, hour_ts=ts, provider=providers[min(i // 24, len(providers) - 1)] if i >= 0 else None,
                         fio2_set=fio2, hospital_id=hosp))
    return pd.DataFrame(rows).astype({'hour_ts': 'datetime64[ns]'})

def entries(pid='A', entry=None, time1=S1, path='sustained'):
    return pd.DataFrame([dict(hospitalizations_joined_id=pid, entry_dttm=entry or at(40), time1_start=time1, entry_path=path, intubation_local=D0)]) \
        .astype({'entry_dttm': 'datetime64[ns]', 'time1_start': 'datetime64[ns]', 'intubation_local': 'datetime64[ns]'})

def run(prone_rows=(), gas_rows=(), grid=None, ent=None, pid='A', pre=True, **kw):
    # pre=True: a not_prone record before everything, so the first prone record is a real start and the patient did not 'arrive prone'
    prone_rows = ([(pd.Timestamp('2020-03-01 00:00'), 'not_prone')] + list(prone_rows)) if (prone_rows and pre) else prone_rows
    g = gases(list(gas_rows), pid) if gas_rows else gases([(at(0), 300, False, True)], pid).iloc[0:0]
    e = ps.build_prone_episodes_v2(pos(list(prone_rows), pid)) if prone_rows else \
        pd.DataFrame({H: pd.Series(dtype='str'), 'episode_start': pd.Series(dtype='datetime64[ns]'), 'episode_end': pd.Series(dtype='datetime64[ns]'),
                      'arrived_prone': pd.Series(dtype=bool)})
    return ps.shift_rows(ent if ent is not None else entries(pid), grid if grid is not None else make_grid(pid=pid), g, e, **kw)

def row(df, k):
    """k = shift number 1..3 -> the row of that shift (or None)."""
    r = df[df['shift_start'] == S1 + pd.Timedelta(days=k - 1)]
    return r.iloc[0] if len(r) else None

def test_no_prone_ever_every_shift_is_a_ding_to_that_shifts_provider():
    d = run()
    assert len(d) == 3 and d['prone_credit'].tolist() == [False] * 3 and d['prone_opportunity'].all()
    assert d['provider'].tolist() == ['A', 'B', 'C'] and d['prone_exposure_hours'].tolist() == [24, 24, 24]
    assert d['prone_phase'].eq('shift').all() and d['date'].tolist() == [pd.Timestamp('2020-03-05'), pd.Timestamp('2020-03-06'), pd.Timestamp('2020-03-07')]

def test_a_prone_start_in_the_shift_credits_the_provider_at_the_start_hour():
    d = run([(at(3, S1), 'prone'), (at(13, S1), 'not_prone')])                    # prone 10:00 to 20:00 on 03-05
    r = row(d, 1)
    assert r['prone_credit'] and r['prone_opportunity'] and r['provider'] == 'A'
    assert r['prone_exposure_hours'] == 14                                          # hours 07,08,09 (3) + 20..06 (11)
    r2 = row(d, 2)
    assert not r2['prone_credit'] and r2['prone_exposure_hours'] == 24 and r2['provider'] == 'B'

def test_credit_goes_to_the_provider_at_the_start_hour_not_the_shifts_first_provider():
    grid = make_grid()
    grid.loc[grid['hour_ts'] >= at(5, S1), 'provider'] = 'X'                        # a handover at 12:00 on 03-05
    d = run([(at(6, S1), 'prone'), (at(10, S1), 'not_prone')], grid=grid)
    assert row(d, 1)['provider'] == 'X'

def test_a_start_with_under_four_exposure_hours_still_counts_and_credits():
    d = run([(at(1.33, S1), 'prone')])                                              # prone from 08:20, runs on (24 h cap)
    r = row(d, 1)
    assert r['prone_credit'] and r['prone_opportunity'] and r['prone_exposure_hours'] == 1      # only hour 07:00 is supine

def test_inherited_shift_with_enough_supine_time_is_a_ding_for_the_inheriting_provider_and_credited_only_in_the_sensitivity():
    # prone 03-06 03:00 (shift 1) until 03-06 17:00: S2 has 10 inherited hours (07..16) and 14 supine hours -> ding for B
    d = run([(at(20, S1), 'prone'), (at(34, S1), 'not_prone')])
    r1, r2 = row(d, 1), row(d, 2)
    assert r1['prone_credit'] and r1['provider'] == 'A'
    assert r2['prone_opportunity'] and not r2['prone_credit'] and r2['provider'] == 'B'
    assert r2['prone_exposure_hours'] == 14 and r2['prone_inherited_hours'] == 10
    assert r2['prone_credit_inherit'] and r2['prone_opportunity_inherit']

def test_fully_inherited_shift_is_not_an_opportunity_in_the_primary_analysis():
    d = run([(at(20, S1), 'prone'), (at(32, S1), 'prone'), (at(44, S1), 'prone'), (at(51, S1), 'not_prone')])   # prone 03-06 03:00 to 03-07 10:00, charted every 12 h
    r2 = row(d, 2)
    assert r2 is not None and not r2['prone_opportunity'] and r2['prone_exposure_hours'] == 0 and r2['prone_inherited_hours'] == 24
    assert r2['prone_opportunity_inherit'] and r2['prone_credit_inherit']
    prim = d[d['prone_opportunity']]
    assert row(prim, 2) is None                                                     # the primary sample has no S2 row
    r3 = row(d, 3)
    assert r3['prone_opportunity'] and r3['prone_inherited_hours'] == 3 and r3['prone_exposure_hours'] == 21

def test_exposure_of_three_hours_is_not_an_opportunity_and_four_is():
    # prone 03-06 06:00 (S1) until 03-07 04:00 (S2): S2 prone 07:00..03:59, supine hours 04,05,06 = 3 -> no ding
    d = run([(at(23, S1), 'prone'), (at(45, S1), 'not_prone')])
    r2 = row(d, 2)
    assert r2 is None or not r2['prone_opportunity']
    # ends at 03:00 -> supine hours 03..06 = 4 -> ding
    d = run([(at(23, S1), 'prone'), (at(44, S1), 'not_prone')])
    r2 = row(d, 2)
    assert r2['prone_opportunity'] and not r2['prone_credit'] and r2['prone_exposure_hours'] == 4

def test_start_exactly_at_07_00_belongs_to_the_new_shift_and_06_59_to_the_old_one():
    d = run([(S1 + pd.Timedelta(days=1), 'prone'), (S1 + pd.Timedelta(days=1, hours=5), 'not_prone')])
    assert row(d, 2)['prone_credit'] and not row(d, 1)['prone_credit']
    d = run([(S1 + pd.Timedelta(days=1) - pd.Timedelta(minutes=1), 'prone'), (S1 + pd.Timedelta(days=1, hours=5), 'not_prone')])
    assert row(d, 1)['prone_credit']

def test_second_start_in_the_same_shift_does_not_make_a_second_row_or_credit():
    d = run([(at(2, S1), 'prone'), (at(4, S1), 'not_prone'), (at(8, S1), 'prone'), (at(10, S1), 'not_prone')])
    assert (d['shift_start'] == S1).sum() == 1 and row(d, 1)['prone_credit']

def test_state_off_after_a_supine_gas_with_pf_above_150_and_on_again_at_the_next_qualifying_gas():
    # supine PF 200 at 03-05 05:00 (before S1) -> OFF from 06:00; qualifying gas 03-06 09:20 -> ON from 10:00
    d = run(gas_rows=[(at(-2, S1), 200, False, True), (pd.Timestamp('2020-03-06 09:20'), 100, True, True)])
    assert row(d, 1) is None                                                        # OFF all of shift 1
    r2 = row(d, 2)
    assert r2['prone_in_state_hours'] == 21 and r2['prone_exposure_hours'] == 21 and r2['provider'] == 'B'

def test_a_start_while_the_state_is_off_is_not_an_opportunity_or_a_credit():
    # supine PF 200 at 08:10 -> OFF from 09:00; prone starts 12:00. In-state hours 07,08 only (2 h): no row at all
    d = run([(at(5, S1), 'prone'), (at(9, S1), 'not_prone')], gas_rows=[(at(1.17, S1), 200, False, True)])
    assert row(d, 1) is None

def test_prone_gas_with_pf_above_150_leaves_the_state_on():
    d = run(gas_rows=[(at(3, S1), 200, False, False)])
    assert row(d, 1)['prone_in_state_hours'] == 24

def test_low_fio2_ends_the_state_only_as_a_sensitivity():
    grid = make_grid()
    grid.loc[(grid['hour_ts'] >= at(24, S1)) & (grid['hour_ts'] < at(29, S1)), 'fio2_set'] = 0.5     # FiO2 0.5 from 03-06 07:00 to 11:59, then back to 0.8
    assert len(run(grid=grid)) == 3                                                   # primary rule: low FiO2 changes nothing
    d = run(grid=grid, off_on_low_fio2=True)                                          # sensitivity: OFF at 03-06 07:00, nothing turns it on
    assert len(d) == 1 and row(d, 1) is not None
    d = run(grid=grid, off_on_low_fio2=True, gas_rows=[(at(30, S1), 100, True, True)])   # qualifying gas 03-06 13:00 -> ON from 14:00
    assert row(d, 2)['prone_in_state_hours'] == 17 and row(d, 3)['prone_in_state_hours'] == 24       # 14:00 .. 06:59 = 17 h

# ------------------------------------------------------------------ 48 h timeout (Nick 11/13 sensitivity)
def test_timeout_turns_the_state_off_48_h_after_entry_when_no_gas_meets_the_physiology():
    # entry 03-03 16:00, no gases: ON until 03-05 15:59, OFF from 03-05 16:00 -> shift 1 has 9 in-state hours (07..15), shifts 2 and 3 none
    assert len(run()) == 3
    d = run(state_timeout_hours=48)
    assert len(d) == 1 and row(d, 1)['prone_in_state_hours'] == 9 and row(d, 1)['prone_exposure_hours'] == 9 and row(d, 1)['prone_opportunity']

def test_timeout_clock_restarts_at_each_gas_meeting_the_physiology_47_h_on_49_h_off():
    # qualifying gas drawn 03-05 10:20 (draw hour 10:00): the clock restarts at 10:00, so 03-07 09:00 (47 h) is ON and 03-07 10:00 (48 h) is OFF
    d = run(gas_rows=[(at(3.33, S1), 100, True, True)], state_timeout_hours=48)
    assert row(d, 1)['prone_in_state_hours'] == 24 and row(d, 2)['prone_in_state_hours'] == 24
    assert row(d, 3) is None                                                         # shift 3 has 3 in-state hours (07..09): under 4, no ding
    d = run(gas_rows=[(at(3.33, S1), 100, True, True)], state_timeout_hours=49)
    assert row(d, 3)['prone_in_state_hours'] == 4 and row(d, 3)['prone_opportunity']   # 49 h: 07..10 ON (4 h) -> a ding

def test_a_prone_start_after_the_timeout_is_not_credited_and_a_new_qualifying_gas_turns_the_state_back_on():
    pr = [(at(27, S1), 'prone'), (at(31, S1), 'not_prone')]                          # prone 03-06 10:00 to 14:00
    assert row(run(pr), 2)['prone_credit']                                           # primary: credited
    d = run(pr, state_timeout_hours=48)
    assert row(d, 2) is None                                                         # timed out 03-05 16:00: no opportunity, no credit
    d = run(pr, gas_rows=[(at(25.5, S1), 100, True, True)], state_timeout_hours=48)  # qualifying gas 03-06 08:30 -> ON from 09:00
    assert row(d, 2)['prone_credit']

def test_variants_never_exceed_the_primary_and_land_on_the_primary_rows():
    pr = [(at(27, S1), 'prone'), (at(31, S1), 'not_prone')]
    prim = run(pr)
    t48 = run(pr, state_timeout_hours=48)
    low = run(pr, off_on_low_fio2=True)
    out, cnt = ps.variant_columns(prim, t48, 't48')
    assert len(out) == len(prim) and out['prone_opportunity_t48'].tolist() == [True, False, False]
    assert not (out['prone_credit_t48'] & ~out['prone_credit']).any() and not (out['prone_opportunity_t48'] & ~out['prone_opportunity_inherit']).any()
    assert cnt['t48_opportunity_rows'] == 1 and cnt['t48_credited_rows'] == 0 and cnt['t48_rows_provider_differs'] == 0
    out2, _ = ps.variant_columns(out, low, 'lowfio2')
    assert out2['prone_credit_lowfio2'].tolist() == out2['prone_credit'].tolist()     # FiO2 0.8 throughout: the low-FiO2 switch changes nothing
    bad = t48.assign(shift_start=t48['shift_start'] + pd.Timedelta(hours=1))
    try:
        ps.variant_columns(prim, bad, 't48'); raise AssertionError('a variant row without a primary row must fail')
    except AssertionError as e:
        assert 'no primary row' in str(e)

def test_arrived_prone_episode_is_never_a_start_and_its_hours_are_inherited():
    # first-ever record prone 03-04 12:00, not_prone 03-05 12:00: S1 hours 07..11 prone (5), start not counted
    d = run([(pd.Timestamp('2020-03-04 12:00'), 'prone'), (pd.Timestamp('2020-03-05 12:00'), 'not_prone')], pre=False)
    r1 = row(d, 1)
    assert not r1['prone_credit'] and r1['prone_inherited_hours'] == 5 and r1['prone_exposure_hours'] == 19
    assert r1['prone_credit_inherit'] and r1['prone_opportunity']

def test_an_episode_that_started_in_the_time_0_window_is_covered_not_a_start():
    d = run([(pd.Timestamp('2020-03-05 02:00'), 'prone'), (pd.Timestamp('2020-03-05 09:00'), 'not_prone')])
    r1 = row(d, 1)
    assert not r1['prone_credit'] and r1['prone_inherited_hours'] == 2 and r1['prone_exposure_hours'] == 22

def test_hospitalizations_do_not_leak_into_each_other():
    grid = pd.concat([make_grid(pid='A'), make_grid(pid='B')])
    e = pd.concat([entries('A'), entries('B')])
    g = pd.concat([gases([(at(3, S1), 200, False, True)], 'A'), gases([(at(3, S1), 100, True, True)], 'B')])
    eps = ps.build_prone_episodes_v2(pos([(at(-50), 'not_prone'), (at(3, S1), 'prone'), (at(8, S1), 'not_prone')], 'B'))
    d = ps.shift_rows(e, grid, g, eps)
    a, b = d[d[H] == 'A'], d[d[H] == 'B']
    assert not a['prone_credit'].any() and b[b['shift_start'] == S1]['prone_credit'].all()
    # A's supine PF 200 gas at 10:00 turns the state OFF from 11:00: in-state hours 07,08,09,10 = 4 (a ding, exactly the 4 h minimum), nothing later
    assert a['prone_in_state_hours'].tolist() == [4] and a['prone_exposure_hours'].tolist() == [4]

def test_late_onset_entry_carries_its_path_label_and_time1():
    d = run(ent=entries(entry=at(20), time1=pd.Timestamp('2020-03-03 07:00'), path='late_onset'), grid=make_grid(start=pd.Timestamp('2020-03-03 07:00'), n_hours=24))
    assert len(d) == 1 and d.loc[0, 'prone_entry_path'] == 'late_onset' and d.loc[0, 'shift_start'] == pd.Timestamp('2020-03-03 07:00')

def test_anchor_is_the_first_in_state_hour_with_its_fio2_hospital_and_hours_since_intubation():
    d = run(gas_rows=[(at(-2, S1), 200, False, True), (at(10, S1), 100, True, True)])   # OFF at 06:00 on 03-05; ON from 18:00
    r = row(d, 1)
    assert r['first_gas_dttm'] == at(11, S1) and r['anchor_fio2'] == 0.8 and r['anchor_hospital_id'] == 'h1'
    assert r['prone_hours_since_intubation'] == (at(11, S1) - D0) / pd.Timedelta(hours=1)

def test_no_grid_hours_after_time1_gives_no_rows_and_empty_input_is_well_formed():
    d = run(ent=entries(time1=pd.Timestamp('2030-01-01')))
    assert d.empty and list(d.columns) == ps.SHIFT_ROW_COLUMNS

def test_credit_implies_opportunity_and_inherit_flags_are_supersets():
    d = run([(at(3, S1), 'prone'), (at(40, S1), 'not_prone')])
    assert (~d['prone_credit'] | d['prone_opportunity']).all()
    assert (~d['prone_opportunity'] | d['prone_opportunity_inherit']).all() and (~d['prone_credit'] | d['prone_credit_inherit']).all()

# ------------------------------------------------------------------ Time 0 rows (N6, N7, Q3, Q4)
def gate_row(met_h=40, wend=None, path='sustained', pid='A', first_h=5, entry=True):
    met = at(met_h)
    return pd.DataFrame([dict(hospitalizations_joined_id=pid, first_qualifying_gas_dttm=at(first_h), first_qualifying_gas_hours=first_h,
                              criteria_met_dttm=met, criteria_met_hours=met_h, entry_path=path, prone_entry_sustained=path == 'sustained',
                              prone_entry_nonsustained=path == 'nonsustained', prone_entry_procedural=False,
                              time0_window_end=wend or max(at(72), met + pd.Timedelta(hours=24)), prone_cohort_entry=entry)]) \
        .astype({'first_qualifying_gas_dttm': 'datetime64[ns]', 'criteria_met_dttm': 'datetime64[ns]', 'time0_window_end': 'datetime64[ns]'})

def prov_hours(mapping, pid='A', start=D0, n=200):
    """mapping: callable(hour_index) -> provider id or None."""
    return pd.DataFrame([dict(hospitalizations_joined_id=pid, hour_ts=start + pd.Timedelta(hours=i), provider=mapping(i)) for i in range(n)]) \
        .astype({'hour_ts': 'datetime64[ns]'})

def intub(pid='A'):
    return pd.DataFrame([dict(hospitalizations_joined_id=pid, intubation_local=D0)]).astype({'intubation_local': 'datetime64[ns]'})

def t0(prone_rows=(), gate=None, mapping=None, pid='A', pre=True):
    prone_rows = ([(at(-100), 'not_prone')] + list(prone_rows)) if (prone_rows and pre) else prone_rows
    gate = gate if gate is not None else gate_row(pid=pid)
    eps = ps.build_prone_episodes_v2(pos(list(prone_rows), pid)) if prone_rows else \
        pd.DataFrame({H: pd.Series(dtype='str'), 'episode_start': pd.Series(dtype='datetime64[ns]'), 'episode_end': pd.Series(dtype='datetime64[ns]'),
                      'arrived_prone': pd.Series(dtype=bool)})
    return ps.time0_rows(gate, intub(pid), eps, prov_hours(mapping or (lambda i: 'A'), pid))

def test_time0_nobody_proned_is_a_ding_to_the_criteria_met_attending():
    r = t0().iloc[0]
    # criteria met at 40 h = 2020-03-03 16:00 -> shift 03-03 07:00; window end 72 h = 03-05 00:00 -> Time 1 = 03-05 07:00
    assert not r['prone_credit'] and r['provider'] == 'A' and r['attending_a1'] == 'A' and not r['prone_credited_to_other']
    assert r['date'] == pd.Timestamp('2020-03-03') and r['shift_start'] == pd.Timestamp('2020-03-03 07:00')
    assert r['time1_start'] == pd.Timestamp('2020-03-05 07:00') and r['prone_phase'] == 'time0' and r['prone_opportunity']

def test_time0_proned_by_the_same_attending_credits_that_attending():
    r = t0([(at(50), 'prone'), (at(55), 'not_prone')]).iloc[0]
    assert r['prone_credit'] and r['provider'] == 'A' and not r['prone_credited_to_other']

def test_time0_proned_by_a_different_attending_gives_that_attending_the_row_and_the_credit():
    mapping = lambda i: 'A' if i < 48 else 'B'                                      # B is on from hour 48
    r = t0([(at(50), 'prone'), (at(55), 'not_prone')], mapping=mapping).iloc[0]
    assert r['prone_credit'] and r['provider'] == 'B' and r['attending_a1'] == 'A' and r['prone_credited_to_other']

def test_time0_prone_before_the_criteria_met_gas_by_someone_else_still_goes_to_that_attending():
    mapping = lambda i: 'B' if i < 10 else 'A'
    r = t0([(at(3), 'prone'), (at(8), 'not_prone')], mapping=mapping).iloc[0]
    assert r['provider'] == 'B' and r['prone_credited_to_other']

def test_time0_arrived_prone_is_credited_to_a1_and_flagged():
    mapping = lambda i: 'B' if i < 10 else 'A'
    r = t0([(at(2), 'prone'), (at(8), 'not_prone')], mapping=mapping, pre=False).iloc[0]       # first-ever record is prone
    assert r['prone_credit'] and r['prone_arrived_prone'] and r['provider'] == 'A'

def test_time0_prone_at_intubation_carries_and_credits_a1():
    mapping = lambda i: 'B' if i < 10 else 'A'
    r = t0([(at(-10), 'not_prone'), (at(-5), 'prone'), (at(10), 'not_prone')], mapping=mapping).iloc[0]
    assert r['prone_credit'] and not r['prone_arrived_prone'] and r['provider'] == 'A'

def test_time0_prone_after_the_window_end_is_a_ding_and_at_the_window_end_is_credit():
    assert not t0([(at(72) + pd.Timedelta(hours=1), 'prone')]).iloc[0]['prone_credit']
    assert t0([(at(72), 'prone')]).iloc[0]['prone_credit']

def test_time0_episode_that_ended_before_intubation_does_not_count():
    assert not t0([(at(-10), 'not_prone'), (at(-8), 'prone'), (at(-2), 'not_prone')]).iloc[0]['prone_credit']

def test_time0_unknown_provider_at_the_first_start_falls_back_to_a1():
    mapping = lambda i: None if i == 50 else 'A'
    r = t0([(at(50), 'prone')], mapping=mapping).iloc[0]
    assert r['provider'] == 'A' and not r['prone_credited_to_other']

def test_time0_window_end_follows_criteria_plus_24_h_when_that_is_later():
    g = gate_row(met_h=71)                                                          # window end = 95 h
    assert t0([(at(90), 'prone')], gate=g).iloc[0]['prone_credit']
    assert not t0([(at(96), 'prone')], gate=g).iloc[0]['prone_credit']
    assert t0(gate=g).iloc[0]['time1_start'] == pd.Timestamp('2020-03-06 07:00')    # 95 h = 03-05 23:00 -> next 07:00

def test_time0_only_cohort_entry_rows_and_empty_input_are_well_formed():
    g = gate_row(entry=False)
    out = t0(gate=g)
    assert out.empty and list(out.columns) == ps.TIME0_ROW_COLUMNS

def test_time0_row_date_uses_the_criteria_met_gas_shift_even_when_credited_to_another_attending():
    mapping = lambda i: 'A' if i < 48 else 'B'
    r = t0([(at(50), 'prone')], mapping=mapping).iloc[0]
    assert r['date'] == pd.Timestamp('2020-03-03') and r['provider'] == 'B'

# ------------------------------------------------------------------ Q8: covariates of a shift row (no gas in the shift) and Q26: valid attendings only
def test_shift_row_covariates_are_the_latest_value_at_or_before_the_anchor_within_24_h_and_never_a_later_one():
    from ebp import prone_day as pdy
    anchor = pd.Timestamp('2020-03-05 07:00')
    rows = pd.DataFrame([dict(hospitalizations_joined_id='A', first_gas_dttm=anchor, fio2_first=.5, hospital_id_first='h1')]).astype({'first_gas_dttm': 'datetime64[ns]'})
    ph = pd.DataFrame([dict(hospitalizations_joined_id='A', lab_dttm=t_, value=v) for t_, v in
                       [(anchor - pd.Timedelta(hours=23, minutes=59), 7.30), (anchor - pd.Timedelta(hours=2), 7.25), (anchor + pd.Timedelta(minutes=1), 7.00),
                        (anchor - pd.Timedelta(hours=25), 7.40)]]).astype({'lab_dttm': 'datetime64[ns]'})
    out = pdy.covariates_at_gas(rows, ph, ph, None, None, None, lab_tolerance=pd.Timedelta(hours=24))
    assert out.loc[0, 'prone_ph'] == 7.25                              # the latest at or before the anchor (not the 7.00 one a minute later)
    rows2 = rows.assign(first_gas_dttm=anchor + pd.Timedelta(days=3)).astype({'first_gas_dttm': 'datetime64[ns]'})
    assert pd.isna(pdy.covariates_at_gas(rows2, ph, ph, None, None, None, lab_tolerance=pd.Timedelta(hours=24)).loc[0, 'prone_ph'])       # all older than 24 h: missing

def test_a_row_credited_to_an_attending_outside_the_base_rule_is_dropped_and_counted():
    tbl = pd.DataFrame([dict(hospitalizations_joined_id='A', prone_phase='time0', prone_provider='P'), dict(hospitalizations_joined_id='B', prone_phase='time0', prone_provider='Z'),
                        dict(hospitalizations_joined_id='C', prone_phase='time0', prone_provider=None), dict(hospitalizations_joined_id='D', prone_phase='shift', prone_provider='Z'),
                        dict(hospitalizations_joined_id='E', prone_phase='shift', prone_provider='P')])
    kept, c = ps.filter_valid_attendings(tbl, {'P'})
    assert kept['hospitalizations_joined_id'].tolist() == ['A', 'E']
    assert c == dict(rows_before=5, time0_dropped_credited_attending_not_valid=1, time0_dropped_attending_missing=1, shift_dropped_attending_not_valid_or_missing=1)

# ------------------------------------------------------------------ Nick 11/24: proned before the criteria-met gas, the criteria-met-owner sensitivity, variant covariates
def test_time0_proned_before_the_criteria_met_gas_is_flagged_with_its_owner():
    r = t0([(at(3), 'prone'), (at(8), 'not_prone')], mapping=lambda i: 'B' if i < 10 else 'A').iloc[0]      # proned at 3 h by B, criteria met at 40 h
    assert r['prone_proned_before_criteria'] and r['first_prone_start'] == at(3) and r['provider'] == 'B' and r['prone_credited_to_other'] and not r['prone_carried_prone']
    r = t0([(at(3), 'prone'), (at(8), 'not_prone')]).iloc[0]                                                  # proned before the gas by A1 itself
    assert r['prone_proned_before_criteria'] and r['provider'] == 'A' and not r['prone_credited_to_other']
    r = t0([(at(50), 'prone'), (at(55), 'not_prone')], mapping=lambda i: 'A' if i < 48 else 'B').iloc[0]   # proned after the gas, by B
    assert not r['prone_proned_before_criteria'] and r['prone_credited_to_other'] and r['first_prone_start'] == at(50)
    r = t0().iloc[0]                                                                                          # never proned
    assert not r['prone_proned_before_criteria'] and pd.isna(r['first_prone_start'])

def test_time0_arrived_or_carried_prone_counts_as_proned_before_the_gas_and_stays_with_a1():
    r = t0([(at(2), 'prone'), (at(8), 'not_prone')], mapping=lambda i: 'B' if i < 10 else 'A', pre=False).iloc[0]
    assert r['prone_arrived_prone'] and r['prone_proned_before_criteria'] and r['provider'] == 'A'
    r = t0([(at(-10), 'not_prone'), (at(-5), 'prone'), (at(10), 'not_prone')], mapping=lambda i: 'B' if i < 10 else 'A').iloc[0]
    assert r['prone_carried_prone'] and r['prone_proned_before_criteria'] and r['first_prone_start'] == at(-5) and r['provider'] == 'A'

def test_criteria_met_owner_columns_keep_a_time0_row_when_either_owner_passes_the_base_rule():
    def r(h, phase, prov, a1, credit=True):
        return dict(hospitalizations_joined_id=h, prone_phase=phase, prone_provider=prov, attending_a1=a1, prone_opportunity=True, prone_credit=credit,
                    prone_opportunity_t48=True, prone_credit_t48=credit)
    tbl = pd.DataFrame([r('A', 'time0', 'P', 'P'), r('B', 'time0', 'Z', 'P'), r('C', 'time0', 'P', 'Z'), r('D', 'time0', 'Z', 'Z'),
                        r('E', 'shift', 'P', None, False), r('F', 'shift', 'Z', None)])
    kept, c = ps.filter_valid_attendings(tbl, {'P'}, primary_flag_cols=['prone_opportunity', 'prone_credit', 'prone_opportunity_t48', 'prone_credit_t48'])
    k = kept.set_index('hospitalizations_joined_id')
    assert list(k.index) == ['A', 'B', 'C', 'E']
    # B: valid only under A1 -> out of every primary sample, in the criteria-met-owner sample with its credit (Casey 11/24: credit unchanged)
    assert not k.loc['B', 'prone_opportunity'] and not k.loc['B', 'prone_credit'] and not k.loc['B', 'prone_opportunity_t48']
    assert k.loc['B', 'prone_opportunity_a1'] and k.loc['B', 'prone_credit_a1'] and k.loc['B', 'prone_provider_a1'] == 'P'
    # C: primary only (A1 fails the rule)
    assert k.loc['C', 'prone_opportunity'] and not k.loc['C', 'prone_opportunity_a1'] and not k.loc['C', 'prone_credit_a1']
    # A: both, owned by A1 in the sensitivity; E: a shift row carries its primary values
    assert k.loc['A', 'prone_opportunity_a1'] and k.loc['A', 'prone_provider_a1'] == 'P'
    assert k.loc['E', 'prone_opportunity_a1'] and not k.loc['E', 'prone_credit_a1'] and k.loc['E', 'prone_provider_a1'] == 'P'
    assert c['time0_dropped_credited_attending_not_valid'] == 2 and c['time0_rows_a1_owner_sample'] == 2
    assert c['time0_rows_valid_only_under_a1_owner'] == 1 and c['time0_rows_valid_only_under_primary_owner'] == 1

def test_variant_covariates_are_measured_at_the_variant_rows_own_anchor():
    T = pd.Timestamp
    prim = pd.DataFrame([dict(hospitalizations_joined_id='A', prone_phase='time0', shift_start=T('2020-03-03 07:00'), first_gas_dttm=T('2020-03-03 09:00'), prone_ph=7.10),
                         dict(hospitalizations_joined_id='A', prone_phase='shift', shift_start=T('2020-03-05 07:00'), first_gas_dttm=T('2020-03-05 07:00'), prone_ph=7.20),
                         dict(hospitalizations_joined_id='A', prone_phase='shift', shift_start=T('2020-03-06 07:00'), first_gas_dttm=T('2020-03-06 07:00'), prone_ph=7.30)])
    var = pd.DataFrame([dict(hospitalizations_joined_id='A', shift_start=T('2020-03-05 07:00'), first_gas_dttm=T('2020-03-05 15:00'), prone_ph=7.25)])
    out, differs = ps.variant_covariate_columns(prim, var, 't48', ['prone_ph'])
    assert out['prone_ph_t48'].tolist() == [7.10, 7.25, 7.30] and differs == 1          # Time 0 and the row without a variant carry the primary value
    var2 = var.assign(prone_ph=np.nan)
    out2, _ = ps.variant_covariate_columns(prim, var2, 't48', ['prone_ph'])
    assert pd.isna(out2.loc[1, 'prone_ph_t48'])                                             # a variant row's missing value stays missing (imputed with its own sample)

if __name__ == '__main__':
    fns = [v for k, v in sorted(globals().items()) if k.startswith('test_') and callable(v)]
    for f in fns:
        f()
    print(f'{len(fns)} prone shift tests passed')
