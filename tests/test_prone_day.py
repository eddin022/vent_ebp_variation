"""Hand-built ground-truth cases for prone_day.py. Run: python tests/test_prone_day.py  (or pytest tests/)."""
import os, sys
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
import numpy as np
import pandas as pd
import prone_day as pdy

H = 'hospitalizations_joined_id'
D0 = pd.Timestamp('2020-03-02')           # a Monday; "intubation" is D0 00:00 unless stated
def t(day, hhmm='00:00'):
    return D0 + pd.Timedelta(days=day) + pd.Timedelta(hours=int(hhmm[:2]), minutes=int(hhmm[3:]))

def pos(rows, pid='A'):
    return pd.DataFrame([dict(hospitalizations_joined_id=pid, pos_dttm=ts, position_category=c) for ts, c in rows])

def gas(rows, pid='A', fio2=0.8, peep=8, intub=None):
    """rows: (timestamp, pf)  -> gases already paired with a vent hour"""
    return pd.DataFrame([dict(hospitalizations_joined_id=pid, abg_dttm=ts, pf_ratio=pf, po2_arterial=pf * fio2,
                              fio2_set=f, peep_set=p, intubation_local=intub or D0)
                         for ts, pf, *rest in rows for f, p in [(rest[0] if rest else fio2, rest[1] if len(rest) > 1 else peep)]])

def run(gases, position, **kw):
    g = pdy.add_supine_flag(gases, position)
    g = pdy.flag_gases(g, None, **kw)
    eps = pdy.build_prone_episodes(position)
    return g, eps, pdy.qualifying_days(g, eps)

# ---------- credit / ding ----------
def test_supine_gas_then_prone_is_credit():
    g, eps, d = run(gas([(t(1, '10:00'), 100)]), pos([(t(1, '06:00'), 'not_prone'), (t(1, '11:00'), 'prone')]))
    assert len(d) == 1 and d.loc[0, 'prone_credit'] and d.loc[0, 'hours_to_prone'] == 1.0

def test_supine_gas_never_proned_is_ding():
    g, eps, d = run(gas([(t(1, '10:00'), 100)]), pos([(t(1, '06:00'), 'not_prone')]))
    assert len(d) == 1 and not d.loc[0, 'prone_credit'] and np.isnan(d.loc[0, 'hours_to_prone'])

def test_prone_start_before_gas_does_not_count():
    g, eps, d = run(gas([(t(1, '10:00'), 100)]), pos([(t(1, '06:00'), 'not_prone'), (t(1, '07:00'), 'prone'), (t(1, '09:00'), 'not_prone')]))
    assert len(d) == 1 and not d.loc[0, 'prone_credit']      # proned at 07:00, flipped, gas 10:00, left supine

def test_morning_prone_flip_gas_reprone_credit_or_ding():
    base = [(t(1, '00:00'), 'prone'), (t(1, '13:00'), 'not_prone')]
    g, eps, d = run(gas([(t(1, '14:00'), 100)]), pos(base + [(t(1, '15:00'), 'prone')]))
    assert d.loc[0, 'prone_credit']
    g, eps, d = run(gas([(t(1, '14:00'), 100)]), pos(base))
    assert len(d) == 1 and not d.loc[0, 'prone_credit']

def test_day_spent_prone_has_no_row():
    # prone midnight to 16:00, flipped, qualifying gas 17:30 is outside the window; a gas at 12:00 is drawn while prone
    g, eps, d = run(gas([(t(1, '12:00'), 100), (t(1, '17:30'), 100)]), pos([(t(1, '00:00'), 'prone'), (t(1, '16:00'), 'not_prone')]))
    assert d.empty

def test_midnight_ends_the_day():
    p23 = pos([(t(1, '06:00'), 'not_prone'), (t(1, '23:50'), 'prone')])
    p00 = pos([(t(1, '06:00'), 'not_prone'), (t(2, '00:10'), 'prone')])
    assert run(gas([(t(1, '16:00'), 100)]), p23)[2].loc[0, 'prone_credit']
    assert not run(gas([(t(1, '16:00'), 100)]), p00)[2].loc[0, 'prone_credit']

