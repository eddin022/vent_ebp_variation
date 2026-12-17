"""Invariants on seeded random cohorts pushed through the REAL prone functions (plan section 4A, layer L4). The cases are generated, not hand-built, so each check is a property
that must hold for any input: one Time 0 row per patient, credit implies opportunity, at most one credit per episode, Time 0 and shift rows never overlap, a shift covered by an
earlier episode is not an opportunity, determinism. Run: python tests/test_invariants.py (or pytest tests/). Covers D2, N5, N7, N8 (properties of the rules)."""
import os, sys
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
import numpy as np
import pandas as pd
from ebp import prone_day as pdy
from ebp import prone_shift as pse
from ebp import shift_logic as sl

H = 'hospitalizations_joined_id'
BASE = pd.Timestamp('2020-03-02 00:00')

def make_cohort(seed, n=150):
    rng = np.random.default_rng(seed)
    gases, pos, prov, grid, intub = [], [], [], [], []
    for k in range(n):
        hid = f'H{k:03d}'
        t0 = BASE + pd.Timedelta(hours=int(rng.integers(0, 24)), minutes=int(rng.integers(0, 60)))
        L = int(rng.integers(30, 200))
        imv_start = t0.floor('h')
        hours = pd.date_range(imv_start, periods=L, freq='h')
        intub.append(dict(hospitalizations_joined_id=hid, intubation_local=t0))
        for h in hours:
            shift_no = int((h - pd.Timedelta(hours=7)).normalize().toordinal())
            p = f'P{(shift_no + k) % 6}' if rng.random() > .01 else None
            prov.append(dict(hospitalizations_joined_id=hid, hour_ts=h, provider=p))
            grid.append(dict(hospitalizations_joined_id=hid, hour_ts=h, provider=p, fio2_set=float(rng.choice([.4, .5, .7, .9])), hospital_id='h'))
        # positions: usually a supine record before intubation (10% arrive prone), then random flips
        t = t0 - pd.Timedelta(hours=1)
        cat = 'prone' if rng.random() < .1 else 'not_prone'
        pos.append(dict(hospitalizations_joined_id=hid, pos_dttm=t, position_category=cat))
        while t < t0 + pd.Timedelta(hours=L):
            t = t + pd.Timedelta(minutes=int(rng.integers(10, 40 * 60)))
            cat = 'prone' if cat == 'not_prone' else 'not_prone'
            if rng.random() < .85:
                pos.append(dict(hospitalizations_joined_id=hid, pos_dttm=t, position_category=cat))
        for _ in range(int(rng.integers(0, 14))):
            ts = t0 + pd.Timedelta(minutes=int(rng.integers(-300, L * 60)))
            pf = float(rng.choice([80, 120, 149, 150, 151, 200, 260]))
            fio2 = float(rng.choice([.4, .6, .8, 1.0]))
            gases.append(dict(hospitalizations_joined_id=hid, abg_dttm=ts, pf_ratio=pf, po2_arterial=pf * fio2, fio2_set=fio2, peep_set=float(rng.choice([4, 5, 8, 12])),
                              intubation_local=t0))
    cast = lambda d, cols: pd.DataFrame(d).astype({c: 'datetime64[ns]' for c in cols})
    return (cast(gases, ['abg_dttm', 'intubation_local']), cast(pos, ['pos_dttm']), cast(prov, ['hour_ts']), cast(grid, ['hour_ts']), cast(intub, ['intubation_local']))

def pipeline(seed):
    gases, pos, prov, grid, intub = make_cohort(seed)
    g = pdy.flag_gases(pdy.add_supine_flag(gases, pos), None, start_hour=None, end_hour=None)
    eps_v2 = pse.build_prone_episodes_v2(pos)
    eps_legacy = pdy.build_prone_episodes(pos)
    gate = pdy.time0_gate(g, pos, eps_legacy)
    t0 = pse.time0_rows(gate, intub, eps_v2, prov)
    passed = set(gate.loc[gate['prone_cohort_entry'], H])
    late = pdy.late_onset_entry(g[~g[H].isin(passed)])
    ent0 = t0.merge(intub, on=H)[[H, 'criteria_met_dttm', 'time1_start', 'prone_entry_path', 'intubation_local']].rename(columns={'criteria_met_dttm': 'entry_dttm', 'prone_entry_path': 'entry_path'})
    ent1 = late.merge(intub, on=H).rename(columns={'late_entry_dttm': 'entry_dttm'})
    ent1['time1_start'] = sl.next_shift_start(ent1['entry_dttm'])
    ent1['entry_path'] = 'late_onset'
    entries = pd.concat([ent0, ent1[ent0.columns]], ignore_index=True)
    sh = pse.shift_rows(entries, grid, g, eps_v2)
    return dict(g=g, eps=eps_v2, gate=gate, t0=t0, entries=entries, sh=sh, grid=grid, prov=prov, late=late, passed=passed)

SEEDS = [11, 23, 57]

def test_cohorts_are_nontrivial():
    p = pipeline(SEEDS[0])
    assert len(p['t0']) > 20 and len(p['sh']) > 50 and p['t0']['prone_credit'].any() and not p['t0']['prone_credit'].all()
    assert p['sh']['prone_credit'].any() and (~p['sh']['prone_credit']).any() and len(p['late']) > 0

