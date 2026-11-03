"""Day-level prone-positioning opportunity logic (pure pandas/numpy, no DuckDB).

Used by vent_ebp_wrangler.ipynb; kept in a module so it can be unit-tested on hand-built cases
(tests/test_prone_day.py) instead of only against data. All timestamps are naive local time.

Design (see plans/261029_plan.md and proning_methods.md):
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
def pair_gases_with_vent_hour(po2, hourly, tolerance=pd.Timedelta('1 hour')):
    """Pair each arterial PaO2 with the hourly IMV row of the hour that CONTAINS the draw (backward as-of on the hour
    start). Backward on purpose: a nearest match can pick the next hour's settings, so FiO2 raised because the gas was
    poor would decide eligibility. po2: HOSP, abg_dttm, po2_arterial. hourly: HOSP, hour_ts, fio2_set, peep_set (+ any
    other columns, e.g. hospital_id)."""
    out = pd.merge_asof(po2.sort_values('abg_dttm'), hourly.sort_values('hour_ts'), by=HOSP,
                        left_on='abg_dttm', right_on='hour_ts', direction='backward', tolerance=tolerance)
    out = out[out['hour_ts'].notna()].copy()
    out['pf_ratio'] = out['po2_arterial'] / out['fio2_set']
    return out[out['pf_ratio'].notna()].reset_index(drop=True)


def add_supine_flag(gases, position):
    """Adds last_position (latest position record at or before the draw; NaN if none)."""
    pos = (position.rename(columns={'pos_dttm': 'last_pos_dttm', 'position_category': 'last_position'})
           [[HOSP, 'last_pos_dttm', 'last_position']].sort_values('last_pos_dttm'))
    out = pd.merge_asof(gases.sort_values('abg_dttm'), pos, by=HOSP, left_on='abg_dttm', right_on='last_pos_dttm',
                        direction='backward')
    return out.reset_index(drop=True)


def drop_gases_from(gases, first_times, col):
    """Drop gases at or after a hospitalization's first ECMO / tracheostomy record. first_times: HOSP + col."""
    m = gases.merge(first_times[[HOSP, col]], on=HOSP, how='left')
    return m[~(m[col].notna() & (m['abg_dttm'] >= m[col]))].drop(columns=col).reset_index(drop=True)


def flag_gases(gases, intubation, pf_max=150, fio2_min=0.6, peep_min=5, start_hour=7, end_hour=17):
    """Per-gas flags. meets_physiology is the physiology alone (any hour, any position); qualifying adds the daytime
    window [start_hour, end_hour) and supine. intubation: HOSP + intubation_local (first IMV record)."""
    g = gases.merge(intubation[[HOSP, 'intubation_local']], on=HOSP, how='left') if 'intubation_local' not in gases else gases.copy()
    g['hours_since_intubation'] = (g['abg_dttm'] - g['intubation_local']) / pd.Timedelta(hours=1)
    g['meets_physiology'] = (g['pf_ratio'] <= pf_max) & (g['fio2_set'] >= fio2_min) & (g['peep_set'] >= peep_min)
    tod = g['abg_dttm'] - g['abg_dttm'].dt.normalize()
    g['in_window'] = (tod >= pd.Timedelta(hours=start_hour)) & (tod < pd.Timedelta(hours=end_hour))
    g['supine'] = g['last_position'] == 'not_prone'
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


