"""Day-level prone-positioning opportunity logic (pure pandas/numpy, no DuckDB).

Used by vent_ebp_wrangler.ipynb; kept in a module so it can be unit-tested on hand-built cases
(tests/test_prone_day.py) instead of only against data. All timestamps are naive local time.

REDESIGN 11/10-11/11 (plans/261110_plan.md): the model is now Time 0 (one row per patient, Barker's windows) plus 7 AM to 7 AM shift rows
(prone_shift.py). This module keeps the gas-level logic (pairing, position, physiology flags, Time 0 gate, covariates at the gas). The
day-level functions further down (qualifying_days, entry_gate with the 12-24 h / 12-48 h windows) are the 11/04 rules, kept only so the rule
ladder (S0) and the legacy designs can be run for comparison.

Day-level design of 11/04 (see plans/261029_plan.md and docs/proning_methods.md):
  * A patient-day is a prone OPPORTUNITY when an arterial blood gas drawn in the daytime window
    (default 07:00 to before 17:00) meets the oxygenation criteria (PF <= 150, FiO2 >= 0.6, PEEP >= 5, with FiO2/PEEP
    taken from the hourly vent row of the draw hour) while the patient is SUPINE at the draw (latest earlier
    position record is not_prone).
  * CREDIT: a new prone episode starts after the day's first qualifying supine gas and before midnight of that local
    date. Otherwise the day is a DING. Both go to the attending the main wrangler attributes to the day (5 h after intubation on day one, 14:00 rule afterwards).
  * COHORT ENTRY (patient level, Anna's definition, settled 11/03): the FIRST qualifying measurement (physiology only,
    any hour, prone or supine) must fall within 36 h of intubation, and then EITHER a second qualifying measurement
    12-24 h after the first ("sustained") OR proned within 24 h of the first. Excluded: a procedural location in the
    48 h before the first qualifying measurement (a tracheostomy at vent start is excluded upstream: every day from a
    patient's first tracheostomy record on is removed from the daily table). "Proned" = any prone record in the 24 h
    window, including already prone at the gas (option B, settled 11/03; `prone_rule='new_start'` keeps option A).
  * `prone_day_one` marks each patient's first opportunity day (the Barker-style one-row-per-patient sensitivity).
"""
import numpy as np
import pandas as pd

HOSP = 'hospitalizations_joined_id'
DAY = pd.Timedelta(days=1)


# ----------------------------------------------------------------------------------------------------------------
# Position episodes
# ----------------------------------------------------------------------------------------------------------------
def build_prone_episodes(pos):
    """One row per prone episode. Episode = run of consecutive prone records; any not_prone record between two prone
    records splits them (no minimum gap). pos: HOSP, pos_dttm, position_category."""
    pos = pos.sort_values([HOSP, 'pos_dttm', 'position_category']).copy()
    pos['is_prone'] = pos['position_category'] == 'prone'
    prev_prone = pos.groupby(HOSP)['is_prone'].shift(1).fillna(False).astype(bool)
    pos['ep_start'] = pos['is_prone'] & ~prev_prone
    pos['ep_no'] = pos.groupby(HOSP)['ep_start'].cumsum()
    prone_rows = pos[pos['is_prone']]
    return (prone_rows.groupby([HOSP, 'ep_no'])['pos_dttm']
            .agg(episode_start='min', episode_end='max').reset_index().drop(columns='ep_no'))


