"""Independent oracle for prone_shift.shift_rows (plan section 4A, layer L4b). A deliberately naive hour-by-hour re-implementation of the written shift rules
(plain Python loops, no numpy vectorisation, no groupby) is compared with the production function on the seeded random cohorts of test_invariants.py. It catches
vectorisation / indexing / ordering slips that hand-built cases and invariants cannot. It re-derives the state, the prone and inherited hours, the starts, the
opportunity and credit flags, the exposure counts and the attributed provider; the episode builder and the gas flags are shared (each has its own tests).
Run: python tests/test_oracle_shift_rows.py (or pytest tests/)."""
import os, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
import numpy as np
import pandas as pd
from ebp import prone_shift as pse
from ebp import shift_logic as sl
from test_invariants import pipeline, SEEDS, H

HR = pd.Timedelta(hours=1)
FAR = pd.Timestamp('1900-01-01')


def oracle_rows(entries, grid, g, eps, min_expo=4, inherit_min=4):
    out = []
    for en in entries.itertuples(index=False):
        hid = getattr(en, H)
        gr = grid[(grid[H] == hid) & (grid['hour_ts'] >= en.time1_start)].sort_values('hour_ts')
        if gr.empty:
            continue
        ep = eps[eps[H] == hid]
        gg = g[(g[H] == hid) & (g['abg_dttm'] >= en.entry_dttm)].sort_values('abg_dttm', kind='stable')
        hours = gr['hour_ts'].tolist()
        info = []                                                        # per hour: shift, in_state, prone, inherited
        for h in hours:
            state = True
            for r in gg.itertuples(index=False):
                effective = r.abg_dttm.floor('h') + HR                  # a gas acts from the next whole hour
                if effective > h:
                    continue
                if r.meets_physiology:
                    state = True
                elif r.supine and r.pf_ratio > 150:
                    state = False
            shift = sl.shift_start(h)
            prone = inh = False
            for e in ep.itertuples(index=False):
                s = FAR if e.arrived_prone else e.episode_start
                if s < h + HR and e.episode_end > h:
                    prone = True
                    if s < shift:
                        inh = True
            info.append((shift, state, prone, inh))
        # starts: first non-arrived episode start per shift whose start hour is a grid hour with the state ON
        starts = {}
        for e in ep.sort_values('episode_start').itertuples(index=False):
            if e.arrived_prone:
                continue
            fh = e.episode_start.floor('h')
            if fh in hours:
                i = hours.index(fh)
                if info[i][1] and info[i][0] not in starts:
                    starts[info[i][0]] = (e.episode_start, gr['provider'].iloc[i])
        for shift in sorted({x[0] for x in info}):
            idx = [i for i, x in enumerate(info) if x[0] == shift]
            ins = [i for i in idx if info[i][1]]
            if not ins:
                continue
            expo = [i for i in ins if not info[i][2]]
            inhs = [i for i in ins if info[i][3]]
            credit = shift in starts
            opp = credit or len(expo) >= min_expo
            opp_i = opp or len(inhs) >= inherit_min
            if not opp_i:
                continue
            if credit:
                who = starts[shift][1]
            elif len(expo) >= min_expo:
                who = gr['provider'].iloc[expo[0]]
            else:
                who = gr['provider'].iloc[inhs[0]]
            out.append(dict(hid=hid, shift=shift, who=who, opp=opp, credit=credit, opp_i=opp_i, credit_i=credit or len(inhs) >= inherit_min,
                            expo=len(expo), inh=len(inhs), instate=len(ins)))
    return pd.DataFrame(out)


def _compare(seed):
    r = pipeline(seed)
    got = r['sh'].copy()
    want = oracle_rows(r['entries'], r['grid'], r['g'], r['eps'])
    assert len(got) > 20 and len(want) > 20, (seed, len(got), len(want))
    got = got.rename(columns={H: 'hid', 'shift_start': 'shift'}).sort_values(['hid', 'shift']).reset_index(drop=True)
    want = want.sort_values(['hid', 'shift']).reset_index(drop=True)
    assert len(got) == len(want), (seed, len(got), len(want))
    assert (got['hid'].tolist() == want['hid'].tolist()) and (got['shift'].tolist() == want['shift'].tolist()), seed
    for a, b in [('prone_opportunity', 'opp'), ('prone_credit', 'credit'), ('prone_opportunity_inherit', 'opp_i'), ('prone_credit_inherit', 'credit_i'),
                 ('prone_exposure_hours', 'expo'), ('prone_inherited_hours', 'inh'), ('prone_in_state_hours', 'instate')]:
        assert got[a].tolist() == want[b].tolist(), (seed, a)
    gp, wp = got['provider'].fillna('NA').tolist(), want['who'].fillna('NA').tolist()
    assert gp == wp, (seed, [(i, x, y) for i, (x, y) in enumerate(zip(gp, wp)) if x != y][:5])
    return len(got), int(got['prone_credit'].sum()), int((~got['prone_credit'] & got['prone_opportunity']).sum())


def test_shift_rows_match_the_naive_hour_by_hour_oracle_on_seeded_cohorts():
    stats = [_compare(s) for s in SEEDS]
    # the cohorts must exercise both outcomes, or agreement would be vacuous
    assert all(n > 20 for n, _, _ in stats) and sum(c for _, c, _ in stats) > 5 and sum(d for _, _, d in stats) > 5, stats


def test_the_oracle_is_sensitive_to_a_changed_rule():
    """Guard against a vacuous oracle: changing the exposure minimum in the oracle only must produce a disagreement."""
    r = pipeline(SEEDS[0])
    base = oracle_rows(r['entries'], r['grid'], r['g'], r['eps'])
    alt = oracle_rows(r['entries'], r['grid'], r['g'], r['eps'], min_expo=6)
    assert len(base) != len(alt) or base['opp'].tolist() != alt['opp'].tolist()


if __name__ == '__main__':
    fns = [v for k, v in sorted(globals().items()) if k.startswith('test_') and callable(v)]
    for f in fns:
        f()
    print(f'{len(fns)} shift-row oracle tests passed')
