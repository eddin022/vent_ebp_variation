"""Hand-built ground truth for the glucose views on SHIFTS clipped to VENTILATED hours (cells 'Hypoglycemia' and 'Hyperglycemia'): the notebook's own SQL is executed as written.
Plan section 4A, Phase 7. Covers N13, Q12, Q28 (the 4 h minimum is a column built in the pandas step; its arithmetic is tested here too), m7 (floor > 0), m8 (a ward reading
is never charged to the ICU), DST elapsed-time weighting. Run: python tests/test_glucose_view.py (or pytest tests/). Time zone America/Chicago.
Ventilated hours: 07:00 to 12:59 on 2020-03-03 (hour_ts 07:00 .. 12:00 = 6 hours) unless stated. TWA = sum(glucose x covered seconds) / sum(covered seconds); each reading
holds until the next reading, at most 6 h, and only ventilated time counts."""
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

def L(s): return pd.Timestamp(s).tz_localize(TZ)
def ds(x): return pd.Timestamp(x).strftime('%Y-%m-%d')          # a DuckDB DATE comes back as a date or a Timestamp depending on the frame

def run(cases):
    """cases: {name: dict(vent=(first naive hour, last naive hour), skip=[naive hours], readings=[(naive time, value)])}"""
    tmp = tempfile.mkdtemp()
    hrs, labs = [], []
    for name, c in cases.items():
        lo, hi = c.get('vent', ('2020-03-03 07:00', '2020-03-03 12:00'))
        for t in pd.date_range(lo, hi, freq='h'):
            if t in [pd.Timestamp(x) for x in c.get('skip', [])]:
                continue
            hrs.append(dict(hospitalizations_joined_id=name, hour_ts=t, hour_date=t.date(), hour_h=t.hour, hour_fio2_set=.4, hour_peep_set=5., hour_hospital_id='H1'))
        for ts, v in c['readings']:
            labs.append(dict(hospitalizations_joined_id=name, lab_category='glucose_serum', lab_value_numeric=float(v), lab_collect_dttm=L(ts)))
    pd.DataFrame(labs).to_parquet(f'{tmp}/labs.parquet')
    con = duckdb.connect(); con.execute(f"SET TimeZone='{TZ}'")
    con.register('imv_df', pd.DataFrame(hrs)); con.execute('CREATE TEMP TABLE imv_hours AS SELECT * FROM imv_df')
    con.register('cm_df', pd.DataFrame({H: list(cases)})); con.execute('CREATE TEMP TABLE cohort_meta AS SELECT * FROM cm_df')
    con.execute("CREATE OR REPLACE TEMP MACRO shift_date_of(ts) AS CAST(ts - INTERVAL 7 HOUR AS DATE)")
    g = dict(con=con, pd=pd, timezone=TZ, labs_path=f'{tmp}/labs.parquet')
    with contextlib.redirect_stdout(io.StringIO()):
        exec(cell_source('CREATE OR REPLACE TEMP VIEW hypoglycemia AS'), g)
        exec(cell_source('CREATE OR REPLACE TEMP VIEW hyperglycemia AS'), g)
    return con, g

def hyper(con, name):
    r = con.sql(f"SELECT * FROM hyperglycemia WHERE hospitalizations_joined_id = '{name}' ORDER BY date").df()
    return r

def hypo(con, name):
    return con.sql(f"SELECT * FROM hypoglycemia WHERE hospitalizations_joined_id = '{name}' ORDER BY date").df()

# ------------------------------------------------------------------ hyperglycemia: the time-weighted average
def test_one_reading_holds_until_the_end_of_the_ventilated_time_and_is_capped_at_6_h():
    con, _ = run({'a': dict(readings=[('2020-03-03 07:30', 200)])})
    r = hyper(con, 'a').iloc[0]
    # holds to 13:30 (cap 6 h) but ventilated time ends at 13:00: covered 07:30 to 13:00 = 5.5 h at 200
    assert abs(r['glucose_covered_hours'] - 5.5) < 1e-9 and abs(r['glucose_twa'] - 200) < 1e-9 and r['glucose_n_readings'] == 1 and r['hyperglycemia']
    assert ds(r['date']) == '2020-03-03'

def test_two_readings_are_weighted_by_the_time_each_one_holds():
    con, _ = run({'a': dict(readings=[('2020-03-03 08:00', 100), ('2020-03-03 10:00', 300)])})
    r = hyper(con, 'a').iloc[0]
    # 100 for 2 h (08:00-10:00), 300 from 10:00 to the end of ventilation at 13:00 = 3 h: (200 + 900) / 5 = 220
    assert abs(r['glucose_twa'] - 220) < 1e-9 and abs(r['glucose_covered_hours'] - 5) < 1e-9 and r['glucose_n_readings'] == 2 and r['hyperglycemia']

def test_a_twa_of_exactly_180_is_not_hyperglycemia_and_180_01_is():
    con, _ = run({'a': dict(readings=[('2020-03-03 07:00', 180)]), 'b': dict(readings=[('2020-03-03 07:00', 180.01)])})
    assert not hyper(con, 'a').iloc[0]['hyperglycemia'] and hyper(con, 'b').iloc[0]['hyperglycemia']

def test_a_ward_reading_before_ventilation_carries_in_but_is_not_a_reading_of_the_shift():
    con, _ = run({'a': dict(readings=[('2020-03-03 05:00', 250)])})
    r = hyper(con, 'a').iloc[0]
    # holds 05:00 to 11:00; ventilated from 07:00: covered 4 h at 250; no reading was collected during ventilated hours
    assert abs(r['glucose_covered_hours'] - 4) < 1e-9 and abs(r['glucose_twa'] - 250) < 1e-9 and r['glucose_n_readings'] == 0

