"""Hand-built ground truth for the wrangler's SBT view (the SQL in the notebook cells is executed as written, nothing is re-implemented here).
Run: python tests/test_sbt_view.py  (or pytest tests/). Every case is a separate hospitalization intubated 2020-03-01 00:00 UTC with hourly
low-support (FiO2 .4, PEEP 5) volume-control records, so Mar 3 is eligible with met_time 04:00 (six overnight IMV hours: 22:00-04:00)."""
import json, os, sys, tempfile
import duckdb, pandas as pd, numpy as np

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..')
H = 'hospitalizations_joined_id'
T0 = pd.Timestamp('2020-03-01 00:00', tz='UTC')
D = pd.Timestamp('2020-03-03', tz='UTC')           # the eligible day
def at(h, m=0, day=D): return day + pd.Timedelta(hours=h, minutes=m)

def cell_source(marker):
    nb = json.load(open(os.path.join(ROOT, 'vent_ebp_wrangler.ipynb')))
    hits = [''.join(c['source']) for c in nb['cells'] if c['cell_type'] == 'code' and marker in ''.join(c['source'])]
    assert len(hits) == 1, (marker, len(hits))
    return hits[0]

def build(cases):
    """cases: {name: dict(end=Timestamp of the last IMV record, ps=[(ts, mode_category, mode_name, ps_set, peep_set)], para=[(ts, dose)], after=[(ts, device, trach)])}"""
    resp, meta, paras = [], [], []
    for name, c in cases.items():
        end = c['end']
        for t in pd.date_range(T0, end, freq='h'):
            resp.append(dict(hospitalizations_joined_id=name, recorded_dttm=t, device_category='IMV', tracheostomy=0, mode_category='assist control-volume control',
                             mode_name='ac/vc', pressure_support_set=np.nan, peep_set=5., fio2_set=.4))
        for ts, cat, mname, ps, peep in c.get('ps', []):
            r = [x for x in resp if x[H] == name and x['recorded_dttm'] == ts]
            if r: r[0].update(mode_category=cat, mode_name=mname, pressure_support_set=ps, peep_set=peep)
            else: resp.append(dict(hospitalizations_joined_id=name, recorded_dttm=ts, device_category='IMV', tracheostomy=0, mode_category=cat, mode_name=mname,
                                   pressure_support_set=ps, peep_set=peep, fio2_set=.4))
        for ts, dev, trach in c.get('after', []):
            resp.append(dict(hospitalizations_joined_id=name, recorded_dttm=ts, device_category=dev, tracheostomy=trach, mode_category=None, mode_name=None,
                             pressure_support_set=np.nan, peep_set=np.nan, fio2_set=.4))
        meta.append(dict(hospitalizations_joined_id=name, ep1_end_local=(end + pd.Timedelta(minutes=59, seconds=59)).tz_localize(None)))
        for ts, dose in c.get('para', []):
            paras.append(dict(hospitalizations_joined_id=name, admin_dttm=ts, med_group='paralytics', med_dose=str(dose)))
    return pd.DataFrame(resp), pd.DataFrame(meta), pd.DataFrame(paras)

def run(cases, apply_limits=True):
    tmp = tempfile.mkdtemp()
    resp, meta, paras = build(cases)
    resp.to_parquet(f'{tmp}/resp.parquet')
    paras = paras if len(paras) else pd.DataFrame(columns=[H, 'admin_dttm', 'med_group', 'med_dose']).astype({'admin_dttm': 'datetime64[ns, UTC]'})
    paras.to_parquet(f'{tmp}/medc.parquet')
    pd.DataFrame(columns=[H, 'admin_dttm', 'med_group', 'med_dose']).astype({'admin_dttm': 'datetime64[ns, UTC]'}).to_parquet(f'{tmp}/medi.parquet')
    pd.DataFrame(columns=[H, 'lab_collect_dttm', 'lab_category', 'lab_value_numeric']).astype({'lab_collect_dttm': 'datetime64[ns, UTC]', 'lab_value_numeric': float}).to_parquet(f'{tmp}/labs.parquet')
    pd.DataFrame(columns=[H, 'recorded_dttm', 'vital_category', 'vital_value']).astype({'recorded_dttm': 'datetime64[ns, UTC]', 'vital_value': float}).to_parquet(f'{tmp}/vitals.parquet')
    con = duckdb.connect(); con.execute("SET TimeZone='UTC'")
    con.register('meta_df', meta); con.execute('CREATE TEMP TABLE cohort_meta AS SELECT * FROM meta_df')
    days = pd.DataFrame([dict(hospitalizations_joined_id=n, date=D.tz_localize(None).date()) for n in cases])
    con.register('days_df', days); con.execute('CREATE TEMP TABLE data AS SELECT * FROM days_df')
    g = dict(con=con, pd=pd, timezone='UTC', resp_supp_path=f'{tmp}/resp.parquet', meds_continuous_path=f'{tmp}/medc.parquet',
             meds_intermittent_path=f'{tmp}/medi.parquet', labs_path=f'{tmp}/labs.parquet', vitals_path=f'{tmp}/vitals.parquet', output_box_path=tmp)
    src = cell_source('SBT_ELIGIBILITY_OVERNIGHT_HOURS   = 6').replace('SBT_APPLY_PS_PEEP_LIMITS = True', f'SBT_APPLY_PS_PEEP_LIMITS = {apply_limits}')
    import io, contextlib
    with contextlib.redirect_stdout(io.StringIO()):
        exec(src, g)
        exec(cell_source('CREATE OR REPLACE TEMP VIEW sbt AS'), g)
    v = con.sql('SELECT * FROM sbt').df()
    v = v[pd.to_datetime(v['date']) == D.tz_localize(None)]            # the day under test (Mar 2 is also eligible; Mar 3 is the one the cases are built around)
    return v.set_index(H).sort_index()

