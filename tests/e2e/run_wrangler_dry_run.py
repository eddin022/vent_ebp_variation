"""End-to-end dry run of vent_ebp_wrangler.ipynb: executes every code cell in order against the synthetic mini CLIF dataset
(tests/e2e/make_mini_clif.py). Only the external pieces are stubbed: the LAPS2 and ARDS-classifier R subprocesses (stand-in laps2_data.parquet
and ards_classifier_cohort.csv, the latter built from real PaO2 times so the UTC -> local enrollment check is exercised) and the diagnosis /
CCSR tables. Plotting cells run with a headless matplotlib backend.

    python tests/e2e/make_mini_clif.py
    MPLBACKEND=Agg python tests/e2e/run_wrangler_dry_run.py        # exit code 1 if any cell fails
Outputs (parquet, Table 1 HTML, diagnostics) go to tests/e2e/_work/ (gitignored).
"""
import sys, os, json, traceback, shutil, re, types, pickle
HERE=os.path.dirname(os.path.abspath(__file__)); REPO=os.path.abspath(os.path.join(HERE,'..','..'))
sys.path.insert(0,REPO)
import duckdb, pandas as pd, numpy as np
import json as _json
os.chdir(REPO)
E=os.path.join(HERE,'_work')
CL=os.environ.get('CLIF_DIR',E+'/clif'); W=os.environ.get('WORK_DIR',E+'/wrangler_out')
shutil.rmtree(W,ignore_errors=True); os.makedirs(W+'/intermediate_outputs'); os.makedirs(W+'/output_to_box')
TZ='America/Chicago'
ip=types.ModuleType('IPython'); ipd=types.ModuleType('IPython.display'); ipd.display=lambda *a,**k: None; ipd.HTML=lambda x:x; ip.display=ipd; ip.version_info=(8,0,0); ip.get_ipython=lambda: None
sys.modules['IPython']=ip; sys.modules['IPython.display']=ipd
import builtins; builtins.display=lambda *a,**k: None
_nb=_json.load(open('vent_ebp_wrangler.ipynb'))
class _C: pass
cells=_nb['cells']
g={'__name__':'__main__'}
con=duckdb.connect(); con.execute(f"SET TimeZone='{TZ}'")
g.update(con=con,timezone=TZ,output_path=W+'/intermediate_outputs',output_box_path=W+'/output_to_box',
  cfg={'hospital_id_map':{'H1':'Hospital Ref','H2':'Hospital 1','H3':'Hospital 2'},'R_timezone':TZ},clif_path=CL,raw_path=W,db_path=CL,project_root=REPO,
  hourly_resp_path=f'{CL}/hourly.parquet',patient_path=f'{CL}/patient.parquet',hosp_path=f'{CL}/hosp.parquet',vitals_path=f'{CL}/vitals.parquet',
  provider_path=f'{CL}/provider.parquet',position_path=f'{CL}/position.parquet',meds_continuous_path=f'{CL}/medc.parquet',meds_intermittent_path=f'{CL}/medi.parquet',
  labs_path=f'{CL}/labs.parquet',micro_non_culture_path=f'{CL}/micro.parquet',ecmo_path=f'{CL}/ecmo.parquet',resp_supp_path=f'{CL}/resp.parquet',adt_path=f'{CL}/adt.parquet',code_status_path=f'{CL}/code_status.parquet')
_ids=sorted(pd.read_parquet(CL+'/hosp.parquet').hospitalizations_joined_id)
pd.DataFrame(dict(hospitalizations_joined_id=_ids,diagnosis_code=['J96']*len(_ids))).assign(ccsr_category='RSP',ccsr_category_name='Respiratory').to_pickle(W+'/ppdx.pkl')
hr=pd.read_parquet(f'{CL}/hourly.parquet')
pd.DataFrame([dict(hospitalizations_joined_id=h,recorded_date=d,laps2=float(np.random.default_rng(abs(hash((h,d)))%2**32).normal(80,20))) for (h,d),_ in hr.groupby(['hospitalizations_joined_id','recorded_date'])]).to_parquet(W+'/intermediate_outputs/laps2_data.parquet')
_labs=pd.read_parquet(CL+'/labs.parquet'); _po=_labs[_labs.lab_category=='po2_arterial'].sort_values('lab_collect_dttm').drop_duplicates('hospitalizations_joined_id')
_po=_po[_po.hospitalizations_joined_id.isin(_ids[::3])]
pd.DataFrame(dict(hospitalization_id=_po.hospitalizations_joined_id+'_9',cohort_eligible=1,t_enrollment=_po.lab_collect_dttm.dt.tz_convert('UTC').dt.strftime('%Y-%m-%d %H:%M:%S'),cardiac_arrest_primary_dx=0)).to_csv(W+'/ards_classifier_cohort.csv')
errors=[]; ran=0
for i,c in enumerate(cells):
    if c['cell_type']!='code': continue
    src=''.join(c['source'])
    if i<=5:
        if 'import numpy' in src: exec(src,g)
        continue
    if 'subprocess.run' in src: print(f'-- cell {i} skipped: external R'); continue
    if 'ccsr' in src and 'DXCCSR' in src or 'intermediate_diagnosis_code' in src or 'CREATE OR REPLACE TEMP TABLE primary_principle_diagnosis_code' in src or src.startswith('# result = subprocess'):
        print(f'-- cell {i} skipped: diagnosis/ccsr'); continue
    if 'CREATE OR REPLACE TABLE final_df AS' in src:
        con.register('ppdx',pd.read_pickle(W+'/ppdx.pkl')); con.execute('CREATE OR REPLACE TEMP TABLE primary_principle_diagnosis_code AS SELECT * FROM ppdx')
    if "pd.read_csv(f'{output_path}/ards_classifier_cohort.csv'" in src:
        src=src.replace("f'{output_path}/ards_classifier_cohort.csv'",f"'{W}/ards_classifier_cohort.csv'")
    try:
        exec(compile(src,f'cell{i}','exec'),g); ran+=1
    except BaseException as e:
        tb=traceback.extract_tb(sys.exc_info()[2]); ln=[f for f in tb if f.filename==f'cell{i}']
        errors.append(i); print(f'!! cell {i} FAILED: {type(e).__name__}: {str(e)[:350]}  (line {ln[-1].lineno if ln else "?"})  [{src.split(chr(10))[0][:70]}]')
