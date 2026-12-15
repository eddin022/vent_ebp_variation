"""Synthetic mini CLIF dataset for the end-to-end dry runs: N hospitalizations (default 900), 10 afternoon attendings who differ in prone / SUP / SBT / glucose behaviour,
pressure-support trials in the day shift with no set tidal volume (and a few patients on PS all night), three hospitals, ICU types, 2011-2023 admissions;
outside-hospital / facility transfers, SARS-CoV-2 positives, raw FiO2 entry errors above 1 and SUP 'started' records without a dose (the 11/13 rules).

    python tests/e2e/make_mini_clif.py [N] [OUT_DIR]      (OUT_DIR defaults to tests/e2e/_work/clif; gitignored)
"""
import pandas as pd, numpy as np, os, sys
N=int(sys.argv[1]) if len(sys.argv)>1 else 900
TZ='America/Chicago'; OUT=os.path.abspath(sys.argv[2] if len(sys.argv)>2 else os.path.join(os.path.dirname(os.path.abspath(__file__)),'_work','clif')); os.makedirs(OUT,exist_ok=True)
rng=np.random.default_rng(7)
L=lambda s: pd.Timestamp(s,tz=TZ)
NP=10; eff_prone=rng.normal(0,.9,NP); eff_sup=rng.normal(0,.8,NP); eff_sbt=rng.normal(0,.8,NP); eff_glu=rng.normal(0,.5,NP)
plogis=lambda x:1/(1+np.exp(-x))
hosp=[];resp=[];hourly=[];labs=[];vit=[];prov=[];pos=[];medc=[];medi=[];adt=[];pat=[];micro=[];cstat=[]
for k in range(1,N+1):
    h=f'H{k:04d}_x'; pid=f'PT{k:04d}'
    hrs=int(rng.integers(30,130)); t0=L('2011-03-02 08:00')+pd.Timedelta(days=int(rng.integers(0,4500)),hours=int(rng.integers(0,6)))
    persistent=(k%4==1)          # 11/24: persistent hypoxemia for 6 days (PF 100 on FiO2 0.8) with proning chances throughout, so Prone: Subsequent has credited shift rows
    if persistent: hrs+=72       # (the extra days take extra random draws, so later stays differ from the pre-11/24 mini CLIF; the e2e checks are on properties, not exact values)
    if k%20==0: t0=t0.tz_convert(TZ).normalize()+pd.Timedelta(hours=23)         # intubated at 23:00 (the old daily table made a phantom row before day one)
    elif k%20==10: t0=t0.tz_convert(TZ).normalize()+pd.Timedelta(hours=5)       # intubated at 05:00 (belongs to the previous 07:00 shift)
    times=pd.date_range(t0,periods=hrs,freq='h'); age=int(rng.integers(19,90))
    adm_type,adm_lag=('osh',pd.Timedelta(hours=1)) if k%15==0 else (('facility',pd.Timedelta(days=1)) if k%15==7 else ('ed',pd.Timedelta(days=1)))   # osh, 1 h before the first IMV record = a ventilated transfer
    hosp.append(dict(hospitalizations_joined_id=h,patient_id=pid,admission_dttm=t0-adm_lag,discharge_dttm=t0+pd.Timedelta(hours=hrs+60),age_at_admission=age,elix_vw=int(rng.integers(0,15)),admission_type_category=adm_type,discharge_category='Expired' if rng.random()<.2 else 'Home'))
    pat.append(dict(mdm_link_id=pid,sex_category=rng.choice(['Female','Male']),language_category='English',race_category=rng.choice(['White','Black or African American','Other'],p=[.7,.2,.1]),ethnicity_category='Non-Hispanic',death_dttm=pd.NaT,birth_date=pd.Timestamp('1950-01-01')))
    adt.append(dict(hospitalizations_joined_id=h,in_dttm=t0-pd.Timedelta(hours=6),out_dttm=t0+pd.Timedelta(hours=hrs+50),location_category='icu',location_type=rng.choice(['medical_icu','cardiac_icu','surgical_icu'],p=[.5,.2,.3]),hospital_id='H1'))
    hid=str(rng.choice(['H1','H2','H3'],p=[.5,.3,.2]))
    hid_late=str(rng.choice(['H1','H2','H3'])) if rng.random()<.25 else hid       # stitched stay: moves hospital after hour 30
    trach_start=rng.random()<.03                                                   # tracheostomy already present at vent start
    trach_at=None if trach_start else (t0+pd.Timedelta(hours=int(rng.integers(36,hrs-4))) if rng.random()<.10 and hrs>45 else None)
    if rng.random()<.15:                                                           # procedural location shortly before the first qualifying gas
        adt.append(dict(hospitalizations_joined_id=h,in_dttm=t0-pd.Timedelta(hours=10),out_dttm=t0-pd.Timedelta(hours=8),location_category='procedural',location_type=None,hospital_id='H1'))
    days=sorted({t.tz_convert(TZ).normalize() for t in times})
    day_prov={d:int(rng.integers(0,NP)) for d in days}
    handover={d for j,d in enumerate(days) if j>=1 and (3*k+j)%13==0}         # plan 261214 A: R0 (never on a first shift, so it fails the base rule) holds 07:00-08:59 of these later shifts; the shift is cut and a Time 0 gas drawn there (by a Q attending) is moved to the next shift row. Deterministic: no rng draw, the rest of the data is unchanged
    psdays={d for d in days[1:] if rng.random()<plogis(-.4+eff_sbt[day_prov[d]])}      # pressure-support days (a charted trial) with no set tidal volume; the attending's tendency decides how often (the PS/PEEP limits are no longer applied)
    aclow={d for d in days[1:] if d not in psdays and rng.random()<.35}   # low FiO2/PEEP on a volume mode: SBT-eligible but no charted trial
    ps_val={d:(5. if rng.random()<plogis(.3+eff_sbt[day_prov[d]]) else 14.) for d in days}   # low support (SBT-like) vs higher support
    if persistent:                                                                # high FiO2 / PEEP on the hypoxemic days (no trial, no low-support day)
        psdays={d for d in psdays if (d-days[0]).days>=6}; aclow={d for d in aclow if (d-days[0]).days>=6}
    if k%53==0:                                                                   # arrives prone (the first-ever position record is prone), flipped supine 6 h later
        pos.append(dict(hospitalizations_joined_id=h,recorded_dttm=t0,position_category='prone')); pos.append(dict(hospitalizations_joined_id=h,recorded_dttm=t0+pd.Timedelta(hours=6),position_category='not_prone'))
    else:
        pos.append(dict(hospitalizations_joined_id=h,recorded_dttm=t0,position_category='not_prone'))
    for n_t,t in enumerate(times):
        loc=t.tz_convert(TZ); dn=loc.normalize(); allps=(k%31==0 and n_t>=24)   # k%31: on PS all night and day from hour 24 (the non-PS screen rule removes those shifts)
        ps=allps or (dn in psdays and 8<=loc.hour<16); low=(dn in psdays) or (dn in aclow) or allps   # a PS trial in the day shift; volume control at night
        trach_flag=1 if (trach_start or (trach_at is not None and t>=trach_at and rng.random()<.5)) else 0     # sparse flag after the trach: not every row carries it
        resp.append(dict(hospitalizations_joined_id=h,recorded_dttm=t,device_category='IMV',tracheostomy=trach_flag,tidal_volume_set=np.nan if ps else 450.0,tidal_volume_obs=480.0,fio2_set=(4.0 if (k%25==0 and n_t==26) else (.4 if low else .8)),peep_set=5. if low else 8.,
                         mode_category='pressure support/cpap' if ps else 'assist control-volume control',mode_name='ps' if ps else 'ac/vc',pressure_support_set=ps_val[dn] if ps else np.nan))
        hourly.append(dict(hospitalizations_joined_id=h,recorded_date=loc.date(),recorded_hour=loc.hour,device_category=('IMV' if k%7==0 else 'imv'),vent_episode_id='1',vent_episode_duration_hours=float(hrs),location_category=('ICU' if k%7==0 else 'icu'),ibw=60.,hospital_id=hid if n_t<30 else hid_late,fio2_set=.4 if low else .8,peep_set=5. if low else 8.))
        sdn=dn if loc.hour>=7 else dn-pd.Timedelta(days=1)            # 7a-7a: the shifted provider column
        pidx=day_prov.get(sdn,day_prov[days[0]])
        prov.append(dict(hospitalizations_joined_id=h,hospitalization_id=h+'_1',recorded_date=loc.date(),recorded_hour=loc.hour,prov_npi_shifted=('R0' if (sdn in handover and loc.hour in (7,8)) else f'Q{pidx}'),prov_name_shifted='n',prov_spec_shifted='pulm'))
    if rng.random()<.8 and not trach_start and trach_at is None:         # extubated to a nasal cannula within the hour after the last IMV record
        resp.append(dict(hospitalizations_joined_id=h,recorded_dttm=times[-1]+pd.Timedelta(hours=1),device_category='Nasal Cannula',tracheostomy=0,tidal_volume_set=np.nan,tidal_volume_obs=np.nan,fio2_set=.4,peep_set=np.nan,mode_category=None,mode_name=None,pressure_support_set=np.nan))
    for d in days:
        pidx=day_prov[d]
        po2=80. if (d-days[0]).days<(6 if persistent else 3) else 160.     # PF 100 on the first three days (six when persistent; FiO2 .8 days), else PF 200
        gh=15 if rng.random()<.25 else 10             # a quarter of the gases are drawn in the afternoon (short clock to midnight)
        labs.append(dict(hospitalizations_joined_id=h,lab_collect_dttm=d+pd.Timedelta(hours=gh),lab_category='po2_arterial',lab_value_numeric=po2,reference_unit='mmHg'))
        labs.append(dict(hospitalizations_joined_id=h,lab_collect_dttm=d+pd.Timedelta(hours=6),lab_category='ph_arterial',lab_value_numeric=float(rng.normal(7.33,.06)),reference_unit=''))
        labs.append(dict(hospitalizations_joined_id=h,lab_collect_dttm=d+pd.Timedelta(hours=6),lab_category='pco2_arterial',lab_value_numeric=float(rng.normal(45,9)),reference_unit='mmHg'))
        ph_gas=float(np.clip(rng.normal(7.33,.05),7.25,7.42))       # values AT the gas ...
        labs.append(dict(hospitalizations_joined_id=h,lab_collect_dttm=d+pd.Timedelta(hours=gh),lab_category='ph_arterial',lab_value_numeric=ph_gas,reference_unit=''))
        labs.append(dict(hospitalizations_joined_id=h,lab_collect_dttm=d+pd.Timedelta(hours=gh),lab_category='pco2_arterial',lab_value_numeric=float(rng.normal(48,6)),reference_unit='mmHg'))
        labs.append(dict(hospitalizations_joined_id=h,lab_collect_dttm=d+pd.Timedelta(hours=21),lab_category='ph_arterial',lab_value_numeric=ph_gas-0.1-abs(float(rng.normal(0,.04))),reference_unit=''))   # ... and a LOWER one hours later (the daily minimum): the at-gas value must win
        vit.append(dict(hospitalizations_joined_id=h,recorded_dttm=d+pd.Timedelta(hours=gh-0.25),vital_category='spo2',vital_value=float(round(rng.normal(93,2)))))
        for hh in (7,13,19):
            labs.append(dict(hospitalizations_joined_id=h,lab_collect_dttm=d+pd.Timedelta(hours=hh),lab_category='glucose_serum',lab_value_numeric=float(max(30,rng.normal(150+40*eff_glu[pidx],45))),reference_unit='mg/dL'))
        vit.append(dict(hospitalizations_joined_id=h,recorded_dttm=d+pd.Timedelta(hours=9),vital_category='spo2',vital_value=float(rng.normal(94,2))))
        if rng.random()<plogis(.2+eff_sup[pidx]) :
            medi.append(dict(hospitalizations_joined_id=h,admin_dttm=d+pd.Timedelta(hours=int(rng.integers(6,22))),med_category='pantoprazole',med_group='ppi',med_dose='40',mar_action_category='given'))
        if rng.random()<plogis(-1.2+eff_prone[pidx]) and (d-days[0]).days<(6 if persistent else 4):     # proned at 11:00 after the 10:00 gas, supine again 20:00
            if rng.random()<.12:      # proned just after midnight (00:10 next day): a ding under the midnight rule, a credit if the window ran to 06:00
                pos.append(dict(hospitalizations_joined_id=h,recorded_dttm=d+pd.Timedelta(days=1,minutes=10),position_category=('Prone' if k%3==0 else 'prone'))); pos.append(dict(hospitalizations_joined_id=h,recorded_dttm=d+pd.Timedelta(days=1,hours=9),position_category='not_prone'))
            else:
                pos.append(dict(hospitalizations_joined_id=h,recorded_dttm=d+pd.Timedelta(hours=gh+1),position_category='prone')); pos.append(dict(hospitalizations_joined_id=h,recorded_dttm=d+pd.Timedelta(hours=gh+10),position_category='not_prone'))
    vit.append(dict(hospitalizations_joined_id=h,recorded_dttm=t0,vital_category='height_cm',vital_value=float(rng.normal(170,9)))); vit.append(dict(hospitalizations_joined_id=h,recorded_dttm=t0,vital_category='weight_kg',vital_value=float(rng.normal(82,18))))
    micro.append(dict(patient_id=pid,collect_dttm=t0,organism_category='influenza',result_category='not detected'))
    if k%9==0: micro.append(dict(patient_id=pid,collect_dttm=t0-pd.Timedelta(days=3),organism_category='sars_cov_2',result_category='detected'))   # COVID within 14 days
    if k%37==0: cstat.append(dict(patient_id=pid,start_dttm=t0+pd.Timedelta(hours=hrs),code_status_category='AND'))      # comfort care around the extubation
    if k%12==0: medi.append(dict(hospitalizations_joined_id=h,admin_dttm=t0+pd.Timedelta(hours=5),med_category='pantoprazole',med_group='ppi',med_dose=None,mar_action_category='started'))   # 'started' with no dose: never a credit (Nick 11/13)
    if k%10==0: medi.append(dict(hospitalizations_joined_id=h,admin_dttm=t0+pd.Timedelta(hours=3),med_category='pantoprazole',med_group='ppi',med_dose='40',mar_action_category='not_given'))   # a held dose
def w(rows,name): pd.DataFrame(rows).to_parquet(f'{OUT}/{name}.parquet')
w(cstat,'code_status');w(hosp,'hosp');w(resp,'resp');w(hourly,'hourly');w(labs,'labs');w(vit,'vitals');w(prov,'provider');w(pos,'position');w(medi,'medi');w(adt,'adt');w(pat,'patient');w(micro,'micro')
pd.DataFrame([dict(hospitalizations_joined_id='H0001_x',admin_dttm=L('2011-03-02 08:00'),med_category='x',med_group='x',med_dose='0',mar_action_category='given')]).to_parquet(f'{OUT}/medc.parquet')
pd.DataFrame([dict(hospitalization_id='ZZZ_x_1',recorded_dttm=L('2030-01-01 00:00'),mcs_group='ecmo')]).to_parquet(f'{OUT}/ecmo.parquet')
import json
json.dump(dict(prone=eff_prone.tolist(),sup=eff_sup.tolist(),sbt=eff_sbt.tolist(),glucose=eff_glu.tolist()),open(f'{OUT}/truth.json','w'))   # true attending effects Q0..Q9, for the recovery check
print({k:len(v) for k,v in dict(resp=resp,labs=labs,pos=pos,medi=medi).items()})