PS = 'pressure support/cpap'
CASES = dict(
    A_single_low_ps_record_no_hold=dict(end=at(23), ps=[(at(10), PS, 'ps', 5., 5.)]),
    B_ps12_only_without_limits=dict(end=at(23), ps=[(at(10), PS, 'ps', 12., 5.)]),
    C_ps_before_met_time=dict(end=at(23), ps=[(at(3), PS, 'ps', 5., 5.)]),
    D1_paralytic_stopped_59_min_before=dict(end=at(23), ps=[(at(10), PS, 'ps', 5., 5.)], para=[(at(8, 30), 4.0), (at(9, 1), 0)]),
    D2_paralytic_stopped_before_lookback=dict(end=at(23), ps=[(at(11, 30), PS, 'ps', 5., 5.)], para=[(at(8, 30), 4.0), (at(9, 0), 0)]),
    D3_paralytic_still_running=dict(end=at(23), ps=[(at(10), PS, 'ps', 5., 5.)], para=[(at(8, 30), 4.0)]),
    E_t_piece=dict(end=at(23), ps=[(at(12), 'other', 't-piece', np.nan, np.nan)]),
    F_extubated_no_trial=dict(end=at(15), after=[(at(16), 'Nasal Cannula', 0)]),
    G_no_record_after_the_vent=dict(end=at(15)),
    H_trach_collar_after=dict(end=at(15), after=[(at(16), 'Trach Collar', 1)]),
    I_extubated_next_day=dict(end=at(23, day=D + pd.Timedelta(days=1)), after=[(at(2, day=D + pd.Timedelta(days=2)), 'Nasal Cannula', 0)]),
    J_cpap_blank_ps=dict(end=at(23), ps=[(at(10), PS, 'cpap', np.nan, 5.)]),
)

def test_credit_rules_with_limits():
    r = run(CASES, apply_limits=True)
    g = lambda name, col: bool(r.loc[name, col])
    assert all(r.sbt_eligible)
    assert g('A_single_low_ps_record_no_hold', 'sbt_performed')                   # one record is enough: no 30-minute hold
    assert not g('B_ps12_only_without_limits', 'sbt_performed') and g('B_ps12_only_without_limits', 'sbt_performed_without_limits')
    assert not g('C_ps_before_met_time', 'sbt_performed_without_limits')           # a record before eligibility does not count
    assert not g('D1_paralytic_stopped_59_min_before', 'sbt_performed_without_limits')      # paralytic running 59 min before the record
    assert g('D2_paralytic_stopped_before_lookback', 'sbt_performed')               # stopped exactly 2 h before the record: clear
    assert not g('D3_paralytic_still_running', 'sbt_performed_without_limits')
    assert g('E_t_piece', 'sbt_performed')                                          # T-piece is exempt from the PS/PEEP limits
    assert g('F_extubated_no_trial', 'sbt_extubated') and g('F_extubated_no_trial', 'sbt_performed') and not g('F_extubated_no_trial', 'sbt_trial_without_limits')
    assert not g('G_no_record_after_the_vent', 'sbt_extubated') and not g('G_no_record_after_the_vent', 'sbt_performed')
    assert not g('H_trach_collar_after', 'sbt_extubated')                           # a tracheostomy is not an extubation
    assert not g('I_extubated_next_day', 'sbt_extubated') and not g('I_extubated_next_day', 'sbt_performed')   # extubation credited on the day the episode ends
    assert not g('J_cpap_blank_ps', 'sbt_performed') and g('J_cpap_blank_ps', 'sbt_performed_without_limits')  # blank PS fails the limits, counts without them

def test_switch_picks_the_primary_and_keeps_both():
    on, off = run(CASES, True), run(CASES, False)
    assert list(on.sbt_performed) == list(on.sbt_performed_with_limits) and list(off.sbt_performed) == list(off.sbt_performed_without_limits)
    assert list(on.sbt_performed_without_limits) == list(off.sbt_performed_without_limits)
    assert not (on.sbt_performed_with_limits & ~on.sbt_performed_without_limits).any()      # dropping the limits can only add credit

if __name__ == '__main__':
    test_credit_rules_with_limits(); test_switch_picks_the_primary_and_keeps_both(); print('SBT view tests passed')