# ---------- gas criteria and window ----------
def test_window_edges():
    p = pos([(t(1, '00:00'), 'not_prone')])
    times = ['06:59', '07:00', '16:59', '17:00']
    g, _, d = run(gas([(t(1, x), 100) for x in times]), p)
    assert g['qualifying'].tolist() == [False, True, True, False]
    g, _, d = run(gas([(t(1, x), 100) for x in times]), p, end_hour=19)
    assert g['qualifying'].tolist() == [False, True, True, True]

def test_physiology_thresholds():
    p = pos([(t(1, '00:00'), 'not_prone')])
    g, _, _ = run(gas([(t(1, '09:00'), 150), (t(1, '10:00'), 151), (t(1, '11:00'), 100, 0.8, 4), (t(1, '12:00'), 100, 0.55, 8), (t(1, '13:00'), 100, 0.6, 5)]), p)
    assert g['qualifying'].tolist() == [True, False, False, False, True]

def test_no_earlier_position_record_is_excluded():
    g, _, d = run(gas([(t(1, '10:00'), 100)]), pos([(t(1, '11:00'), 'not_prone')]))
    assert d.empty and g['last_position'].isna().all()

def test_several_gases_first_one_sets_the_clock_and_diagnostic():
    p = pos([(t(1, '00:00'), 'not_prone'), (t(1, '09:00'), 'prone'), (t(1, '12:00'), 'not_prone')])
    g, eps, d = run(gas([(t(1, '08:00'), 100), (t(1, '13:00'), 100)]), p)
    assert len(d) == 1 and d.loc[0, 'n_qualifying_gases'] == 2 and d.loc[0, 'prone_credit'] and d.loc[0, 'n_gases_after_prone_start'] == 1

def test_pairing_uses_the_hour_containing_the_draw():
    po2 = pd.DataFrame([dict(hospitalizations_joined_id='A', abg_dttm=t(1, '10:30'), po2_arterial=70.0)])
    hourly = pd.DataFrame([dict(hospitalizations_joined_id='A', hour_ts=t(1, '10:00'), fio2_set=0.8, peep_set=8),
                           dict(hospitalizations_joined_id='A', hour_ts=t(1, '11:00'), fio2_set=1.0, peep_set=14)])
    out = pdy.pair_gases_with_vent_hour(po2, hourly)
    assert out.loc[0, 'fio2_set'] == 0.8 and abs(out.loc[0, 'pf_ratio'] - 87.5) < 1e-9
    far = po2.assign(abg_dttm=t(1, '13:30'))                    # 2.5 h after the last hourly row -> no pair
    assert pdy.pair_gases_with_vent_hour(far, hourly).empty

def test_ecmo_trach_cut():
    gs = pd.concat([gas([(t(1, '10:00'), 100), (t(2, '10:00'), 100)]), gas([(t(1, '10:00'), 100)], pid='B')])
    first = pd.DataFrame([dict(hospitalizations_joined_id='A', ecmo_first_dttm=t(2, '00:00'))])
    out = pdy.drop_gases_from(gs, first, 'ecmo_first_dttm')
    assert out.groupby(H).size().to_dict() == {'A': 1, 'B': 1}

# ---------- entry gate ----------
def gate(rows, position, **kw):
    g = pdy.add_supine_flag(gas(rows), position); g = pdy.flag_gases(g, None)
    return pdy.entry_gate(g, position, pdy.build_prone_episodes(position), **kw).iloc[0]

def test_sustained_via_any_hour_gases():
    p = pos([(t(0, '00:00'), 'not_prone')])
    r = gate([(t(0, '20:00'), 100), (t(1, '16:00'), 100)], p)             # hour 20 and hour 40 (20 h later), both outside daytime
    assert r['prone_entry_first_in_window'] and r['prone_entry_sustained'] and r['prone_cohort_entry']

def test_second_gas_must_be_12_to_24_h_after_the_first():
    p = pos([(t(0, '00:00'), 'not_prone')])
    ok = lambda second: gate([(t(0, '10:00'), 100), (second, 100)], p)['prone_entry_sustained']
    assert not ok(t(0, '21:59'))          # 11 h 59 min later: too soon
    assert ok(t(0, '22:00'))              # exactly 12 h: in (inclusive)
    assert ok(t(1, '10:00'))              # exactly 24 h: in (inclusive)
    assert not ok(t(1, '10:01'))          # 24 h 1 min: too late

