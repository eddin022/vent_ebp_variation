"""Aggregate-only diagnostics for the daily (patient-day) EBP datasets.

Purpose: let a site share enough about the wrangled data to test, troubleshoot and sanity-check the SBT, SUP,
glucose, prone (day-level) and paralytic logic WITHOUT sharing patient-level data.

Privacy rules enforced here (see PRIVACY below):
  * Output is counts, rates and quantiles only. No identifiers, no dates/timestamps, no row-level data,
    no minimum or maximum values, no provider-level rows.
  * Any count between 1 and MIN_CELL - 1 is replaced by "<MIN_CELL". Counts that would let a suppressed count be
    recovered by subtraction (the next smallest stratum, the other side of a partition, the neighbouring step of a
    flowchart) are replaced by "suppressed". Rates are blanked whenever any count in their row is suppressed.
  * Quantiles are only reported for groups with at least MIN_N_QUANTILES values (MIN_PROVIDERS_QUANTILES
    providers for provider-level distributions), and only at the 10th/25th/50th/75th/90th percentile.
  * Before anything is written, every output frame is checked for forbidden column names and for unsuppressed
    small counts; the write is refused if either is found.

Typical use from vent_ebp_wrangler.ipynb:

    from ebp import ebp_diagnostics as ebpd
    ebpd.snapshot(data, '01_before_exclusions')      # repeat after each exclusion step
    ...
    ebpd.write_all(data, f'{output_box_path}/ebp_diagnostics', con=con, constants=..., timezone=timezone)
"""
import datetime as _dt
import os
import platform

import numpy as np
import pandas as pd

# ----------------------------------------------------------------------------------------------------------------
# Settings
# ----------------------------------------------------------------------------------------------------------------
MIN_CELL = 10                 # CLIF consortium rule: counts of 1-9 are never shown
MIN_N_QUANTILES = 50          # values required before quantiles of a patient-day variable are reported
MIN_PROVIDERS_QUANTILES = 20  # providers required before provider-level quantiles are reported
QUANTILES = (0.10, 0.25, 0.50, 0.75, 0.90)

# Mirrors the model filters in vent_ebp_regressions.ipynb so the funnel predicts the model sample sizes.
# Keep in sync with min_provider_days / min_admit_year there (tests/test_docs_consistency.py checks MIN_PROVIDER_DAYS; Nick 11/13 dropped the 10-row rule).
MIN_PROVIDER_DAYS = 1
PRONE_MIN_ADMIT_YEAR = 2014
SUP_ERA_SPLIT_YEAR = 2022      # Nick 11/24: SUP 2011-2021 and SUP 2022-2025 (SUP entered an order set in 2022); matches SUP_ERA_SPLIT_YEAR in the regression notebook and the wrangler
PRONE_PF_MAX = 150            # PF <= 150, inclusive (Barker; matches PRONE_PF_MAX in the wrangler)
PRONE_FIO2_MIN = 0.6
PRONE_PEEP_MIN = 5
MIN_PRONE_DAYS_NOTE = 'prone gate = prone_opportunity (a Time 0 row or a shift with a prone start / >= 4 h of in-state supine time), admit year >= 2014'

HOSP_KEY = 'hospitalizations_joined_id'
DATE_KEY = 'date'
PROVIDER_KEY = 'prov_npi_shifted'

# Column names that must never appear in an output file.
FORBIDDEN_OUTPUT_COLUMNS = {
    'hospitalizations_joined_id', 'hospitalization_id', 'mdm_link_id', 'patient_id', 'prov_npi_shifted',
    'prov_name_shifted', 'prov_spec_shifted', 'date', 'recorded_date', 'recorded_dttm', 'admission_dttm',
    'discharge_dttm', 'death_dttm', 'death_date', 'birth_date', 't_enrollment', 'enrollment_date',
    'intubation_dttm', 'lab_collect_dttm', 'admin_dttm',
}

# Plausibility bounds used only to COUNT out-of-range values (nothing is excluded or modified).
# Overridden for glucose by the constants passed to write_all().
PLAUSIBLE = {
    'age': (18, 110), 'bmi': (10, 80), 'bmi_calc': (10, 80), 'ph': (6.5, 8.0), 'pco2': (5, 200),
    'sf_ratio': (0, 500), 'pf_ratio_paired_min': (0, 800), 'vent_peep_max': (0, 40), 'vent_fio2_max': (0.21, 1.0),
    'vent_fio2_min': (0.21, 1.0), 'spo2_min': (50, 100), 'glucose_twa': (0, 2000), 'glucose_covered_hours': (0, 25),
    'glucose_n_readings': (0, 500), 'ibw': (30, 120),
}

CONTINUOUS_COLUMNS = [
    'age', 'bmi', 'bmi_calc', 'elix_vw', 'laps2', 'ph', 'pco2', 'sf_ratio', 'pf_ratio_paired_min', 'vent_peep_max',
    'vent_peep_min', 'vent_fio2_max', 'vent_fio2_min', 'spo2_min', 'daily_hours_on_vent', 'glucose_twa',
    'glucose_covered_hours', 'glucose_n_readings', 'vent_episode_duration_hours', 'ibw',
]
MISSINGNESS_COLUMNS = CONTINUOUS_COLUMNS + [
    'sex_category', 'race_category', 'hospital_id', 'icu_type', PROVIDER_KEY, 'tracheostomy', 'ecmo',
]

# Views produced by the wrangler's DuckDB section: name -> {flag label: SQL boolean expression over the view}
VIEW_FLAGS = {
    'sbt': {'sbt_eligible': 'sbt_eligible', 'sbt_performed': 'sbt_performed'},
    'hypoglycemia': {'hypoglycemia': 'hypoglycemia'},
    'hyperglycemia': {'hyperglycemia': 'hyperglycemia', 'glucose_measured_day': 'glucose_n_readings >= 1'},
    'paralytic_meds': {'paralytic_meds': 'paralytic_meds'},
    'prone': {'prone_position': 'prone_position'},
}

_SNAPSHOTS = []


# ----------------------------------------------------------------------------------------------------------------
# Suppression helpers
# ----------------------------------------------------------------------------------------------------------------
def _small(n):
    return 0 < n < MIN_CELL


def _count(n):
    """Count for output: the integer, or '<10' when it is between 1 and 9."""
    n = int(n)
    return f'<{MIN_CELL}' if _small(n) else n


def _pct(num, den, digits=2):
    """Percent, or None when the denominator, numerator or complement is a suppressed count."""
    num, den = int(num), int(den)
    if den < MIN_CELL or _small(num) or _small(den - num):
        return None
    return round(100.0 * num / den, digits)


def _quantiles(values, prefix, min_n):
    s = pd.to_numeric(pd.Series(values), errors='coerce').dropna()
    out = {}
    for q in QUANTILES:
        key = f'{prefix}p{int(round(q * 100)):02d}'
        out[key] = round(float(s.quantile(q)), 4) if len(s) >= min_n else None
    return out


