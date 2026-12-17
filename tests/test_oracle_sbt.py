"""Independent oracle for shift_models.sbt_shifts (plan section 4A, layer L4b). A naive re-implementation of Nick's two-window rule (minute-by-minute coverage of the
screen window instead of interval arithmetic, plain loops, no numpy time algebra) is compared with the production function on seeded random cohorts: irregular
records, random modes / PEEP / FiO2, sparse pH and SpO2, random paralytic runs, random extubations (some excluded for comfort care). Compares which shifts get a
row, sbt_e1 / sbt_s2, the trial flags and sbt_performed. Run: python tests/test_oracle_sbt.py (or pytest tests/)."""
import os, sys
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
import numpy as np
import pandas as pd
from ebp import shift_models as sm

H = 'hospitalizations_joined_id'
MIN = pd.Timedelta(minutes=1)
HR = pd.Timedelta(hours=1)


def make(seed, n=120):
    rng = np.random.default_rng(seed)
    resp, intub, para, ph, sp, ext, shifts = [], [], [], [], [], [], []
    for k in range(n):
        hid = f'H{k:03d}'
        t0 = pd.Timestamp('2020-06-01 00:00') + pd.Timedelta(hours=int(rng.integers(0, 30)), minutes=int(rng.integers(0, 60)))
        L = int(rng.integers(26, 130))
        intub.append({H: hid, 'intubation_local': t0})
        t = t0
        while t < t0 + pd.Timedelta(hours=L):
            if rng.random() < .9:                                     # 10% of the scheduled hourly records are missing -> gaps
                mode = rng.choice(['ac/vc', 'pressure support/cpap', 'simv', 'pressure control'], p=[.35, .3, .15, .2])
                name = 't-piece' if rng.random() < .04 else str(mode)
                resp.append({H: hid, 'ts': t, 'mode_category': mode, 'mode_name': name, 'pressure_support_set': float(rng.choice([5, 8, 12, np.nan])),
                             'peep_set': float(rng.choice([5, 8, 10, 12, np.nan], p=[.35, .25, .15, .15, .1])), 'fio2_set': float(rng.choice([.3, .4, .5, .6, np.nan], p=[.2, .3, .2, .2, .1]))})
            t = t + pd.Timedelta(minutes=int(rng.choice([30, 60, 60, 60, 90, 180, 300])))
        for _ in range(int(rng.integers(0, 6))):
            ph.append({H: hid, 'ts': t0 + pd.Timedelta(minutes=int(rng.integers(0, L * 60))), 'value': float(rng.choice([7.1, 7.19, 7.2, 7.3, 7.4]))})
            sp.append({H: hid, 'ts': t0 + pd.Timedelta(minutes=int(rng.integers(0, L * 60))), 'value': float(rng.choice([80, 87, 88, 94, 99]))})
        for _ in range(int(rng.integers(0, 4))):
            ts = t0 + pd.Timedelta(minutes=int(rng.integers(0, L * 60)))
            para.append({H: hid, 'ts': ts, 'dose': float(rng.choice([0, 0, 1, 2]))})
        if rng.random() < .35:
            ext.append({H: hid, 'extubation_time': t0 + pd.Timedelta(minutes=int(rng.integers(24 * 60, L * 60))), 'excluded': bool(rng.random() < .25)})
        d0 = (t0 - pd.Timedelta(hours=7)).normalize()
        for d in pd.date_range(d0, (t0 + pd.Timedelta(hours=L)).normalize(), freq='D'):
            shifts.append({H: hid, 'date': d})
    mk = lambda rows, cols: pd.DataFrame(rows).astype({c: 'datetime64[ns]' for c in cols})
    return (pd.DataFrame(shifts), mk(resp, ['ts']), mk(intub, ['intubation_local']), mk(para, ['ts']), mk(ph, ['ts']), mk(sp, ['ts']),
            mk(ext, ['extubation_time']) if ext else None)