# ----------------------------------------------------------------------------------------------------------------
# Blood gases
# ----------------------------------------------------------------------------------------------------------------
def pair_gases_with_vent_hour(po2, hourly, window='before_2h', hours=2):
    """Pair each arterial PaO2 with hourly IMV rows around the draw (Nick, 11/10; settings window).
    PF = PaO2 / FiO2 of the hourly row of the hour that CONTAINS the draw. If that hour has no FiO2, fall back to the nearest hourly row
    within +/- `hours` that has one (ties go to the EARLIER row); `settings_hour_offset` says which hour supplied it.
    The FiO2 >= 0.6 and PEEP >= 5 criteria are judged on the best value in a window of hourly rows:
      window='before_2h' (default): the draw hour and the `hours` hours before it (plus the fallback row, if one was used). A FiO2 turned up
                                    AFTER a poor gas is a reaction to that gas and is not used while the draw hour has its own FiO2.
      window='both_2h':             the draw hour and `hours` hours on either side (the 11/09 meeting wording; a sensitivity).
    po2: HOSP, abg_dttm, po2_arterial.  hourly: HOSP, hour_ts, fio2_set, peep_set (+ any other columns, e.g. hospital_id, taken from the row that
    supplied the FiO2). Adds pf_ratio, fio2_set, peep_set (the row that supplied the FiO2), fio2_window_max, peep_window_max,
    settings_hour_offset and hour_ts (the draw hour). Gases with no FiO2 within +/- `hours` are dropped."""
    if window not in ('before_2h', 'both_2h'):
        raise ValueError("window must be 'before_2h' or 'both_2h'")
    g = po2.copy().reset_index(drop=True)
    g['hour_ts'] = g['abg_dttm'].dt.floor('h')
    hr = hourly.drop_duplicates([HOSP, 'hour_ts'], keep='last')
    extra = [c for c in hr.columns if c not in (HOSP, 'hour_ts', 'fio2_set', 'peep_set')]
    ks = list(range(-hours, hours + 1))
    for k in ks:                                   # one merge per hourly offset: columns _f<k>, _p<k>, _x<col><k>
        sh = hr.rename(columns={'hour_ts': f'_ts{k}', 'fio2_set': f'_f{k}', 'peep_set': f'_p{k}', **{c: f'_x{c}{k}' for c in extra}})
        g[f'_ts{k}'] = g['hour_ts'] + pd.Timedelta(hours=k)
        g = g.merge(sh, on=[HOSP, f'_ts{k}'], how='left').drop(columns=f'_ts{k}')
    f = {k: g[f'_f{k}'].to_numpy(dtype=float) for k in ks}
    p = {k: g[f'_p{k}'].to_numpy(dtype=float) for k in ks}
    # which hour supplies the FiO2 for PF: the draw hour, else the nearest hour with one (ties to the earlier hour: -1, +1, -2, +2, ...)
    used = np.where(~np.isnan(f[0]), 0.0, np.nan)
    for k in [s * d for d in range(1, hours + 1) for s in (-1, 1)]:
        used = np.where(np.isnan(used) & ~np.isnan(f[k]), float(k), used)
    fio2_used = np.full(len(g), np.nan)
    peep_used = np.full(len(g), np.nan)
    for k in ks:
        m = used == k
        fio2_used[m], peep_used[m] = f[k][m], p[k][m]
    for c in extra:                                # other hourly columns (e.g. hospital_id) come from the row that supplied the FiO2
        vals = np.full(len(g), None, dtype=object)
        for k in ks:
            m = used == k
            vals[m] = g[f'_x{c}{k}'].to_numpy(dtype=object)[m]
        g[c] = vals
    wk = [k for k in ks if (k <= 0 or window == 'both_2h')]
    fmax = pd.DataFrame({k: f[k] for k in wk}).max(axis=1).to_numpy(dtype=float)      # NaN-skipping row max
    pmax = pd.DataFrame({k: p[k] for k in wk}).max(axis=1).to_numpy(dtype=float)
    fallback = ~np.isnan(used) & (used != 0)       # a fallback row was used: its values count as well (it may be an hour AFTER the draw)
    fmax = np.fmax(fmax, np.where(fallback, fio2_used, np.nan))
    pmax = np.fmax(pmax, np.where(fallback, peep_used, np.nan))
    g['settings_hour_offset'], g['fio2_set'], g['peep_set'] = used, fio2_used, peep_used
    g['fio2_window_max'], g['peep_window_max'] = fmax, pmax
    g = g.drop(columns=[c for c in g.columns if c.startswith(('_f', '_p', '_x', '_ts'))])
    g = g[g['fio2_set'].notna()].copy()
    g['pf_ratio'] = g['po2_arterial'] / g['fio2_set']
    return g.reset_index(drop=True)


