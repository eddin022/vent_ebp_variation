"""raw_table_profile.py (12/15): the aggregate profile of the raw CLIF tables. A hand-built site with known answers: the cohort funnel rebuilt from
the raw tables, the tracheostomy / ECMO timing, small cells (1-9 as '<10', the complementary rule, no percentage of a hidden count) and no
identifier in any output. Run: python tests/test_raw_table_profile.py (or pytest tests/)."""
import os, re, sys, tempfile
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
import pandas as pd
import raw_table_profile as rp

TZ = 'America/Chicago'
H = 'hospitalizations_joined_id'
HOSP_MAP = {'GENERAL_HOSP_A': 'Hospital Ref'}


def _sid(i):
    return f'stay_{i:04d}'


def _site(d):
    """92 stays: 0-55 the cohort (episode 1 >= 24 h in an ICU), 56-67 episode too short, 68-79 not in an ICU, 80-91 no IMV."""
    hourly, prov, resp, hosp = [], [], [], []
    for i in range(92):
        start = pd.Timestamp('2015-04-01 10:00') + pd.Timedelta(days=i)
        n = 10 if 56 <= i <= 67 else 48
        device = 'NIPPV' if i >= 80 else ('IMV' if i % 2 else 'imv')        # upper and lower case, as at older sites
        loc = 'ward' if 68 <= i <= 79 else 'ICU'
        site = 'UNMAPPED_HOSP_Z' if 40 <= i <= 51 else 'GENERAL_HOSP_A'
        for h in range(n):
            t = start + pd.Timedelta(hours=h)
            hourly.append({H: _sid(i), 'recorded_date': t.date(), 'recorded_hour': t.hour, 'device_category': device, 'vent_episode_id': '1',
                           'vent_episode_duration_hours': float(n), 'location_category': loc, 'hospital_id': site, 'fio2_set': 0.5, 'peep_set': 5.0})
            if not (30 <= i <= 41):
                prov.append({H: _sid(i), 'recorded_date': t.date(), 'recorded_hour': t.hour, 'prov_npi_shifted': 'PROV_NPI_0001', 'prov_spec_shifted': 'pulm'})
            utc = t.tz_localize(TZ).tz_convert('UTC')
            resp.append({H: _sid(i), 'recorded_dttm': utc, 'device_category': device, 'tracheostomy': 0, 'fio2_set': 4.0 if h == 0 and i < 20 else 0.5})
        if i < 12:          # a tracheostomy record 2 h before the first IMV hour
            resp.append({H: _sid(i), 'recorded_dttm': (start - pd.Timedelta(hours=2)).tz_localize(TZ).tz_convert('UTC'), 'device_category': 'trach collar',
                         'tracheostomy': 1, 'fio2_set': 0.3})
        if i in (12, 13):   # one 30 h after
            resp.append({H: _sid(i), 'recorded_dttm': (start + pd.Timedelta(hours=30)).tz_localize(TZ).tz_convert('UTC'), 'device_category': device,
                         'tracheostomy': 1, 'fio2_set': 0.5})
        hosp.append({H: _sid(i), 'patient_id': f'pat_{i:04d}', 'admission_dttm': (start - pd.Timedelta(hours=5)).tz_localize(TZ).tz_convert('UTC'),
                     'age_at_admission': 16 if 52 <= i <= 55 else 50, 'admission_type_category': 'ed'})
    ecmo = [{'hospitalization_id': f'{_sid(i)}_9', 'recorded_dttm': (pd.Timestamp('2015-04-01 10:00') + pd.Timedelta(days=i, hours=100)).tz_localize(TZ).tz_convert('UTC'),
             'mcs_group': 'ECMO'} for i in range(20, 32)]
    meds = [{H: _sid(i), 'admin_dttm': (pd.Timestamp('2015-04-01 12:00') + pd.Timedelta(days=i)).tz_localize(TZ).tz_convert('UTC'), 'med_category': 'pantoprazole',
             'med_group': 'ppi', 'med_route_category': 'iv', 'med_dose': '40', 'mar_action_category': 'given'} for i in range(30)]
    tables = dict(hourly=hourly, provider=prov, respiratory_support=resp, hospitalization=hosp, ecmo_mcs=ecmo, medication_admin_intermittent=meds)
    paths = {t: os.path.join(d, f'{t}.parquet') for t in list(rp.CLIF_FILES) + ['hourly']}
    for t, rows in tables.items():
        pd.DataFrame(rows).to_parquet(paths[t])
    return paths, {r[k] for rows in tables.values() for r in rows for k in (H, 'patient_id', 'prov_npi_shifted', 'hospitalization_id', 'hospital_id') if k in r}