def test_one_time0_row_per_hospitalization_and_only_for_entries():
    for s in SEEDS:
        p = pipeline(s)
        assert not p['t0'].duplicated(H).any()
        assert set(p['t0'][H]) == p['passed']

def test_credit_implies_opportunity_and_the_inherited_flags_are_supersets():
    for s in SEEDS:
        sh, t0 = pipeline(s)['sh'], pipeline(s)['t0']
        assert (~sh['prone_credit'] | sh['prone_opportunity']).all()
        assert (~sh['prone_opportunity'] | sh['prone_opportunity_inherit']).all() and (~sh['prone_credit'] | sh['prone_credit_inherit']).all()
        assert (~t0['prone_credit'] | t0['prone_opportunity']).all()

def test_shift_rows_are_unique_and_well_formed():
    for s in SEEDS:
        sh = pipeline(s)['sh']
        assert not sh.duplicated([H, 'shift_start']).any()
        assert ((sh['prone_exposure_hours'] >= 0) & (sh['prone_exposure_hours'] <= 25)).all()
        assert (sh['prone_in_state_hours'] >= sh['prone_exposure_hours']).all() and (sh['prone_in_state_hours'] >= sh['prone_inherited_hours']).all()
        assert ((sh['shift_start'].dt.hour == 7)).all()

def test_a_shift_without_a_start_and_under_four_exposure_hours_is_not_an_opportunity():
    for s in SEEDS:
        sh = pipeline(s)['sh']
        assert not (sh['prone_opportunity'] & ~sh['prone_credit'] & (sh['prone_exposure_hours'] < 4)).any()
        assert (sh[~sh['prone_opportunity']]['prone_exposure_hours'] < 4).all()
        assert (sh[~sh['prone_opportunity']]['prone_opportunity_inherit']).all()           # the row exists only for the inherited-credit sensitivity

def test_time0_and_shift_rows_never_overlap_in_time():
    for s in SEEDS:
        p = pipeline(s)
        t1 = p['entries'].set_index(H)['time1_start']
        w = p['t0'].set_index(H)['time0_window_end']
        sh = p['sh']
        assert (sh['shift_start'] >= sh[H].map(t1)).all()
        both = [h for h in p['t0'][H] if h in set(sh[H])]
        for h in both:
            assert t1[h] >= w[h]
            assert sh[sh[H] == h]['shift_start'].min() >= w[h] - pd.Timedelta(hours=24)

def test_at_most_one_credit_per_episode_and_the_credited_provider_is_the_one_at_the_start_hour():
    for s in SEEDS:
        p = pipeline(s)
        sh, eps, prov = p['sh'], p['eps'], p['prov']
        lk = prov.drop_duplicates([H, 'hour_ts']).set_index([H, 'hour_ts'])['provider']
        starts = eps[~eps['arrived_prone']]
        for hid, v in sh[sh['prone_credit']].groupby(H):
            e = starts[starts[H] == hid]
            assert len(v) <= len(e)
            for r in v.itertuples():
                in_shift = e[(e['episode_start'] >= r.shift_start) & (e['episode_start'] < r.shift_start + pd.Timedelta(hours=25))]
                assert len(in_shift) >= 1
                ok = [lk.get((hid, s0.floor('h')), np.nan) for s0 in in_shift['episode_start']]
                assert r.provider in ok or (pd.isna(r.provider) and any(pd.isna(x) for x in ok))

def test_a_time0_row_credited_to_another_attending_names_a_different_attending():
    for s in SEEDS:
        t0 = pipeline(s)['t0']
        o = t0[t0['prone_credited_to_other']]
        assert (o['provider'] != o['attending_a1']).all() and o['prone_credit'].all()
        assert (~t0[~t0['prone_credit']]['prone_credited_to_other']).all()

def test_the_late_onset_entry_is_never_a_time0_patient_and_has_a_qualifying_pair():
    for s in SEEDS:
        p = pipeline(s)
        assert not set(p['late'][H]) & p['passed']
        g = p['g']
        for r in p['late'].itertuples():
            gg = g[(g[H] == r.hospitalizations_joined_id) & g['meets_physiology'] & (g['hours_since_intubation'] >= 0)]
            assert ((gg['abg_dttm'] >= r.late_entry_dttm - pd.Timedelta(hours=48)) & (gg['abg_dttm'] <= r.late_entry_dttm - pd.Timedelta(hours=12))).any()

def test_the_pipeline_is_deterministic():
    a, b = pipeline(SEEDS[0]), pipeline(SEEDS[0])
    pd.testing.assert_frame_equal(a['sh'].reset_index(drop=True), b['sh'].reset_index(drop=True))
    pd.testing.assert_frame_equal(a['t0'].reset_index(drop=True), b['t0'].reset_index(drop=True))

def test_gate_rows_have_consistent_times():
    for s in SEEDS:
        gate = pipeline(s)['gate']
        e = gate[gate['prone_cohort_entry']]
        assert (e['criteria_met_dttm'] >= e['first_qualifying_gas_dttm']).all()
        assert (e['time0_window_end'] >= e['criteria_met_dttm'] + pd.Timedelta(hours=24)).all()
        assert (e['entry_path'].isin(['sustained', 'nonsustained'])).all()

if __name__ == '__main__':
    fns = [v for k, v in sorted(globals().items()) if k.startswith('test_') and callable(v)]
    for f in fns:
        f()
    print(f'{len(fns)} invariant tests passed')
