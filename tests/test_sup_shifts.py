"""Ground truth for sup_rows / given_doses / sup_daily_after_48 (shift_models.py): stress-ulcer prophylaxis with a 48 h runway. Plan section 4A,
Phase 6. Expected values are worked out by hand. Run: python tests/test_sup_shifts.py (or pytest tests/). Covers D11, N11, Q11, M3.
Intubation I = 2020-03-02 10:00, so hour 48 = 2020-03-04 10:00. Provider: 'A' for the first 30 h after I, 'B' afterwards."""
import os, sys
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
import numpy as np
import pandas as pd
from ebp import shift_models as sm

H = 'hospitalizations_joined_id'
I = pd.Timestamp('2020-03-02 10:00')
def at(h): return I + pd.Timedelta(hours=h)

def cohort(pid='A', end_h=100, intub=I):
    return pd.DataFrame([dict(hospitalizations_joined_id=pid, intubation_local=intub, ep1_end_local=intub + pd.Timedelta(hours=end_h))]) \
        .astype({'intubation_local': 'datetime64[ns]', 'ep1_end_local': 'datetime64[ns]'})

def provider(pid='A', n=200, switch=30, intub=I):
    return pd.DataFrame([dict(hospitalizations_joined_id=pid, hour_ts=intub + pd.Timedelta(hours=i - 20), provider='A' if i - 20 < switch else 'B')
                         for i in range(n)]).astype({'hour_ts': 'datetime64[ns]'})

def doses(rows, pid='A'):
    """rows: (timestamp, action, dose)"""
    return pd.DataFrame([dict(hospitalizations_joined_id=pid, ts=ts, mar_action_category=a, dose=d) for ts, a, d in rows],
                        columns=[H, 'ts', 'mar_action_category', 'dose']).astype({'ts': 'datetime64[ns]', 'dose': float})

def run(rows=(), **kw):
    d = sm.given_doses(doses(list(rows)))
    return sm.sup_rows(cohort(**{k: v for k, v in kw.items() if k in ('pid', 'end_h', 'intub')}), d, provider())

# ------------------------------------------------------------------ given doses only (N11, M3)
def test_given_doses_drops_not_given_held_zero_and_missing_doses_but_keeps_a_blank_action_with_a_dose():
    d = doses([(at(1), 'given', 40), (at(2), 'not_given', 40), (at(3), 'HELD', 40), (at(4), 'given', 0), (at(5), None, 40), (at(6), 'given', np.nan)])
    out = sm.given_doses(d)
    assert out['ts'].tolist() == [at(1), at(5)]                                    # a missing dose no longer counts (Nick 11/13)
    assert sm.given_doses(d, require_dose=False)['ts'].tolist() == [at(1), at(5), at(6)]   # the 11/12 rule, kept for the flip count

# ------------------------------------------------------------------ a dose must be present (Nick 11/13)
def test_started_with_no_dose_does_not_credit_but_given_with_a_dose_does():
    assert run([(at(3), 'given', 5)]).iloc[0]['sup']
    assert not run([(at(3), 'started', np.nan)]).iloc[0]['sup']
    assert not run([(at(3), 'started', 0)]).iloc[0]['sup']
    assert not run([(at(3), 'held', 5)]).iloc[0]['sup']
    assert run([(at(3), 'started', 8)]).iloc[0]['sup']                              # "started" WITH a dose counts (every action except the not-given list)
    assert not run([(at(3), 'stopped', 8)]).iloc[0]['sup']

def test_a_dose_given_as_text_is_read_as_a_number():
    d = doses([(at(3), 'given', 40)]); d['dose'] = d['dose'].astype(str)
    assert len(sm.given_doses(d)) == 1

# ------------------------------------------------------------------ credit and ding
def test_dose_at_hour_3_credits_the_attending_at_the_dose_hour():
    r = run([(at(3), 'given', 40)]).iloc[0]
    assert r['sup'] and r['provider'] == 'A' and r['sup_first_dose_dttm'] == at(3) and r['sup_hours_to_first_dose'] == 3
    assert r['sup_attribution_dttm'] == at(3) and r['date'] == pd.Timestamp('2020-03-02') and r['shift_start'] == pd.Timestamp('2020-03-02 07:00')

def test_credit_goes_to_the_provider_at_the_dose_hour_even_if_the_provider_changed_later():
    r = run([(at(35), 'given', 40)]).iloc[0]                                       # B is on from hour 30
    assert r['sup'] and r['provider'] == 'B'

def test_no_dose_dings_the_attending_at_hour_48():
    r = run().iloc[0]
    assert not r['sup'] and r['provider'] == 'B' and r['sup_attribution_dttm'] == at(48) and pd.isna(r['sup_first_dose_dttm'])
    assert r['date'] == pd.Timestamp('2020-03-04') and r['shift_start'] == pd.Timestamp('2020-03-04 07:00')

def test_a_dose_before_intubation_is_ignored():
    r = run([(at(-5), 'given', 40)]).iloc[0]
    assert not r['sup']

def test_not_given_row_does_not_credit():
    assert not run([(at(3), 'not_given', 40)]).iloc[0]['sup']

