"""The "waterfall" (D7, Q30): the upstream forward-fill of ventilator settings into clif_hourly_resp_support.parquet is clifpy's
process_resp_support_waterfall. This tests, on hand-built raw respiratory_support records, the behaviors the prone gate relies on:
a setting charted at one time is carried into the following hourly rows; a new value replaces it from its own time; a blank is filled; FiO2 and
PEEP are carried independently; the carry has no hour limit inside one mode and RESETS at a mode change (so a blank PEEP after a mode change fails
PEEP >= 5); FiO2 given as a percent is divided by 100; the tracheostomy flag is carried per encounter; encounters do not mix.
The real table is built upstream (not in this repo), so on the server the same behaviors are checked by the diagnostic in the wrangler (hourly fill share).
Run: python tests/test_waterfall_ffill.py (or pytest tests/). The installed clifpy version is printed: if it differs from the one that built the real
parquet, the result describes the installed version only."""
import warnings
import numpy as np
import pandas as pd

try:
    import clifpy
    from clifpy.utils.waterfall import process_resp_support_waterfall as waterfall
except Exception as e:                      # pragma: no cover
    raise SystemExit(f'clifpy is required for the waterfall test: {e}')

T0 = pd.Timestamp('2020-03-01 08:20', tz='UTC')
AC = dict(device_category='imv', device_name='Vent', mode_category='assist control-volume control', mode_name='ac/vc')
PS = dict(device_category='imv', device_name='Vent', mode_category='pressure support/cpap', mode_name='ps/cpap')

def rec(ts, pid='H1', mode=AC, fio2=np.nan, peep=np.nan, ps=np.nan, trach=np.nan):
    return dict(hospitalization_id=pid, recorded_dttm=ts, **mode, fio2_set=fio2, peep_set=peep, tidal_volume_set=np.nan, lpm_set=np.nan, resp_rate_set=np.nan,
                pressure_support_set=ps, peak_inspiratory_pressure_set=np.nan, resp_rate_obs=np.nan, tracheostomy=trach)

def run(rows):
    with warnings.catch_warnings():
        warnings.simplefilter('ignore')
        return waterfall(pd.DataFrame(rows), verbose=False).sort_values(['hospitalization_id', 'recorded_dttm']).reset_index(drop=True)

def at(out, ts, pid='H1'):
    r = out[(out['hospitalization_id'] == pid) & (out['recorded_dttm'] == ts)]
    assert len(r) == 1, (ts, len(r))
    return r.iloc[0]

def test_a_setting_is_carried_into_the_following_hourly_rows_with_no_new_record():
    out = run([rec(T0, fio2=.4, peep=8.), rec(T0 + pd.Timedelta(hours=5), fio2=.4, peep=8.)])
    for h in (1, 2, 3, 4):
        r = out[out['recorded_dttm'] == pd.Timestamp('2020-03-01 08:59:59', tz='UTC') + pd.Timedelta(hours=h - 1)]
        assert len(r) == 1 and r.iloc[0]['fio2_set'] == .4 and r.iloc[0]['peep_set'] == 8.

def test_every_hour_after_the_first_record_has_a_row_and_nothing_exists_before_it():
    out = run([rec(T0, fio2=.4, peep=8.), rec(T0 + pd.Timedelta(hours=5), fio2=.4, peep=8.)])
    assert out['recorded_dttm'].min() == T0
    hours = out['recorded_dttm'].dt.floor('h').nunique()
    assert hours == 6                                               # 08:xx, 09:xx, ... 13:xx

def test_a_new_value_replaces_the_carried_one_from_its_own_time_and_a_blank_is_filled():
    out = run([rec(T0, fio2=.4, peep=8.), rec(T0 + pd.Timedelta(hours=3, minutes=10), fio2=.6, peep=np.nan),
               rec(T0 + pd.Timedelta(hours=6), fio2=.6, peep=8.)])
    assert at(out, pd.Timestamp('2020-03-01 10:59:59', tz='UTC'))['fio2_set'] == .4          # still the old value before the new record
    r = at(out, T0 + pd.Timedelta(hours=3, minutes=10))
    assert r['fio2_set'] == .6 and r['peep_set'] == 8.                                        # new FiO2 from its own time; the blank PEEP is filled with 8
    assert at(out, pd.Timestamp('2020-03-01 12:59:59', tz='UTC'))['fio2_set'] == .6

