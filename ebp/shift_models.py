"""SBT and SUP on shifts (plans/261110_plan.md, Phases 5 and 6). Pure pandas/numpy so every rule is unit-tested on hand-built cases
(tests/test_sbt_shifts.py, tests/test_sup_shifts.py). All times are naive local wall-clock.

SBT (Nick, 11/09 and 11/10): one row per (hospitalization, shift D) with S = the shift start (07:00 of D):
  screen 1  [S-6h, S): on IMV the whole window and at S, >= 24 h since intubation, no paralytic running in the window, and the screen at S
            (PEEP < 10, FiO2 < 0.5, pH >= 7.2, SpO2 >= 88; pH/SpO2 only when charted in the prior 6 h; a missing value passes). Strict, as in Nick's email.
  chance 1  [S, S+6h)    chance 2  [S+6h, S+12h): a pressure-support/CPAP or T-piece record with no paralytic running in the 2 h before it, or an
            extubation, counts as a trial.
  screen 2  any IMV record in [S, S+6h) that passes the same screen (own PEEP/FiO2, latest pH/SpO2 with the 6 h staleness rule, >= 24 h since
            intubation, no paralytic running at that record).
  row exists = (E1 and T1) or S2;  sbt_performed = T1 or T2.  A criteria lapse (E1 true, no trial, S2 false) is not a ding: no row.
  non-PS rule (Nick 11/13, scope Casey 11/17): the screen window [S-6h, S) must hold at least screen_min_non_ps_hours (1) of IMV time in a mode
            that is not pressure support / CPAP (held coverage, same cap as screen 1; a T-piece record counts as non-PS). Otherwise the WHOLE shift
            has no SBT row, whatever screen 2 finds. 0 turns the rule off (the 11/12 behavior).
  Comfort care / death within 12 h of extubation: the shift that holds the extubation is removed (no credit, no ding).
SUP (Nick, 11/09 and 11/10): one row per hospitalization still on IMV at hour 48. A GIVEN dose (dose > 0, Nick 11/13) after intubation and before hour 48 credits the
  provider at the dose hour; no such dose dings the provider at hour 48. A daily model for shifts after hour 48 is a sensitivity.
"""
import re
import numpy as np
import pandas as pd

from ebp.shift_logic import HOSP, shift_start, shift_date

HOUR = pd.Timedelta(hours=1)

SBT_DEFAULTS = dict(gap_cap_hours=4, min_hours_since_intubation=24, screen_peep_max=10, screen_fio2_max=0.5, screen_ph_min=7.2, screen_spo2_min=88,
                    screen_lookback_hours=6, ps_threshold=8, peep_threshold=8, paralytic_lookback_hours=2, paralytic_gap_hours=4,
                    screen_window_hours=6, chance_hours=6, apply_limits=False, screen_min_non_ps_hours=1)

_TPIECE = re.compile(r't[- ]?piece')


def sbt_row_logic(e1, s2, t1, t2):
    """(row exists, performed) from the four flags: row = (E1 and T1) or S2; performed = T1 or T2."""
    return bool((e1 and t1) or s2), bool(t1 or t2)


def paralytic_runs(events, gap_hours=4):
    """HOSP, start, end of each paralytic infusion/dose row with dose > 0. A row runs until the next paralytic row of the hospitalization
    (INCLUDING dose = 0 'stop' rows) but no longer than gap_hours. events: HOSP, ts, dose."""
    if events is None or len(events) == 0:
        return pd.DataFrame({HOSP: pd.Series(dtype='str'), 'start': pd.Series(dtype='datetime64[ns]'), 'end': pd.Series(dtype='datetime64[ns]')})
    e = events.sort_values([HOSP, 'ts']).copy()
    e['next_ts'] = e.groupby(HOSP)['ts'].shift(-1)
    cap = e['ts'] + pd.Timedelta(hours=gap_hours)
    e['end'] = np.where(e['next_ts'].isna(), cap, np.minimum(e['next_ts'], cap))
    e = e[e['dose'] > 0]
    return e.rename(columns={'ts': 'start'})[[HOSP, 'start', 'end']].reset_index(drop=True)


def _asof(ts_sorted, vals, t):
    """value of the latest reading at or before t and its time (NaT/NaN when none)."""
    j = int(np.searchsorted(ts_sorted, t, side='right')) - 1
    return (vals[j], ts_sorted[j]) if j >= 0 else (np.nan, None)


