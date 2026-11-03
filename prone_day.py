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
  * COHORT ENTRY (patient level, Barker's definition): a qualifying measurement (physiology only, any hour, prone or
    supine) in hours 0-36 after intubation AND another in hours 36-72 ("sustained"), OR proned within 24 h of the first
    qualifying measurement. What counts as "proned" is a switch (see entry_gate) pending the study team's answer.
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
def qualifying_days(g, episodes):
    """One row per (hospitalization, local date) with >= 1 qualifying supine daytime gas.
    prone_credit: a new prone episode starts in [first qualifying gas, midnight). hours_to_prone is NaN without credit."""
    q = g[g['qualifying']].copy()
    q['date'] = q['abg_dttm'].dt.normalize()
    q = q.sort_values('abg_dttm')
    day = q.groupby([HOSP, 'date']).agg(
        first_gas_dttm=('abg_dttm', 'first'), n_qualifying_gases=('abg_dttm', 'size'),
        pf_ratio_first=('pf_ratio', 'first'), fio2_first=('fio2_set', 'first'), peep_first=('peep_set', 'first'),
        hours_since_intubation_first=('hours_since_intubation', 'first')).reset_index()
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
def _any_time_in_window(times_by_hosp, hosp, t0, hours):
    """For each (hosp, t0): is there a time in [t0, t0 + hours]?"""
    out = np.zeros(len(hosp), dtype=bool)
    span = np.timedelta64(int(hours * 3600), 's')
    empty = np.array([], dtype='datetime64[ns]')
    for n, (h, t) in enumerate(zip(hosp, t0.astype('datetime64[ns]'))):
        s = times_by_hosp.get(h, empty)
        j = int(np.searchsorted(s, t, side='left'))
        out[n] = j < len(s) and s[j] <= t + span
    return out


def entry_gate(g, position, episodes, prone_rule='any_record', early_hours=36, late_hours=72, proned_within_hours=24):
    """Barker's sustained-hypoxemia definition, one row per hospitalization with a qualifying measurement in the first
    late_hours after intubation. Uses gases that meet the PHYSIOLOGY only (any hour, prone or supine).
      sustained: a measurement in hours [0, early_hours) AND one in [early_hours, late_hours)
      proned24:  proned within proned_within_hours of the FIRST qualifying measurement, where
                 prone_rule = 'any_record': any prone position record in [gas, gas + 24 h], or already prone at the gas
                 prone_rule = 'new_start':  a new prone episode starts in [gas, gas + 24 h]
    The rule is a switch because what counts as "proned" is an open question for the study team."""
    if prone_rule not in ('any_record', 'new_start'):
        raise ValueError("prone_rule must be 'any_record' or 'new_start'")
    p = g[g['meets_physiology'] & (g['hours_since_intubation'] >= 0) & (g['hours_since_intubation'] < late_hours)].sort_values('abg_dttm')
    if p.empty:
        return pd.DataFrame(columns=[HOSP, 'first_qualifying_gas_dttm', 'prone_entry_sustained', 'prone_entry_proned24', 'prone_cohort_entry'])
    h = p['hours_since_intubation']
    flags = pd.DataFrame({HOSP: p[HOSP], 'early': h < early_hours, 'late': h >= early_hours}).groupby(HOSP).any()
    # drop_duplicates keeps the FIRST ROW as a whole (groupby().first() would skip a NaN last_position and report a later gas's position)
    first = (p.drop_duplicates(HOSP, keep='first').set_index(HOSP)[['abg_dttm', 'last_position']]
             .rename(columns={'abg_dttm': 'first_qualifying_gas_dttm', 'last_position': 'position_at_first_gas'}))
    out = flags.join(first).reset_index()
    out['prone_entry_sustained'] = out['early'] & out['late']
    t0 = out['first_qualifying_gas_dttm'].values
    if prone_rule == 'any_record':
        recs = {k: np.sort(v['pos_dttm'].values.astype('datetime64[ns]')) for k, v in position[position['position_category'] == 'prone'].groupby(HOSP)}
        in_win = _any_time_in_window(recs, out[HOSP].values, t0, proned_within_hours)
        out['prone_entry_proned24'] = in_win | (out['position_at_first_gas'] == 'prone')
    else:
        starts = {k: np.sort(v['episode_start'].values.astype('datetime64[ns]')) for k, v in episodes.groupby(HOSP)}
        out['prone_entry_proned24'] = _any_time_in_window(starts, out[HOSP].values, t0, proned_within_hours)
    out['prone_cohort_entry'] = out['prone_entry_sustained'] | out['prone_entry_proned24']
    return out[[HOSP, 'first_qualifying_gas_dttm', 'prone_entry_sustained', 'prone_entry_proned24', 'prone_cohort_entry']]