def _complementary(raw, group_cols, count_cols, complementary=True):
    """Returns (primary, derived) boolean frames. primary = counts of 1..MIN_CELL-1. derived = cells that must also be
    hidden: in each group where exactly one cell of a column is primary-suppressed, the smallest remaining positive
    cell (so the small one cannot be recovered by subtraction from a total shown elsewhere)."""
    primary = pd.DataFrame(False, index=raw.index, columns=count_cols)
    derived = pd.DataFrame(False, index=raw.index, columns=count_cols)
    for c in count_cols:
        primary[c] = raw[c].apply(lambda v: _small(int(v)))
    if complementary:
        groups = raw.groupby(group_cols, sort=False).groups if group_cols else {None: raw.index}
        for _, idx in groups.items():
            for c in count_cols:
                p = primary.loc[idx, c]
                if p.sum() == 1:
                    rest = raw.loc[idx, c][~p & (raw.loc[idx, c] > 0)]
                    if len(rest):
                        derived.loc[rest.idxmin(), c] = True
    return primary, derived


def _render_counts(raw, group_cols, count_cols, complementary=True):
    """Replace count columns by suppressed values. Returns (frame, row_masked) where row_masked flags rows that have
    any suppressed count (their rates must be blanked)."""
    primary, derived = _complementary(raw, group_cols, count_cols, complementary)
    out = raw.copy()
    for c in count_cols:
        # object dtype on purpose: a column with no suppressed cell must still be able to take a string later
        out[c] = pd.Series([f'<{MIN_CELL}' if p else ('suppressed' if d else int(v))
                            for v, p, d in zip(raw[c], primary[c], derived[c])], index=raw.index, dtype=object)
    return out, (primary | derived).any(axis=1)


def _blank_if(values, row_masked):
    return [None if m else v for v, m in zip(values, row_masked)]


# ----------------------------------------------------------------------------------------------------------------
# EBP definitions (patient-day level; mirrors the model filters in vent_ebp_regressions.ipynb)
# ----------------------------------------------------------------------------------------------------------------
def _bool(s):
    # nullable-boolean cast first: avoids the object-dtype fillna downcasting warning and handles None/NaN/0/1
    return s.astype('boolean').fillna(False).astype(bool)


def _num(df, col):
    return pd.to_numeric(df[col], errors='coerce')


def ebp_definitions(df):
    """Returns (defs, skipped). defs[key] = dict(label, gate, flag, modeled, modeled_name, flag_is_adverse).
    gate    = the population the regression models (days where the practice applies / was measurable)
    flag    = the column as stored in the wrangler output
    modeled = the adherent-coded outcome the regression uses (TRUE = adherent)"""
    defs, skipped = {}, {}

    def add(key, label, needs, build):
        missing = [c for c in needs if c not in df.columns]
        if missing:
            skipped[key] = missing
            return
        d = dict(label=label, **build())
        d.setdefault('provider_mask', d['gate'])
        defs[key] = d

    def sbt():
        flag = _bool(df['sbt_performed'])
        return dict(gate=_bool(df['sbt_eligible']), flag=flag, modeled=flag, modeled_name='sbt_performed',
                    flag_is_adverse=False)

    def sup(era=None):
        # one row per hospitalization on IMV at hour 48; the attending is the provider at the first given dose (credit) or at hour 48 (ding).
        # the SUP by hour 48 models: the supplement since 11/25 (Casey; the daily model below is the primary), in two eras and all years
        def build():
            flag = _bool(df['sup'])
            gate = _bool(df['sup_row'])
            if era is not None:
                yr = _num(df, 'admit_year')
                gate = gate & ((yr < SUP_ERA_SPLIT_YEAR) if era == 'early' else (yr >= SUP_ERA_SPLIT_YEAR)).fillna(False)
            return dict(gate=gate, flag=flag, modeled=flag, modeled_name='sup', flag_is_adverse=False, provider_col='sup_provider')
        return build

    def glucose(flag_col, modeled_name):
        def build():
            flag = _bool(df[flag_col])
            gate = (_num(df, 'glucose_n_readings') >= 1) & _bool(df['glucose_shift_eligible'])     # a reading in the shift AND >= 4 h on the ventilator
            return dict(gate=gate.fillna(False), flag=flag, modeled=~flag, modeled_name=modeled_name,
                        flag_is_adverse=True)
        return build

    def _prone(extra=None, phase=None):
        # Prone: All = Time 0 rows plus shift rows; Prone: Initial = Time 0 rows (Barker replication); Prone: Subsequent = shift rows. The model outcome is prone_credit and the
        # attending is prone_provider (the credited attending, or the shift's provider for a ding).
        flag = _bool(df['prone_credit'])
        gate = _bool(df['prone_opportunity'])
        if phase is not None:
            gate = gate & (df['prone_phase'] == phase)
        if 'admit_year' in df.columns:
            gate = gate & (_num(df, 'admit_year') >= PRONE_MIN_ADMIT_YEAR)
        return dict(gate=gate.fillna(False), flag=flag, modeled=flag, modeled_name='prone_credit', flag_is_adverse=False, provider_col='prone_provider')

    def prone():
        return _prone()

    def prone_time0():
        return _prone(phase='time0')

    def prone_shift():
        return _prone(phase='shift')

    def sup_daily(era=None):
        # the PRIMARY SUP model since 11/25 (Casey; plan 261125 B1): shifts starting at or after hour 48, any given dose in the shift, the shift's attending; two eras
        def build():
            flag = _bool(df['sup_daily'])
            gate = _bool(df['sup_daily_eligible'])
            if era is not None:
                yr = _num(df, 'admit_year')
                gate = gate & ((yr < SUP_ERA_SPLIT_YEAR) if era == 'early' else (yr >= SUP_ERA_SPLIT_YEAR)).fillna(False)
            return dict(gate=gate, flag=flag, modeled=flag, modeled_name='sup_daily', flag_is_adverse=False)
        return build

    def hyper_first_controlled():
        # a subset of the hyperglycemia model's rows (Nick 11/24: the count lacked the 4 h rule, 103,353 vs 100,995 for the main model)
        flag = _bool(df['hyperglycemia'])
        gate = (_num(df, 'glucose_n_readings') >= 1).fillna(False) & _bool(df['glucose_shift_eligible']) & _bool(df['on_or_after_first_glucose_le180'])
        return dict(gate=gate, flag=flag, modeled=~flag, modeled_name='hyperglycemia_avoided', flag_is_adverse=True)

    def paralytic():
        flag = _bool(df['paralytic_meds'])
        return dict(gate=pd.Series(True, index=df.index), flag=flag, modeled=flag, modeled_name='paralytic_meds',
                    flag_is_adverse=False)

    add('sbt', 'SBT (gate: sbt_eligible)', ['sbt_eligible', 'sbt_performed'], sbt)
    add('sup_daily_2011_2021', f'SUP daily 2011-{SUP_ERA_SPLIT_YEAR - 1} (primary; shifts starting at or after hour 48, any given dose in the shift; admit year < {SUP_ERA_SPLIT_YEAR})',
        ['sup_daily', 'sup_daily_eligible', 'admit_year'], sup_daily('early'))
    add('sup_daily_2022_2025', f'SUP daily {SUP_ERA_SPLIT_YEAR} on (primary; shifts starting at or after hour 48, any given dose in the shift; admit year >= {SUP_ERA_SPLIT_YEAR})',
        ['sup_daily', 'sup_daily_eligible', 'admit_year'], sup_daily('late'))
    add('sup_2011_2021', f'SUP by hour 48, 2011-{SUP_ERA_SPLIT_YEAR - 1} (supplement; one row per hospitalization on IMV at hour 48; admit year < {SUP_ERA_SPLIT_YEAR})',
        ['sup', 'sup_row', 'sup_provider', 'admit_year'], sup('early'))
    add('sup_2022_2025', f'SUP by hour 48, {SUP_ERA_SPLIT_YEAR} on (supplement; one row per hospitalization on IMV at hour 48; admit year >= {SUP_ERA_SPLIT_YEAR})',
        ['sup', 'sup_row', 'sup_provider', 'admit_year'], sup('late'))
    add('sup', 'SUP by hour 48, all years (supplement; one row per hospitalization on IMV at hour 48; gate: sup_row)', ['sup', 'sup_row', 'sup_provider'], sup())
    add('hypoglycemia', 'Hypoglycemia avoidance (gate: >= 1 glucose reading in the shift and >= 4 h on the ventilator)',
        ['hypoglycemia', 'glucose_n_readings', 'glucose_shift_eligible'], glucose('hypoglycemia', 'hypoglycemia_avoided'))
    add('hyperglycemia', 'Hyperglycemia avoidance (gate: >= 1 glucose reading in the shift and >= 4 h on the ventilator)',
        ['hyperglycemia', 'glucose_n_readings', 'glucose_shift_eligible'], glucose('hyperglycemia', 'hyperglycemia_avoided'))
    # the three prone models (Nick 11/24): Initial (the primary, Barker replication) = Time 0 rows; Subsequent = shift rows; All = both
    add('prone_initial', f'Prone: Initial (primary): Time 0 rows (Barker windows, PF<={PRONE_PF_MAX}, FiO2>={PRONE_FIO2_MIN}, PEEP>={PRONE_PEEP_MIN}; admit year>={PRONE_MIN_ADMIT_YEAR})',
        ['prone_credit', 'prone_opportunity', 'prone_phase', 'prone_provider'], prone_time0)
    add('prone_subsequent', 'Prone: Subsequent: shift rows after the Time 0 window (or a late-onset entry)',
        ['prone_credit', 'prone_opportunity', 'prone_phase', 'prone_provider'], prone_shift)
    add('prone_all', 'Prone: All: Time 0 rows + shift rows',
        ['prone_credit', 'prone_opportunity', 'prone_phase', 'prone_provider'], prone)
    add('sup_daily_after_48', 'SUP daily, all years (the two primary eras together; shifts at or after hour 48, any given dose in the shift)',
        ['sup_daily', 'sup_daily_eligible'], sup_daily())
    add('hyperglycemia_first_controlled', 'Hyperglycemia sensitivity: shifts of the hyperglycemia model from the first glucose <= 180',
        ['hyperglycemia', 'glucose_n_readings', 'glucose_shift_eligible', 'on_or_after_first_glucose_le180'], hyper_first_controlled)
    add('paralytic', 'Paralytic use (all days; no model yet)', ['paralytic_meds'], paralytic)
    return defs, skipped


