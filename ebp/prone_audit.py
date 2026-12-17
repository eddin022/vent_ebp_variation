"""Attrition and rule-ladder helpers for the prone model (plans/261110_plan.md, Phases 0 and 1; Nick's drop-reason request, 11/09).

Pure pandas, unit-tested in tests/test_prone_audit.py. Nothing here writes files; the wrangler passes counts through the small-cell suppression
helper (ebp_diagnostics._render_counts) before they reach output_to_box/.
"""
import numpy as np
import pandas as pd

from ebp import prone_day as pdy

HOSP = pdy.HOSP


def first_fail_step(df, steps, passed_label='in_model'):
    """steps: ordered list of (name, column). A hospitalization's first_fail_step is the first step whose column is False (or missing/NaN);
    passed_label when every step passes. Returns a Series aligned to df."""
    out = pd.Series(passed_label, index=df.index, dtype=object)
    done = pd.Series(False, index=df.index)
    for name, col in steps:
        ok = df[col].fillna(False).astype(bool)
        hit = ~ok & ~done
        out[hit] = name
        done |= hit
    return out


def gas_criteria_table(gases, pf_max=150, fio2_min=0.6, peep_min=5):
    """Counts of gases by criterion, for 'is it PF, FiO2 or PEEP?'. gases need pf_ratio, fio2_set (or fio2_window_max), peep_set (or peep_window_max).
    alone: gases failing each criterion regardless of the others. first_failing: each gas assigned to ONE criterion in the order PF, FiO2, PEEP.
    peep_blank is a subset of the PEEP failures. Returns a one-row-per-measure frame (measure, n)."""
    fio2 = gases['fio2_window_max'] if 'fio2_window_max' in gases else gases['fio2_set']
    peep = gases['peep_window_max'] if 'peep_window_max' in gases else gases['peep_set']
    f_pf = ~(gases['pf_ratio'] <= pf_max)
    f_fio2 = ~(fio2 >= fio2_min)
    f_peep = ~(peep >= peep_min)
    first = np.where(f_pf, 'pf', np.where(f_fio2, 'fio2', np.where(f_peep, 'peep', 'meets')))
    m = [('gases', len(gases)), ('meets_all', int((first == 'meets').sum())),
         ('fail_pf_alone', int(f_pf.sum())), ('fail_fio2_alone', int(f_fio2.sum())), ('fail_peep_alone', int(f_peep.sum())),
         ('peep_blank', int(peep.isna().sum())),
         ('first_fail_pf', int((first == 'pf').sum())), ('first_fail_fio2', int((first == 'fio2').sum())), ('first_fail_peep', int((first == 'peep').sum()))]
    return pd.DataFrame(m, columns=['measure', 'n'])


def closest_gas_fail_reason(gases, pf_max=150, fio2_min=0.6, peep_min=5):
    """For hospitalizations with no gas meeting the physiology: why did the CLOSEST gas fail (most criteria met, ties to the lowest PF)?
    Reason of that gas, first failing in the order PF, FiO2, PEEP: pf_gt_150, fio2_lt_0.6, peep_blank, peep_lt_5. One row per hospitalization."""
    fio2 = gases['fio2_window_max'] if 'fio2_window_max' in gases else gases['fio2_set']
    peep = gases['peep_window_max'] if 'peep_window_max' in gases else gases['peep_set']
    g = gases[[HOSP, 'pf_ratio']].copy()
    g['ok_pf'], g['ok_fio2'], g['ok_peep'] = g['pf_ratio'] <= pf_max, fio2 >= fio2_min, peep >= peep_min
    g['peep_blank'] = peep.isna()
    g['n_ok'] = g[['ok_pf', 'ok_fio2', 'ok_peep']].sum(axis=1)
    g = g[g['n_ok'] < 3].sort_values([HOSP, 'n_ok', 'pf_ratio'], ascending=[True, False, True]).drop_duplicates(HOSP, keep='first')
    g['gas_fail_reason'] = np.where(~g['ok_pf'], f'pf_gt_{pf_max}', np.where(~g['ok_fio2'], f'fio2_lt_{fio2_min}',
                                    np.where(g['peep_blank'], 'peep_blank', f'peep_lt_{peep_min}')))
    return g[[HOSP, 'gas_fail_reason']].reset_index(drop=True)


