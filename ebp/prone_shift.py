"""Prone positioning on shifts: Time 0 rows plus shift-by-shift opportunity rows (plans/261110_plan.md, Phase 4).

Pure pandas/numpy, no DuckDB, so every rule is unit-tested on hand-built cases (tests/test_prone_shifts.py). All times are naive local.

Two kinds of row, one per credit decision:
  Time 0  (time0_rows): one row per patient who passes the Barker gate (prone_day.time0_gate). The attending is the one whose hour holds the
          gas where the criteria are met (N7, Nick 11/11). Credit if the patient is proned anywhere in [intubation, window_end]; the credit goes
          to the attending at the first prone start (a different attending from the first one gets the row and the credit, A1 is not dinged).
  Shifts  (shift_rows): from Time 1 (the first 07:00 at or after the Time 0 window end, or after the late-onset entry gas) every 7a-7a shift in
          which the patient 'should be proned'. State: ON at entry, OFF the hour after a SUPINE gas with PF > 150, ON again the hour after any
          gas meeting the physiology. A prone start while the state is ON is an opportunity AND a credit (to the provider at the start hour); a
          shift without a start is an opportunity (a ding) only with >= 4 h of in-state, supine time. Hours covered by an episode that started in
          an earlier shift are 'inherited': never an opportunity in the primary analysis (sensitivity: >= 4 inherited in-state hours = credited).
          Sensitivities on the state (Nick 11/13): state_timeout_hours (48) also turns the state OFF when that many hours pass with no gas meeting
          the physiology (the clock starts at entry and restarts at each such gas, which also turns the state back ON); off_on_low_fio2 also ends
          it at the first supine hour with FiO2 < 0.6. Both can only turn the state off earlier, so their rows are a subset of the primary's
          (variant_columns puts them on the primary rows).
"""
import numpy as np
import pandas as pd

from ebp.shift_logic import HOSP, shift_start, shift_date, next_shift_start

HOUR = pd.Timedelta(hours=1)
FAR_PAST = pd.Timestamp('1900-01-01')


# ----------------------------------------------------------------------------------------------------------------
# Position episodes
# ----------------------------------------------------------------------------------------------------------------
def build_prone_episodes_v2(pos, merge_gap_hours=1.0, hold_cap_hours=24.0):
    """One row per prone episode: HOSP, episode_start, episode_end, arrived_prone.
    An episode starts at the first prone record after a not_prone record (or the first record). It ends at the next not_prone record, but never
    later than hold_cap_hours after the LAST prone record (stale charting expires); two prone records more than the cap apart are separate
    episodes. A supine stretch shorter than merge_gap_hours (strictly) between two episodes merges them (N9); merge_gap_hours=0 restores the
    11/03 rule (any not_prone record splits). arrived_prone marks the first episode of a hospitalization whose FIRST-EVER record is prone."""
    cap, gap = pd.Timedelta(hours=hold_cap_hours), pd.Timedelta(hours=merge_gap_hours)
    rows = []
    pos = pos.sort_values([HOSP, 'pos_dttm', 'position_category'])
    for hid, v in pos.groupby(HOSP, sort=False):
        times, cats = v['pos_dttm'].tolist(), v['position_category'].tolist()
        eps, cur = [], None                                    # cur = [start, last prone record]
        for tm, c in zip(times, cats):
            if c == 'prone':
                if cur is not None and tm - cur[1] > cap:
                    eps.append([cur[0], cur[1] + cap]); cur = None
                if cur is None:
                    cur = [tm, tm]
                else:
                    cur[1] = tm
            elif cur is not None:
                eps.append([cur[0], min(tm, cur[1] + cap)]); cur = None
        if cur is not None:
            eps.append([cur[0], cur[1] + cap])
        merged = []
        for s, e in eps:
            if merged and (s - merged[-1][1]) < gap:
                merged[-1][1] = max(merged[-1][1], e)
            else:
                merged.append([s, e])
        first_prone = bool(cats) and cats[0] == 'prone'
        rows += [(hid, s, e, first_prone and n == 0) for n, (s, e) in enumerate(merged)]
    return pd.DataFrame(rows, columns=[HOSP, 'episode_start', 'episode_end', 'arrived_prone'])


