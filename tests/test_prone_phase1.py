"""Phase 1 ground truth (plans/261110_plan.md, section 4A): position rule, settings window, thresholds, Barker Time 0 gate, late onset,
procedural flag. Expected values are worked out by hand beside each case. Run: python tests/test_prone_phase1.py (or pytest tests/).
Decision IDs covered: D4, D5, N1, N2, N6, Q2, Q3, Q22, Q24 (late-onset entry), M7 (stale position records) (see tests/test_decision_coverage.py)."""
import os, sys
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
import numpy as np
import pandas as pd
from ebp import prone_day as pdy

H = 'hospitalizations_joined_id'
D0 = pd.Timestamp('2020-03-02 00:00')            # intubation (first IMV record) unless stated
def at(hours): return D0 + pd.Timedelta(hours=hours)

def pos(rows, pid='A'):
    if not rows:
        return pd.DataFrame({H: pd.Series(dtype='str'), 'pos_dttm': pd.Series(dtype='datetime64[ns]'), 'position_category': pd.Series(dtype='str')})
    return pd.DataFrame([dict(hospitalizations_joined_id=pid, pos_dttm=ts, position_category=c) for ts, c in rows]).astype({'pos_dttm': 'datetime64[ns]'})

def gas(rows, pid='A', fio2=0.8, peep=8):
    """rows: (timestamp, pf[, fio2, peep]) already paired with a vent hour."""
    out = []
    for ts, pf, *rest in rows:
        f = rest[0] if rest else fio2
        p = rest[1] if len(rest) > 1 else peep
        out.append(dict(hospitalizations_joined_id=pid, abg_dttm=ts, pf_ratio=pf, po2_arterial=pf * f, fio2_set=f, peep_set=p, intubation_local=D0))
    return pd.DataFrame(out).astype({'abg_dttm': 'datetime64[ns]', 'intubation_local': 'datetime64[ns]'})

def flagged(rows, position_rows=(), pid='A', **kw):
    g = pdy.add_supine_flag(gas(rows, pid), pos(list(position_rows), pid))
    return pdy.flag_gases(g, None, start_hour=None, end_hour=None, **kw)

# ------------------------------------------------------------------ D4: position rule
def test_no_position_record_at_all_is_supine():
    g = flagged([(at(10), 100)])
    assert g.loc[0, 'supine'] and g.loc[0, 'qualifying'] and not g.loc[0, 'prone_at_gas']

def test_no_earlier_record_and_first_documented_is_prone_is_not_supine():
    g = flagged([(at(10), 100)], [(at(11), 'prone')])          # the first (and only) record is prone, charted after the gas
    assert not g.loc[0, 'supine'] and not g.loc[0, 'qualifying']

def test_no_earlier_record_and_first_documented_is_not_prone_is_supine():
    g = flagged([(at(10), 100)], [(at(11), 'not_prone')])
    assert g.loc[0, 'supine'] and g.loc[0, 'qualifying']

def test_latest_earlier_record_decides_when_there_is_one():
    g = flagged([(at(10), 100)], [(at(6), 'not_prone'), (at(8), 'prone')])
    assert not g.loc[0, 'supine'] and g.loc[0, 'prone_at_gas']
    g = flagged([(at(10), 100)], [(at(6), 'prone'), (at(8), 'not_prone')])
    assert g.loc[0, 'supine'] and not g.loc[0, 'prone_at_gas']

def test_a_later_not_prone_record_does_not_make_an_earlier_prone_one_supine():
    g = flagged([(at(10), 100)], [(at(6), 'prone'), (at(12), 'not_prone')])
    assert not g.loc[0, 'supine']

def test_strict_rule_keeps_the_11_04_behaviour():
    g = flagged([(at(10), 100)], supine_rule='strict')
    assert not g.loc[0, 'supine'] and not g.loc[0, 'qualifying']

def test_stale_prone_record_expires_only_when_an_age_limit_is_set():
    p = [(at(6), 'prone')]
    assert not flagged([(at(40), 100)], p).loc[0, 'supine']                                # 34 h old, no limit
    g = flagged([(at(40), 100)], p, max_position_age_hours=24)
    assert g.loc[0, 'supine'] and not g.loc[0, 'prone_at_gas']
    assert not flagged([(at(29), 100)], p, max_position_age_hours=24).loc[0, 'supine']     # 23 h old: still prone