def test_first_gas_must_be_within_36_h_of_intubation():
    p = pos([(t(0, '00:00'), 'not_prone')])
    assert gate([(t(1, '11:59'), 100), (t(2, '11:59'), 100)], p)['prone_entry_sustained']          # first at hour 35:59
    r = gate([(t(1, '12:00'), 100), (t(2, '12:00'), 100)], p)                                         # first at hour 36:00
    assert not r['prone_entry_first_in_window'] and not r['prone_entry_sustained'] and not r['prone_cohort_entry']

def test_a_late_second_pair_does_not_rescue_a_late_first_gas():
    # the FIRST qualifying gas (hour 40) decides the window; hours 40 and 60 would be a valid pair but the first is outside 36 h
    p = pos([(t(0, '00:00'), 'not_prone')])
    assert not gate([(t(1, '16:00'), 100), (t(2, '12:00'), 100)], p)['prone_cohort_entry']

def test_second_gas_is_not_capped_at_72_h():
    p = pos([(t(0, '00:00'), 'not_prone')])
    assert gate([(t(1, '11:00'), 100), (t(2, '10:00'), 100)], p)['prone_entry_sustained']          # hour 35 then hour 58; fine
    assert gate([(t(1, '10:00'), 100), (t(2, '09:00'), 100)], p)['prone_entry_sustained']

def test_proned_within_24h_exception():
    p = pos([(t(0, '00:00'), 'not_prone'), (t(0, '20:00'), 'prone')])
    for rule in ('any_record', 'new_start'):
        r = gate([(t(0, '10:00'), 100)], p, prone_rule=rule)
        assert r['prone_entry_proned24'] and r['prone_cohort_entry'] and not r['prone_entry_sustained']

def test_proned_exception_also_needs_the_first_gas_within_36_h():
    p = pos([(t(0, '00:00'), 'not_prone'), (t(2, '08:00'), 'prone')])
    r = gate([(t(1, '20:00'), 100)], p)                                   # first gas at hour 44, proned 12 h later
    assert not r['prone_entry_proned24'] and not r['prone_cohort_entry']

def test_procedural_stay_in_the_48_h_before_the_first_gas_excludes():
    p = pos([(t(0, '00:00'), 'not_prone')])
    rows = [(t(0, '20:00'), 100), (t(1, '16:00'), 100)]                   # first gas 20:00 day 0, sustained
    proc = lambda a, b: pd.DataFrame([dict(hospitalizations_joined_id='A', in_dttm=a, out_dttm=b)])
    assert gate(rows, p, procedural=proc(t(-1, '22:00'), t(-1, '23:00')))['prone_entry_procedural']      # 22 h before the gas
    assert gate(rows, p, procedural=proc(t(-2, '19:00'), t(-2, '20:00')))['prone_entry_procedural']      # ends exactly 48 h before: inside (inclusive)
    assert not gate(rows, p, procedural=proc(t(-2, '19:00'), t(-2, '19:59')))['prone_entry_procedural']  # ended 48 h 1 min before
    assert gate(rows, p, procedural=proc(t(-3), t(0, '19:00')))['prone_entry_procedural']                # stay spans the window start
    assert not gate(rows, p, procedural=proc(t(0, '20:01'), t(0, '23:00')))['prone_entry_procedural']    # starts after the gas
    r = gate(rows, p, procedural=proc(t(-1, '22:00'), t(-1, '23:00')))
    assert r['prone_entry_sustained'] and not r['prone_cohort_entry']                                    # physiology passes, procedural vetoes
    assert not gate(rows, p, procedural=proc(t(-1, '22:00'), t(-1, '23:00')).assign(hospitalizations_joined_id='B'))['prone_entry_procedural']

def test_never_proned_single_gas_is_dropped():
    r = gate([(t(0, '10:00'), 100)], pos([(t(0, '00:00'), 'not_prone')]))
    assert not r['prone_cohort_entry']