print('\ncells run:',ran,'| failed:',len(errors),errors)
if errors: sys.exit(1)
if hasattr(g.get('data'),'shape'): print('final data shape',g['data'].shape); g['data'].to_pickle(W+'/data.pkl')
# plan 261214 A: the mini CLIF's R0 handover shifts (a low-volume attending at 07:00, see make_mini_clif.py) must exercise the Time 0 relink end to end
_pfc=g['prone_fc']
assert _pfc['prone_rows_without_a_shift_row_time0_shift_attending_fails_base_rule'] > 0 and _pfc['time0_rows_moved_to_the_next_shift_row'] > 0, 'the Time 0 relink was not exercised'
print(f"Time 0 relink exercised: {_pfc['time0_rows_moved_to_the_next_shift_row']} rows moved")
# plan 261214: the main Table 1 (one Overall column) and the cohort flow counts
_ob = g['output_box_path']
assert os.path.exists(f'{_ob}/table1_cohort.html') and 'P value' not in open(f'{_ob}/table1_cohort.html', encoding='utf-8').read()
_cf = pd.read_csv(f'{_ob}/cohort_flow_counts.csv', dtype=str, keep_default_na=False)
assert list(_cf['step']) == ['imv_any', 'first_episode_24h_icu', 'attending_base_rule', 'before_tracheostomy', 'before_ecmo', 'analytic_cohort']
assert not _cf.drop(columns=['step', 'label']).isin([str(i) for i in range(1, 10)]).any().any(), 'a count of 1-9 in cohort_flow_counts.csv'
_ck = pd.read_csv(f'{_ob}/ebp_diagnostics/17_check_counts.csv', dtype=str, keep_default_na=False)
assert {'gate', 'relink', 'table1'} <= set(_ck['source']) and (_ck.set_index('item').loc['moved:total', 'n_value'] == _ck.set_index('item').loc['moved:landing_shift_found', 'n_value'])
print('check counts ok:', _ck.groupby('source').size().to_dict())
print('Table 1 (cohort) and cohort flow counts ok:', _cf.set_index('step').loc['analytic_cohort', ['n_hospitalizations', 'n_shifts', 'n_attendings', 'n_patients']].to_dict())
# 12/15: the raw table profile rebuilds the cohort from the raw tables on its own; its first two steps must equal the wrangler's cohort flow
import raw_table_profile as _rp
_names = dict(patient='patient', hospitalization='hosp', adt='adt', vitals='vitals', labs='labs', respiratory_support='resp', position='position', provider='provider',
              ecmo_mcs='ecmo', medication_admin_continuous='medc', medication_admin_intermittent='medi', microbiology_nonculture='micro', code_status='code_status', hourly='hourly')
_rpf = _rp.run({k: f'{CL}/{v}.parquet' for k, v in _names.items()}, g['cfg']['hospital_id_map'], TZ, f'{_ob}/raw_profile')
_fun = dict(zip(_rpf['05_cohort_funnel_raw.csv']['step'], _rpf['05_cohort_funnel_raw.csv']['stays'].astype(str)))
for _s in ('imv_any', 'first_episode_24h_icu'):
    assert _fun[_s] == _cf.set_index('step').loc[_s, 'n_hospitalizations'], f'raw profile {_s} {_fun[_s]} != cohort flow'
_tr = _rpf['05_cohort_funnel_raw.csv'].set_index('step')['stays']
print('raw table profile ok: cohort steps match the wrangler', {s: _fun[s] for s in ('imv_any', 'first_episode_24h_icu', 'later_trach_first_24h')})