# ----------------------------------------------------------------------------------------------------------------
# Time 0 rows
# ----------------------------------------------------------------------------------------------------------------
TIME0_ROW_COLUMNS = [HOSP, 'date', 'shift_start', 'provider', 'attending_a1', 'prone_credited_to_other', 'prone_phase', 'prone_entry_path',
                     'prone_opportunity', 'prone_credit', 'prone_arrived_prone', 'prone_hours_since_intubation', 'first_gas_dttm',
                     'criteria_met_dttm', 'time0_window_end', 'time1_start', 'first_prone_start', 'prone_carried_prone', 'prone_proned_before_criteria']


def _provider_lookup(provider_by_hour):
    s = provider_by_hour.drop_duplicates([HOSP, 'hour_ts'], keep='last').set_index([HOSP, 'hour_ts'])['provider']
    return s


def time0_rows(gate, intubation, episodes, provider_by_hour, start_hour=None):
    """One Time 0 row per hospitalization that passed the gate (gate = prone_day.time0_gate output; only rows with prone_cohort_entry are used).
    intubation: HOSP, intubation_local. episodes: build_prone_episodes_v2 output. provider_by_hour: HOSP, hour_ts, provider (the shifted provider
    for each local hour).
      attending_a1 = provider at the hour of the criteria-met gas; the row's date / shift_start are the shift of that gas.
      proned in the window = an episode overlaps [intubation, time0_window_end] (a patient already prone at intubation counts).
      credit attending = A1 if nobody proned, if the patient was already prone at intubation, if the first episode is an 'arrived prone' one
      (Q3), if the first prone start is by A1, or if the provider at the first start is unknown; otherwise the provider at the hour of the first
      prone start (a different attending), who then owns the row and the credit and A1 is not dinged (N7).
      first_prone_start = start of that first episode (NaT when not proned); prone_carried_prone = the episode started before intubation;
      prone_proned_before_criteria = credited AND the first episode started before the criteria-met gas (Nick 11/24 asked for the count)."""
    gt = gate[gate['prone_cohort_entry'].astype(bool)].merge(intubation[[HOSP, 'intubation_local']], on=HOSP, how='left')
    if gt.empty:
        return pd.DataFrame(columns=TIME0_ROW_COLUMNS)
    prov = _provider_lookup(provider_by_hour)
    eps = {k: v for k, v in episodes.groupby(HOSP)}
    out = []
    for r in gt.itertuples(index=False):
        hid, met, wend, intub = r.hospitalizations_joined_id, r.criteria_met_dttm, r.time0_window_end, r.intubation_local
        a1 = prov.get((hid, met.floor('h')), np.nan)
        credit, who, arrived, other, carried, first_start = False, a1, False, False, False, pd.NaT
        e = eps.get(hid)
        if e is not None:
            hit = e[(e['episode_start'] <= wend) & (e['episode_end'] > intub)].sort_values('episode_start')
            if len(hit):
                f = hit.iloc[0]
                credit = True
                first_start = f['episode_start']
                arrived = bool(f['arrived_prone'])
                carried = bool(f['episode_start'] < intub)
                if not arrived and not carried:
                    p = prov.get((hid, f['episode_start'].floor('h')), np.nan)
                    if pd.notna(p) and p != a1:
                        who, other = p, True
        out.append(dict(hospitalizations_joined_id=hid, date=shift_date(met, start_hour), shift_start=shift_start(met, start_hour), provider=who,
                        attending_a1=a1, prone_credited_to_other=other, prone_phase='time0', prone_entry_path=r.entry_path,
                        prone_opportunity=True, prone_credit=credit, prone_arrived_prone=arrived,
                        prone_hours_since_intubation=r.criteria_met_hours, first_gas_dttm=r.first_qualifying_gas_dttm,
                        criteria_met_dttm=met, time0_window_end=wend, time1_start=next_shift_start(wend, start_hour),
                        first_prone_start=first_start, prone_carried_prone=carried,
                        prone_proned_before_criteria=bool(credit and pd.notna(first_start) and first_start < met)))
    return pd.DataFrame(out)[TIME0_ROW_COLUMNS]


# ----------------------------------------------------------------------------------------------------------------
# Shift rows
# ----------------------------------------------------------------------------------------------------------------
SHIFT_ROW_COLUMNS = [HOSP, 'date', 'shift_start', 'provider', 'prone_phase', 'prone_entry_path', 'prone_opportunity', 'prone_credit',
                     'prone_opportunity_inherit', 'prone_credit_inherit', 'prone_exposure_hours', 'prone_inherited_hours', 'prone_in_state_hours',
                     'prone_hours_since_intubation', 'first_gas_dttm', 'anchor_fio2', 'anchor_hospital_id']