def _screen_ok(peep, fio2, t, ph, spo2, c):
    """The screen at time t. peep/fio2 may be NaN (pass). ph / spo2: (ts array, value array) or None."""
    if not (np.isnan(peep) or peep < c['screen_peep_max']):
        return False
    if not (np.isnan(fio2) or fio2 < c['screen_fio2_max']):
        return False
    for tab, mn in ((ph, c['screen_ph_min']), (spo2, c['screen_spo2_min'])):
        if tab is None or len(tab[0]) == 0:
            continue
        v, tv = _asof(tab[0], tab[1], t)
        if tv is None or np.isnan(v):
            continue
        if (t - tv) <= np.timedelta64(int(c['screen_lookback_hours'] * 3600), 's') and v < mn:
            return False
    return True


def sbt_shifts(shifts, resp, intubation, paralytic=None, ph=None, spo2=None, extubation=None, start_hour=7, **overrides):
    """One row per (hospitalization, shift) that has an SBT opportunity (see the module docstring).
    shifts:      HOSP, date (the shift date D); the shift start is D + start_hour.
    resp:        HOSP, ts, mode_category, mode_name, pressure_support_set, peep_set, fio2_set  (IMV records of episode 1)
    intubation:  HOSP, intubation_local
    paralytic:   HOSP, ts, dose (continuous and intermittent paralytic rows)
    ph / spo2:   HOSP, ts, value (already range-filtered by the caller: pH 6.5 to 7.8, SpO2 50 to 100)
    extubation:  HOSP, extubation_time (end of episode 1 when a non-IMV, non-trach record follows within 24 h), excluded (comfort care or
                 death within 12 h of extubation).
    Returns HOSP, date, sbt_eligible, met_time, sbt_e1, sbt_s2, sbt_t1_with_limits, sbt_t1_without_limits, sbt_t2_with_limits, sbt_t2_without_limits,
    sbt_extubated, sbt_trial_without_limits (a charted trial, extubation not counted), sbt_performed_with_limits, sbt_performed_without_limits, sbt_performed,
    sbt_ps_at_screen, sbt_screen_non_ps_hours (charted IMV hours in the screen window on a mode other than PS/CPAP; the 4-of-6 sensitivity, Nick 11/24, keeps rows
    with >= 4; uncharted time never counts, so a window with fewer charted hours cannot pass), sbt_screen_charted_hours (charted IMV hours in the window).
    The non-PS rule's removals are counted in out.attrs['non_ps_rule'] (aggregate): shifts removed, of them credited under the old rule, and
    whether their window was fully charted (PS/CPAP throughout, or under the minimum of non-PS time) or partly uncharted (gaps beyond the hold cap);
    out.attrs['non_ps_removed_keys'] lists the removed (HOSP, date) pairs for aggregate counts (by race)."""
    c = {**SBT_DEFAULTS, **overrides}
    non_ps_min = np.timedelta64(int(round(c['screen_min_non_ps_hours'] * 3600)), 's')
    removed = dict(shifts_removed=0, removed_credited_under_old_rule=0, removed_with_extubation_in_chances=0, removed_window_fully_charted=0,
                   removed_window_partly_uncharted=0)
    removed_keys = []
    cap = np.timedelta64(int(c['gap_cap_hours'] * 3600), 's')
    para = paralytic_runs(paralytic, c['paralytic_gap_hours'])
    para_by = {k: (v['start'].to_numpy('datetime64[ns]'), v['end'].to_numpy('datetime64[ns]')) for k, v in para.groupby(HOSP)}
    ph_by = {k: (v.sort_values('ts')['ts'].to_numpy('datetime64[ns]'), v.sort_values('ts')['value'].to_numpy(float)) for k, v in ph.groupby(HOSP)} if ph is not None and len(ph) else {}
    sp_by = {k: (v.sort_values('ts')['ts'].to_numpy('datetime64[ns]'), v.sort_values('ts')['value'].to_numpy(float)) for k, v in spo2.groupby(HOSP)} if spo2 is not None and len(spo2) else {}
    intub = intubation.set_index(HOSP)['intubation_local'].to_dict()
    ext = {}
    if extubation is not None and len(extubation):
        ext = {r.hospitalizations_joined_id: (r.extubation_time, bool(r.excluded)) for r in extubation.itertuples(index=False)}
    resp_by = {k: v.sort_values('ts') for k, v in resp.groupby(HOSP)}
    sh = shifts[[HOSP, 'date']].drop_duplicates()
    sh_by = {k: v['date'].tolist() for k, v in sh.groupby(HOSP)}
    t_min = np.timedelta64(int(c['min_hours_since_intubation'] * 3600), 's')
    rows = []
    for hid, dates in sh_by.items():
        rb = resp_by.get(hid)
        if rb is None or hid not in intub:
            continue
        ts = rb['ts'].to_numpy('datetime64[ns]')
        n = len(ts)
        end = ts.copy()
        if n > 1:
            end[:-1] = np.minimum(ts[1:], ts[:-1] + cap)              # each record holds until the next, capped; the last record holds nothing
        peep = rb['peep_set'].to_numpy(float)
        fio2 = rb['fio2_set'].to_numpy(float)
        psv = rb['pressure_support_set'].to_numpy(float)
        mc = rb['mode_category'].fillna('').str.lower().to_numpy()
        mn = rb['mode_name'].fillna('').str.lower().to_numpy()
        is_ps = np.array([('pressure support' in a) or ('cpap' in a) for a in mc], dtype=bool)
        is_t = np.array([bool(_TPIECE.search(a)) for a in mn], dtype=bool)
        within = (psv <= c['ps_threshold']) & (peep <= c['peep_threshold'])                # NaN compares False: blank PS fails the limits
        trial_nl = is_ps | is_t
        trial_wl = is_t | (is_ps & within)
        pst, pen = para_by.get(hid, (np.array([], dtype='datetime64[ns]'), np.array([], dtype='datetime64[ns]')))
        phh, spp = ph_by.get(hid), sp_by.get(hid)
        t_int = np.datetime64(intub[hid], 'ns')
        e_time, e_excl = ext.get(hid, (None, False))
        e_np = np.datetime64(e_time, 'ns') if e_time is not None and not pd.isna(e_time) else None

        def para_running_at(t):
            return bool(((pst <= t) & (pen > t)).any())
        def para_overlaps(a, b):
            return bool(((pst < b) & (pen > a)).any())
        def para_blocks_trial(r):
            lb = np.timedelta64(int(c['paralytic_lookback_hours'] * 3600), 's')
            return bool(((pst < r) & (pen > r - lb)).any())

        for d in sorted(dates):
            S = np.datetime64(pd.Timestamp(d) + pd.Timedelta(hours=start_hour), 'ns')
            w0 = S - np.timedelta64(int(c['screen_window_hours'] * 3600), 's')
            c1 = S + np.timedelta64(int(c['chance_hours'] * 3600), 's')
            c2 = c1 + np.timedelta64(int(c['chance_hours'] * 3600), 's')
            if e_np is not None and e_excl and S <= e_np < S + np.timedelta64(24 * 3600, 's'):
                continue                                                                      # the shift that holds the extubation (S .. S+24h)
            # ---- screen 1
            held = np.maximum(np.timedelta64(0, 's'), np.minimum(end, S) - np.maximum(ts, w0)) if n else np.array([], dtype='timedelta64[ns]')
            cov = held.sum() if n else np.timedelta64(0, 's')
            cov_non_ps = held[~is_ps | is_t].sum() if n else np.timedelta64(0, 's')  # IMV time in the window on a mode that is not PS/CPAP (a T-piece counts as non-PS)
            on_at_S = bool((((ts <= S) & (S < end)) | (ts == S)).any())
            j = int(np.searchsorted(ts, S, side='right')) - 1
            e1 = False
            if j >= 0 and on_at_S and (S - t_int) >= t_min and cov >= (S - w0) and not para_overlaps(w0, S):
                e1 = _screen_ok(peep[j], fio2[j], S, phh, spp, c)
            # ---- screen 2 and trials
            in1 = (ts >= S) & (ts < c1)
            in2 = (ts >= c1) & (ts < c2)
            s2 = False
            for i in np.where(in1)[0]:
                if (ts[i] - t_int) >= t_min and not para_running_at(ts[i]) and _screen_ok(peep[i], fio2[i], ts[i], phh, spp, c):
                    s2 = True
                    break
            def trial(mask, flag):
                return any(flag[i] and not para_blocks_trial(ts[i]) for i in np.where(mask)[0])
            t1_nl, t1_wl = trial(in1, trial_nl), trial(in1, trial_wl)
            t2_nl, t2_wl = trial(in2, trial_nl), trial(in2, trial_wl)
            ex1 = e_np is not None and not e_excl and S <= e_np < c1
            ex2 = e_np is not None and not e_excl and c1 <= e_np < c2
            trial_only_nl = bool(t1_nl or t2_nl)                                  # a charted PS/CPAP/T-piece trial, before extubation is added as credit
            t1_nl, t1_wl, t2_nl, t2_wl = t1_nl or ex1, t1_wl or ex1, t2_nl or ex2, t2_wl or ex2
            t1p = t1_wl if c['apply_limits'] else t1_nl
            t2p = t2_wl if c['apply_limits'] else t2_nl
            row, performed = sbt_row_logic(e1, s2, t1p, t2p)
            if not row:
                continue
            if non_ps_min > np.timedelta64(0, 's') and cov_non_ps < non_ps_min:
                removed_keys.append((hid, pd.Timestamp(d), bool(performed)))
                removed['shifts_removed'] += 1                                    # the whole shift is out (Casey 11/17), screen 2 cannot bring it back
                removed['removed_credited_under_old_rule'] += int(performed)
                removed['removed_with_extubation_in_chances'] += int(bool(ex1 or ex2))   # weaned on PS overnight, extubated in the morning: removed too
                if cov >= (S - w0):
                    removed['removed_window_fully_charted'] += 1
                else:
                    removed['removed_window_partly_uncharted'] += 1
                continue
            # a patient resting on pressure support: the latest IMV record at or before the screen is already PS/CPAP
            ps_at_screen = bool(j >= 0 and is_ps[j])
            rows.append(dict(hospitalizations_joined_id=hid, date=pd.Timestamp(d), sbt_eligible=True, met_time=pd.Timestamp(S),
                             sbt_e1=e1, sbt_s2=s2, sbt_t1_with_limits=t1_wl, sbt_t1_without_limits=t1_nl,
                             sbt_t2_with_limits=t2_wl, sbt_t2_without_limits=t2_nl, sbt_extubated=bool(ex1 or ex2), sbt_trial_without_limits=trial_only_nl,
                             sbt_performed_with_limits=bool(t1_wl or t2_wl), sbt_performed_without_limits=bool(t1_nl or t2_nl),
                             sbt_performed=performed, sbt_ps_at_screen=ps_at_screen,
                             sbt_screen_non_ps_hours=float(cov_non_ps / np.timedelta64(1, 's')) / 3600.0,
                             sbt_screen_charted_hours=float(cov / np.timedelta64(1, 's')) / 3600.0))
    cols = [HOSP, 'date', 'sbt_eligible', 'met_time', 'sbt_e1', 'sbt_s2', 'sbt_t1_with_limits', 'sbt_t1_without_limits', 'sbt_t2_with_limits',
            'sbt_t2_without_limits', 'sbt_extubated', 'sbt_trial_without_limits', 'sbt_performed_with_limits', 'sbt_performed_without_limits', 'sbt_performed', 'sbt_ps_at_screen', 'sbt_screen_non_ps_hours',
            'sbt_screen_charted_hours']
    out = pd.DataFrame(rows, columns=cols)
    out.attrs['non_ps_rule'] = removed
    # the removed shifts themselves (hospitalization, shift date, credited under the old rule): aggregated by race in the wrangler, never written as rows
    out.attrs['non_ps_removed_keys'] = pd.DataFrame(removed_keys, columns=[HOSP, 'date', 'removed_credited_under_old_rule'])
    return out