# ----------------------------------------------------------------------------------------------------------------
# Rule ladder (cumulative scenarios, day-level definitions of 11/04 so each step changes one rule)
# ----------------------------------------------------------------------------------------------------------------
LADDER_SCENARIOS = [
    ('S0', '11/04 rules: legacy pairing, strict position, 36 h / 12-24 h gate, procedural excluded'),
    ('S1', 'S0 + no earlier position record means supine unless the first documented position is prone'),
    ('S2', 'S1 + FiO2/PEEP from the draw hour and the 2 h before (fallback hours as specified)'),
    ('S3', 'S2 + Barker entry windows (0-36 h and 36-72 h, or one gas plus proned within 24 h)'),
    ('S4', 'S3 + procedural-location exclusion dropped'),
]


def rule_ladder(po2, hourly, position, vent_times, ecmo_first, trach_first, procedural=None, day_attending=None, min_days=10,
                window='before_2h'):
    """One row per scenario with: gases paired, gases meeting the physiology, hospitalizations with a physiology gas, hospitalizations passing the
    gate, opportunity days (11/04 day definition: qualifying supine daytime gas, restricted to gate-passing hospitalizations), credited days,
    and attendings with >= min_days opportunity days (needs day_attending: HOSP, date, provider; NaN otherwise).
    po2: HOSP, abg_dttm, po2_arterial.  hourly: HOSP, hour_ts, fio2_set, peep_set.  position: HOSP, pos_dttm, position_category.
    vent_times: HOSP, intubation_local, ep1_end_local.  ecmo_first / trach_first: HOSP + ecmo_first_dttm / trach_first_dttm.
    procedural: HOSP, in_dttm, out_dttm (procedural ADT stays)."""
    episodes = pdy.build_prone_episodes(position)
    rows = []
    for name, desc in LADDER_SCENARIOS:
        legacy_pair = name == 'S0' or name == 'S1'
        gases = pdy.pair_gases_legacy(po2, hourly) if legacy_pair else pdy.pair_gases_with_vent_hour(po2, hourly, window=window)
        n_paired = len(gases)
        gases = gases.merge(vent_times[[HOSP, 'intubation_local', 'ep1_end_local']], on=HOSP, how='inner')
        gases = gases[(gases['abg_dttm'] >= gases['intubation_local']) & (gases['abg_dttm'] <= gases['ep1_end_local'])]
        gases = pdy.drop_gases_from(gases, ecmo_first, 'ecmo_first_dttm')
        gases = pdy.drop_gases_from(gases, trach_first, 'trach_first_dttm')
        gases = pdy.add_supine_flag(gases, position)
        rule = 'strict' if name == 'S0' else 'first_documented'
        g = pdy.flag_gases(gases, None, supine_rule=rule)
        phys = g[g['meets_physiology'] & (g['hours_since_intubation'] >= 0)]
        if name in ('S0', 'S1', 'S2'):
            gate = pdy.entry_gate(g, position, episodes, procedural=procedural)
            passed = gate.loc[gate['prone_cohort_entry'], HOSP]
        else:
            gate = pdy.time0_gate(g, position, episodes, procedural=procedural, procedural_exclude=(name == 'S3'))
            passed = gate.loc[gate['prone_cohort_entry'], HOSP]
        days = pdy.qualifying_days(g, episodes)
        days = days[days[HOSP].isin(set(passed))]
        n_att = np.nan
        if day_attending is not None and len(days):
            dd = days.merge(day_attending, on=[HOSP, 'date'], how='inner')
            n_att = int((dd.groupby('provider').size() >= min_days).sum())
        rows.append(dict(scenario=name, description=desc, gases_paired=n_paired, gases_meet_physiology=len(phys),
                         hosp_with_physiology_gas=phys[HOSP].nunique(), hosp_passing_gate=int(len(set(passed))),
                         opportunity_days=len(days), credited_days=int(days['prone_credit'].sum()) if len(days) else 0,
                         attendings_with_min_days=n_att))
    return pd.DataFrame(rows)