_USED_COLUMNS = set([HOSP_KEY, DATE_KEY, PROVIDER_KEY, 'mdm_link_id', 'hospital_id', 'admit_year', 'icu_type',
                     'sbt_eligible', 'sbt_performed', 'sup', 'sup_row', 'sup_provider', 'sup_daily', 'sup_daily_eligible', 'vent_episode_duration_48hr_min',
                     'prone_provider', 'prone_phase', 'prone_credit_inherit', 'prone_opportunity_inherit', 'glucose_shift_eligible', 'shift_vent_hours', 'sbt_e1', 'sbt_s2',
                     'vent_episode_duration_hours', 'hypoglycemia', 'hyperglycemia', 'glucose_n_readings',
                     'glucose_twa', 'glucose_covered_hours', 'prone_position', 'paralytic_meds', 'pf_ratio_paired_min',
                     'vent_fio2_max', 'vent_peep_max', 'prone_opportunity', 'prone_credit', 'sbt_performed_with_limits', 'sbt_performed_without_limits',
                     'on_or_after_first_glucose_le180', 'ever_glucose_le180']) | set(CONTINUOUS_COLUMNS) | set(MISSINGNESS_COLUMNS)


def _prep(df):
    """Only the columns this module reads, with a clean RangeIndex (a duplicated index would misalign the boolean
    masks). Returns a copy of that subset; the caller's data frame is not modified."""
    cols = [c for c in df.columns if c in _USED_COLUMNS]
    return df.loc[:, cols].reset_index(drop=True)


def _calendar_year(df):
    return pd.to_datetime(df[DATE_KEY], errors='coerce').dt.year.astype('Int64')


def _nunique(df, mask, col):
    return int(df.loc[mask, col].nunique()) if col in df.columns else 0


# ----------------------------------------------------------------------------------------------------------------
# Tables
# ----------------------------------------------------------------------------------------------------------------
def table_overview(df):
    rows = []
    n_days = len(df)
    per_hosp = df.groupby(HOSP_KEY).size() if HOSP_KEY in df.columns else pd.Series(dtype=int)
    per_prov = df.groupby(PROVIDER_KEY).size() if PROVIDER_KEY in df.columns else pd.Series(dtype=int)
    year = _calendar_year(df) if DATE_KEY in df.columns else pd.Series(dtype=float)

    def row(metric, value, note=''):
        rows.append({'metric': metric, 'value': value, 'note': note})

    row('n_patient_days', _count(n_days))
    row('n_hospitalizations', _count(per_hosp.size))
    row('n_providers', _count(per_prov.size))
    if 'mdm_link_id' in df.columns:
        row('n_patients', _count(df['mdm_link_id'].nunique()))
    if 'hospital_id' in df.columns:
        row('n_hospitals', _count(df['hospital_id'].nunique()))
    if year.notna().any():
        row('calendar_year_range', f'{int(year.min())}-{int(year.max())}', 'earliest and latest year only')
    for k, v in _quantiles(per_hosp.values, 'days_per_hospitalization_', MIN_N_QUANTILES).items():
        row(k, v)
    for k, v in _quantiles(per_prov.values, 'days_per_provider_', MIN_PROVIDERS_QUANTILES).items():
        row(k, v)
    return pd.DataFrame(rows)