# ----------------------------------------------------------------------------------------------------------------
# SUP
# ----------------------------------------------------------------------------------------------------------------
SUP_ROW_COLUMNS = [HOSP, 'date', 'shift_start', 'provider', 'sup', 'sup_attribution_dttm', 'sup_first_dose_dttm', 'sup_hours_to_first_dose',
                   'sup_cov_start', 'sup_cov_end']


def _prov_lookup(provider_by_hour):
    return provider_by_hour.drop_duplicates([HOSP, 'hour_ts'], keep='last').set_index([HOSP, 'hour_ts'])['provider']


def given_doses(doses, not_given_actions=('not_given', 'held', 'missed', 'refused', 'cancelled', 'canceled', 'hold', 'stopped'), require_dose=True):
    """Keep GIVEN doses only: mar_action_category not in the not-given list (case-insensitive; NaN counts as given) and a dose must be present:
    dose > 0 (Nick 11/13: "a dose has to be there"; a missing or zero dose does not count). require_dose=False restores the 11/12 rule, where a
    missing dose counted as given (kept only to count how many rows the rule changes). doses: HOSP, ts, mar_action_category, dose (+ any other columns)."""
    a = doses['mar_action_category'].fillna('').astype(str).str.lower()
    ok = ~a.isin([x.lower() for x in not_given_actions])
    d = pd.to_numeric(doses['dose'], errors='coerce')
    ok &= (d > 0) if require_dose else (d.isna() | (d > 0))
    return doses[ok]


