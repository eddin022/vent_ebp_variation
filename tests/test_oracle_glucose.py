"""Independent oracle for the glucose SQL views (plan section 4A, layer L4b). The notebook's own SQL ('Hypoglycemia' and 'Hyperglycemia' cells) is executed on seeded
random cases (random ventilated hours with gaps, random readings including invalid values, a DST crossing, America/Chicago) and compared with a naive minute-by-minute
re-implementation: each valid reading (0 < value <= 2000) holds until the next valid reading but at most 6 h; only ventilated minutes count; TWA = mean over covered
minutes, keyed on the shift (07:00 start) of the ventilated hour; n readings = valid readings charted in a ventilated hour of the shift; hypoglycemia = such a reading <= 50.
Run: python tests/test_oracle_glucose.py (or pytest tests/)."""
import os, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import numpy as np
import pandas as pd
from test_glucose_view import run, L, ds, TZ

SH = pd.Timedelta(hours=7)

def make(seed, n=40):
    rng = np.random.default_rng(seed)
    cases = {}
    for k in range(n):
        lo = pd.Timestamp('2020-03-07 00:00') + pd.Timedelta(hours=int(rng.integers(0, 24)))      # the US DST change is 2020-03-08 02:00
        hi = lo + pd.Timedelta(hours=int(rng.integers(6, 50)))
        gap = lambda t: pd.Timestamp('2020-03-08 02:00') <= t < pd.Timestamp('2020-03-08 03:00')       # nonexistent local times
        skip = [str(t) for t in pd.date_range(lo, hi, freq='h') if rng.random() < .08 or gap(t)]
        rd = []
        for _ in range(int(rng.integers(1, 10))):
            t = lo + pd.Timedelta(minutes=int(rng.integers(-300, int((hi - lo) / pd.Timedelta(minutes=1)) + 120)))
            t = t + pd.Timedelta(hours=1) if gap(t) else t
            rd.append((str(t), float(rng.choice([0, 30, 50, 51, 90, 150, 180, 181, 250, 400, 2000, 2500]))))
        cases[f'c{k:02d}'] = dict(vent=(str(lo), str(hi)), skip=skip, readings=rd)
    return cases

def oracle(c):
    vent = [t for t in pd.date_range(*map(pd.Timestamp, c['vent']), freq='h') if t not in [pd.Timestamp(x) for x in c['skip']]]
    rs = sorted((L(t), v) for t, v in c['readings'] if 0 < v <= 2000)
    ventset = set(vent)
    out = {}
    for h in vent:
        shift = ds((h - SH).normalize()) if True else None
        d = out.setdefault(shift, dict(sum=0., minutes=0, n=0, low=False))
        start = L(h)
        for m in range(60):
            t = start + pd.Timedelta(minutes=m)
            cur = [(tr, v) for tr, v in rs if tr <= t]
            if cur and t < cur[-1][0] + pd.Timedelta(hours=6):
                d['sum'] += cur[-1][1]; d['minutes'] += 1
        for tr, v in rs:
            if tr.tz_convert(TZ).tz_localize(None).floor('h') == h:
                d['n'] += 1
                d['low'] |= v <= 50
    return out

def test_glucose_views_match_the_naive_oracle_on_seeded_cases():
    cases = make(7)
    con, _ = run(cases)
    seen_hyper = seen_non = seen_low = 0
    for name, c in cases.items():
        want = oracle(c)
        hv = con.sql(f"SELECT * FROM hyperglycemia WHERE hospitalizations_joined_id = '{name}'").df()
        lv = con.sql(f"SELECT * FROM hypoglycemia WHERE hospitalizations_joined_id = '{name}'").df()
        got_h = {ds(r['date']): r for _, r in hv.iterrows()}
        for sh, w in want.items():
            if w['minutes'] > 0:
                assert sh in got_h, (name, sh, 'missing hyperglycemia row')
                r = got_h[sh]
                twa = w['sum'] / w['minutes']
                assert abs(r['glucose_twa'] - twa) < 1e-6 and abs(r['glucose_covered_hours'] - w['minutes'] / 60) < 1e-6, (name, sh, r['glucose_twa'], twa)
                assert bool(r['hyperglycemia']) == (twa > 180), (name, sh)
                assert int(r['glucose_n_readings']) == w['n'], (name, sh, r['glucose_n_readings'], w['n'])
                seen_hyper += twa > 180; seen_non += twa <= 180
        got_l = {ds(r['date']): r for _, r in lv.iterrows()}
        for sh, w in want.items():
            if w['low']:
                assert sh in got_l and bool(got_l[sh]['hypoglycemia']), (name, sh, 'missed hypoglycemia')
                seen_low += 1
        for sh, r in got_l.items():
            if bool(r['hypoglycemia']):
                assert want.get(sh, {}).get('low'), (name, sh, 'spurious hypoglycemia')
    assert seen_hyper > 5 and seen_non > 5 and seen_low > 3, (seen_hyper, seen_non, seen_low)      # both outcomes occur: not vacuous

if __name__ == '__main__':
    fns = [v for k, v in sorted(globals().items()) if k.startswith('test_') and callable(v)]
    for f in fns:
        f()
    print(f'{len(fns)} glucose oracle tests passed')