def table_funnel(df, defs):
    raw = []
    for key, d in defs.items():
        gate, flag, modeled = d['gate'], d['flag'], d['modeled']
        pmask = d['provider_mask']
        pk = d.get('provider_col', PROVIDER_KEY)                 # prone and SUP rows carry their own attending column
        per_prov = df[pmask].groupby(pk).size() if pk in df.columns else pd.Series(dtype=int)
        keep_prov = set(per_prov[per_prov >= MIN_PROVIDER_DAYS].index)
        in_keep = gate & df[pk].isin(keep_prov) if pk in df.columns else gate
        steps = [
            ('1_all_days', pd.Series(True, index=df.index)),
            ('2_gate_days', gate),
            (f'3_gate_days_providers_ge_{MIN_PROVIDER_DAYS}_gate_days', in_keep),
        ]
        for step, m in steps:
            raw.append(dict(
                ebp=key, step=step, n_days=int(m.sum()), n_hospitalizations=_nunique(df, m, HOSP_KEY),
                n_providers=_nunique(df, m, pk), n_flag_true=int((flag & m).sum()),
                n_modeled_outcome_true=int((modeled & m).sum()),
            ))
        # flag outside the gate: should be 0 for sbt_performed (checked in integrity file); informative for the rest
        m = ~gate
        raw.append(dict(ebp=key, step='4_outside_gate_days', n_days=int(m.sum()),
                        n_hospitalizations=_nunique(df, m, HOSP_KEY), n_providers=_nunique(df, m, pk),
                        n_flag_true=int((flag & m).sum()), n_modeled_outcome_true=int((modeled & m).sum())))
    if not raw:
        return pd.DataFrame()
    raw = pd.DataFrame(raw)
    counts = ['n_days', 'n_hospitalizations', 'n_providers', 'n_flag_true', 'n_modeled_outcome_true']
    out, masked = _render_counts(raw, ['ebp'], counts, complementary=False)
    # all_days = gate + outside_gate (a partition) and gate_providers_ge_min is nested in gate: if either part is small
    # the shown total would reveal it, so hide both parts / the nested step.
    hide = pd.Series(False, index=raw.index)
    for key in raw['ebp'].unique():
        sel = raw['ebp'] == key
        r = {st: raw[sel & raw['step'].str.startswith(st)].iloc[0] for st in ('1_', '2_', '3_', '4_')}
        for c in ('n_days', 'n_flag_true', 'n_modeled_outcome_true'):          # true partitions of all_days
            if _small(int(r['2_'][c])) or _small(int(r['4_'][c])):
                hide[r['2_'].name] = hide[r['4_'].name] = True
        for c in ('n_days', 'n_hospitalizations', 'n_providers', 'n_flag_true', 'n_modeled_outcome_true'):
            if _small(int(r['2_'][c]) - int(r['3_'][c])):                         # step 3 is nested in step 2
                hide[r['3_'].name] = True
    for c in counts:
        out.loc[hide & ~out[c].astype(str).str.startswith('<'), c] = 'suppressed'
    masked = masked | hide
    out['flag_pct_of_days'] = _blank_if([_pct(f, n) for f, n in zip(raw['n_flag_true'], raw['n_days'])], masked)
    out['modeled_outcome_pct_of_days'] = _blank_if(
        [_pct(f, n) for f, n in zip(raw['n_modeled_outcome_true'], raw['n_days'])], masked)
    out['modeled_outcome'] = out['ebp'].map({k: d['modeled_name'] for k, d in defs.items()})
    return out


def table_strata(df, defs):
    strata = {}
    if DATE_KEY in df.columns:
        strata['calendar_year'] = _calendar_year(df)
    if 'hospital_id' in df.columns:
        strata['hospital_id'] = df['hospital_id']
    raw = []
    for key, d in defs.items():
        gate = d['gate']
        for var, s in strata.items():
            sub = pd.DataFrame({'s': s[gate], 'flag': d['flag'][gate], 'mod': d['modeled'][gate]})
            sub = sub.dropna(subset=['s'])
            for val, g in sub.groupby('s'):
                raw.append(dict(ebp=key, stratum_var=var, stratum=str(val), n_gate_days=len(g),
                                n_flag_true=int(g['flag'].sum()), n_modeled_outcome_true=int(g['mod'].sum())))
    if not raw:
        return pd.DataFrame()
    raw = pd.DataFrame(raw)
    counts = ['n_gate_days', 'n_flag_true', 'n_modeled_outcome_true']
    out, masked = _render_counts(raw, ['ebp', 'stratum_var'], counts)
    out['flag_pct'] = _blank_if([_pct(f, n) for f, n in zip(raw['n_flag_true'], raw['n_gate_days'])], masked)
    out['modeled_outcome_pct'] = _blank_if(
        [_pct(f, n) for f, n in zip(raw['n_modeled_outcome_true'], raw['n_gate_days'])], masked)
    return out


def table_provider_distribution(df, defs):
    """Distribution ACROSS providers (no provider-level rows)."""
    raw_rows, extra = [], []
    if PROVIDER_KEY not in df.columns:
        return pd.DataFrame()
    for key, d in defs.items():
        gate, pmask = d['gate'], d['provider_mask']
        pk = d.get('provider_col', PROVIDER_KEY)
        vol = df.loc[pmask, pk].value_counts()                  # rows used for the provider-volume filter
        keep = set(vol[vol >= MIN_PROVIDER_DAYS].index)
        sub = pd.DataFrame({'p': df.loc[gate, pk], 'm': d['modeled'][gate].astype(float)})
        per_all = sub.groupby('p')['m'].agg(['size', 'mean'])
        per = per_all                                                     # every provider with >= 1 gate day
        ge = per_all[per_all.index.isin(keep)]                            # kept by the model's volume filter
        lt = per_all[~per_all.index.isin(keep)]
        raw_rows.append(dict(
            ebp=key, n_providers_with_gate_days=len(per), n_providers_ge_min_days=len(ge),
            n_providers_lt_min_days=len(lt), n_gate_days_in_lt_min_providers=int(lt['size'].sum()),
            n_ge_min_providers_with_zero_modeled_outcome=int((ge['mean'] == 0).sum()),
            n_ge_min_providers_with_all_modeled_outcome=int((ge['mean'] == 1).sum()),
        ))
        q = {}
        q.update(_quantiles(per['size'].values, 'gate_days_per_provider_', MIN_PROVIDERS_QUANTILES))
        q.update(_quantiles(100 * ge['mean'].values, 'modeled_outcome_pct_per_provider_ge_min_',
                            MIN_PROVIDERS_QUANTILES))
        extra.append(q)
    raw = pd.DataFrame(raw_rows)
    counts = [c for c in raw.columns if c.startswith('n_')]
    out, _ = _render_counts(raw, [], counts, complementary=False)
    # providers_with_gate_days = ge_min + lt_min: if one part is small the total would reveal it
    for i in raw.index:
        if _small(int(raw.loc[i, 'n_providers_lt_min_days'])) or _small(int(raw.loc[i, 'n_providers_ge_min_days'])):
            for c in ('n_providers_ge_min_days', 'n_providers_lt_min_days'):
                if not str(out.loc[i, c]).startswith('<'):
                    out.loc[i, c] = 'suppressed'
    out = pd.concat([out, pd.DataFrame(extra)], axis=1)
    out['min_provider_days_threshold'] = MIN_PROVIDER_DAYS
    out['modeled_outcome'] = out['ebp'].map({k: d['modeled_name'] for k, d in defs.items()})
    return out


def _populations(df, defs):
    pops = {'all_days': pd.Series(True, index=df.index)}
    for key, d in defs.items():
        if key != 'paralytic':
            pops[f'{key}_gate_days'] = d['gate']
    return pops