def pair_gases_legacy(po2, hourly, tolerance=pd.Timedelta('1 hour')):
    """The 11/04 pairing, kept for the rule ladder (scenario S0): the hourly row of the hour that contains the draw (backward as-of on the hour
    start, 1 h tolerance); a gas whose draw hour has no row, or no FiO2, is dropped silently."""
    out = pd.merge_asof(po2.sort_values('abg_dttm'), hourly.sort_values('hour_ts'), by=HOSP,
                        left_on='abg_dttm', right_on='hour_ts', direction='backward', tolerance=tolerance)
    out = out[out['hour_ts'].notna()].copy()
    out['pf_ratio'] = out['po2_arterial'] / out['fio2_set']
    return out[out['pf_ratio'].notna()].reset_index(drop=True)


def add_supine_flag(gases, position):
    """Adds last_position / last_pos_dttm (latest position record at or before the draw; NaN if none) and first_position (the
    hospitalization's earliest position record of any kind, even one AFTER the gas; NaN if it has no record at all). Needed for the
    11/09 rule: no earlier record means supine, as long as the first documented position is not prone."""
    pos = (position.rename(columns={'pos_dttm': 'last_pos_dttm', 'position_category': 'last_position'})
           [[HOSP, 'last_pos_dttm', 'last_position']].sort_values('last_pos_dttm'))
    out = pd.merge_asof(gases.sort_values('abg_dttm'), pos, by=HOSP, left_on='abg_dttm', right_on='last_pos_dttm',
                        direction='backward')
    first = (position.sort_values(['pos_dttm', 'position_category']).drop_duplicates(HOSP, keep='first')
             [[HOSP, 'position_category']].rename(columns={'position_category': 'first_position'}))
    out = out.merge(first, on=HOSP, how='left')
    return out.reset_index(drop=True)


def drop_gases_from(gases, first_times, col):
    """Drop gases at or after a hospitalization's first ECMO / tracheostomy record. first_times: HOSP + col."""
    m = gases.merge(first_times[[HOSP, col]], on=HOSP, how='left')
    return m[~(m[col].notna() & (m['abg_dttm'] >= m[col]))].drop(columns=col).reset_index(drop=True)


def flag_gases(gases, intubation, pf_max=150, fio2_min=0.6, peep_min=5, start_hour=7, end_hour=17, supine_rule='first_documented',
               max_position_age_hours=None):
    """Per-gas flags. meets_physiology is the physiology alone (any hour, any position); qualifying adds the daytime window
    [start_hour, end_hour) and supine. intubation: HOSP + intubation_local (first IMV record).
    New design (11/10): start_hour=None and end_hour=None switch the daytime window off (every hour qualifies).
    FiO2 and PEEP are judged on fio2_window_max / peep_window_max when the gases carry them (pair_gases_with_vent_hour), else on fio2_set / peep_set.
    supine_rule 'first_documented' (11/09): supine = the latest earlier record is not_prone, OR there is no earlier record and the first
      documented position is not prone (a hospitalization with no position record at all is supine); 'strict' (11/04): only a not_prone record counts.
    max_position_age_hours (optional): a PRONE record older than this at the draw has expired, the patient is taken to be supine (stale charting).
    prone_at_gas: the patient was prone at the draw (latest earlier record is prone and not expired)."""
    g = gases.merge(intubation[[HOSP, 'intubation_local']], on=HOSP, how='left') if 'intubation_local' not in gases else gases.copy()
    if supine_rule not in ('first_documented', 'strict'):
        raise ValueError("supine_rule must be 'first_documented' or 'strict'")
    g['hours_since_intubation'] = (g['abg_dttm'] - g['intubation_local']) / pd.Timedelta(hours=1)
    fio2 = g['fio2_window_max'] if 'fio2_window_max' in g else g['fio2_set']
    peep = g['peep_window_max'] if 'peep_window_max' in g else g['peep_set']
    g['meets_physiology'] = (g['pf_ratio'] <= pf_max) & (fio2 >= fio2_min) & (peep >= peep_min)
    if start_hour is None or end_hour is None:
        g['in_window'] = True
    else:
        tod = g['abg_dttm'] - g['abg_dttm'].dt.normalize()
        g['in_window'] = (tod >= pd.Timedelta(hours=start_hour)) & (tod < pd.Timedelta(hours=end_hour))
    lp = g['last_position']
    stale = pd.Series(False, index=g.index)
    if max_position_age_hours is not None and 'last_pos_dttm' in g:
        stale = (lp == 'prone') & ((g['abg_dttm'] - g['last_pos_dttm']) > pd.Timedelta(hours=max_position_age_hours))
    g['prone_at_gas'] = (lp == 'prone') & ~stale
    if supine_rule == 'strict':
        g['supine'] = (lp == 'not_prone') | stale
    else:
        first = g['first_position'] if 'first_position' in g else pd.Series(np.nan, index=g.index)
        g['supine'] = (lp == 'not_prone') | stale | (lp.isna() & (first != 'prone'))
    g['qualifying'] = g['meets_physiology'] & g['in_window'] & g['supine']
    return g