def oracle(shifts, resp, intub, para, ph, sp, ext, cap_h=4, start_hour=7, non_ps_minutes=60):
    out, removed = {}, []
    tint = dict(zip(intub[H], intub['intubation_local']))
    extd = {r[H]: (r['extubation_time'], r['excluded']) for _, r in ext.iterrows()} if ext is not None else {}
    for hid, dts in shifts.groupby(H)['date']:
        recs = resp[resp[H] == hid].sort_values('ts').reset_index(drop=True)
        if recs.empty:
            continue
        cap = pd.Timedelta(hours=cap_h)
        holds = []                                                    # (start, end) of each record's hold
        for i in range(len(recs)):
            e = recs['ts'][i] if i == len(recs) - 1 else min(recs['ts'][i + 1], recs['ts'][i] + cap)
            holds.append((recs['ts'][i], e))
        pe = para[para[H] == hid].sort_values('ts').reset_index(drop=True) if para is not None and len(para) else pd.DataFrame(columns=['ts', 'dose'])
        runs = []
        for i in range(len(pe)):
            e = pe['ts'][i] + pd.Timedelta(hours=4)
            if i + 1 < len(pe):
                e = min(e, pe['ts'][i + 1])
            if pe['dose'][i] > 0:
                runs.append((pe['ts'][i], e))

        def latest(tab, t):
            x = tab[(tab[H] == hid) & (tab['ts'] <= t)].sort_values('ts')
            return (x['value'].iloc[-1], x['ts'].iloc[-1]) if len(x) else (None, None)

        def screen_ok(i, t):
            if not (np.isnan(recs['peep_set'][i]) or recs['peep_set'][i] < 10):
                return False
            if not (np.isnan(recs['fio2_set'][i]) or recs['fio2_set'][i] < .5):
                return False
            for tab, mn in ((ph, 7.2), (sp, 88)):
                v, tv = latest(tab, t)
                if v is not None and (t - tv) <= pd.Timedelta(hours=6) and v < mn:
                    return False
            return True

        def para_blocks(r):
            return any(s < r and e > r - pd.Timedelta(hours=2) for s, e in runs)

        def trial_flag(i):
            mc, mn = str(recs['mode_category'][i]).lower(), str(recs['mode_name'][i]).lower()
            return ('pressure support' in mc) or ('cpap' in mc) or ('t-piece' in mn) or ('t piece' in mn) or ('tpiece' in mn)

        et, ex_excl = extd.get(hid, (None, False))
        for d in sorted(set(dts)):
            S = pd.Timestamp(d) + pd.Timedelta(hours=start_hour)
            w0, c1, c2 = S - 6 * HR, S + 6 * HR, S + 12 * HR
            if et is not None and ex_excl and S <= et < S + 24 * HR:
                continue
            # screen 1: every minute of [w0, S) covered by some record's hold; on IMV at S
            covered = True
            m = w0
            while m < S:
                if not any(a <= m < b for a, b in holds):
                    covered = False
                    break
                m += MIN
            on_at_S = any((a <= S < b) or a == S for a, b in holds)
            jj = [i for i in range(len(recs)) if recs['ts'][i] <= S]
            e1 = False
            if jj and on_at_S and (S - tint[hid]) >= pd.Timedelta(hours=24) and covered and not any(s < S and e > w0 for s, e in runs):
                e1 = screen_ok(jj[-1], S)
            s2 = any(S <= recs['ts'][i] < c1 and (recs['ts'][i] - tint[hid]) >= pd.Timedelta(hours=24)
                     and not any(s <= recs['ts'][i] < e for s, e in runs) and screen_ok(i, recs['ts'][i]) for i in range(len(recs)))
            t1 = any(S <= recs['ts'][i] < c1 and trial_flag(i) and not para_blocks(recs['ts'][i]) for i in range(len(recs)))
            t2 = any(c1 <= recs['ts'][i] < c2 and trial_flag(i) and not para_blocks(recs['ts'][i]) for i in range(len(recs)))
            if et is not None and not ex_excl:
                t1 = t1 or (S <= et < c1)
                t2 = t2 or (c1 <= et < c2)
            # non-PS rule: at least 60 minutes of [w0, S) held by a record whose mode is not PS/CPAP (a T-piece name counts as non-PS)
            non_ps_min = 0
            m = w0
            while m < S:
                k = [i for i, (a, b) in enumerate(holds) if a <= m < b]
                if k:
                    mc, mn = str(recs['mode_category'][k[-1]]).lower(), str(recs['mode_name'][k[-1]]).lower()
                    ps = ('pressure support' in mc) or ('cpap' in mc)
                    tp = ('t-piece' in mn) or ('t piece' in mn) or ('tpiece' in mn)
                    non_ps_min += int((not ps) or tp)
                m += MIN
            if ((e1 and t1) or s2) and non_ps_min < non_ps_minutes:
                removed.append((hid, pd.Timestamp(d)))
                continue
            if (e1 and t1) or s2:
                out[(hid, pd.Timestamp(d))] = dict(e1=e1, s2=s2, t1=t1, t2=t2, performed=bool(t1 or t2))
    return out, removed