def test_bad_supine_rule_raises():
    try:
        flagged([(at(10), 100)], supine_rule='x')
    except ValueError:
        return
    raise AssertionError

# ------------------------------------------------------------------ thresholds, inclusive edges
def test_physiology_thresholds_inclusive_edges():
    rows = [(at(1), 150), (at(2), 150.01), (at(3), 100, 0.6, 5), (at(4), 100, 0.59, 5), (at(5), 100, 0.8, 5), (at(6), 100, 0.8, 4),
            (at(7), 100, 0.8, np.nan)]
    g = flagged(rows)
    # PF 150 yes; 150.01 no; FiO2 0.60/PEEP 5 yes; FiO2 0.59 no; PEEP 5 yes; PEEP 4 no; blank PEEP no
    assert g['meets_physiology'].tolist() == [True, False, True, False, True, False, False]

# ------------------------------------------------------------------ N1: settings window
def hourly(rows, pid='A', start=at(8)):
    """rows: list of (fio2, peep) for consecutive hours starting at `start`; None skips the hour (no row)."""
    out = []
    for i, r in enumerate(rows):
        if r is None:
            continue
        out.append(dict(hospitalizations_joined_id=pid, hour_ts=start + pd.Timedelta(hours=i), fio2_set=r[0], peep_set=r[1], hospital_id=f'h{i}'))
    return pd.DataFrame(out).astype({'hour_ts': 'datetime64[ns]'})

def po2(ts, v=50., pid='A'):
    return pd.DataFrame([dict(hospitalizations_joined_id=pid, abg_dttm=ts, po2_arterial=v)]).astype({'abg_dttm': 'datetime64[ns]'})

def test_draw_hour_with_fio2_is_used_and_a_later_turn_up_is_ignored():
    # hours 8,9,10,11 = (.4,5) (.4,5) (.4,5) (.9,9); gas at 10:30 -> PF = 50/.4 = 125; window 8..10 max FiO2 .4 -> NOT meeting
    hr = hourly([(.4, 5), (.4, 5), (.4, 5), (.9, 9)])
    r = pdy.pair_gases_with_vent_hour(po2(at(10.5)), hr).iloc[0]
    assert r['settings_hour_offset'] == 0 and r['fio2_set'] == .4 and r['pf_ratio'] == 125 and r['fio2_window_max'] == .4
    g = pdy.flag_gases(pdy.add_supine_flag(pdy.pair_gases_with_vent_hour(po2(at(10.5)), hr).assign(intubation_local=D0), pos([])), None, start_hour=None, end_hour=None)
    assert not g.loc[0, 'meets_physiology']
    # the 11/09 'both_2h' wording would let the turn-up decide it
    b = pdy.pair_gases_with_vent_hour(po2(at(10.5)), hr, window='both_2h').iloc[0]
    assert b['fio2_window_max'] == .9 and b['peep_window_max'] == 9

def test_fio2_and_peep_may_come_from_the_two_hours_before():
    # hours 8,9,10 = (.7,6) (.4,2) (.4,3); gas 10:15 -> PF 50/.4=125; FiO2 max .7 (hour 8), PEEP max 6 (hour 8): meets
    hr = hourly([(.7, 6), (.4, 2), (.4, 3)])
    r = pdy.pair_gases_with_vent_hour(po2(at(10.25)), hr).iloc[0]
    assert r['fio2_window_max'] == .7 and r['peep_window_max'] == 6 and r['pf_ratio'] == 125
    g = pdy.flag_gases(pdy.add_supine_flag(pdy.pair_gases_with_vent_hour(po2(at(10.25)), hr).assign(intubation_local=D0), pos([])), None, start_hour=None, end_hour=None)
    assert g.loc[0, 'meets_physiology']

def test_a_row_three_hours_before_is_outside_the_window():
    hr = hourly([(.9, 9), (.4, 3), (.4, 3), (.4, 3)])          # hours 8,9,10,11; gas in hour 11 -> window 9..11
    r = pdy.pair_gases_with_vent_hour(po2(at(11.5)), hr).iloc[0]
    assert r['fio2_window_max'] == .4 and r['peep_window_max'] == 3