def test_dose_at_exactly_hour_48_is_a_ding_and_at_47_59_is_credit():
    assert not run([(at(48), 'given', 40)]).iloc[0]['sup']
    r = run([(at(47) + pd.Timedelta(minutes=59), 'given', 40)]).iloc[0]
    assert r['sup'] and r['provider'] == 'B'

def test_dose_exactly_at_intubation_counts():
    assert run([(at(0), 'given', 40)]).iloc[0]['sup']

def test_the_earliest_dose_decides_the_attending():
    r = run([(at(40), 'given', 40), (at(3), 'given', 40)]).iloc[0]
    assert r['provider'] == 'A' and r['sup_first_dose_dttm'] == at(3)

# ------------------------------------------------------------------ who has a row (still on IMV at hour 48)
def test_extubated_before_hour_48_has_no_row_and_at_hour_48_has_one():
    assert run(end_h=47.99).empty
    assert len(run(end_h=48)) == 1

def test_covariate_window_is_the_first_24_hours_for_credited_and_dinged_rows_alike():
    for r in (run([(at(3), 'given', 40)]).iloc[0], run().iloc[0]):
        assert r['sup_cov_start'] == I and r['sup_cov_end'] == I + pd.Timedelta(hours=24)

def test_one_row_per_hospitalization_and_hospitalizations_do_not_interact():
    c = pd.concat([cohort('A'), cohort('B')])
    d = sm.given_doses(pd.concat([doses([(at(3), 'given', 40)], 'A'), doses([], 'B')]))
    out = sm.sup_rows(c, d, pd.concat([provider('A'), provider('B')]))
    assert out.set_index(H)['sup'].to_dict() == {'A': True, 'B': False}

def test_missing_provider_at_the_attribution_hour_is_nan_and_empty_input_is_well_formed():
    pv = provider()
    pv = pv[pv['hour_ts'] != at(48)]
    out = sm.sup_rows(cohort(), sm.given_doses(doses([])), pv)
    assert pd.isna(out.loc[0, 'provider'])
    empty = sm.sup_rows(cohort(end_h=10), sm.given_doses(doses([])), provider())
    assert empty.empty and list(empty.columns) == sm.SUP_ROW_COLUMNS

# ------------------------------------------------------------------ daily sensitivity after hour 48
def test_daily_after_48_uses_shifts_starting_at_or_after_hour_48_and_any_given_dose_in_the_shift():
    sh = pd.DataFrame([dict(hospitalizations_joined_id='A', date=pd.Timestamp(d), shift_start=pd.Timestamp(d) + pd.Timedelta(hours=7), provider='X')
                       for d in ['2020-03-03', '2020-03-04', '2020-03-05', '2020-03-06']])
    d = sm.given_doses(doses([(pd.Timestamp('2020-03-05 08:00'), 'given', 40), (pd.Timestamp('2020-03-06 06:59'), 'given', 40),
                              (pd.Timestamp('2020-03-06 07:00'), 'not_given', 40)]))
    out = sm.sup_daily_after_48(sh, cohort(), d)
    # hour 48 = 03-04 10:00: the 03-04 07:00 shift starts before it (excluded); 03-05 has the 08:00 dose; 03-06 07:00 shift: the 06:59 dose belongs to the
    # 03-05 shift (06:59 is before 07:00 on 03-06) and the 07:00 row was not given
    assert out['date'].dt.strftime('%m-%d').tolist() == ['03-05', '03-06']
    assert out['sup_daily'].tolist() == [True, False]

def test_daily_window_is_the_wall_clock_shift_on_a_dst_day():
    # 261125 plan B1: the daily model is now the primary SUP model. Shift starts and dose times are naive LOCAL wall-clock times, so shift_start + 24 h is the next
    # 07:00 even when the shift lasts 25 h (US fall back, 2020-11-01) or 23 h (spring forward, 2020-03-08): a dose is counted in exactly one shift.
    for days, dose_times in [(['2020-10-31', '2020-11-01', '2020-11-02'], ['2020-11-02 06:30', '2020-11-02 07:00']),
                             (['2020-03-07', '2020-03-08', '2020-03-09'], ['2020-03-09 06:30', '2020-03-09 07:00'])]:
        intub = pd.Timestamp(days[0]) - pd.Timedelta(hours=60)
        sh = pd.DataFrame([dict(hospitalizations_joined_id='A', date=pd.Timestamp(d), shift_start=pd.Timestamp(d) + pd.Timedelta(hours=7), provider='X') for d in days])
        d = sm.given_doses(doses([(pd.Timestamp(dose_times[0]), 'given', 40)]))
        out = sm.sup_daily_after_48(sh, cohort(intub=intub, end_h=200), d)
        assert out['sup_daily'].tolist() == [False, True, False], days         # 06:30 before the next 07:00 belongs to the DST-day shift only
        d2 = sm.given_doses(doses([(pd.Timestamp(dose_times[1]), 'given', 40)]))
        assert sm.sup_daily_after_48(sh, cohort(intub=intub, end_h=200), d2)['sup_daily'].tolist() == [False, False, True], days

if __name__ == '__main__':
    fns = [v for k, v in sorted(globals().items()) if k.startswith('test_') and callable(v)]
    for f in fns:
        f()
    print(f'{len(fns)} sup shift tests passed')