def sup_rows(cohort, doses, provider_by_hour, runway_hours=48, start_hour=None):
    """One row per hospitalization still on IMV at hour `runway_hours` after intubation.
    cohort: HOSP, intubation_local, ep1_end_local (a hospitalization qualifies when intubation + runway <= ep1_end_local).
    doses:  GIVEN doses only (use given_doses first): HOSP, ts.
    Credit (sup = True): the earliest dose in [intubation, intubation + 48 h); the provider is the one at that dose's hour. A dose before intubation is
    ignored. Ding (sup = False): no such dose; the provider at the hour that contains hour 48. date / shift_start are those of the attribution time."""
    c = cohort.copy()
    c['hour48'] = c['intubation_local'] + pd.Timedelta(hours=runway_hours)
    c = c[c['hour48'] <= c['ep1_end_local']]
    prov = _prov_lookup(provider_by_hour)
    d = doses[[HOSP, 'ts']].merge(c[[HOSP, 'intubation_local', 'hour48']], on=HOSP, how='inner')
    d = d[(d['ts'] >= d['intubation_local']) & (d['ts'] < d['hour48'])]
    first = d.groupby(HOSP)['ts'].min().rename('first_dose')
    c = c.merge(first, on=HOSP, how='left')
    c['sup'] = c['first_dose'].notna()
    c['attr'] = c['first_dose'].where(c['sup'], c['hour48'])
    c['provider'] = [prov.get((h, t.floor('h')), np.nan) for h, t in zip(c[HOSP], c['attr'])]
    c['date'] = shift_date(c['attr'], start_hour)
    c['shift_start'] = shift_start(c['attr'], start_hour)
    c['sup_hours_to_first_dose'] = (c['first_dose'] - c['intubation_local']) / HOUR
    out = c.rename(columns={'attr': 'sup_attribution_dttm', 'first_dose': 'sup_first_dose_dttm'})
    out['sup_cov_start'] = out['intubation_local']
    out['sup_cov_end'] = out['intubation_local'] + pd.Timedelta(hours=24)
    return out[SUP_ROW_COLUMNS].reset_index(drop=True)