def table_continuous(df, defs, plausible):
    raw, qs = [], []
    for pop, m in _populations(df, defs).items():
        sub = df[m]
        for col in CONTINUOUS_COLUMNS:
            if col not in df.columns:
                continue
            s = pd.to_numeric(sub[col], errors='coerce')
            lo, hi = plausible.get(col, (None, None))
            below = int((s < lo).sum()) if lo is not None else 0
            above = int((s > hi).sum()) if hi is not None else 0
            raw.append(dict(population=pop, variable=col, n_days=len(sub), n_nonmissing=int(s.notna().sum()),
                            n_below_plausible=below, n_above_plausible=above,
                            plausible_low=lo, plausible_high=hi))
            qs.append(_quantiles(s, '', MIN_N_QUANTILES))
    if not raw:
        return pd.DataFrame()
    raw = pd.DataFrame(raw)
    counts = ['n_days', 'n_nonmissing', 'n_below_plausible', 'n_above_plausible']
    out, masked = _render_counts(raw, [], counts, complementary=False)
    out['pct_nonmissing'] = _blank_if([_pct(a, b) for a, b in zip(raw['n_nonmissing'], raw['n_days'])], masked)
    qdf = pd.DataFrame(qs).rename(columns=lambda c: f'q{c[1:]}' if c.startswith('p') else c)
    return pd.concat([out, qdf], axis=1)


def table_missingness(df, defs):
    raw = []
    for pop, m in _populations(df, defs).items():
        sub = df[m]
        for col in MISSINGNESS_COLUMNS:
            if col in df.columns:
                raw.append(dict(population=pop, variable=col, n_days=len(sub), n_missing=int(sub[col].isna().sum())))
    if not raw:
        return pd.DataFrame()
    raw = pd.DataFrame(raw)
    out, masked = _render_counts(raw, [], ['n_days', 'n_missing'], complementary=False)
    out['pct_missing'] = _blank_if([_pct(a, b) for a, b in zip(raw['n_missing'], raw['n_days'])], masked)
    return out


def table_integrity(df, constants):
    """Logical consistency checks on the final daily table. n_violations is suppressed when 1-9; status is exact."""
    glu_min = constants.get('GLUCOSE_VALID_MIN_MGDL', PLAUSIBLE['glucose_twa'][0])
    glu_max = constants.get('GLUCOSE_VALID_MAX_MGDL', PLAUSIBLE['glucose_twa'][1])
    hyper_thr = constants.get('HYPERGLYCEMIA_THRESHOLD_MGDL', 180)
    results = []

    def check(name, description, needs, violation):
        missing = [c for c in needs if c not in df.columns]
        if missing:
            results.append(dict(check=name, description=description, status='SKIPPED',
                                n_violations=None, note='missing columns: ' + ', '.join(missing)))
            return
        n = int(violation().sum())
        results.append(dict(check=name, description=description, status='PASS' if n == 0 else 'FAIL',
                            n_violations=_count(n), note=''))

    check('key_unique', 'one row per (hospitalization, date)', [HOSP_KEY, DATE_KEY],
          lambda: df.duplicated(subset=[HOSP_KEY, DATE_KEY]))
    check('date_present', 'date is not null', [DATE_KEY], lambda: df[DATE_KEY].isna())
    check('provider_present', 'attending is not null', [PROVIDER_KEY], lambda: df[PROVIDER_KEY].isna())
    check('sbt_flags_not_null', 'sbt_eligible / sbt_performed have no nulls', ['sbt_eligible', 'sbt_performed'],
          lambda: df['sbt_eligible'].isna() | df['sbt_performed'].isna())
    check('sbt_performed_implies_eligible', 'sbt_performed is TRUE only on sbt_eligible days',
          ['sbt_eligible', 'sbt_performed'], lambda: _bool(df['sbt_performed']) & ~_bool(df['sbt_eligible']))
    if 'sbt_performed_with_limits' in df.columns and 'sbt_performed_without_limits' in df.columns:
        check('sbt_limits_version_nested', 'sbt_performed_with_limits TRUE implies sbt_performed_without_limits TRUE (dropping the limits can only add credit)',
              ['sbt_performed_with_limits', 'sbt_performed_without_limits'],
              lambda: _bool(df['sbt_performed_with_limits']) & ~_bool(df['sbt_performed_without_limits']))
    check('hypoglycemia_has_reading', 'hypoglycemia TRUE only on days with >= 1 glucose reading '
          '(violation suggests the date/time-zone differs between the hypoglycemia and hyperglycemia views)',
          ['hypoglycemia', 'glucose_n_readings'],
          lambda: _bool(df['hypoglycemia']) & ~(_num(df, 'glucose_n_readings') >= 1))
    check('hyperglycemia_matches_twa', f'hyperglycemia TRUE exactly when glucose_twa > {hyper_thr}',
          ['hyperglycemia', 'glucose_twa'],
          lambda: _bool(df['hyperglycemia']) != (_num(df, 'glucose_twa') > hyper_thr))
    check('glucose_twa_in_valid_range', f'glucose_twa within {glu_min}-{glu_max} mg/dL', ['glucose_twa'],
          lambda: (_num(df, 'glucose_twa') < glu_min) | (_num(df, 'glucose_twa') > glu_max))
    check('glucose_covered_hours_le_25', 'glucose_covered_hours <= 25 (a DST day has 25 h)',
          ['glucose_covered_hours'], lambda: _num(df, 'glucose_covered_hours') > 25)
    check('glucose_n_readings_nonnegative', 'glucose_n_readings >= 0', ['glucose_n_readings'],
          lambda: _num(df, 'glucose_n_readings') < 0)
    check('vent48_flag_matches_duration', 'vent_episode_duration_48hr_min equals duration >= 48 h',
          ['vent_episode_duration_48hr_min', 'vent_episode_duration_hours'],
          lambda: _bool(df['vent_episode_duration_48hr_min']) != (_num(df, 'vent_episode_duration_hours') >= 48))
    check('prone_credit_implies_opportunity', 'prone_credit TRUE only on prone_opportunity days',
          ['prone_credit', 'prone_opportunity'], lambda: _bool(df['prone_credit']) & ~_bool(df['prone_opportunity']))
    check('prone_time0_unique', 'at most one Time 0 prone row per hospitalization', ['prone_phase', 'prone_opportunity', HOSP_KEY],
          lambda: (_bool(df['prone_opportunity']) & (df['prone_phase'] == 'time0')) & df.assign(_d=_bool(df['prone_opportunity']) & (df['prone_phase'] == 'time0')).groupby(HOSP_KEY)['_d'].transform('sum').gt(1))
    check('prone_provider_present', 'every prone opportunity row has an attending', ['prone_opportunity', 'prone_provider'],
          lambda: _bool(df['prone_opportunity']) & df['prone_provider'].isna())
    check('prone_inherit_credit_superset', 'prone_credit TRUE implies prone_credit_inherit TRUE (the inherited-credit sensitivity only adds credit)',
          ['prone_credit', 'prone_credit_inherit'], lambda: _bool(df['prone_credit']) & ~_bool(df['prone_credit_inherit']))
    check('sup_row_requires_provider', 'a SUP row has an attending', ['sup_row', 'sup_provider'], lambda: _bool(df['sup_row']) & df['sup_provider'].isna())
    check('sup_one_row_per_hosp', 'at most one sup_row per hospitalization', ['sup_row', HOSP_KEY],
          lambda: _bool(df['sup_row']) & df.assign(_d=_bool(df['sup_row'])).groupby(HOSP_KEY)['_d'].transform('sum').gt(1))
    check('sup_outcome_only_on_sup_rows', 'sup TRUE only on sup_row rows', ['sup', 'sup_row'], lambda: _bool(df['sup']) & ~_bool(df['sup_row']))
    check('sup_row_needs_48h_vent', 'sup_row only for hospitalizations with a vent episode >= 48 h', ['sup_row', 'vent_episode_duration_hours'],
          lambda: _bool(df['sup_row']) & ~(_num(df, 'vent_episode_duration_hours') >= 48))
    check('shift_vent_hours_valid', 'shift_vent_hours between 1 and 25 (a DST shift has 25 h)', ['shift_vent_hours'],
          lambda: (_num(df, 'shift_vent_hours') < 1) | (_num(df, 'shift_vent_hours') > 25))
    check('sbt_e1_or_s2_for_every_row', 'every SBT row has screen 1 or screen 2 true', ['sbt_eligible', 'sbt_e1', 'sbt_s2'],
          lambda: _bool(df['sbt_eligible']) & ~(_bool(df['sbt_e1']) | _bool(df['sbt_s2'])))
    check('first_controlled_implies_ever', 'on_or_after_first_glucose_le180 TRUE only when ever_glucose_le180',
          ['on_or_after_first_glucose_le180', 'ever_glucose_le180'], lambda: _bool(df['on_or_after_first_glucose_le180']) & ~_bool(df['ever_glucose_le180']))
    check('fio2_is_fraction', 'vent_fio2_max <= 1 (a value above 1 suggests FiO2 stored as a percent)',
          ['vent_fio2_max'], lambda: _num(df, 'vent_fio2_max') > 1.0)
    check('ph_plausible', 'pH between 6.5 and 8.0', ['ph'],
          lambda: (_num(df, 'ph') < 6.5) | (_num(df, 'ph') > 8.0))
    return pd.DataFrame(results)


