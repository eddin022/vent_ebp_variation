"""Attrition and rule-ladder helpers for the prone model (plans/261110_plan.md, Phases 0 and 1; Nick's drop-reason request, 11/09).

Pure pandas, unit-tested in tests/test_prone_audit.py. Nothing here writes files; the wrangler passes counts through the small-cell suppression
helper (ebp_diagnostics._render_counts) before they reach output_to_box/.
"""
import numpy as np
import pandas as pd

import prone_day as pdy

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
