"""Independent oracle for prone_day.time0_gate and prone_day.late_onset_entry (plan section 4A, layer L4b). A plain-loop re-implementation of Barker's windows works
from the RAW gases and position records (it recomputes the physiology and the position at the gas itself) and is compared with the production gate on the seeded random
cohorts of test_invariants.py: entry path, criteria-met gas, window end, first qualifying gas, and the late-onset entry gas.
Run: python tests/test_oracle_time0.py (or pytest tests/)."""
import os, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
import numpy as np
import pandas as pd
from ebp import prone_day as pdy
from ebp import prone_shift as pse
from test_invariants import make_cohort, SEEDS, H

HR = pd.Timedelta(hours=1)


def oracle_gate(gases, pos, intub):
    res = {}
    t_int = dict(zip(intub[H], intub['intubation_local']))
    for hid, gv in gases.groupby(H):
        pv = pos[pos[H] == hid].sort_values('pos_dttm')
        recs = list(zip(pv['pos_dttm'], pv['position_category']))
        q = []
        for r in gv.sort_values('abg_dttm').itertuples(index=False):
            hrs = (r.abg_dttm - t_int[hid]) / HR
            if hrs < 0 or not (r.pf_ratio <= 150 and r.fio2_set >= .6 and r.peep_set >= 5):
                continue
            earlier = [c for t, c in recs if t <= r.abg_dttm]
            prone_at = bool(earlier) and earlier[-1] == 'prone'
            q.append((r.abg_dttm, hrs, prone_at))
        if not q:
            continue
        first = q[0][0]
        bin1 = [x for x in q if x[1] < 36]
        bin2 = [x for x in q if 36 <= x[1] <= 72]
        sustained = bool(bin1) and bool(bin2)
        non = None
        for t, hrs, prone_at in q:
            if hrs <= 72 and (prone_at or any(c == 'prone' and t <= tp <= t + 24 * HR for tp, c in recs)):
                non = t
                break
        if sustained:
            path, met = 'sustained', bin2[0][0]
        elif non is not None:
            path, met = 'nonsustained', non
        else:
            path, met = None, None
        wend = max(t_int[hid] + 72 * HR, met + 24 * HR) if met is not None else None
        res[hid] = dict(path=path, met=met, wend=wend, first=first)
    return res


def oracle_late(gases, intub):
    t_int = dict(zip(intub[H], intub['intubation_local']))
    out = {}
    for hid, gv in gases.groupby(H):
        ts = sorted(r.abg_dttm for r in gv.itertuples(index=False)
                    if (r.abg_dttm - t_int[hid]) / HR >= 0 and r.pf_ratio <= 150 and r.fio2_set >= .6 and r.peep_set >= 5)
        for t2 in ts:
            if any(12 * HR <= t2 - t1 <= 48 * HR for t1 in ts if t1 < t2):
                out[hid] = t2
                break
    return out


def _check(seed):
    gases, pos, prov, grid, intub = make_cohort(seed)
    g = pdy.flag_gases(pdy.add_supine_flag(gases, pos), None, start_hour=None, end_hour=None)
    gate = pdy.time0_gate(g, pos, pdy.build_prone_episodes(pos))
    want = oracle_gate(gases, pos, intub)
    got = {r[H]: r for _, r in gate.iterrows()}
    assert set(got) == set(want), (seed, sorted(set(got) ^ set(want))[:5])
    for hid, w in want.items():
        r = got[hid]
        gp = r['entry_path'] if isinstance(r['entry_path'], str) else None
        assert gp == w['path'], (seed, hid, gp, w['path'])
        assert r['first_qualifying_gas_dttm'] == w['first'], (seed, hid)
        if w['path']:
            assert r['criteria_met_dttm'] == w['met'] and r['time0_window_end'] == w['wend'], (seed, hid, r['criteria_met_dttm'], w['met'])
            assert bool(r['prone_cohort_entry'])
        else:
            assert not bool(r['prone_cohort_entry'])
    late = pdy.late_onset_entry(g)
    lw = oracle_late(gases, intub)
    lg = dict(zip(late[H], late['late_entry_dttm']))
    assert lg == lw, (seed, sorted(set(lg.items()) ^ set(lw.items()))[:4])
    paths = [w['path'] for w in want.values()]
    return paths.count('sustained'), paths.count('nonsustained'), paths.count(None), len(lw)


def test_time0_gate_and_late_onset_match_the_naive_oracle_on_seeded_cohorts():
    stats = [_check(s) for s in SEEDS + [101, 202]]
    s, n, none, late = (sum(x[i] for x in stats) for i in range(4))
    assert s > 5 and n > 5 and none > 5 and late > 5, stats          # every branch occurs, or agreement would be vacuous


if __name__ == '__main__':
    fns = [v for k, v in sorted(globals().items()) if k.startswith('test_') and callable(v)]
    for f in fns:
        f()
    print(f'{len(fns)} time0 oracle tests passed')