def _check(seed, non_ps_hours=1):
    shifts, resp, intub, para, ph, sp, ext = make(seed)
    got = sm.sbt_shifts(shifts, resp, intub, paralytic=para, ph=ph, spo2=sp, extubation=ext, screen_min_non_ps_hours=non_ps_hours)
    want, removed = oracle(shifts, resp, intub, para, ph, sp, ext, non_ps_minutes=int(non_ps_hours * 60))
    assert got.attrs['non_ps_rule']['shifts_removed'] == len(removed), (seed, got.attrs['non_ps_rule'], len(removed))
    if non_ps_hours:
        assert removed, f'seed {seed}: the non-PS rule removed nothing, so the comparison does not exercise it'
    g = {(r[H], pd.Timestamp(r['date'])): r for _, r in got.iterrows()}
    only_g, only_w = sorted(set(g) - set(want)), sorted(set(want) - set(g))
    assert not only_g and not only_w, (seed, only_g[:3], only_w[:3])
    for k, w in want.items():
        r = g[k]
        assert (bool(r['sbt_e1']), bool(r['sbt_s2']), bool(r['sbt_t1_without_limits']), bool(r['sbt_t2_without_limits']), bool(r['sbt_performed'])) == \
               (w['e1'], w['s2'], w['t1'], w['t2'], w['performed']), (seed, k, dict(r), w)
    return len(want), sum(w['performed'] for w in want.values()), sum(w['e1'] for w in want.values()), sum(w['s2'] for w in want.values())


def test_sbt_shifts_match_the_naive_oracle_on_seeded_cohorts():
    stats = [_check(s) for s in (5, 17, 41)]
    rows, performed, e1, s2 = (sum(x[i] for x in stats) for i in range(4))
    # both outcomes and both screens must occur, or agreement would be vacuous
    assert rows > 40 and 5 < performed < rows and e1 > 5 and s2 > 5, stats


def test_with_the_non_ps_rule_off_the_oracle_still_agrees():
    for s in (5, 17):
        _check(s, non_ps_hours=0)


def test_the_oracle_is_sensitive_to_a_changed_rule():
    shifts, resp, intub, para, ph, sp, ext = make(5)
    base = oracle(shifts, resp, intub, para, ph, sp, ext)[0]
    assert base != oracle(shifts, resp, intub, para, ph, sp, ext, cap_h=2)[0]
    assert base != oracle(shifts, resp, intub, para, ph, sp, ext, non_ps_minutes=0)[0]


if __name__ == '__main__':
    fns = [v for k, v in sorted(globals().items()) if k.startswith('test_') and callable(v)]
    for f in fns:
        f()
    print(f'{len(fns)} sbt oracle tests passed')
