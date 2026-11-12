"""Covariates measured BEFORE the row's anchor (Q13, review M5, m9) and the Q16 before/after attending table. The notebook's own SQL / pandas cells are executed as
written on hand-built tables. Plan section 4A, Phases 3.3 and 3.1. Run: python tests/test_covariates_anchor.py (or pytest tests/). Time zone America/Chicago.
anchor_dttm = max(shift start, intubation). The row under test has anchor 2020-03-03 07:00 (a shift row), 24 h window = (03-02 07:00, 03-03 07:00]."""
import io, contextlib, json, os, sys, tempfile
import duckdb, numpy as np, pandas as pd

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..')
sys.path.insert(0, ROOT)
TZ = 'America/Chicago'
H = 'hospitalizations_joined_id'
ANCHOR = pd.Timestamp('2020-03-03 07:00')

def cell_source(marker):
    nb = json.load(open(os.path.join(ROOT, 'vent_ebp_wrangler.ipynb')))
    hits = [''.join(c['source']) for c in nb['cells'] if c['cell_type'] == 'code' and marker in ''.join(c['source'])]
    assert len(hits) == 1, (marker, len(hits))
    return hits[0]

def L(s): return pd.Timestamp(s).tz_localize(TZ)

def setup(labs=(), vitals=(), sf_pairs=()):
    tmp = tempfile.mkdtemp()
    pd.DataFrame(labs, columns=['lab_category', 'lab_value_numeric', 'lab_collect_dttm']).assign(hospitalizations_joined_id='a') \
        [['hospitalizations_joined_id', 'lab_category', 'lab_value_numeric', 'lab_collect_dttm']].to_parquet(f'{tmp}/labs.parquet')
    v = pd.DataFrame(vitals, columns=['vital_category', 'vital_value', 'recorded_dttm']).assign(hospitalizations_joined_id='a')
    v[['hospitalizations_joined_id', 'vital_category', 'vital_value', 'recorded_dttm']].to_parquet(f'{tmp}/vitals.parquet')
    con = duckdb.connect(); con.execute(f"SET TimeZone='{TZ}'")
    data = pd.DataFrame([dict(hospitalizations_joined_id='a', date=pd.Timestamp('2020-03-03').date(), anchor_dttm=ANCHOR)])
    con.register('data_df', data); con.execute('CREATE TEMP TABLE data AS SELECT * FROM data_df')
    if len(sf_pairs):
        sf = pd.DataFrame(sf_pairs, columns=['fio2_dttm', 'sf_ratio']).assign(hospitalizations_joined_id='a')
        con.register('sf_ratio_raw', sf)
    g = dict(con=con, pd=pd, np=np, timezone=TZ, labs_path=f'{tmp}/labs.parquet', vitals_path=f'{tmp}/vitals.parquet')
    return con, g, tmp

def view(con, name, col):
    r = con.sql(f'SELECT {col} FROM {name}').df()
    return None if r.empty else r.iloc[0, 0]

def run_view(marker, g):
    with contextlib.redirect_stdout(io.StringIO()):
        exec(cell_source(marker), g)

def test_ph_minimum_over_the_24_hours_ending_at_the_anchor_and_nothing_after_it():
    labs = [('ph_arterial', 7.30, L('2020-03-03 06:00')), ('ph_venous', 7.25, L('2020-03-02 08:00')),   # inside the window
            ('ph_arterial', 7.10, L('2020-03-03 07:00:01')),                                           # one second AFTER the anchor: never used
            ('ph_arterial', 7.05, L('2020-03-02 07:00')),                                              # exactly 24 h before: the window is open at that end
            ('ph_arterial', 7.20, L('2020-03-03 07:00'))]                                              # exactly AT the anchor: used
    con, g, _ = setup(labs=labs)
    run_view('CREATE OR REPLACE TEMP VIEW ph AS', g)
    assert abs(view(con, 'ph', 'ph_min_arterial_or_venous') - 7.20) < 1e-9

def test_a_value_charted_after_the_anchor_alone_leaves_the_covariate_missing():
    con, g, _ = setup(labs=[('ph_arterial', 7.0, L('2020-03-03 08:00')), ('pco2_arterial', 80., L('2020-03-03 08:00'))])
    run_view('CREATE OR REPLACE TEMP VIEW ph AS', g); run_view('CREATE OR REPLACE TEMP VIEW pco2 AS', g)
    assert view(con, 'ph', 'ph_min_arterial_or_venous') is None and view(con, 'pco2', 'pco2_min_arterial_or_venous') is None

def test_pco2_minimum_uses_arterial_or_venous_before_the_anchor():
    con, g, _ = setup(labs=[('pco2_venous', 55., L('2020-03-03 01:00')), ('pco2_arterial', 48., L('2020-03-02 20:00')), ('pco2_arterial', 20., L('2020-03-03 09:00'))])
    run_view('CREATE OR REPLACE TEMP VIEW pco2 AS', g)
    assert abs(view(con, 'pco2', 'pco2_min_arterial_or_venous') - 48.) < 1e-9