def table_view_reconciliation(con, base_table='final_df', views=None):
    """How many days the DuckDB views produced vs how many survive the left join onto the daily base table.
    Restricted to hospitalizations present in the base table. Needs the wrangler's DuckDB connection."""
    views = views or VIEW_FLAGS
    raw = []
    for view, flags in views.items():
        for label, expr in flags.items():
            sql = f"""
                WITH base AS (SELECT DISTINCT {HOSP_KEY}, "{DATE_KEY}" FROM {base_table}),
                v AS (SELECT * FROM {view}
                      WHERE {HOSP_KEY} IN (SELECT DISTINCT {HOSP_KEY} FROM {base_table}))
                SELECT
                    SUM(CASE WHEN {expr} THEN 1 ELSE 0 END)                                   AS n_view_days,
                    SUM(CASE WHEN {expr} AND b."{DATE_KEY}" IS NOT NULL THEN 1 ELSE 0 END)    AS n_matched_to_base
                FROM v LEFT JOIN base b
                  ON v.{HOSP_KEY} = b.{HOSP_KEY} AND v."{DATE_KEY}" = b."{DATE_KEY}"
            """
            try:
                r = con.sql(sql).fetchone()
            except Exception as e:                                   # a view may not exist at this point
                raw.append(dict(view=view, flag=label, n_view_days=None, n_matched_to_base=None,
                                note=f'not computed: {type(e).__name__}'))
                continue
            n_view, n_match = int(r[0] or 0), int(r[1] or 0)
            raw.append(dict(view=view, flag=label, n_view_days=n_view, n_matched_to_base=n_match,
                            n_lost_in_join=n_view - n_match, note=''))
    out = pd.DataFrame(raw)
    ok = out['n_view_days'].notna()
    if ok.any():
        sub = out[ok].copy()
        for c in ['n_view_days', 'n_matched_to_base', 'n_lost_in_join']:
            sub[c] = sub[c].astype(int)
        shown, masked = _render_counts(sub, [], ['n_view_days', 'n_matched_to_base', 'n_lost_in_join'],
                                       complementary=False)
        # lost = view - matched: if lost is small, showing both of the others would reveal it
        hide = sub['n_lost_in_join'].apply(lambda v: _small(int(v)))
        shown.loc[hide & ~shown['n_matched_to_base'].astype(str).str.startswith('<'),
                  'n_matched_to_base'] = 'suppressed'
        shown['pct_lost_in_join'] = _blank_if(
            [_pct(l, t) for l, t in zip(sub['n_lost_in_join'], sub['n_view_days'])], masked | hide)
        out = pd.concat([shown, out[~ok]], ignore_index=True)
    return out


def table_sup_dosing(con):
    """Once-daily dosing and held-dose look at the PPI/H2 administrations (DuckDB view sup_admin). Counts only: how many rows
    are charted as not given / zero dose, and how many administrations a patient-day has for each drug."""
    try:
        a = con.sql("""SELECT 'by_action' AS part, source AS grp, COALESCE(mar_action_category, '(missing)') AS sub,
                         COUNT(*) AS n_rows, SUM(CASE WHEN med_dose IS NULL OR med_dose = 0 THEN 1 ELSE 0 END) AS n_zero_or_missing_dose
                  FROM sup_admin GROUP BY 1, 2, 3 ORDER BY 2, 4 DESC""").df()
        b = con.sql("""WITH d AS (SELECT hospitalizations_joined_id, CAST(admin_dttm AS DATE) AS date, med_category, COUNT(*) AS n
                                FROM sup_admin GROUP BY 1, 2, 3)
                  SELECT 'admins_per_patient_day' AS part, med_category AS grp, '' AS sub, COUNT(*) AS n_rows,
                         SUM(CASE WHEN n = 1 THEN 1 ELSE 0 END) AS n_one, SUM(CASE WHEN n = 2 THEN 1 ELSE 0 END) AS n_two,
                         SUM(CASE WHEN n >= 3 THEN 1 ELSE 0 END) AS n_three_plus
                  FROM d GROUP BY 1, 2 ORDER BY 4 DESC""").df()
    except Exception as e:
        return pd.DataFrame([dict(part='not computed', grp=type(e).__name__, sub='')])
    outs = []
    for raw, cols in ((a, ['n_rows', 'n_zero_or_missing_dose']), (b, ['n_rows', 'n_one', 'n_two', 'n_three_plus'])):
        if raw.empty:
            continue
        shown, masked = _render_counts(raw, ['part'], cols, complementary=False)
        if 'n_one' in cols:
            shown['pct_one_admin'] = _blank_if([_pct(x, n) for x, n in zip(raw['n_one'], raw['n_rows'])], masked)
        else:
            shown['pct_zero_or_missing_dose'] = _blank_if([_pct(x, n) for x, n in zip(raw['n_zero_or_missing_dose'], raw['n_rows'])], masked)
        outs.append(shown)
    return pd.concat(outs, ignore_index=True) if outs else pd.DataFrame()