# ----------------------------------------------------------------------------------------------------------------
# Phase 0 checks on the upstream tables (the shifted provider column and the hourly vent table)
# ----------------------------------------------------------------------------------------------------------------
def provider_table_checks(provider_by_hour, start_hour=7):
    """Does prov_npi_shifted look like a 7a-7a column? provider_by_hour: HOSP, hour_ts (naive local), provider (NaN when missing).
    Returns a dict: rows, rows_with_provider, shifts, share_shifts_with_more_than_one_provider (expect ~0 apart from the admission shift), and
    change_hour_counts: for each hour of the day, how many times the provider CHANGES between consecutive hours at that hour (expect all at start_hour,
    apart from admission hours), share_changes_at_start_hour, duplicate_hours (rows per HOSP and hour above 1)."""
    p = provider_by_hour.sort_values([HOSP, 'hour_ts']).copy()
    dup = int(p.duplicated([HOSP, 'hour_ts']).sum())
    p = p.drop_duplicates([HOSP, 'hour_ts'], keep='last')
    p['shift'] = ((p['hour_ts'] - pd.Timedelta(hours=start_hour)).dt.normalize())
    g = p.dropna(subset=['provider']).groupby([HOSP, 'shift'])['provider'].nunique()
    prev = p.groupby(HOSP)['provider'].shift(1)
    consecutive = (p.groupby(HOSP)['hour_ts'].diff() == pd.Timedelta(hours=1))
    chg = p[consecutive & p['provider'].notna() & prev.notna() & (p['provider'] != prev)]
    by_hour = chg['hour_ts'].dt.hour.value_counts().sort_index().to_dict()
    n_chg = int(sum(by_hour.values()))
    return dict(rows=len(p), rows_with_provider=int(p['provider'].notna().sum()), shifts=int(len(g)),
                share_shifts_with_more_than_one_provider=float((g > 1).mean()) if len(g) else float('nan'),
                change_hour_counts=by_hour, share_changes_at_start_hour=(by_hour.get(start_hour, 0) / n_chg) if n_chg else float('nan'),
                duplicate_hours=dup)


def fio2_unit_check(fio2_series, max_median=1.5):
    """The hourly table's fio2_set must be a FRACTION (CLIF reference unit). A median above max_median means percent: every gas would then
    'meet' FiO2 >= 0.6 and PF = PaO2 / 60 would be below 150 (review m4). Returns (ok, median)."""
    med = float(pd.Series(fio2_series).dropna().median()) if len(pd.Series(fio2_series).dropna()) else float('nan')
    return (bool(med <= max_median) if med == med else True), med


# ---- Prone rows with no shift row (11/20 review: 157; 261125: 42 Time 0 rows for an unlisted reason; plan 261125 A3; plan 261214 A) ----
UNLINKED_REASONS = ('trach_shift_or_later', 'ecmo_shift_or_later', 'no_icu_imv_hour_in_shift', 'age_under_18', 'hospital_unmapped_or_deleted',
                    'no_attending', 'shift_attending_fails_base_rule', 'other_shift_missing')
# Plan 261214 A (Casey 12/01: keep the 42 rows): a Time 0 row whose shift is missing only because of WHO was on at the shift's first hour, or because the gas came just
# before the ICU hours, moves to the hospitalization's next shift row, as the SUP hour-48 rows already do. The excluding reasons (trach / ECMO from that shift on, age,
# hospital) still drop the row.
RELINK_REASONS = ('no_icu_imv_hour_in_shift', 'no_attending', 'shift_attending_fails_base_rule')