def test_spo2_minimum_before_the_anchor_only():
    con, g, _ = setup(vitals=[('spo2', 91., L('2020-03-03 03:00')), ('spo2', 85., L('2020-03-03 07:30')), ('spo2', 94., L('2020-03-02 12:00')), ('heart_rate', 40., L('2020-03-03 03:00'))])
    run_view('CREATE OR REPLACE TEMP VIEW spo2_min AS', g)
    assert abs(view(con, 'spo2_min', 'spo2_min') - 91.) < 1e-9

def test_sf_ratio_pairs_after_the_anchor_are_not_used_and_the_24_hour_window_is_respected():
    sf = [(pd.Timestamp('2020-03-03 05:00'), 150.), (pd.Timestamp('2020-03-03 07:00'), 120.), (pd.Timestamp('2020-03-03 07:01'), 60.), (pd.Timestamp('2020-03-02 07:00'), 40.),
          (pd.Timestamp('2020-03-02 12:00'), 200.)]
    con, g, _ = setup(sf_pairs=sf)
    src = cell_source('# SF ratio: pair SpO2 (from vitals) with FiO2 (from raw resp_supp),')
    tail = src[src.index('# SF ratio of a shift row:'):]            # only the view over the registered pairs (the pairing itself is merge_asof, backward)
    with contextlib.redirect_stdout(io.StringIO()):
        exec(tail, g)
    assert abs(view(con, 'sf_ratio_paired', 'sf_ratio') - 120.) < 1e-9          # min of 150, 120 and 200; the 07:01 pair (after) and the exactly-24-h-old pair (40) are out

def test_sf_ratio_pairing_looks_backward_only():
    src = cell_source('# SF ratio: pair SpO2 (from vitals) with FiO2 (from raw resp_supp),')
    assert "direction='backward'" in src and "direction='nearest'" not in src

def test_bmi_uses_the_latest_weight_at_or_before_the_anchor():
    tmp = tempfile.mkdtemp()
    v = pd.DataFrame([dict(hospitalizations_joined_id='a', vital_category='weight_kg', vital_value=v_, recorded_dttm=L(t))
                      for t, v_ in [('2020-03-01 08:00', 70.), ('2020-03-03 06:00', 80.), ('2020-03-03 07:00', 90.), ('2020-03-03 08:00', 150.)]])
    v.to_parquet(f'{tmp}/vitals.parquet')
    con = duckdb.connect(); con.execute(f"SET TimeZone='{TZ}'")
    data = pd.DataFrame([dict(hospitalizations_joined_id='a', date=pd.Timestamp('2020-03-03').date(), anchor_dttm=ANCHOR, height_cm=200.),
                         dict(hospitalizations_joined_id='b', date=pd.Timestamp('2020-03-03').date(), anchor_dttm=ANCHOR, height_cm=200.)])
    g = dict(con=con, pd=pd, np=np, timezone=TZ, vitals_path=f'{tmp}/vitals.parquet', data=data)
    with contextlib.redirect_stdout(io.StringIO()):
        exec(cell_source("weight = con.sql(f\"\"\"\n    SELECT\n        hospitalizations_joined_id,\n        CAST(recorded_dttm AT TIME ZONE"), g)
    out = g['data'].set_index(H)
    assert out.loc['a', 'weight_kg'] == 90. and abs(out.loc['a', 'bmi_calc'] - 22.5) < 1e-9          # 90 / 2.0^2 at the anchor itself; the 150 kg after the anchor is not used
    assert pd.isna(out.loc['b', 'weight_kg'])                                                         # no weight at all: missing stays missing

# ------------------------------------------------------------------ Q16 before/after attending table (executes the wrangler cell)
def test_q16_table_counts_first_encounters_under_the_old_and_the_new_rule():
    import test_shift_table as ST
    con = ST.run()
    tmp = tempfile.mkdtemp()
    # old rule: the attending at the first IMV raw record at least 5 h after intubation; here A's first record is 23:20 so the old day-one record is 04:20 (hour 04) on 03-03,
    # whose provider is P like every other hour: the old and the new rule agree on P for all but nothing moves. Build the cell's inputs from the same tables.
    hourly, prov, resp, hosp = ST.build()
    hourly.to_parquet(f'{tmp}/hourly.parquet'); prov.to_parquet(f'{tmp}/prov.parquet'); resp.to_parquet(f'{tmp}/resp.parquet'); hosp.to_parquet(f'{tmp}/hosp.parquet')
    g = dict(con=con, pd=pd, np=np, timezone=TZ, provider_path=f'{tmp}/prov.parquet', resp_supp_path=f'{tmp}/resp.parquet', output_box_path=tmp)
    with contextlib.redirect_stdout(io.StringIO()):
        exec(cell_source('# Before/after table for the base 25 rule'), g)
    t = g['base_rule'].set_index('prov_npi_shifted')
    # P: A, B, C, D, E and 25 fillers = 30 first shifts. Old rule: D's day-one record (07:00 + 5 h = 12:00) is attended by Q, the handover case, so P has 29 and Q has 1.
    assert t.loc['P', 'n_first_encounters_new_rule'] == 30 and t.loc['P', 'n_first_encounters_old_rule'] == 29 and t.loc['P', 'status'] == 'kept under both'
    assert t.loc['Q', 'n_first_encounters_old_rule'] == 1 and t.loc['Q', 'n_first_encounters_new_rule'] == 0 and t.loc['Q', 'status'] == 'cut under both'
    assert t.loc['R', 'n_first_encounters_new_rule'] == 24 and t.loc['R', 'status'] == 'cut under both'
    assert os.path.exists(f'{tmp}/for_nick/base_rule_attending_before_after.csv')