def sup_daily_after_48(shifts, cohort, doses, runway_hours=48, start_hour=None):
    """Sensitivity: the daily model after the runway. One row per shift whose START is at or after hour 48 (shifts: HOSP, date, shift_start,
    provider), outcome sup_daily = any GIVEN dose in [shift_start, shift_start + 24 h). cohort: HOSP, intubation_local."""
    s = shifts.merge(cohort[[HOSP, 'intubation_local']], on=HOSP, how='inner')
    s = s[s['shift_start'] >= s['intubation_local'] + pd.Timedelta(hours=runway_hours)].copy()
    dd = doses[[HOSP, 'ts']]
    m = s[[HOSP, 'shift_start']].reset_index().merge(dd, on=HOSP, how='left')
    hit = m[(m['ts'] >= m['shift_start']) & (m['ts'] < m['shift_start'] + pd.Timedelta(hours=24))]['index'].unique()
    s['sup_daily'] = s.index.isin(hit)
    return s.drop(columns='intubation_local').reset_index(drop=True)


# ----------------------------------------------------------------------------------------------------------------
# Transfers admitted already ventilated (Nick 11/13, N15; definition Casey 11/17)
# ----------------------------------------------------------------------------------------------------------------
def transfer_flag(adm, transfer_types=('osh', 'facility'), within_hours=2):
    """One row per hospitalization: arrived_ventilated_transfer = admission_type_category (case-insensitive) is a transfer type AND the first
    IMV record is at most `within_hours` after the admission time. A first IMV record charted BEFORE the admission time (negative hours, e.g. in
    the ED) also counts. A hospitalization with no IMV record or no admission time is not flagged.
    adm: HOSP, admission_type_category, hours_admit_to_first_imv. Returns HOSP, admission_type_category, hours_admit_to_first_imv,
    arrived_ventilated_transfer."""
    out = adm[[HOSP, 'admission_type_category', 'hours_admit_to_first_imv']].copy()
    t = out['admission_type_category'].fillna('').astype(str).str.strip().str.lower()
    h = pd.to_numeric(out['hours_admit_to_first_imv'], errors='coerce')
    out['arrived_ventilated_transfer'] = (t.isin([x.lower() for x in transfer_types]) & (h <= within_hours)).astype(bool)
    return out