def test_already_prone_at_first_gas_depends_on_rule():
    p = pos([(t(0, '06:00'), 'prone')])                                    # proned 06:00, stays prone; gas 08:00
    assert gate([(t(0, '08:00'), 100)], p, prone_rule='any_record')['prone_entry_proned24']
    assert not gate([(t(0, '08:00'), 100)], p, prone_rule='new_start')['prone_entry_proned24']   # new start was before the gas

def test_prone_ended_before_gas_does_not_count_under_either_rule():
    p = pos([(t(0, '02:00'), 'prone'), (t(0, '05:00'), 'not_prone')])
    for rule in ('any_record', 'new_start'):
        assert not gate([(t(0, '10:00'), 100)], p, prone_rule=rule)['prone_entry_proned24']

def test_bad_rule_raises():
    try: gate([(t(0, '10:00'), 100)], pos([(t(0, '00:00'), 'not_prone')]), prone_rule='x'); raise AssertionError
    except ValueError: pass

# ---------- day one / day complete ----------
def test_day_one_flag_and_hours_since_intubation():
    p = pos([(t(0, '00:00'), 'not_prone')])
    g, eps, d = run(gas([(t(1, '10:00'), 100), (t(3, '10:00'), 100)]), p)
    d = pdy.mark_day_one(d)
    assert d['prone_day_one'].tolist() == [True, False] and d['hours_since_intubation_first'].tolist() == [34.0, 82.0]

def test_day_complete():
    p = pos([(t(1, '00:00'), 'not_prone')])
    g, eps, d = run(gas([(t(1, '10:00'), 100)]), p)
    ok = dict(hospitalizations_joined_id='A', ep1_end_local=t(5), discharge_local=t(9), death_date=pd.NaT, ecmo_first_dttm=pd.NaT)
    def dc(**kw): return pdy.add_day_complete(d, pd.DataFrame([{**ok, **kw}])).loc[0, 'day_complete']
    assert dc()
    assert not dc(ep1_end_local=t(1, '15:00'))                  # extubated that afternoon
    assert not dc(discharge_local=t(1, '18:00'))
    assert not dc(ecmo_first_dttm=t(1, '20:00'))
    assert not dc(death_date=t(1))                              # died that day; death_dttm itself is 00:00 and is not compared
    assert dc(death_date=t(4))                                   # died days later: the day was fully observed

def test_credited_day_is_complete_even_if_cut_short():
    p = pos([(t(1, '00:00'), 'not_prone'), (t(1, '11:00'), 'prone')])
    g, eps, d = run(gas([(t(1, '10:00'), 100)]), p)
    out = pdy.add_day_complete(d, pd.DataFrame([dict(hospitalizations_joined_id='A', ep1_end_local=t(1, '12:00'), discharge_local=t(9), death_date=pd.NaT, ecmo_first_dttm=pd.NaT)]))
    assert out.loc[0, 'day_complete']

def test_hospitalizations_do_not_interact():
    gs = pd.concat([gas([(t(1, '10:00'), 100)], pid='A'), gas([(t(1, '10:00'), 100)], pid='B')])
    p = pd.concat([pos([(t(1, '06:00'), 'not_prone'), (t(1, '11:00'), 'prone')], 'A'), pos([(t(1, '06:00'), 'not_prone')], 'B')])
    g, eps, d = run(gs, p)
    assert d.set_index(H)['prone_credit'].to_dict() == {'A': True, 'B': False}

def test_episode_builder():
    p = pos([(t(0, '00:00'), 'not_prone'), (t(0, '01:00'), 'prone'), (t(0, '02:00'), 'prone'), (t(0, '03:00'), 'not_prone'), (t(0, '04:00'), 'prone')])
    e = pdy.build_prone_episodes(p)
    assert e['episode_start'].tolist() == [t(0, '01:00'), t(0, '04:00')] and e['episode_end'].tolist() == [t(0, '02:00'), t(0, '04:00')]