def _run():
    d = tempfile.mkdtemp()
    paths, ids = _site(d)
    files = rp.run(paths, HOSP_MAP, TZ, os.path.join(d, 'out'))
    return files, ids, os.path.join(d, 'out')


FILES, IDS, OUT = _run()


def test_funnel_matches_the_hand_built_site():
    f = dict(zip(FILES['05_cohort_funnel_raw.csv']['step'], FILES['05_cohort_funnel_raw.csv']['stays']))
    assert f['hourly_any_row'] == 92 and f['imv_any'] == 80 and f['imv_episode_1'] == 80 and f['imv_episode_1_24h'] == 68 and f['first_episode_24h_icu'] == 56
    assert f['later_age_under_18'] == '<10' and f['later_hospital_not_in_map'] == 12 and f['later_no_attending_any_hour'] == 12
    assert f['later_trach_any'] == 14 and f['later_trach_before_first_imv'] == 12 and f['later_ecmo_any'] == 12
    assert f['ecmo_ids_total'] == 12 and f['ecmo_ids_matching_imv_stays'] == 12
    notes = dict(zip(FILES['05_cohort_funnel_raw.csv']['step'], FILES['05_cohort_funnel_raw.csv']['note']))
    assert notes['episode_id_values'].startswith('values: 1 ')


def test_timing_bins_and_the_complementary_rule():
    t = FILES['06_trach_ecmo_timing.csv']
    tr = dict(zip(t.loc[t.event == 'first tracheostomy record', 'window'], zip(t.loc[t.event == 'first tracheostomy record', 'stays'],
                                                                                 t.loc[t.event == 'first tracheostomy record', 'pct_of_cohort'])))
    assert tr['1-3 days after'] == ('<10', 'suppressed')
    assert tr['0-24 h before'] == ('suppressed', 'suppressed')       # 12: hidden with the lone small cell, and so is its percentage
    assert tr['none in the stay'] == (42, 75.0)
    ec = dict(zip(t.loc[t.event == 'first ECMO record', 'window'], t.loc[t.event == 'first ECMO record', 'stays']))
    assert ec['3-7 days after'] == 12


def test_fio2_above_one_is_counted_and_absent_tables_are_listed():
    n = FILES['07_numeric_ranges.csv']
    row = n[(n.variable == 'fio2_set') & n.table.str.startswith('respiratory_support')].iloc[0]
    assert row['n_outside'] == 20
    t = FILES['01_tables.csv'].set_index('table')
    assert not bool(t.loc['labs', 'present']) and bool(t.loc['hourly', 'present'])


def test_no_identifier_and_no_small_count_in_any_file():
    for name in os.listdir(OUT):
        if not name.endswith('.csv'):
            continue
        df = pd.read_csv(os.path.join(OUT, name), dtype=str).fillna('')
        cells = set(df.to_numpy().ravel())
        assert not (cells & IDS), (name, cells & IDS)
        for c in ('rows', 'stays', 'patients', 'records', 'hours', 'attendings', 'n', 'n_outside'):
            if c in df:
                assert not any(re.fullmatch(r'[1-9](\.0)?', v) for v in df[c]), (name, c)
    h = FILES['08_signals_by_year_hospital.csv']
    assert set(h['hospital']) <= {'all', 'Hospital Ref', '(not in hospital_id_map)'}


if __name__ == '__main__':
    n = 0
    for k, v in list(globals().items()):
        if k.startswith('test_'):
            v(); n += 1
    print(f'{n} raw table profile tests passed')