def test_blank_draw_hour_falls_back_to_the_earlier_hour():
    hr = hourly([(.8, 8), None, None])                          # only hour 8; gas 09:40 (hour 9 has no row)
    r = pdy.pair_gases_with_vent_hour(po2(at(9.67)), hr).iloc[0]
    assert r['settings_hour_offset'] == -1 and r['fio2_set'] == .8 and r['hospital_id'] == 'h0'

def test_blank_fio2_in_the_draw_hour_row_also_falls_back():
    hr = hourly([(.8, 8), (np.nan, np.nan)])
    r = pdy.pair_gases_with_vent_hour(po2(at(9.5)), hr).iloc[0]
    assert r['settings_hour_offset'] == -1 and r['fio2_set'] == .8

def test_only_a_later_row_is_used_after_the_draw_hour_and_counts_for_the_window():
    hr = hourly([None, (.8, 8)], start=at(10))                  # hour 11 only; gas at 10:30
    r = pdy.pair_gases_with_vent_hour(po2(at(10.5)), hr).iloc[0]
    assert r['settings_hour_offset'] == 1 and r['fio2_set'] == .8 and r['fio2_window_max'] == .8 and r['peep_window_max'] == 8

def test_tie_between_an_earlier_and_a_later_row_goes_to_the_earlier_row():
    hr = hourly([(.7, 7), None, (.9, 9)])                       # hours 8 and 10; gas in hour 9 (blank)
    r = pdy.pair_gases_with_vent_hour(po2(at(9.5)), hr).iloc[0]
    assert r['settings_hour_offset'] == -1 and r['fio2_set'] == .7

def test_nothing_within_two_hours_drops_the_gas():
    hr = hourly([(.8, 8)])
    assert pdy.pair_gases_with_vent_hour(po2(at(13.5)), hr).empty
    assert len(pdy.pair_gases_with_vent_hour(po2(at(10.5)), hr)) == 1      # exactly 2 h after: kept

def test_bad_settings_window_raises():
    try:
        pdy.pair_gases_with_vent_hour(po2(at(10)), hourly([(.8, 8)]), window='x')
    except ValueError:
        return
    raise AssertionError

def test_hospitalizations_do_not_mix_in_pairing():
    hr = pd.concat([hourly([(.8, 8)], pid='A'), hourly([(.3, 3)], pid='B')])
    po = pd.concat([po2(at(8.5), pid='A'), po2(at(8.5), pid='B')])
    r = pdy.pair_gases_with_vent_hour(po, hr).sort_values(H).reset_index(drop=True)
    assert r['fio2_set'].tolist() == [.8, .3]

# ------------------------------------------------------------------ N2 / N6: Barker Time 0 gate
def gate(rows, position_rows=(), **kw):
    g = flagged(rows, position_rows)
    return pdy.time0_gate(g, pos(list(position_rows)), pdy.build_prone_episodes(pos(list(position_rows))), **kw)

def test_bin_edges_35_59_and_36_00():
    r = gate([(at(5), 100), (at(36), 100)]).iloc[0]
    assert r['prone_entry_sustained'] and r['entry_path'] == 'sustained' and r['criteria_met_dttm'] == at(36)
    r = gate([(at(5), 100), (at(35 + 59 / 60), 100)]).iloc[0]                    # both in bin 1
    assert not r['prone_entry_sustained'] and r['entry_path'] is None and not r['prone_cohort_entry']
    r = gate([(at(36), 100)]).iloc[0]                                             # bin 2 only
    assert not r['prone_entry_sustained']

def test_bin_2_ends_at_72_00_inclusive():
    assert gate([(at(20), 100), (at(72), 100)]).iloc[0]['prone_entry_sustained']
    assert not gate([(at(20), 100), (at(72 + 1 / 60), 100)]).iloc[0]['prone_entry_sustained']

def test_any_gas_in_each_bin_counts_not_only_the_first():
    r = gate([(at(20), 100), (at(50), 100)]).iloc[0]
    assert r['prone_entry_sustained'] and r['first_qualifying_gas_hours'] == 20 and r['criteria_met_hours'] == 50
    r = gate([(at(5), 100), (at(30), 100), (at(60), 100), (at(70), 100)]).iloc[0]
    assert r['criteria_met_dttm'] == at(60)                                       # the FIRST gas in [36, 72]