# ---------- regression tests added in the audit ----------
def test_first_gas_with_no_position_record_keeps_its_own_position_in_entry_gate():
    # first qualifying gas (hour 10) has NO earlier position record; a later gas (hour 30) is drawn while already prone.
    # groupby().first() would skip the NaN and report 'prone' for the first gas, wrongly passing the already-prone rule.
    p = pos([(t(0, '12:00'), 'prone')])                    # first record is AFTER the first gas
    g = pdy.add_supine_flag(gas([(t(0, '10:00'), 100), (t(1, '16:00'), 100)]), p); g = pdy.flag_gases(g, None)
    assert g.loc[0, 'last_position'] != g.loc[0, 'last_position']          # NaN for the first gas
    r = pdy.entry_gate(g, p, pdy.build_prone_episodes(p), prone_rule='any_record').iloc[0]
    # proned at 12:00, within 24 h of the first gas (10:00): this passes via the prone record, not via 'already prone at the gas'
    assert r['prone_entry_proned24']
    p2 = pos([(t(1, '16:00'), 'prone')])                    # prone only at the SECOND gas, > 24 h after the first
    g2 = pdy.add_supine_flag(gas([(t(0, '10:00'), 100), (t(1, '16:00'), 100)]), p2); g2 = pdy.flag_gases(g2, None)
    r2 = pdy.entry_gate(g2, p2, pdy.build_prone_episodes(p2), prone_rule='any_record').iloc[0]
    assert not r2['prone_entry_proned24'], 'the first gas had no position record; a later prone gas must not leak in'
    assert r2['first_qualifying_gas_dttm'] == t(0, '10:00')

def test_no_qualifying_gases_gives_empty_but_well_formed_tables():
    g, eps, d = run(gas([(t(1, '10:00'), 300)]), pos([(t(1, '06:00'), 'not_prone')]))
    assert d.empty and {'prone_credit', 'prone_opportunity', 'n_gases_after_prone_start', 'credit_start'} <= set(d.columns)
    d = pdy.add_day_complete(pdy.mark_day_one(d), pd.DataFrame([dict(hospitalizations_joined_id='A', ep1_end_local=t(5), discharge_local=t(9), death_date=pd.NaT, ecmo_first_dttm=pd.NaT)]))
    assert d.empty and 'day_complete' in d.columns
    gate_ = pdy.entry_gate(g, pos([(t(1, '06:00'), 'not_prone')]), eps)
    assert gate_.empty and 'prone_cohort_entry' in gate_.columns

def test_vent_through_the_last_hour_of_the_day_is_a_complete_day():
    # ep1_end_local is the END of the last ventilated hour (23:59:59 for hour 23): vent through hour 23 observed the whole day
    p = pos([(t(1, '00:00'), 'not_prone')])
    g, eps, d = run(gas([(t(1, '10:00'), 100)]), p)
    out = pdy.add_day_complete(d, pd.DataFrame([dict(hospitalizations_joined_id='A', ep1_end_local=t(1, '23:59') + pd.Timedelta(seconds=59), discharge_local=t(9), death_date=pd.NaT, ecmo_first_dttm=pd.NaT)]))
    assert out.loc[0, 'day_complete']
    out = pdy.add_day_complete(d, pd.DataFrame([dict(hospitalizations_joined_id='A', ep1_end_local=t(1, '22:59') + pd.Timedelta(seconds=59), discharge_local=t(9), death_date=pd.NaT, ecmo_first_dttm=pd.NaT)]))
    assert not out.loc[0, 'day_complete']

def test_same_timestamp_prone_and_not_prone_does_not_crash_and_is_deterministic():
    p = pos([(t(1, '10:00'), 'not_prone'), (t(1, '10:00'), 'prone')])
    g, eps, d = run(gas([(t(1, '10:00'), 100)]), p)
    assert g.loc[0, 'last_position'] in ('prone', 'not_prone')

def test_gas_exactly_at_midnight_belongs_to_the_new_day_and_is_outside_window():
    g, _, d = run(gas([(t(2, '00:00'), 100)]), pos([(t(1, '00:00'), 'not_prone')]))
    assert d.empty