def gas_events(gases, entry_dttm):
    """State events for one hospitalization, from gases at or after entry: (event hour, True=ON / False=OFF). A gas changes the state from the
    NEXT whole hour after its draw hour (Q6). Meeting the physiology turns it ON; a SUPINE gas with PF > 150 turns it OFF. gases need
    abg_dttm, meets_physiology, supine, pf_ratio."""
    g = gases[gases['abg_dttm'] >= entry_dttm].sort_values('abg_dttm')
    on = g['meets_physiology'].to_numpy(dtype=bool)
    off = (g['supine'].to_numpy(dtype=bool) & (g['pf_ratio'].to_numpy(dtype=float) > 150)) & ~on
    keep = on | off
    return list(zip((g['abg_dttm'][keep].dt.floor('h') + HOUR).tolist(), on[keep].tolist()))


def shift_rows(entries, grid, gases, episodes, min_exposure_hours=4, off_on_low_fio2=False, start_hour=None, inherit_min_hours=4,
               state_timeout_hours=None):
    """Shift-phase rows (see the module docstring).
    entries: HOSP, entry_dttm (state ON from here), time1_start, entry_path, intubation_local (optional).
    grid:    HOSP, hour_ts, provider, fio2_set (+ hospital_id optional): one row per IMV hour of vent episode 1 BEFORE any ECMO / tracheostomy.
    gases:   HOSP, abg_dttm, meets_physiology, supine, pf_ratio (all gases in episode 1).  episodes: build_prone_episodes_v2 output."""
    cols = [HOSP, 'hour_ts', 'provider', 'fio2_set'] + (['hospital_id'] if 'hospital_id' in grid else [])
    grid = grid[cols].sort_values([HOSP, 'hour_ts'])
    g_by = {k: v for k, v in gases.groupby(HOSP)}
    e_by = {k: v for k, v in episodes.groupby(HOSP)}
    gr_by = {k: v for k, v in grid.groupby(HOSP)}
    rows = []
    for en in entries.itertuples(index=False):
        hid = en.hospitalizations_joined_id
        gr = gr_by.get(hid)
        if gr is None:
            continue
        gr = gr[gr['hour_ts'] >= en.time1_start]
        if gr.empty:
            continue
        hrs = gr['hour_ts'].to_numpy(dtype='datetime64[ns]')
        hts = pd.DatetimeIndex(hrs)
        n = len(hrs)
        sh = shift_start(pd.Series(hts), start_hour).to_numpy(dtype='datetime64[ns]')
        # episodes: which hours are prone, and which of those are covered by an episode that started before the hour's shift
        prone = np.zeros(n, dtype=bool); inh = np.zeros(n, dtype=bool)
        starts = []
        ev_ = e_by.get(hid)
        if ev_ is not None:
            for s, e, arrived in zip(ev_['episode_start'], ev_['episode_end'], ev_['arrived_prone']):
                s0 = np.datetime64(FAR_PAST if arrived else s, 'ns'); e0 = np.datetime64(e, 'ns')
                m = (s0 < hrs + np.timedelta64(1, 'h')) & (e0 > hrs)
                prone |= m
                inh |= m & (s0 < sh)
                if not arrived:
                    starts.append(pd.Timestamp(s))
        # state
        events = gas_events(g_by[hid], en.entry_dttm) if hid in g_by else []
        fio2 = gr['fio2_set'].to_numpy(dtype=float)
        state, k = True, 0
        timeout = pd.Timedelta(hours=state_timeout_hours) if state_timeout_hours is not None else None
        last_on = pd.Timestamp(en.entry_dttm)                        # the timeout clock: entry, then each gas meeting the physiology
        in_state = np.zeros(n, dtype=bool)
        for i in range(n):
            while k < len(events) and events[k][0] <= hts[i]:
                state = events[k][1]
                if events[k][1]:
                    last_on = events[k][0] - HOUR                    # the gas's draw hour (the event takes effect the hour after it)
                k += 1
            if timeout is not None and state and hts[i] >= last_on + timeout:
                state = False
            if off_on_low_fio2 and state and not prone[i] and fio2[i] < 0.6:
                state = False
            in_state[i] = state
        idx_of = {t: i for i, t in enumerate(hts)}
        # starts that count: inside the grid, at or after Time 1, with the state ON at the start hour
        qual = {}
        for s in sorted(starts):
            i = idx_of.get(s.floor('h'))
            if i is not None and in_state[i]:
                qual.setdefault(pd.Timestamp(sh[i]), (s, gr['provider'].iloc[i]))
        d = pd.DataFrame({'shift': sh, 'i': np.arange(n), 'in_state': in_state, 'prone': prone, 'inh': inh})
        for sft, v in d.groupby('shift', sort=True):
            ii = v['i'].to_numpy()
            ins = v['in_state'].to_numpy()
            if not ins.any():
                continue
            expo = ins & ~v['prone'].to_numpy()
            inhs = ins & v['inh'].to_numpy()
            n_expo, n_inh, n_in = int(expo.sum()), int(inhs.sum()), int(ins.sum())
            sft = pd.Timestamp(sft)
            start = qual.get(sft)
            credit = start is not None
            opp = credit or n_expo >= min_exposure_hours
            opp_i = opp or n_inh >= inherit_min_hours
            if not opp_i:
                continue
            first_in = ii[ins][0]
            if credit:
                who = start[1]
            elif n_expo >= min_exposure_hours:
                who = gr['provider'].iloc[ii[expo][0]]
            else:
                who = gr['provider'].iloc[ii[inhs][0]]
            intub = getattr(en, 'intubation_local', pd.NaT)
            rows.append(dict(hospitalizations_joined_id=hid, date=shift_date(sft, start_hour), shift_start=sft, provider=who, prone_phase='shift',
                             prone_entry_path=en.entry_path, prone_opportunity=opp, prone_credit=credit, prone_opportunity_inherit=opp_i,
                             prone_credit_inherit=credit or n_inh >= inherit_min_hours, prone_exposure_hours=n_expo, prone_inherited_hours=n_inh,
                             prone_in_state_hours=n_in,
                             prone_hours_since_intubation=((hts[first_in] - intub) / HOUR) if pd.notna(intub) else np.nan,
                             first_gas_dttm=hts[first_in], anchor_fio2=fio2[first_in],
                             anchor_hospital_id=gr['hospital_id'].iloc[first_in] if 'hospital_id' in gr else np.nan))
    if not rows:
        return pd.DataFrame(columns=SHIFT_ROW_COLUMNS)
    return pd.DataFrame(rows)[SHIFT_ROW_COLUMNS]