def test_two_gases_both_in_bin_1_never_proned_is_not_entry():
    assert not gate([(at(10), 100), (at(30), 100)]).iloc[0]['prone_cohort_entry']

def test_nonsustained_proned_exactly_24_h_after_the_gas():
    r = gate([(at(10), 100)], [(at(34), 'prone')]).iloc[0]
    assert r['entry_path'] == 'nonsustained' and r['criteria_met_dttm'] == at(10) and r['prone_cohort_entry']
    assert not gate([(at(10), 100)], [(at(34 + 1 / 60), 'prone')]).iloc[0]['prone_cohort_entry']

def test_nonsustained_needs_no_second_gas_and_counts_a_patient_already_prone():
    assert gate([(at(10), 100)], [(at(8), 'prone')]).iloc[0]['entry_path'] == 'nonsustained'   # already prone at the gas
    assert not gate([(at(10), 100)], [(at(6), 'prone'), (at(9), 'not_prone')]).iloc[0]['prone_cohort_entry']   # flipped before the gas, never again

def test_nonsustained_gas_must_be_within_72_h():
    assert gate([(at(72), 100)], [(at(80), 'prone')]).iloc[0]['entry_path'] == 'nonsustained'
    assert not gate([(at(72.5), 100)], [(at(80), 'prone')]).iloc[0]['prone_cohort_entry']

def test_sustained_takes_precedence_over_nonsustained():
    r = gate([(at(5), 100), (at(40), 100)], [(at(6), 'prone')]).iloc[0]
    assert r['entry_path'] == 'sustained' and r['criteria_met_dttm'] == at(40) and r['prone_entry_nonsustained']

def test_nonsustained_criteria_met_is_the_first_gas_that_has_a_prone_record_within_24_h():
    # gas at 5 h (prone record at 40 h is 35 h later: no), gas at 20 h (20 h later: yes) -> criteria met at 20 h; covariate anchor stays the 5 h gas
    r = gate([(at(5), 100), (at(20), 100)], [(at(40), 'prone')]).iloc[0]
    assert r['entry_path'] == 'nonsustained' and r['criteria_met_hours'] == 20 and r['first_qualifying_gas_hours'] == 5

def test_time0_window_end_is_the_later_of_72_h_and_criteria_plus_24_h():
    assert gate([(at(5), 100), (at(40), 100)]).iloc[0]['time0_window_end'] == at(72)            # 64 h < 72 h
    assert gate([(at(20), 100), (at(71), 100)]).iloc[0]['time0_window_end'] == at(95)           # 71 + 24
    assert gate([(at(70), 100)], [(at(80), 'prone')]).iloc[0]['time0_window_end'] == at(94)      # nonsustained at 70 h
    assert gate([(at(10), 100)], [(at(12), 'prone')]).iloc[0]['time0_window_end'] == at(72)

def test_gases_before_intubation_are_ignored():
    r = gate([(at(-5), 100), (at(10), 100)], [(at(12), 'prone')]).iloc[0]
    assert r['first_qualifying_gas_hours'] == 10

def test_new_start_rule_ignores_a_patient_already_prone():
    p = [(at(8), 'prone')]
    g = flagged([(at(10), 100)], p)
    eps = pdy.build_prone_episodes(pos(p))
    assert not pdy.time0_gate(g, pos(p), eps, prone_rule='new_start').iloc[0]['prone_cohort_entry']
    p2 = [(at(6), 'not_prone'), (at(11), 'prone')]
    g = flagged([(at(10), 100)], p2)
    assert pdy.time0_gate(g, pos(p2), pdy.build_prone_episodes(pos(p2)), prone_rule='new_start').iloc[0]['prone_cohort_entry']

def test_bad_prone_rule_raises():
    try:
        gate([(at(10), 100)], prone_rule='x')
    except ValueError:
        return
    raise AssertionError

def test_no_physiology_gas_gives_an_empty_well_formed_table():
    out = gate([(at(10), 300)])
    assert out.empty and list(out.columns) == pdy.TIME0_COLUMNS

def test_hospitalizations_do_not_interact_in_the_gate():
    g = pd.concat([flagged([(at(5), 100), (at(40), 100)], pid='A'), flagged([(at(5), 100)], pid='B')])
    out = pdy.time0_gate(g, pos([]), pdy.build_prone_episodes(pos([]))).set_index(H)
    assert out.loc['A', 'prone_cohort_entry'] and not out.loc['B', 'prone_cohort_entry']