def add_day_complete(days, info):
    """day_complete = credited, or the rest of the local day was observable: the vent episode, ECMO, discharge and
    death did not cut it short. info: HOSP, ep1_end_local, discharge_local, death_date, ecmo_first_dttm.
    death_date is a DATE: CLIF death_dttm is set to 00:00 of the day of death, so it is compared by date only (a
    timestamp comparison would end the window at midnight of the death day)."""
    d = days.merge(info[[HOSP, 'ep1_end_local', 'discharge_local', 'death_date', 'ecmo_first_dttm']], on=HOSP, how='left')
    ends = d[['day_end', 'ep1_end_local', 'discharge_local', 'ecmo_first_dttm']].min(axis=1)
    died_that_day = d['death_date'].notna() & (pd.to_datetime(d['death_date']).dt.normalize() == d['date'])
    # ep1_end_local is the END of the last ventilated hour (hh:59:59), so vent through hour 23 observed the whole day:
    # allow one second of slack before calling the day cut short
    d['day_complete'] = d['prone_credit'] | ((ends >= d['day_end'] - pd.Timedelta(seconds=1)) & ~died_that_day)
    return d.drop(columns=['ep1_end_local', 'discharge_local', 'death_date', 'ecmo_first_dttm'])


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
               proned_within_hours=24, procedural=None, procedural_hours=48):
    """Day-one cohort entry, one row per hospitalization with a qualifying measurement after intubation. Uses gases that meet the
    PHYSIOLOGY only (any hour, prone or supine).
      first_in_window: the FIRST qualifying measurement is within first_within_hours of intubation (hours 0 up to, not including, 36)
      sustained:       first_in_window AND a second qualifying measurement in [first + 12 h, first + 24 h] (both ends inclusive)
      proned24:        first_in_window AND proned within proned_within_hours of the first measurement, where
                         prone_rule = 'any_record': any prone position record in [gas, gas + 24 h], or already prone at the gas
                         prone_rule = 'new_start':  a new prone episode starts in [gas, gas + 24 h]
      procedural:      a procedural ADT stay overlapping [first - procedural_hours, first] -> excluded
      entry = (sustained or proned24) and not procedural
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
    out['prone_cohort_entry'] = (out['prone_entry_sustained'] | out['prone_entry_proned24']) & ~out['prone_entry_procedural']
    return out[ENTRY_COLUMNS]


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


# ----------------------------------------------------------------------------------------------------------------
# Timing diagnostics for the midnight-window discussion (11/03): no rule changes, counts only
# ----------------------------------------------------------------------------------------------------------------
def timing_diagnostics(days, episodes, afternoon_hour=12, early_hours=6):
    """Counts for the credit-window discussion. days: qualifying_days() output (needs first_gas_dttm, prone_credit, day_end).
      first gas at/after afternoon_hour: days whose clock to midnight is short (a 16:00 gas has ~8 h, an 08:00 gas ~16 h)
      ding days proned within early_hours after midnight: a ding that a window ending at 06:00 would have credited. Those pronings are
      credited under the current rule to NO ONE on the gas day, and the next day's attending (not the one who saw the gas) owns the day
      they happen on.
    Also returns the first-gas hour table and every prone-episode start between 00:00 and early_hours (any cause)."""
    d = days.copy()
    hour = d['first_gas_dttm'].dt.hour
    out = dict(opportunity_days=len(d),
               first_gas_at_or_after_noon=int((hour >= afternoon_hour).sum()),
               first_gas_at_or_after_14=int((hour >= 14).sum()),
               credited_first_gas_before_noon=int((d['prone_credit'] & (hour < afternoon_hour)).sum()),
               days_first_gas_before_noon=int((hour < afternoon_hour).sum()),
               credited_first_gas_at_or_after_noon=int((d['prone_credit'] & (hour >= afternoon_hour)).sum()))
    starts = {k: np.sort(v['episode_start'].values.astype('datetime64[ns]')) for k, v in episodes.groupby(HOSP)}
    empty = np.array([], dtype='datetime64[ns]')
    ding = d[~d['prone_credit']]
    n = 0
    for pid, end in zip(ding[HOSP].values, ding['day_end'].values.astype('datetime64[ns]')):
        s = starts.get(pid, empty)
        j = int(np.searchsorted(s, end, side='left'))
        n += int(j < len(s) and s[j] < end + np.timedelta64(int(early_hours * 3600), 's'))
    out['ding_days_proned_within_early_hours_after_midnight'] = n
    out['ding_days'] = len(ding)
    es = episodes['episode_start']
    out['prone_episode_starts_total'] = len(episodes)
    out['prone_episode_starts_midnight_to_early_hours'] = int((es.dt.hour < early_hours).sum())
    by_hour = pd.DataFrame({'first_gas_hour': hour, 'credit': d['prone_credit']}).groupby('first_gas_hour')['credit'].agg(['size', 'sum'])
    by_hour.columns = ['opportunity_days', 'credited_days']
    return out, by_hour.reset_index()