def gas_funnel(g):
    """Counts for the flow diagram (all gases already inside vent episode 1, after ECMO/trach cut)."""
    p = g[g['meets_physiology']]
    w = p[p['in_window']]
    return dict(
        gases=len(g), gases_meet_physiology=len(p), gases_physiology_in_window=len(w),
        gases_in_window_no_position_record=int(w['last_position'].isna().sum()),
        gases_in_window_already_prone=int((w['last_position'] == 'prone').sum()),
        gases_qualifying=int(g['qualifying'].sum()))


# ----------------------------------------------------------------------------------------------------------------
# Opportunity days and credit
# ----------------------------------------------------------------------------------------------------------------
def qualifying_days(g, episodes, carry=()):
    """One row per (hospitalization, local date) with >= 1 qualifying supine daytime gas.
    prone_credit: a new prone episode starts in [first qualifying gas, midnight). hours_to_prone is NaN without credit.
    carry: extra gas-table columns to keep as of the day's FIRST qualifying gas, named `<col>_first` (e.g. hospital_id)."""
    q = g[g['qualifying']].copy()
    q['date'] = q['abg_dttm'].dt.normalize()
    q = q.sort_values('abg_dttm')
    day = q.groupby([HOSP, 'date']).agg(
        first_gas_dttm=('abg_dttm', 'first'), n_qualifying_gases=('abg_dttm', 'size'),
        pf_ratio_first=('pf_ratio', 'first'), fio2_first=('fio2_set', 'first'), peep_first=('peep_set', 'first'),
        hours_since_intubation_first=('hours_since_intubation', 'first'),
        **{f'{c}_first': (c, 'first') for c in carry}).reset_index()
    day['day_end'] = day['date'] + DAY
    starts = {k: np.sort(v['episode_start'].values.astype('datetime64[ns]')) for k, v in episodes.groupby(HOSP)}
    empty = np.array([], dtype='datetime64[ns]')
    credit = np.zeros(len(day), dtype=bool)
    hours = np.full(len(day), np.nan)
    cstart = np.full(len(day), np.datetime64('NaT'), dtype='datetime64[ns]')
    for n, (pid, t0, tend) in enumerate(zip(day[HOSP].values, day['first_gas_dttm'].values.astype('datetime64[ns]'),
                                            day['day_end'].values.astype('datetime64[ns]'))):
        s = starts.get(pid, empty)
        j = int(np.searchsorted(s, t0, side='left'))
        if j < len(s) and s[j] < tend:
            credit[n] = True
            hours[n] = (s[j] - t0) / np.timedelta64(1, 'h')
            cstart[n] = s[j]
    day['prone_credit'] = credit
    day['hours_to_prone'] = hours
    day['credit_start'] = cstart
    # Diagnostic for the several-gases-in-a-day rule: credited days that still have a qualifying supine gas AFTER the
    # prone start (the patient was flipped back and re-qualified). The first-gas rule credits them.
    m = q.merge(day[[HOSP, 'date', 'credit_start']], on=[HOSP, 'date'])
    later = m[m['credit_start'].notna() & (m['abg_dttm'] > m['credit_start'])].groupby([HOSP, 'date']).size()
    day = day.merge(later.rename('n_gases_after_prone_start').reset_index(), on=[HOSP, 'date'], how='left')
    day['n_gases_after_prone_start'] = day['n_gases_after_prone_start'].fillna(0).astype(int)
    day['prone_opportunity'] = True
    return day