# ------------------------------------------------------------------ Q22 / D5: procedural stays are a flag only now
def test_procedural_stay_is_flagged_but_nobody_is_excluded():
    rows = [(at(10), 100)]
    p = [(at(12), 'prone')]
    stay = pd.DataFrame([dict(hospitalizations_joined_id='A', in_dttm=at(-30), out_dttm=at(-20))])   # ends 30 h before the gas: outside 48 h? gas-48 h = -38 h, stay -30..-20 overlaps
    r = gate(rows, p, procedural=stay).iloc[0]
    assert r['prone_entry_procedural'] and r['prone_cohort_entry']                                  # flagged, still in
    r = gate(rows, p, procedural=stay, procedural_exclude=True).iloc[0]
    assert r['prone_entry_procedural'] and not r['prone_cohort_entry']                              # the old rule, as a switch
    far = pd.DataFrame([dict(hospitalizations_joined_id='A', in_dttm=at(-60), out_dttm=at(-40))])   # ends 50 h before the gas: outside
    assert not gate(rows, p, procedural=far).iloc[0]['prone_entry_procedural']
    edge = pd.DataFrame([dict(hospitalizations_joined_id='A', in_dttm=at(-60), out_dttm=at(-38))])   # ends exactly 48 h before the gas: counts
    assert gate(rows, p, procedural=edge).iloc[0]['prone_entry_procedural']

def test_legacy_entry_gate_flag_only_switch():
    p = [(at(12), 'prone')]
    g = flagged([(at(10), 100)], p)
    stay = pd.DataFrame([dict(hospitalizations_joined_id='A', in_dttm=at(-30), out_dttm=at(-20))])
    eps = pdy.build_prone_episodes(pos(p))
    assert not pdy.entry_gate(g, pos(p), eps, procedural=stay).iloc[0]['prone_cohort_entry']
    assert pdy.entry_gate(g, pos(p), eps, procedural=stay, procedural_exclude=False).iloc[0]['prone_cohort_entry']

# ------------------------------------------------------------------ N4: late-onset entry
def late(rows):
    return pdy.late_onset_entry(flagged(rows))

def test_late_onset_pair_edges_12_h_and_48_h_inclusive():
    assert late([(at(0), 100), (at(12), 100)]).loc[0, 'late_entry_dttm'] == at(12)
    assert late([(at(0), 100), (at(11 + 59 / 60), 100)]).empty
    assert late([(at(0), 100), (at(48), 100)]).loc[0, 'late_entry_dttm'] == at(48)
    assert late([(at(0), 100), (at(48 + 1 / 60), 100)]).empty

def test_late_onset_uses_the_earliest_second_gas_and_any_earlier_partner():
    r = late([(at(0), 100), (at(13), 100), (at(60), 100)])
    assert r.loc[0, 'late_entry_dttm'] == at(13)
    r = late([(at(0), 100), (at(5), 100), (at(55), 100)])           # 55-5 = 50 h too far, 55-0 too far; no pair
    assert r.empty
    r = late([(at(0), 100), (at(30), 100), (at(70), 100)])          # (0,30) = 30 h
    assert r.loc[0, 'late_entry_dttm'] == at(30)

def test_late_onset_counts_pairs_inside_the_first_36_h_and_ignores_pre_intubation_gases():
    assert late([(at(2), 100), (at(20), 100)]).loc[0, 'late_entry_dttm'] == at(20)
    assert late([(at(-30), 100), (at(-10), 100)]).empty

def test_late_onset_is_per_hospitalization_and_empty_is_well_formed():
    g = pd.concat([flagged([(at(0), 100), (at(20), 100)], pid='A'), flagged([(at(0), 100)], pid='B')])
    r = pdy.late_onset_entry(g)
    assert r[H].tolist() == ['A']
    assert list(late([(at(1), 400)]).columns) == [H, 'late_entry_dttm']

if __name__ == '__main__':
    fns = [v for k, v in sorted(globals().items()) if k.startswith('test_') and callable(v)]
    for f in fns:
        f()
    print(f'{len(fns)} prone phase 1 tests passed')