# ---------- covariates measured at the gas (11/03) ----------
def test_covariates_are_taken_at_the_first_gas_not_the_daily_minimum():
    p = pos([(t(1, '06:00'), 'not_prone')])
    g, eps, d = run(gas([(t(1, '10:00'), 100), (t(1, '15:00'), 90)], fio2=0.8), p)
    ph = pd.DataFrame([dict(hospitalizations_joined_id='A', lab_dttm=t(1, '10:00'), value=7.31),         # same draw as the gas
                       dict(hospitalizations_joined_id='A', lab_dttm=t(1, '20:00'), value=7.05)])      # later, after proning: must not be used
    pco2 = pd.DataFrame([dict(hospitalizations_joined_id='A', lab_dttm=t(1, '09:50'), value=48.0)])
    spo2 = pd.DataFrame([dict(hospitalizations_joined_id='A', spo2_dttm=t(1, '09:30'), spo2=92.0),
                         dict(hospitalizations_joined_id='A', spo2_dttm=t(1, '10:30'), spo2=99.0)])    # after the gas: must not be used
    out = pdy.covariates_at_gas(d, ph, pco2, spo2).iloc[0]
    assert out['prone_ph'] == 7.31 and out['prone_pco2'] == 48.0
    assert abs(out['prone_sf_ratio'] - 92.0 / 0.8) < 1e-9

def test_covariates_never_use_a_value_recorded_after_the_gas():
    # 11/03: nothing after the gas may enter, however close. Before, a pH 5 minutes AFTER the gas was the 'nearest' and was used.
    p = pos([(t(1, '06:00'), 'not_prone')])
    g, eps, d = run(gas([(t(1, '10:00'), 100)], fio2=0.8), p)
    ph = pd.DataFrame([dict(hospitalizations_joined_id='A', lab_dttm=t(1, '09:40'), value=7.28),
                       dict(hospitalizations_joined_id='A', lab_dttm=t(1, '10:05'), value=7.05)])      # 5 min after: closer, but must not be used
    pco2 = pd.DataFrame([dict(hospitalizations_joined_id='A', lab_dttm=t(1, '10:01'), value=61.0)])     # only value is 1 min after: NaN
    out = pdy.covariates_at_gas(d, ph, pco2, None).iloc[0]
    assert out['prone_ph'] == 7.28
    assert np.isnan(out['prone_pco2'])

def test_bmi_uses_the_latest_weight_at_or_before_the_gas():
    p = pos([(t(1, '06:00'), 'not_prone')])
    g, eps, d = run(gas([(t(1, '10:00'), 100)]), p)
    w = pd.DataFrame([dict(hospitalizations_joined_id='A', weight_dttm=t(0, '12:00'), weight_kg=100.0),
                      dict(hospitalizations_joined_id='A', weight_dttm=t(1, '10:00'), weight_kg=90.0),     # exactly at the gas: allowed
                      dict(hospitalizations_joined_id='A', weight_dttm=t(1, '10:01'), weight_kg=60.0)])    # after the gas: must not be used
    h = pd.DataFrame([dict(hospitalizations_joined_id='A', height_cm=180.0)])
    out = pdy.covariates_at_gas(d, None, None, None, w, h).iloc[0]
    assert abs(out['prone_bmi'] - round(90.0 / 1.8 ** 2, 2)) < 1e-9
    only_later = w[w['weight_dttm'] > t(1, '10:00')]
    assert np.isnan(pdy.covariates_at_gas(d, None, None, None, only_later, h).iloc[0]['prone_bmi'])

def test_covariates_missing_outside_tolerance_stay_nan():
    p = pos([(t(1, '06:00'), 'not_prone')])
    g, eps, d = run(gas([(t(1, '10:00'), 100)]), p)
    ph = pd.DataFrame([dict(hospitalizations_joined_id='A', lab_dttm=t(1, '09:29'), value=7.31)])         # more than 30 min before
    spo2 = pd.DataFrame([dict(hospitalizations_joined_id='A', spo2_dttm=t(1, '08:59'), spo2=92.0)])      # more than 1 h before
    out = pdy.covariates_at_gas(d, ph, None, spo2).iloc[0]
    assert np.isnan(out['prone_ph']) and np.isnan(out['prone_pco2']) and np.isnan(out['prone_sf_ratio'])