# ----------------------------------------------------------------------------------------------------------------
# Exclusion-step snapshots
# ----------------------------------------------------------------------------------------------------------------
def snapshot(df, tag):
    """Store aggregate counts at one point of the wrangler (the data frame itself is NOT retained)."""
    df = _prep(df)
    defs, _ = ebp_definitions(df)
    row = {'step': tag, 'n_days': len(df),
           'n_hospitalizations': int(df[HOSP_KEY].nunique()) if HOSP_KEY in df.columns else 0,
           'n_providers': int(df[PROVIDER_KEY].nunique()) if PROVIDER_KEY in df.columns else 0}
    for key, d in defs.items():
        row[f'{key}_gate_days'] = int(d['gate'].sum())
        row[f'{key}_flag_days'] = int((d['flag'] & d['gate']).sum())
    _SNAPSHOTS[:] = [s for s in _SNAPSHOTS if s['step'] != tag] + [row]
    print(f'[ebp_diagnostics] snapshot {tag}: {len(df):,} days')


FLOW_COUNT_COLS = ['n_hospitalizations', 'n_shifts', 'n_attendings', 'n_patients']

# Check counts (plan 261214, Casey 12/14: aggregate descriptions so the new work can be checked from the outputs alone). Wrangler cells record counts here
# (the Time 0 relink, Table 1's per-model stays); write_all adds every model gate (rows, stays, attendings) and writes 17_check_counts.csv. The regression
# notebook compares its fitted samples with these in 18_cross_checks.csv.
_CHECK_COUNTS = []


def record_check(source, item, value, note=''):
    """Store one integer count under (source, item); a later call with the same key replaces it. Written with _count (1-9 -> '<10')."""
    _CHECK_COUNTS[:] = [r for r in _CHECK_COUNTS if (r['source'], r['item']) != (source, item)] + \
                       [dict(source=source, item=item, n_value=int(value), note=note)]


def table_check_counts(df, defs):
    rows = list(_CHECK_COUNTS)
    for key, d in defs.items():
        g = d['gate'].fillna(False).astype(bool)
        sub = df.loc[g]
        prov = d.get('provider_col', PROVIDER_KEY)
        rows.append(dict(source='gate', item=f'{key}:rows', n_value=int(g.sum()), note=d['label']))
        rows.append(dict(source='gate', item=f'{key}:stays', n_value=int(sub[HOSP_KEY].nunique()) if HOSP_KEY in sub else 0, note=''))
        rows.append(dict(source='gate', item=f'{key}:attendings', n_value=int(sub[prov].nunique()) if prov in sub else 0, note=f'distinct {prov}'))
    out = pd.DataFrame(rows, columns=['source', 'item', 'n_value', 'note'])
    out['n_value'] = [_count(v) for v in out['n_value']]
    return out


def cohort_flow_table(steps):
    """Plan 261214 (the cohort flow figure, main text): `steps` is a list of dicts in flow order, each with `step`, `label` and raw counts for any of
    FLOW_COUNT_COLS (missing or None = not measured at that step). Returns the table written to output_to_box/cohort_flow_counts.csv: a count is the
    integer, or '<10' when it is 1-9. A count that differs from the previous SHOWN count of the same column by 1-9 is 'suppressed' (showing it would give the
    small difference back), and excluded_<x> is measured against the previous shown count, so a suppressed step cannot be recovered."""
    out, last = [], {c: None for c in FLOW_COUNT_COLS}
    for s in steps:
        row = {'step': s['step'], 'label': s['label']}
        for c in FLOW_COUNT_COLS:
            ex = 'excluded_' + c[2:]
            v = s.get(c)
            if v is None or pd.isna(v):
                row[c], row[ex] = '', ''
                continue
            v, prev = int(v), last[c]
            if prev is not None and _small(abs(prev - v)):
                row[c], row[ex] = 'suppressed', 'suppressed'
                continue
            row[c] = _count(v)
            row[ex] = '' if prev is None else _count(prev - v)
            last[c] = v
        out.append(row)
    return pd.DataFrame(out, columns=['step', 'label'] + FLOW_COUNT_COLS + ['excluded_' + c[2:] for c in FLOW_COUNT_COLS])


def table_snapshots():
    """Flowchart counts after each exclusion step. A step that changes a count by 1..9 has the later value hidden, and
    the 'dropped' column is measured against the previous SHOWN step, so a hidden step cannot be recovered from it."""
    if not _SNAPSHOTS:
        return pd.DataFrame()
    raw = pd.DataFrame(_SNAPSHOTS).fillna(0)
    count_cols = [c for c in raw.columns if c != 'step']
    raw[count_cols] = raw[count_cols].astype(int)
    out = raw.copy()
    for c in count_cols:
        out[c] = pd.Series([int(v) for v in raw[c]], index=raw.index, dtype=object)
    dropped = pd.Series([None] * len(raw), index=raw.index, dtype=object)
    for c in count_cols:
        last_shown = None
        for i in raw.index:
            v = int(raw.loc[i, c])
            hide = _small(v) or (last_shown is not None and _small(abs(last_shown - v)))
            if hide:
                out.loc[i, c] = f'<{MIN_CELL}' if _small(v) else 'suppressed'
                if c == 'n_days':
                    dropped[i] = f'<{MIN_CELL}'
                continue
            if c == 'n_days':
                dropped[i] = 0 if last_shown is None else last_shown - v
            last_shown = v
    out['n_days_dropped_since_previous_shown_step'] = dropped
    return out


# ----------------------------------------------------------------------------------------------------------------
# Safety scan + writer
# ----------------------------------------------------------------------------------------------------------------
def assert_safe(df, name):
    """Refuse to write a frame that has an identifier-like column or an unsuppressed small count."""
    bad_cols = [c for c in df.columns if str(c).lower() in FORBIDDEN_OUTPUT_COLUMNS]
    if bad_cols:
        raise ValueError(f'{name}: forbidden column(s) in output: {bad_cols}')
    for c in df.columns:
        if str(c).startswith('n_') and df[c].dtype != object:
            vals = pd.to_numeric(df[c], errors='coerce').dropna()
            if ((vals > 0) & (vals < MIN_CELL)).any():
                raise ValueError(f'{name}: column {c} has an unsuppressed count between 1 and {MIN_CELL - 1}')
        if str(c).startswith('n_') and df[c].dtype == object:
            for v in df[c].dropna():
                if isinstance(v, (int, np.integer)) and 0 < v < MIN_CELL:
                    raise ValueError(f'{name}: column {c} has an unsuppressed count between 1 and {MIN_CELL - 1}')


