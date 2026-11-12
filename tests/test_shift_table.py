"""Hand-built ground truth for the wrangler's SHIFT TABLE (cells 'cohort_meta + shift macros + imv_hours' and 'shift_table_all' / 'data'): the SQL in the
notebook is executed as written, nothing is re-implemented here. Plan section 4A, Phases 2 and 3. Covers D1, D8, N10 (24 h minimum), M1 (no row before day one), Q16, Q31 (attending
of the first hour), DST. Run: python tests/test_shift_table.py (or pytest tests/). Time zone America/Chicago (never UTC only).
Cases (each its own hospitalization; every first shift is attended by P so the >= 25 first-shift rule is exercised by 25 filler hospitalizations):
  A  intubated 23:20 on 03-02, ventilated until 12:59 on 03-04: shifts 03-02 (23:00-06:59 = 8 h), 03-03 (24 h), 03-04 (07:00-12:59 = 6 h); no row before day one
  B  first IMV hour 05:00 on 03-02: belongs to the shift of 03-01 (2 h); C  first hour exactly 07:00: shift 03-02 (24 h)
  D  the provider changes at 12:00 inside the shift: the row's attending is the one at the FIRST hour, n_providers_in_shift = 2
  E  DST (2023-03-12, 02:00 does not exist): hourly rows 20:00 on 03-11 to 10:00 on 03-13"""
import io, contextlib, json, os, sys, tempfile
import duckdb, numpy as np, pandas as pd

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..')
sys.path.insert(0, ROOT)
TZ = 'America/Chicago'
H = 'hospitalizations_joined_id'

def cell_source(marker):
    nb = json.load(open(os.path.join(ROOT, 'vent_ebp_wrangler.ipynb')))
    hits = [''.join(c['source']) for c in nb['cells'] if c['cell_type'] == 'code' and marker in ''.join(c['source'])]
    assert len(hits) == 1, (marker, len(hits))
    return hits[0]

def build():
    hourly, prov, resp, hosp = [], [], [], []
    def add(hid, start, end, provider, first_dttm=None, prov_fn=None, skip=()):
        hrs = [t for t in pd.date_range(start, end, freq='h') if t not in skip]
        for t in hrs:
            hourly.append(dict(hospitalizations_joined_id=hid, recorded_date=t.date(), recorded_hour=t.hour, device_category='imv', vent_episode_id='1',
                               vent_episode_duration_hours=float(len(hrs)), location_category='icu', ibw=60., hospital_id='H1', fio2_set=.4, peep_set=5.))
            prov.append(dict(hospitalizations_joined_id=hid, hospitalization_id=hid + '_1', recorded_date=t.date(), recorded_hour=t.hour,
                             prov_npi_shifted=prov_fn(t) if prov_fn else provider, prov_name_shifted='n', prov_spec_shifted='s'))
        first = first_dttm if first_dttm is not None else hrs[0]
        for t in [first] + hrs[1:]:
            resp.append(dict(hospitalizations_joined_id=hid, recorded_dttm=pd.Timestamp(t).tz_localize(TZ), device_category='IMV', tracheostomy=0, tidal_volume_set=450.,
                             tidal_volume_obs=480., fio2_set=.4, peep_set=5., mode_category='assist control-volume control'))
        hosp.append(dict(hospitalizations_joined_id=hid, patient_id='PT_' + hid))
    add('A', pd.Timestamp('2020-03-02 23:00'), pd.Timestamp('2020-03-04 12:00'), 'P', first_dttm=pd.Timestamp('2020-03-02 23:20'))
    add('B', pd.Timestamp('2020-03-02 05:00'), pd.Timestamp('2020-03-03 06:00'), 'P')
    add('C', pd.Timestamp('2020-03-02 07:00'), pd.Timestamp('2020-03-03 06:00'), 'P')
    add('D', pd.Timestamp('2020-03-02 07:00'), pd.Timestamp('2020-03-03 06:00'), None, prov_fn=lambda t: 'P' if t < pd.Timestamp('2020-03-02 12:00') else 'Q')
    add('E', pd.Timestamp('2023-03-11 20:00'), pd.Timestamp('2023-03-13 10:00'), 'P', skip={pd.Timestamp('2023-03-12 02:00')})
    add('G', pd.Timestamp('2020-03-02 08:00'), pd.Timestamp('2020-03-03 03:00'), 'P')                  # ventilated only 20 h: below the 24 h cohort minimum (N10)
    for i in range(25):                                                                                # 25 filler first shifts attended by P (valid) ...
        add(f'F{i:02d}', pd.Timestamp('2020-04-01 08:00'), pd.Timestamp('2020-04-02 08:00'), 'P')
    for i in range(24):                                                                                # ... and 24 attended by R (one short of the rule)
        add(f'R{i:02d}', pd.Timestamp('2020-05-01 08:00'), pd.Timestamp('2020-05-02 08:00'), 'R')
    return pd.DataFrame(hourly), pd.DataFrame(prov), pd.DataFrame(resp), pd.DataFrame(hosp)