def test_a_reading_after_extubation_is_not_counted_and_nothing_is_covered_after_the_last_ventilated_hour():
    con, _ = run({'a': dict(readings=[('2020-03-03 13:30', 400)])})
    assert hyper(con, 'a').empty                                   # no ventilated time is covered

def test_readings_outside_the_valid_range_are_ignored():
    con, _ = run({'a': dict(readings=[('2020-03-03 07:30', 0), ('2020-03-03 08:00', 2001), ('2020-03-03 09:00', 150)])})
    r = hyper(con, 'a').iloc[0]
    assert r['glucose_n_readings'] == 1 and abs(r['glucose_twa'] - 150) < 1e-9 and abs(r['glucose_covered_hours'] - 4) < 1e-9    # 09:00 to 13:00

def test_a_dst_shift_weights_by_elapsed_time():
    # 2023-03-12: clocks jump from 01:59 to 03:00. Ventilated hours 01:00, 03:00, 04:00. Reading 100 at 01:30, 200 at 04:00.
    # 100 covers 0.5 h of the 01:00 hour and the whole 03:00 hour (1 h, 01:30 to 04:00 is only 1.5 h elapsed); 200 covers 04:00-05:00 (1 h).
    # covered 2.5 h; TWA = (100 x 1.5 + 200 x 1) / 2.5 = 140
    con, _ = run({'a': dict(vent=('2023-03-12 01:00', '2023-03-12 04:00'), skip=['2023-03-12 02:00'], readings=[('2023-03-12 01:30', 100), ('2023-03-12 04:00', 200)])})
    r = hyper(con, 'a')
    assert len(r) == 1 and ds(r.iloc[0]['date']) == '2023-03-11'                     # 01:00 on the 12th belongs to the shift that started on the 11th at 07:00
    assert abs(r.iloc[0]['glucose_covered_hours'] - 2.5) < 1e-9 and abs(r.iloc[0]['glucose_twa'] - 140) < 1e-9

def test_a_shift_boundary_splits_the_average_between_two_shifts():
    # ventilated 05:00 03-03 to 08:59 03-03: hours 05, 06 belong to the 03-02 shift and 07, 08 to the 03-03 shift; reading 100 at 05:00 holds 6 h -> 11:00
    con, _ = run({'a': dict(vent=('2020-03-03 05:00', '2020-03-03 08:00'), readings=[('2020-03-03 05:00', 100)])})
    r = hyper(con, 'a')
    assert [ds(d) for d in r['date']] == ['2020-03-02', '2020-03-03']
    assert abs(r['glucose_covered_hours'].tolist()[0] - 2) < 1e-9 and abs(r['glucose_covered_hours'].tolist()[1] - 2) < 1e-9
    assert r['glucose_n_readings'].tolist() == [1, 0]

# ------------------------------------------------------------------ hypoglycemia
def test_a_reading_of_50_in_a_ventilated_hour_flags_and_51_does_not():
    con, _ = run({'a': dict(readings=[('2020-03-03 09:00', 50)]), 'b': dict(readings=[('2020-03-03 09:00', 51)])})
    assert len(hypo(con, 'a')) == 1 and hypo(con, 'a').iloc[0]['hypoglycemia'] and hypo(con, 'b').empty

def test_a_zero_reading_is_an_instrument_error_not_hypoglycemia():
    con, _ = run({'a': dict(readings=[('2020-03-03 09:00', 0)])})
    assert hypo(con, 'a').empty

def test_a_low_reading_before_ventilation_or_after_extubation_is_not_charged_to_the_icu_shift():
    con, _ = run({'a': dict(readings=[('2020-03-03 06:30', 45), ('2020-03-03 13:30', 45)])})
    assert hypo(con, 'a').empty
    con, _ = run({'b': dict(readings=[('2020-03-03 12:59', 45)])})                      # inside the last ventilated hour
    assert len(hypo(con, 'b')) == 1

def test_hypoglycemia_is_keyed_on_the_shift_date():
    con, _ = run({'a': dict(vent=('2020-03-03 05:00', '2020-03-03 08:00'), readings=[('2020-03-03 05:30', 40), ('2020-03-03 08:30', 40)])})
    assert [ds(d) for d in hypo(con, 'a')['date']] == ['2020-03-02', '2020-03-03']

# ------------------------------------------------------------------ the 4 h minimum (the column built in the pandas step) and the constants
def test_the_min_vent_hours_constant_and_the_eligibility_arithmetic():
    _, g = run({'a': dict(readings=[('2020-03-03 07:30', 100)])})
    assert g['GLUCOSE_MIN_VENT_HOURS_PER_SHIFT'] == 4 and g['GLUCOSE_VALID_MIN_MGDL'] == 0 and g['HYPOGLYCEMIA_THRESHOLD_MGDL'] == 50
    hours = pd.Series([3, 4, 5])
    assert (hours >= g['GLUCOSE_MIN_VENT_HOURS_PER_SHIFT']).tolist() == [False, True, True]       # 3 h 59 min of ventilation rounds to 3 hourly rows: dropped; 4 kept

if __name__ == '__main__':
    fns = [v for k, v in sorted(globals().items()) if k.startswith('test_') and callable(v)]
    for f in fns:
        f()
    print(f'{len(fns)} glucose view tests passed')