def unlinked_reasons(unl, trach_first, ecmo_first, shifts_before_final_exclusions, icu_imv_hours, start_hour=7):
    """Why a prone row (HOSP, date) has no row in the final shift table. First match wins, in UNLINKED_REASONS order:
    trach_shift_or_later / ecmo_shift_or_later : the row's shift is at or after the shift holding the first tracheostomy / ECMO record (excluded shifts);
    no_icu_imv_hour_in_shift : the hospitalization has no ICU IMV hour in that shift, so the shift table never had it (e.g. a gas drawn just before ICU arrival
                               and paired with an ICU vent hour of the next shift, within the 2 h pairing window);
    age_under_18 / hospital_unmapped_or_deleted / no_attending : the shift was in the table before the final exclusions (cell "Final exclusion criteria") and
                               was removed by that filter;
    shift_attending_fails_base_rule : the shift has ICU IMV hours but was not in the table before the final exclusions either. The only filter before them is the
                               base rule's inner join (cell 9): the attending at the shift's FIRST IMV hour fails the >= 25 first-shift rule or is missing, while
                               the Time 0 row belongs to the attending at the gas or the prone start (261130: all 42 such rows);
    other_shift_missing      : none of the above (should be 0).
    unl: HOSP, date. trach_first: HOSP, trach_first_dttm. ecmo_first: HOSP, ecmo_first_dttm. shifts_before_final_exclusions: HOSP, date, age, hospital_id,
    prov_npi_shifted (one row per shift, taken just before the final exclusions). icu_imv_hours: HOSP, hour_ts (naive local). Returns a numpy array of reasons."""
    u = unl[[HOSP, 'date']].copy()
    u['_d'] = pd.to_datetime(u['date']).dt.normalize()
    u = u.merge(trach_first[[HOSP, 'trach_first_dttm']], on=HOSP, how='left').merge(ecmo_first[[HOSP, 'ecmo_first_dttm']], on=HOSP, how='left')
    tr = (pd.to_datetime(u['trach_first_dttm']) - pd.Timedelta(hours=start_hour)).dt.normalize()
    ec = (pd.to_datetime(u['ecmo_first_dttm']) - pd.Timedelta(hours=start_hour)).dt.normalize()
    ih = icu_imv_hours[[HOSP, 'hour_ts']].copy()
    ih['_d'] = (pd.to_datetime(ih['hour_ts']) - pd.Timedelta(hours=start_hour)).dt.normalize()
    has_icu = u.set_index([HOSP, '_d']).index.isin(ih.drop_duplicates([HOSP, '_d']).set_index([HOSP, '_d']).index)
    s = shifts_before_final_exclusions[[HOSP, 'date', 'age', 'hospital_id', 'prov_npi_shifted']].copy()
    s['_d'] = pd.to_datetime(s['date']).dt.normalize()
    s = s.drop_duplicates([HOSP, '_d']).drop(columns='date')
    m = u[[HOSP, '_d']].merge(s.assign(_in=True), on=[HOSP, '_d'], how='left')
    in_pre = m['_in'].notna().to_numpy()
    age_bad = in_pre & ~(pd.to_numeric(m['age'], errors='coerce') >= 18).to_numpy()
    hosp_bad = in_pre & (m['hospital_id'].isna() | (m['hospital_id'].astype(str) == 'delete')).to_numpy()
    prov = m['prov_npi_shifted']
    prov_bad = in_pre & (prov.isna() | prov.astype(str).isin(['None', 'none', 'nan'])).to_numpy()
    conds = [(tr <= u['_d']).to_numpy(), (ec <= u['_d']).to_numpy(), ~has_icu, age_bad, hosp_bad, prov_bad, ~in_pre]
    return np.select(conds, list(UNLINKED_REASONS[:-1]), default='other_shift_missing')


def relink_time0_to_next_shift(unl, reasons, shift_keys, occupied_keys):
    """Plan 261214 A. For the unlinked prone rows `unl` (HOSP, date, prone_phase) with their `reasons` (unlinked_reasons), move each Time 0 row whose reason is in
    RELINK_REASONS to the hospitalization's NEXT shift row: the first (HOSP, date) of `shift_keys` (the final shift table) strictly after the row's date. The move is
    refused when that next shift row already holds a prone row (`occupied_keys`: HOSP, date of the linked prone rows), so a Time 0 row never lands on a shift-phase
    row and never skips past one. Shift-phase rows and the other reasons are not moved.
    Returns (new_date, status), aligned with unl: new_date is the target date (NaT when not moved); status is 'moved', 'next_shift_taken', 'no_later_shift' or
    'not_moved' (a shift-phase row or another reason)."""
    n = len(unl)
    status = np.full(n, 'not_moved', dtype=object)
    new_date = pd.Series(pd.NaT, index=unl.index, dtype='datetime64[ns]')
    if n == 0:
        return new_date, status
    u = unl[[HOSP]].copy()
    u['_d'] = pd.to_datetime(unl['date']).dt.normalize().astype('datetime64[ns]')
    u['_i'] = np.arange(n)
    elig = (unl['prone_phase'].astype(str) == 'time0').to_numpy() & np.isin(np.asarray(reasons, dtype=object), RELINK_REASONS)
    if not elig.any():
        return new_date, status
    k = shift_keys[[HOSP, 'date']].copy()
    k['_next'] = pd.to_datetime(k['date']).dt.normalize().astype('datetime64[ns]')
    k = k[[HOSP, '_next']].drop_duplicates().sort_values('_next')
    e = pd.merge_asof(u[elig].sort_values('_d'), k, by=HOSP, left_on='_d', right_on='_next', direction='forward', allow_exact_matches=False)
    occ = occupied_keys[[HOSP, 'date']].copy()
    occ['_next'] = pd.to_datetime(occ['date']).dt.normalize().astype('datetime64[ns]')
    taken = e.set_index([HOSP, '_next']).index.isin(occ.set_index([HOSP, '_next']).index)
    st = np.where(e['_next'].isna(), 'no_later_shift', np.where(taken, 'next_shift_taken', 'moved'))
    status[e['_i'].to_numpy()] = st
    mv = e[st == 'moved']
    new_date.iloc[mv['_i'].to_numpy()] = mv['_next'].to_numpy()
    return new_date, status