def run(start_hour=7):
    tmp = tempfile.mkdtemp()
    hourly, prov, resp, hosp = build()
    hourly.to_parquet(f'{tmp}/hourly.parquet'); prov.to_parquet(f'{tmp}/prov.parquet'); resp.to_parquet(f'{tmp}/resp.parquet'); hosp.to_parquet(f'{tmp}/hosp.parquet')
    con = duckdb.connect(); con.execute(f"SET TimeZone='{TZ}'")
    g = dict(con=con, pd=pd, np=np, timezone=TZ, hourly_resp_path=f'{tmp}/hourly.parquet', provider_path=f'{tmp}/prov.parquet',
             resp_supp_path=f'{tmp}/resp.parquet', hosp_path=f'{tmp}/hosp.parquet')
    src8 = cell_source('CREATE OR REPLACE TEMP TABLE cohort_meta AS').replace('SHIFT_START_HOUR = 7', f'SHIFT_START_HOUR = {start_hour}')
    with contextlib.redirect_stdout(io.StringIO()):
        exec(src8, g)
        exec(cell_source('CREATE OR REPLACE TEMP TABLE shift_table_all AS'), g)
    return con

def rows(con, hid, table='shift_table_all'):
    return con.sql(f"SELECT * FROM {table} WHERE hospitalizations_joined_id = '{hid}' ORDER BY date").df()

def test_intubation_at_23_00_has_a_partial_first_shift_dated_that_day_and_no_row_before_day_one():
    con = run()
    d = rows(con, 'A')
    assert d['date'].astype(str).tolist() == ['2020-03-02', '2020-03-03', '2020-03-04']
    assert d['shift_vent_hours'].tolist() == [8, 24, 6]
    assert d['initial_vent_day'].tolist() == [True, False, False]
    assert pd.Timestamp(d.loc[0, 'shift_start']) == pd.Timestamp('2020-03-02 07:00')
    assert pd.Timestamp(d.loc[0, 'first_hour_ts']) == pd.Timestamp('2020-03-02 23:00')

def test_anchor_is_the_later_of_the_shift_start_and_intubation():
    d = rows(run(), 'A')
    assert pd.Timestamp(d.loc[0, 'anchor_dttm']) == pd.Timestamp('2020-03-02 23:20')          # intubation after the shift start
    assert pd.Timestamp(d.loc[1, 'anchor_dttm']) == pd.Timestamp('2020-03-03 07:00')          # a later shift: its own start
    assert pd.Timestamp(d.loc[0, 'intubation_local']) == pd.Timestamp('2020-03-02 23:20')

def test_a_first_hour_at_05_00_belongs_to_the_shift_of_the_previous_day_and_07_00_starts_a_new_shift():
    b = rows(run(), 'B')
    assert b['date'].astype(str).tolist() == ['2020-03-01', '2020-03-02'] and b['shift_vent_hours'].tolist() == [2, 24]
    c = rows(run(), 'C')
    assert c['date'].astype(str).tolist() == ['2020-03-02'] and c['shift_vent_hours'].tolist() == [24]

def test_the_attending_is_the_provider_at_the_first_hour_of_the_shift_and_a_handover_is_flagged():
    d = rows(run(), 'D').iloc[0]
    assert d['prov_npi_shifted'] == 'P' and d['n_providers_in_shift'] == 2