def mark_day_one(days):
    """prone_day_one = each hospitalization's first opportunity day (call after restricting to days that exist in the
    daily table)."""
    days = days.sort_values([HOSP, 'date']).copy()
    days['prone_day_one'] = days.groupby(HOSP).cumcount() == 0
    return days


# ----------------------------------------------------------------------------------------------------------------
# Cohort entry gate (patient level)
# ----------------------------------------------------------------------------------------------------------------
def _any_time_between(times_by_hosp, hosp, t0, lo_hours, hi_hours):
    """For each (hosp, t0): is there a time in [t0 + lo_hours, t0 + hi_hours] (both ends inclusive)?"""
    out = np.zeros(len(hosp), dtype=bool)
    lo = np.timedelta64(int(round(lo_hours * 3600)), 's')
    hi = np.timedelta64(int(round(hi_hours * 3600)), 's')
    empty = np.array([], dtype='datetime64[ns]')
    for n, (h, t) in enumerate(zip(hosp, t0.astype('datetime64[ns]'))):
        s = times_by_hosp.get(h, empty)
        j = int(np.searchsorted(s, t + lo, side='left'))
        out[n] = j < len(s) and s[j] <= t + hi
    return out


def _any_time_in_window(times_by_hosp, hosp, t0, hours):
    """For each (hosp, t0): is there a time in [t0, t0 + hours]?"""
    return _any_time_between(times_by_hosp, hosp, t0, 0, hours)


ENTRY_COLUMNS = [HOSP, 'first_qualifying_gas_dttm', 'prone_entry_first_in_window', 'prone_entry_sustained', 'prone_entry_proned24',
                 'prone_entry_procedural', 'prone_cohort_entry']


def entry_gate(g, position, episodes, prone_rule='any_record', first_within_hours=36, second_min_hours=12, second_max_hours=24,
               proned_within_hours=24, procedural=None, procedural_hours=48, procedural_exclude=True):
    """Day-one cohort entry, one row per hospitalization with a qualifying measurement after intubation. Uses gases that meet the
    PHYSIOLOGY only (any hour, prone or supine).
      first_in_window: the FIRST qualifying measurement is within first_within_hours of intubation (hours 0 up to, not including, 36)
      sustained:       first_in_window AND a second qualifying measurement in [first + 12 h, first + 24 h] (both ends inclusive)
      proned24:        first_in_window AND proned within proned_within_hours of the first measurement, where
                         prone_rule = 'any_record': any prone position record in [gas, gas + 24 h], or already prone at the gas
                         prone_rule = 'new_start':  a new prone episode starts in [gas, gas + 24 h]
      procedural:      a procedural ADT stay overlapping [first - procedural_hours, first] -> excluded
      entry = (sustained or proned24) and not procedural   (procedural_exclude=False: the flag is still computed but nobody is excluded)
    procedural: DataFrame HOSP, in_dttm, out_dttm of procedural-location stays (optional)."""
    if prone_rule not in ('any_record', 'new_start'):
        raise ValueError("prone_rule must be 'any_record' or 'new_start'")
    p = g[g['meets_physiology'] & (g['hours_since_intubation'] >= 0)].sort_values('abg_dttm')
    if p.empty:
        return pd.DataFrame(columns=ENTRY_COLUMNS)
    # drop_duplicates keeps the FIRST ROW as a whole (groupby().first() would skip a NaN last_position and report a later gas's position)
    out = (p.drop_duplicates(HOSP, keep='first')[[HOSP, 'abg_dttm', 'last_position', 'hours_since_intubation']]
           .rename(columns={'abg_dttm': 'first_qualifying_gas_dttm', 'last_position': 'position_at_first_gas'}).reset_index(drop=True))
    out['prone_entry_first_in_window'] = out['hours_since_intubation'] < first_within_hours
    t0 = out['first_qualifying_gas_dttm'].values
    times = {k: np.sort(v['abg_dttm'].values.astype('datetime64[ns]')) for k, v in p.groupby(HOSP)}
    second = _any_time_between(times, out[HOSP].values, t0, second_min_hours, second_max_hours)
    out['prone_entry_sustained'] = out['prone_entry_first_in_window'] & second
    if prone_rule == 'any_record':
        recs = {k: np.sort(v['pos_dttm'].values.astype('datetime64[ns]')) for k, v in position[position['position_category'] == 'prone'].groupby(HOSP)}
        proned = _any_time_in_window(recs, out[HOSP].values, t0, proned_within_hours) | (out['position_at_first_gas'] == 'prone').values
    else:
        starts = {k: np.sort(v['episode_start'].values.astype('datetime64[ns]')) for k, v in episodes.groupby(HOSP)}
        proned = _any_time_in_window(starts, out[HOSP].values, t0, proned_within_hours)
    out['prone_entry_proned24'] = out['prone_entry_first_in_window'] & proned
    out['prone_entry_procedural'] = False
    if procedural is not None and len(procedural):
        m = out[[HOSP, 'first_qualifying_gas_dttm']].merge(procedural[[HOSP, 'in_dttm', 'out_dttm']], on=HOSP)
        hit = m[(m['in_dttm'] <= m['first_qualifying_gas_dttm'])
                & (m['out_dttm'] >= m['first_qualifying_gas_dttm'] - pd.Timedelta(hours=procedural_hours))]
        out['prone_entry_procedural'] = out[HOSP].isin(hit[HOSP].unique())
    drop = out['prone_entry_procedural'] if procedural_exclude else pd.Series(False, index=out.index)
    out['prone_cohort_entry'] = (out['prone_entry_sustained'] | out['prone_entry_proned24']) & ~drop
    return out[ENTRY_COLUMNS]


