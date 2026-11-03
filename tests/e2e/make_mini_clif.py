"""Synthetic mini CLIF dataset for the end-to-end dry runs: N hospitalizations (default 900), 10 afternoon attendings who differ in prone / SUP / SBT / glucose behaviour,
pressure-support days with no set tidal volume, three hospitals, ICU types, 2011-2019 admissions.

    python tests/e2e/make_mini_clif.py [N] [OUT_DIR]      (OUT_DIR defaults to tests/e2e/_work/clif; gitignored)
"""
import pandas as pd, numpy as np, os, sys
N=int(sys.argv[1]) if len(sys.argv)>1 else 900
TZ='America/Chicago'; OUT=os.path.abspath(sys.argv[2] if len(sys.argv)>2 else os.path.join(os.path.dirname(os.path.abspath(__file__)),'_work','clif')); os.makedirs(OUT,exist_ok=True)
rng=np.random.default_rng(7)
L=lambda s: pd.Timestamp(s,tz=TZ)
NP=10; eff_prone=rng.normal(0,.9,NP); eff_sup=rng.normal(0,.8,NP); eff_sbt=rng.normal(0,.8,NP); eff_glu=rng.normal(0,.5,NP)
plogis=lambda x:1/(1+np.exp(-x))
hosp=[];resp=[];hourly=[];labs=[];vit=[];prov=[];pos=[];medc=[];medi=[];adt=[];pat=[];micro=[]
for k in range(1,N+1):
    h=f'H{k:04d}_x'; pid=f'PT{k:04d}'
    hrs=int(rng.integers(30,130)); t0=L('2011-03-02 08:00')+pd.Timedelta(days=int(rng.integers(0,3000)),hours=int(rng.integers(0,6)))
    times=pd.date_range(t0,periods=hrs,freq='h'); age=int(rng.integers(19,90))
    hosp.append(dict(hospitalizations_joined_id=h,patient_id=pid,admission_dttm=t0-pd.Timedelta(days=1),discharge_dttm=t0+pd.Timedelta(hours=hrs+60),age_at_admission=age,elix_vw=int(rng.integers(0,15)),admission_type_category='ed',discharge_category='Expired' if rng.random()<.2 else 'Home'))
    pat.append(dict(mdm_link_id=pid,sex_category=rng.choice(['Female','Male']),language_category='English',race_category=rng.choice(['White','Black or African American','Other'],p=[.7,.2,.1]),ethnicity_category='Non-Hispanic',death_dttm=pd.NaT,birth_date=pd.Timestamp('1950-01-01')))
    adt.append(dict(hospitalizations_joined_id=h,in_dttm=t0-pd.Timedelta(hours=6),out_dttm=t0+pd.Timedelta(hours=hrs+50),location_category='icu',location_type=rng.choice(['medical_icu','cardiac_icu','surgical_icu'],p=[.5,.2,.3]),hospital_id='H1'))
    hid=str(rng.choice(['H1','H2','H3'],p=[.5,.3,.2]))
    days=sorted({t.tz_convert(TZ).normalize() for t in times})
    day_prov={d:int(rng.integers(0,NP)) for d in days}
    psdays={d for d in days[1:] if rng.random()<.4}      # pressure-support days with no set tidal volume
    ps_val={d:(5. if rng.random()<plogis(.3+eff_sbt[day_prov[d]]) else 14.) for d in days}   # low support (SBT-like) vs higher support
    pos.append(dict(hospitalizations_joined_id=h,recorded_dttm=t0,position_category='not_prone'))
    for t in times:
        loc=t.tz_convert(TZ); dn=loc.normalize(); ps=dn in psdays
        resp.append(dict(hospitalizations_joined_id=h,recorded_dttm=t,device_category='IMV',tracheostomy=0,tidal_volume_set=np.nan if ps else 450.0,tidal_volume_obs=480.0,fio2_set=.4 if ps else .8,peep_set=5. if ps else 8.,
                         mode_category='pressure support/cpap' if ps else 'assist control-volume control',mode_name='ps' if ps else 'ac/vc',pressure_support_set=ps_val[dn] if ps else np.nan))
        hourly.append(dict(hospitalizations_joined_id=h,recorded_date=loc.date(),recorded_hour=loc.hour,device_category='imv',vent_episode_id='1',vent_episode_duration_hours=float(hrs),location_category='icu',ibw=60.,hospital_id=hid,fio2_set=.4 if ps else .8,peep_set=5. if ps else 8.))
        pidx=day_prov.get(dn,0)
        prov.append(dict(hospitalizations_joined_id=h,hospitalization_id=h+'_1',recorded_date=loc.date(),recorded_hour=loc.hour,prov_npi_shifted='P1' if loc.hour<12 else f'Q{pidx}',prov_name_shifted='n',prov_spec_shifted='pulm'))
    for d in days:
        pidx=day_prov[d]
        po2=80. if (d-days[0]).days<3 else 160.     # PF 100 on the first three days (FiO2 .8 days), else PF 200
        labs.append(dict(hospitalizations_joined_id=h,lab_collect_dttm=d+pd.Timedelta(hours=10),lab_category='po2_arterial',lab_value_numeric=po2,reference_unit='mmHg'))
        labs.append(dict(hospitalizations_joined_id=h,lab_collect_dttm=d+pd.Timedelta(hours=6),lab_category='ph_arterial',lab_value_numeric=float(rng.normal(7.33,.06)),reference_unit=''))
        labs.append(dict(hospitalizations_joined_id=h,lab_collect_dttm=d+pd.Timedelta(hours=6),lab_category='pco2_arterial',lab_value_numeric=float(rng.normal(45,9)),reference_unit='mmHg'))
        for hh in (7,13,19):
            labs.append(dict(hospitalizations_joined_id=h,lab_collect_dttm=d+pd.Timedelta(hours=hh),lab_category='glucose_serum',lab_value_numeric=float(max(30,rng.normal(150+40*eff_glu[pidx],45))),reference_unit='mg/dL'))
        vit.append(dict(hospitalizations_joined_id=h,recorded_dttm=d+pd.Timedelta(hours=9),vital_category='spo2',vital_value=float(rng.normal(94,2))))
        if rng.random()<plogis(.2+eff_sup[pidx]) :
            medi.append(dict(hospitalizations_joined_id=h,admin_dttm=d+pd.Timedelta(hours=int(rng.integers(6,22))),med_category='pantoprazole',med_group='ppi',med_dose='40',mar_action_category='given'))
        if rng.random()<plogis(-1.2+eff_prone[pidx]) and (d-days[0]).days<4:     # proned at 11:00 after the 10:00 gas, supine again 20:00
            pos.append(dict(hospitalizations_joined_id=h,recorded_dttm=d+pd.Timedelta(hours=11),position_category='prone')); pos.append(dict(hospitalizations_joined_id=h,recorded_dttm=d+pd.Timedelta(hours=20),position_category='not_prone'))
    vit.append(dict(hospitalizations_joined_id=h,recorded_dttm=t0,vital_category='height_cm',vital_value=float(rng.normal(170,9)))); vit.append(dict(hospitalizations_joined_id=h,recorded_dttm=t0,vital_category='weight_kg',vital_value=float(rng.normal(82,18))))
    micro.append(dict(patient_id=pid,collect_dttm=t0,organism_category='influenza',result_category='not detected'))
def w(rows,name): pd.DataFrame(rows).to_parquet(f'{OUT}/{name}.parquet')
w(hosp,'hosp');w(resp,'resp');w(hourly,'hourly');w(labs,'labs');w(vit,'vitals');w(prov,'provider');w(pos,'position');w(medi,'medi');w(adt,'adt');w(pat,'patient');w(micro,'micro')
pd.DataFrame([dict(hospitalizations_joined_id='H0001_x',admin_dttm=L('2011-03-02 08:00'),med_category='x',med_group='x',med_dose='0',mar_action_category='given')]).to_parquet(f'{OUT}/medc.parquet')
pd.DataFrame([dict(hospitalization_id='ZZZ_x_1',recorded_dttm=L('2030-01-01 00:00'),mcs_group='ecmo')]).to_parquet(f'{OUT}/ecmo.parquet')
import json
json.dump(dict(prone=eff_prone.tolist(),sup=eff_sup.tolist(),sbt=eff_sbt.tolist(),glucose=eff_glu.tolist()),open(f'{OUT}/truth.json','w'))   # true attending effects Q0..Q9, for the recovery check
print({k:len(v) for k,v in dict(resp=resp,labs=labs,pos=pos,medi=medi).items()})