def test_value_in_interval_and_carry_columns():
    p = pos([(t(1, '06:00'), 'not_prone')])
    gs = gas([(t(1, '10:00'), 100)]); gs['hospital_id'] = 'H2'
    g = pdy.flag_gases(pdy.add_supine_flag(gs, p), None)
    d = pdy.qualifying_days(g, pdy.build_prone_episodes(p), carry=['hospital_id'])
    assert d.loc[0, 'hospital_id_first'] == 'H2'
    iv = pd.DataFrame([dict(hospitalizations_joined_id='A', in_dttm=t(1, '00:00'), out_dttm=t(1, '09:59'), icu_type='medical_icu'),
                       dict(hospitalizations_joined_id='A', in_dttm=t(1, '10:00'), out_dttm=t(2, '00:00'), icu_type='general_icu')])
    assert pdy.value_in_interval(d, iv, 'icu_type', 'prone_icu_type').loc[0, 'prone_icu_type'] == 'general_icu'
    assert pd.isna(pdy.value_in_interval(d, iv.iloc[:1], 'icu_type', 'prone_icu_type').loc[0, 'prone_icu_type'])   # stay ended before the gas

def test_value_in_interval_handles_overlapping_stays():
    # a long stay that still covers the gas must not be hidden by a later-starting stay that already ended
    p = pos([(t(1, '06:00'), 'not_prone')])
    g = pdy.flag_gases(pdy.add_supine_flag(gas([(t(1, '10:00'), 100)]), p), None)
    d = pdy.qualifying_days(g, pdy.build_prone_episodes(p))
    iv = pd.DataFrame([dict(hospitalizations_joined_id='A', in_dttm=t(0), out_dttm=t(3), icu_type='medical_icu'),
                       dict(hospitalizations_joined_id='A', in_dttm=t(1, '02:00'), out_dttm=t(1, '04:00'), icu_type='general_icu'),
                       dict(hospitalizations_joined_id='B', in_dttm=t(0), out_dttm=t(3), icu_type='mixed_specialty')])
    assert pdy.value_in_interval(d, iv, 'icu_type', 'prone_icu_type').loc[0, 'prone_icu_type'] == 'medical_icu'

def test_episode_gap_any_supine_record_starts_a_new_episode():
    # a single not_prone record between two prone records splits them, however short the supine interval
    p = pos([(t(1, '08:00'), 'prone'), (t(1, '08:05'), 'not_prone'), (t(1, '08:06'), 'prone')])
    eps = pdy.build_prone_episodes(p)
    assert len(eps) == 2

def test_timing_diagnostics_counts_afternoon_gases_and_post_midnight_pronings():
    # A: 16:00 gas, proned 00:10 next day -> ding that a 06:00 window would credit.  B: 08:00 gas, proned 09:00 -> credit.
    # C: 13:00 gas, never proned -> ding, afternoon.
    p = pd.concat([pos([(t(1, '06:00'), 'not_prone'), (t(2, '00:10'), 'prone')], 'A'),
                   pos([(t(1, '06:00'), 'not_prone'), (t(1, '09:00'), 'prone')], 'B'),
                   pos([(t(1, '06:00'), 'not_prone')], 'C')])
    gs = pd.concat([gas([(t(1, '16:00'), 100)], 'A'), gas([(t(1, '08:00'), 100)], 'B'), gas([(t(1, '13:00'), 100)], 'C')])
    g, eps, d = run(gs, p)
    out, by_hour = pdy.timing_diagnostics(d, eps)
    assert out['opportunity_days'] == 3 and out['first_gas_at_or_after_noon'] == 2 and out['first_gas_at_or_after_14'] == 1
    assert out['days_first_gas_before_noon'] == 1 and out['credited_first_gas_before_noon'] == 1 and out['credited_first_gas_at_or_after_noon'] == 0
    assert out['ding_days'] == 2 and out['ding_days_proned_within_early_hours_after_midnight'] == 1
    assert out['prone_episode_starts_total'] == 2 and out['prone_episode_starts_midnight_to_early_hours'] == 1
    assert set(by_hour['first_gas_hour']) == {8, 13, 16}

if __name__ == '__main__':
    fns = [v for k, v in sorted(globals().items()) if k.startswith('test_') and callable(v)]
    for f in fns: f()
    print(f'{len(fns)} prone_day tests passed (incl. audit regressions)')