TIME0_COLUMNS = [HOSP, 'first_qualifying_gas_dttm', 'first_qualifying_gas_hours', 'criteria_met_dttm', 'criteria_met_hours', 'entry_path',
                 'prone_entry_sustained', 'prone_entry_nonsustained', 'prone_entry_procedural', 'time0_window_end', 'prone_cohort_entry']


def _procedural_flag(first_gas, procedural, procedural_hours):
    """first_gas: HOSP, first_qualifying_gas_dttm. True where a procedural ADT stay overlaps [first gas - hours, first gas]."""
    flag = pd.Series(False, index=first_gas.index)
    if procedural is not None and len(procedural):
        m = first_gas[[HOSP, 'first_qualifying_gas_dttm']].merge(procedural[[HOSP, 'in_dttm', 'out_dttm']], on=HOSP)
        hit = m[(m['in_dttm'] <= m['first_qualifying_gas_dttm'])
                & (m['out_dttm'] >= m['first_qualifying_gas_dttm'] - pd.Timedelta(hours=procedural_hours))]
        flag = first_gas[HOSP].isin(hit[HOSP].unique())
    return flag


def time0_gate(g, position, episodes=None, prone_rule='any_record', bin1_end_hours=36, bin2_end_hours=72, proned_within_hours=24,
               window_hours=72, after_criteria_hours=24, procedural=None, procedural_hours=48, procedural_exclude=False):
    """Time 0 entry, Barker's windows (Nick 11/10; Casey 11/11). Uses gases that meet the physiology alone (any hour, prone or supine).
      sustained:    a physiology gas in [0, 36) h after intubation AND one in [36, 72] h. criteria_met = the FIRST gas in [36, 72].
      nonsustained: a physiology gas in [0, 72] h with the patient proned within 24 h of it (prone_rule 'any_record': any prone record in
                    [gas, gas + 24 h] or already prone at the gas; 'new_start': a new episode starts in that window).
                    criteria_met = the first such gas. No second gas is required.
      Sustained takes precedence. time0_window_end = max(intubation + 72 h, criteria_met + 24 h) (Barker: proned within 72 h of intubation or
      24 h of meeting criteria, whichever is later).
    first_qualifying_gas_dttm is the first physiology gas after intubation (the covariate anchor). The procedural-location overlap in the 48 h
    before it is computed as a FLAG only (prone_entry_procedural); procedural_exclude=True would also exclude (dropped 11/11, Nick: not in Barker).
    One row per hospitalization with a physiology gas after intubation. entry_path is None when neither route is met."""
    if prone_rule not in ('any_record', 'new_start'):
        raise ValueError("prone_rule must be 'any_record' or 'new_start'")
    p = g[g['meets_physiology'] & (g['hours_since_intubation'] >= 0)].sort_values('abg_dttm')
    if p.empty:
        return pd.DataFrame(columns=TIME0_COLUMNS)
    first = (p.drop_duplicates(HOSP, keep='first')[[HOSP, 'abg_dttm', 'hours_since_intubation', 'intubation_local']]
             .rename(columns={'abg_dttm': 'first_qualifying_gas_dttm', 'hours_since_intubation': 'first_qualifying_gas_hours'})
             .reset_index(drop=True))
    h = p['hours_since_intubation']
    b1 = p[h < bin1_end_hours].drop_duplicates(HOSP)[[HOSP]].assign(has_bin1=True)
    b2 = (p[(h >= bin1_end_hours) & (h <= bin2_end_hours)].drop_duplicates(HOSP, keep='first')[[HOSP, 'abg_dttm']]
          .rename(columns={'abg_dttm': 'bin2_first_dttm'}))
    # nonsustained: first gas in [0, 72] with proned within 24 h
    w = p[h <= bin2_end_hours].copy()
    if prone_rule == 'any_record':
        recs = {k: np.sort(v['pos_dttm'].values.astype('datetime64[ns]')) for k, v in position[position['position_category'] == 'prone'].groupby(HOSP)}
        proned = _any_time_in_window(recs, w[HOSP].values, w['abg_dttm'].values, proned_within_hours) | w['prone_at_gas'].to_numpy(dtype=bool)
    else:
        starts = {k: np.sort(v['episode_start'].values.astype('datetime64[ns]')) for k, v in episodes.groupby(HOSP)}
        proned = _any_time_in_window(starts, w[HOSP].values, w['abg_dttm'].values, proned_within_hours)
    non = (w[proned].drop_duplicates(HOSP, keep='first')[[HOSP, 'abg_dttm']].rename(columns={'abg_dttm': 'nonsust_first_dttm'}))
    out = first.merge(b1, on=HOSP, how='left').merge(b2, on=HOSP, how='left').merge(non, on=HOSP, how='left')
    out['has_bin1'] = out['has_bin1'].fillna(False).astype(bool)
    out['prone_entry_sustained'] = out['has_bin1'] & out['bin2_first_dttm'].notna()
    out['prone_entry_nonsustained'] = out['nonsust_first_dttm'].notna()
    out['entry_path'] = np.where(out['prone_entry_sustained'], 'sustained', np.where(out['prone_entry_nonsustained'], 'nonsustained', None))
    out['criteria_met_dttm'] = out['bin2_first_dttm'].where(out['prone_entry_sustained'], out['nonsust_first_dttm'])
    out['criteria_met_hours'] = (out['criteria_met_dttm'] - out['intubation_local']) / pd.Timedelta(hours=1)
    out['time0_window_end'] = np.maximum((out['intubation_local'] + pd.Timedelta(hours=window_hours)).values,
                                         (out['criteria_met_dttm'] + pd.Timedelta(hours=after_criteria_hours)).values)
    out.loc[out['criteria_met_dttm'].isna(), 'time0_window_end'] = pd.NaT
    out['prone_entry_procedural'] = _procedural_flag(out, procedural, procedural_hours)
    entry = out['entry_path'].notna()
    excluded = out['prone_entry_procedural'] if procedural_exclude else pd.Series(False, index=out.index)
    out['prone_cohort_entry'] = entry & ~excluded
    return out[TIME0_COLUMNS]