def variant_columns(primary, variant, suffix):
    """Put a state variant's opportunity / credit on the PRIMARY shift rows (key HOSP + shift_start): prone_opportunity_<suffix>,
    prone_credit_<suffix> (False where the variant has no row). Returns (primary with the two columns, counts). The variant can only turn the
    state off earlier, so a variant row without a primary row is a bug (asserted). counts: variant rows, rows whose provider differs from the
    primary row's (the variant would attribute the row to someone else; expected near 0) and rows whose first in-state hour differs."""
    key = [HOSP, 'shift_start']
    v = variant[key + ['prone_opportunity', 'prone_credit', 'provider', 'first_gas_dttm']].rename(columns={
        'prone_opportunity': f'prone_opportunity_{suffix}', 'prone_credit': f'prone_credit_{suffix}', 'provider': '_v_provider', 'first_gas_dttm': '_v_first'})
    extra = v.merge(primary[key], on=key, how='left', indicator=True)
    assert (extra['_merge'] == 'both').all(), f'{int((extra["_merge"] != "both").sum())} {suffix} rows have no primary row'
    out = primary.merge(v, on=key, how='left')
    for c in (f'prone_opportunity_{suffix}', f'prone_credit_{suffix}'):
        out[c] = out[c].fillna(False).astype(bool)
    has_v = out['_v_provider'].notna() | out['_v_first'].notna()
    vopp = out[f'prone_opportunity_{suffix}']
    counts = {f'{suffix}_opportunity_rows': int(vopp.sum()), f'{suffix}_credited_rows': int(out[f'prone_credit_{suffix}'].sum()),
              f'{suffix}_rows_provider_differs': int((has_v & vopp & (out['_v_provider'] != out['provider'])).sum()),
              f'{suffix}_rows_first_in_state_hour_differs': int((has_v & vopp & (out['_v_first'] != out['first_gas_dttm'])).sum())}
    assert not (out[f'prone_credit_{suffix}'] & ~out['prone_credit']).any(), f'{suffix}: a variant credit without a primary credit'
    return out.drop(columns=['_v_provider', '_v_first']), counts