def test_fio2_and_peep_are_carried_independently():
    out = run([rec(T0, fio2=.4, peep=8.), rec(T0 + pd.Timedelta(hours=2), fio2=.5, peep=np.nan), rec(T0 + pd.Timedelta(hours=4), fio2=np.nan, peep=10.)])
    r = at(out, T0 + pd.Timedelta(hours=2))
    assert r['fio2_set'] == .5 and r['peep_set'] == 8.
    r = at(out, T0 + pd.Timedelta(hours=4))
    assert r['fio2_set'] == .5 and r['peep_set'] == 10.

def test_the_carry_resets_at_a_mode_change_so_a_blank_peep_after_the_change_stays_blank():
    out = run([rec(T0, fio2=.4, peep=8.), rec(T0 + pd.Timedelta(hours=6), mode=PS, ps=8.)])
    r = at(out, T0 + pd.Timedelta(hours=6))
    assert r['mode_category'] == 'pressure support/cpap' and r['pressure_support_set'] == 8.
    assert np.isnan(r['fio2_set']) and np.isnan(r['peep_set'])                                # nothing from the volume-control block is carried in
    later = at(out, pd.Timestamp('2020-03-01 14:59:59', tz='UTC'))
    assert np.isnan(later['peep_set']) and later['pressure_support_set'] == 8.
    before = at(out, pd.Timestamp('2020-03-01 13:59:59', tz='UTC'))
    assert before['fio2_set'] == .4 and before['peep_set'] == 8.                              # the volume-control hours before the change keep their values

def test_there_is_no_hour_limit_on_the_carry_inside_one_mode():
    out = run([rec(T0, fio2=.5, peep=6.), rec(T0 + pd.Timedelta(hours=30))])                  # a blank record 30 h later, same mode
    assert at(out, T0 + pd.Timedelta(hours=30))['fio2_set'] == .5
    assert at(out, pd.Timestamp('2020-03-02 12:59:59', tz='UTC'))['peep_set'] == 6.

def test_fio2_given_as_a_percent_is_divided_by_100():
    out = run([rec(T0, fio2=40., peep=8.), rec(T0 + pd.Timedelta(hours=2), fio2=.6)])
    assert at(out, T0)['fio2_set'] == .4 and at(out, T0 + pd.Timedelta(hours=2))['fio2_set'] == .6

def test_the_tracheostomy_flag_is_carried_per_encounter():
    out = run([rec(T0, fio2=.4, peep=8., trach=0), rec(T0 + pd.Timedelta(hours=2), fio2=.4, peep=8., trach=1), rec(T0 + pd.Timedelta(hours=5), fio2=.4, peep=8., trach=np.nan)])
    assert at(out, T0 + pd.Timedelta(hours=5))['tracheostomy'] == 1
    assert at(out, T0)['tracheostomy'] == 0

def test_encounters_do_not_mix():
    out = run([rec(T0, 'H1', fio2=.4, peep=8.), rec(T0 + pd.Timedelta(hours=3), 'H1', fio2=.4, peep=8.),
               rec(T0, 'H2', fio2=.9, peep=12.), rec(T0 + pd.Timedelta(hours=3), 'H2')])
    assert at(out, T0 + pd.Timedelta(hours=3), 'H2')['fio2_set'] == .9 and at(out, T0 + pd.Timedelta(hours=3), 'H1')['fio2_set'] == .4

if __name__ == '__main__':
    print('clifpy', getattr(clifpy, '__version__', '?'))
    fns = [v for k, v in sorted(globals().items()) if k.startswith('test_') and callable(v)]
    for f in fns:
        f()
    print(f'{len(fns)} waterfall tests passed')