README = """EBP aggregate diagnostics -- no patient-level data
==================================================
Everything here is a count, rate or quantile. Nothing contains identifiers, dates from the data or row-level records
(the run timestamp in 00_run_info.csv is the only date).
Counts of 1-9 are shown as "<10"; rates are blank when a numerator, denominator or complement is suppressed;
quantiles are blank for groups that are too small (patient-day variables: <{mq} values; provider-level: <{mp} providers).
The writer refuses to save a file that has an identifier-like column or an unsuppressed small count.

00_run_info.csv                  run settings, constants used, EBPs that could not be evaluated (missing columns)
01_overview.csv                  size of the final daily table
02_ebp_funnel.csv                per EBP: all days -> gate days -> gate days in providers with >= {mpd} gate days
                                 (predicts the model sample sizes) and days outside the gate
03_ebp_rates_by_stratum.csv      per EBP, by calendar year and by (anonymized) hospital
04_provider_distribution.csv     per EBP: spread ACROSS providers (counts and quantiles; no provider rows)
05_continuous_distributions.csv  quantiles and out-of-plausible-range counts, overall and within each EBP's gate
06_missingness.csv               missingness of model/covariate columns, overall and within each EBP's gate
07_integrity_checks.csv          logical consistency checks (status PASS/FAIL/SKIPPED; exact even when the count is suppressed)
08_view_reconciliation.csv       days produced by each DuckDB view vs days surviving the join onto the daily base table
09_exclusion_steps.csv           counts after each pandas exclusion step (needs snapshot() calls in the wrangler);
                                 a step that changes a count by 1-9 has the later value hidden
13_sup_dosing.csv                SUP drug administrations: rows charted as not given / zero dose, and administrations per patient-day by drug
                                 (once-daily dosing look; needs the DuckDB view sup_admin)
17_check_counts.csv              counts for checking the 12/14 work: every model gate (rows, stays, attendings), the Time 0 relink in detail
                                 (reasons x outcome, days moved, ICU type / hospital / LAPS2 of the landing shift), Table 1's stays per model

Written later by the regression notebook (vent_ebp_regressions.ipynb, ebp_model_diagnostics.R):
10_model_datasets.csv            per model: rows, hospitalizations, attendings and outcome rate of each imputed sample
11_model_fits.csv                per model: fits with convergence messages or singular, attending SD range, largest gradient / coefficient / SE
12_preimputation_missingness.csv missingness of the model covariates before imputation
14_profile_intervals.csv         per model and imputed fit: attending SD, its profile-likelihood interval and the agreement check
15_sup_daily_fe_by_imputation.csv  SUP daily models and their sensitivities: every fixed effect's log OR and SE in each imputed fit, with
                                 convergence messages and singular fits (where a wide pooled interval comes from; plan 261214 B)
16_sup_daily_level_counts.csv    SUP daily rows and credited shifts per race, hospital and ICU-type level in each era, before imputation;
                                 small counts as rate bands, complementary within each era and variable
18_cross_checks.csv              PASS / FAIL: the outputs agree with each other (flow figure vs the analysis data, each fitted model vs its wrangler
                                 gate and Table 1, Figure 1 vs the fits, the reference hospital in every model, pH units, Figure 3 axis)
19_covariate_units.csv           quantiles of each continuous covariate before and after its unit change (per decade, per 5 kg/m2, per 10, per 0.1 pH,
                                 per SD), with a plausibility status for the raw median (catches pH or FiO2 stored in other units)
20_forest_plot_axes.csv          every forest plot: axis type and limits, number of terms, terms drawn at the axis edge
""".format(mq=MIN_N_QUANTILES, mp=MIN_PROVIDERS_QUANTILES, mpd=MIN_PROVIDER_DAYS)


def _pkg_version(name):
    """Installed version of a package, or 'not installed' (the run info records the clifpy version that built the hourly table's environment)."""
    try:
        from importlib.metadata import version
        return version(name)
    except Exception:
        return 'not installed'


def write_all(df, out_dir, con=None, constants=None, timezone=None, base_table='final_df'):
    """Write every diagnostic file to out_dir and return {filename: DataFrame}."""
    constants = {k: v for k, v in (constants or {}).items()
                 if isinstance(v, (int, float, bool))
                 or (isinstance(v, str) and '/' not in v and '\\' not in v)}   # scalars only; never a path
    plausible = dict(PLAUSIBLE)
    if 'GLUCOSE_VALID_MIN_MGDL' in constants and 'GLUCOSE_VALID_MAX_MGDL' in constants:
        plausible['glucose_twa'] = (constants['GLUCOSE_VALID_MIN_MGDL'], constants['GLUCOSE_VALID_MAX_MGDL'])
    os.makedirs(out_dir, exist_ok=True)
    df = _prep(df)
    defs, skipped = ebp_definitions(df)

    info = [
        ('generated_utc', _dt.datetime.now(_dt.timezone.utc).strftime('%Y-%m-%d %H:%M')),
        ('python', platform.python_version()), ('pandas', pd.__version__), ('numpy', np.__version__),
        ('timezone_setting', timezone or ''), ('min_cell', MIN_CELL), ('min_provider_days', MIN_PROVIDER_DAYS),
        ('prone_min_admit_year', PRONE_MIN_ADMIT_YEAR),
        ('duckdb', _pkg_version('duckdb')), ('clifpy', _pkg_version('clifpy')),
        ('prone_gate', f'PF<={PRONE_PF_MAX}, FiO2>={PRONE_FIO2_MIN}, PEEP>={PRONE_PEEP_MIN}; Barker Time 0 windows (sustained 0-36 h + 36-72 h, or nonsustained '
                       'and proned within 24 h), then shift rows from the first 07:00 after the window'),
        ('ebps_evaluated', ', '.join(defs)),
        ('ebps_skipped_missing_columns', '; '.join(f'{k}: {", ".join(v)}' for k, v in skipped.items())),
        ('n_columns_used', df.shape[1]),
    ]
    info += [(f'constant:{k}', v) for k, v in sorted(constants.items())]
    tables = {
        '00_run_info.csv': pd.DataFrame(info, columns=['setting', 'value']),
        '01_overview.csv': table_overview(df),
        '02_ebp_funnel.csv': table_funnel(df, defs),
        '03_ebp_rates_by_stratum.csv': table_strata(df, defs),
        '04_provider_distribution.csv': table_provider_distribution(df, defs),
        '05_continuous_distributions.csv': table_continuous(df, defs, plausible),
        '06_missingness.csv': table_missingness(df, defs),
        '07_integrity_checks.csv': table_integrity(df, constants),
    }
    if con is not None:
        tables['08_view_reconciliation.csv'] = table_view_reconciliation(con, base_table=base_table)
        tables['13_sup_dosing.csv'] = table_sup_dosing(con)
    tables['09_exclusion_steps.csv'] = table_snapshots()
    tables['17_check_counts.csv'] = table_check_counts(df, defs)

    for name, t in tables.items():
        assert_safe(t, name)                      # nothing is written unless every frame passes
    for name, t in tables.items():
        if len(t):
            t.to_csv(os.path.join(out_dir, name), index=False)
    with open(os.path.join(out_dir, 'README.txt'), 'w', encoding='utf-8') as fh:
        fh.write(README)

    fails = tables['07_integrity_checks.csv']
    fails = fails[fails['status'] == 'FAIL']['check'].tolist()
    print(f'[ebp_diagnostics] wrote {sum(len(t) > 0 for t in tables.values())} files to {out_dir}')
    print(f'[ebp_diagnostics] integrity checks failing: {fails if fails else "none"}')
    if skipped:
        print(f'[ebp_diagnostics] EBPs skipped (missing columns): {skipped}')
    return tables