def variant_covariate_columns(primary, variant_cov, suffix, cols):
    """Covariates of a state variant's shift rows measured at the VARIANT row's own anchor (its first in-state hour), as <col>_<suffix> on the primary rows (key HOSP +
    shift_start, shift rows only). A row without a variant row (every Time 0 row, and shift rows the variant does not have) carries the primary value, so the variant
    sample can always read <col>_<suffix>. A variant row whose covariate is missing stays missing (it is imputed with the variant's own sample).
    Returns (primary with the columns, number of variant rows whose anchor differs from the primary's)."""
    key = [HOSP, 'shift_start']
    v = variant_cov[key + list(cols) + ['first_gas_dttm']].rename(columns={**{c: f'{c}_{suffix}' for c in cols}, 'first_gas_dttm': '_v_anchor'})
    v = v.drop_duplicates(key)
    v['_has_v'] = True
    out = primary.merge(v, on=key, how='left')
    has_v = out['_has_v'].fillna(False).astype(bool) & (out['prone_phase'] == 'shift')
    for c in cols:
        out[f'{c}_{suffix}'] = out[f'{c}_{suffix}'].where(has_v, out[c])
    differs = int((has_v & (out['_v_anchor'] != out['first_gas_dttm'])).sum()) if 'first_gas_dttm' in out.columns else 0
    return out.drop(columns=['_has_v', '_v_anchor']), differs


# ----------------------------------------------------------------------------------------------------------------
# Valid attendings (the base rule) applied to event-attributed rows
# ----------------------------------------------------------------------------------------------------------------
A1_OWNER_SUFFIX = 'a1'


def filter_valid_attendings(prone_tbl, valid, primary_flag_cols=('prone_opportunity', 'prone_credit')):
    """Keep the prone rows whose attending passes the base rule (`valid` = a set of attending ids). A missing attending counts as not valid. Returns (kept rows, counts).
    Primary: a row needs its owner (prone_provider) to be valid; a Time 0 row owned by an attending outside the rule is out of the primary and counted (Nick 11/11, Q26).
    Criteria-met-owner sensitivity (Nick 11/24): the attending at the criteria-met gas (attending_a1) always owns the Time 0 row and its credit, even when the patient was
    proned before that gas (Casey 11/24, provisional). Its columns: prone_provider_a1, prone_opportunity_a1 (Time 0 rows: A1 is valid; shift rows: the primary value) and
    prone_credit_a1 (= prone_credit). A Time 0 row is KEPT when either owner is valid; a row valid only under A1 has every primary flag column (primary_flag_cols) set False,
    so it never enters a primary sample. When attending_a1 is absent (older tables) the sensitivity columns are not added."""
    t0 = prone_tbl['prone_phase'] == 'time0'
    ok = prone_tbl['prone_provider'].isin(valid)
    missing = prone_tbl['prone_provider'].isna()
    has_a1 = 'attending_a1' in prone_tbl.columns
    ok_a1 = (prone_tbl['attending_a1'].isin(valid) & t0) if has_a1 else pd.Series(False, index=prone_tbl.index)
    counts = dict(rows_before=len(prone_tbl),
                  time0_dropped_credited_attending_not_valid=int((~ok & t0 & ~missing).sum()),
                  time0_dropped_attending_missing=int((missing & t0).sum()),
                  shift_dropped_attending_not_valid_or_missing=int((~ok & ~t0).sum()))
    keep = ok | ok_a1
    out = prone_tbl[keep].copy()
    if has_a1:
        okk, ok_a1k, t0k = ok[keep], ok_a1[keep], t0[keep]
        out[f'prone_provider_{A1_OWNER_SUFFIX}'] = np.where(t0k, out['attending_a1'], out['prone_provider'])
        out[f'prone_opportunity_{A1_OWNER_SUFFIX}'] = np.where(t0k, ok_a1k & out['prone_opportunity'].astype(bool), out['prone_opportunity'].astype(bool))
        out[f'prone_credit_{A1_OWNER_SUFFIX}'] = out[f'prone_opportunity_{A1_OWNER_SUFFIX}'] & out['prone_credit'].astype(bool)
        only_a1 = ~okk
        for c in primary_flag_cols:
            if c in out.columns:
                out.loc[only_a1, c] = False
        counts.update(time0_rows_a1_owner_sample=int((ok_a1 & t0).sum()),
                      time0_rows_valid_only_under_a1_owner=int((ok_a1 & ~ok & t0).sum()),
                      time0_rows_valid_only_under_primary_owner=int((ok & ~ok_a1 & t0).sum()))
    return out, counts