def test_q16_an_attending_who_moves_in_under_the_new_rule_and_one_who_moves_out():
    # 25 intubations at 03:30 attended by the night attending N until 07:00 and by P afterwards. OLD rule: the first IMV record at least 5 h after intubation is 08:30 (P), so P has
    # 25 day-one encounters and N none. NEW rule: the first SHIFT (03:30 to 06:59) is N's, so N has 25 and P none: N moves IN, P moves OUT.
    tmp = tempfile.mkdtemp()
    hourly, prov, resp, hosp = [], [], [], []
    for i in range(25):
        hid = f'N{i:02d}'
        hrs = list(pd.date_range(pd.Timestamp('2020-06-02 03:00') + pd.Timedelta(days=i), pd.Timestamp('2020-06-03 12:00') + pd.Timedelta(days=i), freq='h'))
        for t0 in hrs:
            hourly.append(dict(hospitalizations_joined_id=hid, recorded_date=t0.date(), recorded_hour=t0.hour, device_category='imv', vent_episode_id='1',
                               vent_episode_duration_hours=float(len(hrs)), location_category='icu', ibw=60., hospital_id='H1', fio2_set=.4, peep_set=5.))
            prov.append(dict(hospitalizations_joined_id=hid, hospitalization_id=hid + '_1', recorded_date=t0.date(), recorded_hour=t0.hour,
                             prov_npi_shifted='N' if (t0.hour >= 21 or t0.hour < 7) else 'P', prov_name_shifted='n', prov_spec_shifted='s'))
            tt = t0 + pd.Timedelta(minutes=30)
            resp.append(dict(hospitalizations_joined_id=hid, recorded_dttm=tt.tz_localize(TZ), device_category='IMV', tracheostomy=0, tidal_volume_set=450., tidal_volume_obs=480.,
                             fio2_set=.4, peep_set=5., mode_category='assist control-volume control'))
        hosp.append(dict(hospitalizations_joined_id=hid, patient_id='PT_' + hid))
    pd.DataFrame(hourly).to_parquet(f'{tmp}/hourly.parquet'); pd.DataFrame(prov).to_parquet(f'{tmp}/prov.parquet')
    pd.DataFrame(resp).to_parquet(f'{tmp}/resp.parquet'); pd.DataFrame(hosp).to_parquet(f'{tmp}/hosp.parquet')
    con = duckdb.connect(); con.execute(f"SET TimeZone='{TZ}'")
    g = dict(con=con, pd=pd, np=np, timezone=TZ, hourly_resp_path=f'{tmp}/hourly.parquet', provider_path=f'{tmp}/prov.parquet', resp_supp_path=f'{tmp}/resp.parquet',
             hosp_path=f'{tmp}/hosp.parquet', output_box_path=tmp)
    with contextlib.redirect_stdout(io.StringIO()):
        exec(cell_source('CREATE OR REPLACE TEMP TABLE cohort_meta AS'), g)
        exec(cell_source('CREATE OR REPLACE TEMP TABLE shift_table_all AS'), g)
        exec(cell_source('# Before/after table for the base 25 rule'), g)
    t = g['base_rule'].set_index('prov_npi_shifted')
    assert (t.loc['N', 'n_first_encounters_old_rule'], t.loc['N', 'n_first_encounters_new_rule']) == (0, 25) and 'moves IN' in t.loc['N', 'status']
    assert (t.loc['P', 'n_first_encounters_old_rule'], t.loc['P', 'n_first_encounters_new_rule']) == (25, 0) and 'moves OUT' in t.loc['P', 'status']

if __name__ == '__main__':
    fns = [v for k, v in sorted(globals().items()) if k.startswith('test_') and callable(v)]
    for f in fns:
        f()
    print(f'{len(fns)} covariate-anchor and Q16 tests passed')