def late_onset_entry(g, min_hours=12, max_hours=48):
    """Late-onset entry to the shift phase (Nick 11/10, N4): the earliest physiology gas that has an EARLIER physiology gas between
    min_hours and max_hours before it (both ends inclusive). Returns HOSP, late_entry_dttm (that second gas). Callers keep only hospitalizations
    that did not pass the Time 0 gate."""
    p = g[g['meets_physiology'] & (g['hours_since_intubation'] >= 0)].sort_values('abg_dttm')
    rows = []
    lo, hi = np.timedelta64(int(round(min_hours * 3600)), 's'), np.timedelta64(int(round(max_hours * 3600)), 's')
    for k, v in p.groupby(HOSP):
        ts = np.sort(v['abg_dttm'].values.astype('datetime64[ns]'))
        for t2 in ts:
            j = int(np.searchsorted(ts, t2 - hi, side='left'))
            if j < len(ts) and ts[j] <= t2 - lo:
                rows.append((k, pd.Timestamp(t2)))
                break
    return pd.DataFrame(rows, columns=[HOSP, 'late_entry_dttm'])


# ----------------------------------------------------------------------------------------------------------------
# Covariates measured AT the day's first qualifying gas (not the daily minimum, which can come from after proning)
# ----------------------------------------------------------------------------------------------------------------
def covariates_at_gas(days, ph=None, pco2=None, spo2=None, weight=None, height=None, lab_tolerance=pd.Timedelta('30 min'),
                      spo2_tolerance=pd.Timedelta('1 hour')):
    """Adds prone_ph, prone_pco2 (arterial values from the same draw: the latest value AT OR BEFORE the gas, within lab_tolerance),
    prone_sf_ratio (latest SpO2 at or before the gas within spo2_tolerance, divided by the FiO2 of the gas hour) and prone_bmi (latest
    weight at or before the gas, no tolerance, over the patient's height) to a qualifying_days() frame. Nothing recorded after the gas is
    ever used (11/03: a value after the gas can reflect proning, which is the outcome).
    ph / pco2: HOSP, lab_dttm, value.  spo2: HOSP, spo2_dttm, spo2.  weight: HOSP, weight_dttm, weight_kg.  height: HOSP, height_cm.
    Missing stays NaN (the regression notebook imputes it)."""
    d = days.sort_values('first_gas_dttm').copy()
    for name, tab, vcol, tcol in (('prone_ph', ph, 'value', 'lab_dttm'), ('prone_pco2', pco2, 'value', 'lab_dttm')):
        if tab is None or tab.empty:
            d[name] = np.nan
            continue
        r = tab[[HOSP, tcol, vcol]].sort_values(tcol).rename(columns={vcol: name})
        d = pd.merge_asof(d, r, by=HOSP, left_on='first_gas_dttm', right_on=tcol, direction='backward', tolerance=lab_tolerance).drop(columns=tcol)
    if spo2 is None or spo2.empty:
        d['prone_sf_ratio'] = np.nan
    else:
        s = spo2[[HOSP, 'spo2_dttm', 'spo2']].sort_values('spo2_dttm')
        d = pd.merge_asof(d, s, by=HOSP, left_on='first_gas_dttm', right_on='spo2_dttm', direction='backward', tolerance=spo2_tolerance)
        d['prone_sf_ratio'] = d['spo2'] / d['fio2_first']
        d = d.drop(columns=['spo2', 'spo2_dttm'])
    if weight is None or weight.empty or height is None or height.empty:
        d['prone_bmi'] = np.nan
    else:
        w = weight[[HOSP, 'weight_dttm', 'weight_kg']].sort_values('weight_dttm')
        d = pd.merge_asof(d, w, by=HOSP, left_on='first_gas_dttm', right_on='weight_dttm', direction='backward')
        d = d.merge(height[[HOSP, 'height_cm']].drop_duplicates(HOSP), on=HOSP, how='left')
        d['prone_bmi'] = (d['weight_kg'] / (d['height_cm'] / 100) ** 2).round(2)
        d = d.drop(columns=['weight_kg', 'weight_dttm', 'height_cm'])
    return d.reset_index(drop=True)


def value_in_interval(days, intervals, value_col, out_col, time_col='first_gas_dttm'):
    """Adds out_col = value_col of the interval (HOSP, in_dttm, out_dttm, value_col) that contains time_col (in <= t < out); NaN when
    none does (used for the ICU type at the gas). When stays overlap, the one that started latest wins (the daily icu_type rule)."""
    d = days.reset_index(drop=True).copy()
    iv = intervals[[HOSP, 'in_dttm', 'out_dttm', value_col]].rename(columns={value_col: out_col})
    m = d[[HOSP, time_col]].reset_index().merge(iv, on=HOSP)
    m = m[(m['in_dttm'] <= m[time_col]) & (m[time_col] < m['out_dttm'])].sort_values('in_dttm').drop_duplicates('index', keep='last')
    d[out_col] = d.index.map(m.set_index('index')[out_col])
    return d