def test_base_rule_keeps_attendings_with_25_first_shift_encounters_and_drops_24():
    con = run()
    kept = set(con.sql('SELECT DISTINCT prov_npi_shifted FROM data').df()['prov_npi_shifted'])
    # P has A, B, C, D, E + 25 fillers = 30 first shifts; R has 24: one short
    assert kept == {'P'}
    assert set(con.sql('SELECT prov_npi_shifted FROM valid_attendings').df()['prov_npi_shifted']) == {'P'}
    assert con.sql("SELECT COUNT(*) FROM data WHERE hospitalizations_joined_id LIKE 'R%'").fetchone()[0] == 0
    assert con.sql("SELECT COUNT(*) FROM shift_table_all WHERE hospitalizations_joined_id LIKE 'R%'").fetchone()[0] > 0     # the full table still has them

def test_the_base_rule_counts_first_shifts_only_not_later_shifts():
    # a provider with 24 first shifts and many later shifts is still cut: build it from R's hospitalizations (two shifts each, all attended by R)
    con = run()
    n = con.sql("SELECT COUNT(*) FROM shift_table_all WHERE prov_npi_shifted = 'R'").fetchone()[0]
    first = con.sql("SELECT COUNT(*) FROM shift_table_all WHERE prov_npi_shifted = 'R' AND initial_vent_day").fetchone()[0]
    assert n > first == 24

def test_dst_day_counts_hourly_rows_and_keeps_wall_clock_shift_membership():
    e = rows(run(), 'E')
    assert e['date'].astype(str).tolist() == ['2023-03-11', '2023-03-12', '2023-03-13']
    # 20:00-23:00 (4) + 00:00-01:00 (2) + 03:00-06:00 (4) = 10 hourly rows on the shift that spans the missing 02:00 hour; then 24; then 07:00-10:00 = 4
    assert e['shift_vent_hours'].tolist() == [10, 24, 4]

def test_the_24_hour_ventilation_minimum_keeps_a_shorter_episode_out_of_every_table():
    con = run()
    assert con.sql("SELECT COUNT(*) FROM shift_table_all WHERE hospitalizations_joined_id = 'G'").fetchone()[0] == 0     # N10: one cohort for every model
    assert con.sql("SELECT COUNT(*) FROM cohort_meta WHERE hospitalizations_joined_id = 'G'").fetchone()[0] == 0
    assert con.sql("SELECT COUNT(*) FROM imv_hours WHERE hospitalizations_joined_id = 'G'").fetchone()[0] == 0

def test_keys_are_unique_and_every_shift_has_at_least_one_hour():
    con = run()
    n, k = con.sql('SELECT COUNT(*), COUNT(DISTINCT (hospitalizations_joined_id, date)) FROM shift_table_all').fetchone()
    assert n == k
    assert con.sql('SELECT COUNT(*) FROM shift_table_all WHERE shift_vent_hours < 1').fetchone()[0] == 0

def test_every_imv_hour_belongs_to_exactly_one_shift():
    con = run()
    total_hours = con.sql('SELECT COUNT(*) FROM imv_hours').fetchone()[0]
    in_shifts = con.sql('SELECT SUM(shift_vent_hours) FROM shift_table_all').fetchone()[0]
    assert total_hours == in_shifts

def test_shift_start_hour_zero_reproduces_calendar_days():
    con = run(start_hour=0)
    a = rows(con, 'A')
    assert a['date'].astype(str).tolist() == ['2020-03-02', '2020-03-03', '2020-03-04']
    assert a['shift_vent_hours'].tolist() == [1, 24, 13]                                      # 23:00 only on the 2nd; whole 3rd; 00:00-12:00 on the 4th
    assert all(pd.Timestamp(s) == pd.Timestamp(d) for s, d in zip(a['shift_start'], a['date']))
    b = rows(con, 'B')
    assert b['date'].astype(str).tolist() == ['2020-03-02', '2020-03-03'] and b['shift_vent_hours'].tolist() == [19, 7]            # 05:00-23:00 on the 2nd (19 h), 00:00-06:00 on the 3rd (7 h)

if __name__ == '__main__':
    fns = [v for k, v in sorted(globals().items()) if k.startswith('test_') and callable(v)]
    for f in fns:
        f()
    print(f'{len(fns)} shift table tests passed')
