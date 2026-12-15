"""Aggregate, no-PHI profile of the raw CLIF tables the wrangler reads, so the cohort can be checked from outside the site.

    conda activate vent_ebp_r            (not needed for this script; Python only)
    uv run python raw_table_profile.py   (reads config.json; writes output_to_box/raw_profile/)

What it writes (every count of 1-9 is shown as '<10'; a percentage only when both of its counts are >= 10 or 0):
    01_tables.csv               each table: present, rows, stays, patients, years covered, timestamp type
    02_columns.csv              each column: type and % missing (no values)
    03_category_values.csv      each category-like column: its values with row and stay counts (top 100 per column)
    04_rows_by_year.csv         rows and stays per table per year of the table's main timestamp
    05_cohort_funnel_raw.csv    the cohort rebuilt from the raw tables, step by step, with the stays each later exclusion would touch
    06_trach_ecmo_timing.csv    first tracheostomy / ECMO record relative to the first IMV hour of the cohort stays
    07_numeric_ranges.csv       quantiles of the values the models use (FiO2, PEEP, gases, glucose, SpO2, weight, age, ...)
    08_signals_by_year_hospital.csv   per admission year and study hospital: stays, and the % with each data source (position, prone, gases, glucose, SUP, ...)
    09_provider_coverage.csv    attending coverage of the cohort's IMV hours and the first-shift encounters per attending (base rule >= 25)
    10_sup_medications.csv      SUP medication records of the cohort by category, route, action and dose present
    README.txt

Never written: identifiers (hospitalization, patient, provider), names, raw hospital names (only the config labels), dates finer than the year,
single values. Category values are written only from category-like columns, and a value that looks like an identifier is redacted.
The cohort definition mirrors the wrangler (vent_ebp_wrangler.ipynb cells 8, 9, 29, 90, 94, 98); keep them in step.
"""
import json
import os
import re
import sys

import duckdb
import pandas as pd

SMALL = 10
TOP_VALUES = 100
QUANTILES = [0.001, 0.01, 0.05, 0.25, 0.5, 0.75, 0.95, 0.99, 0.999]
SUP_MED_CATEGORIES = ['omeprazole', 'pantoprazole', 'esomeprazole', 'lansoprazole', 'rabeprazole',
                      'famotidine', 'ranitidine', 'nizatidine', 'cimetidine']   # = the wrangler's SUP_MED_CATEGORIES
SUP_NOT_GIVEN_ACTIONS = ('not_given', 'held', 'missed', 'refused', 'cancelled', 'canceled', 'hold', 'stopped')
BASE_RULE_MIN_FIRST_SHIFTS = 25
SHIFT_START_HOUR = 7
TIMING_BINS = [(-1e9, -24, 'more than 24 h before the first IMV hour'), (-24, 0, '0-24 h before'), (0, 24, '0-24 h after'), (24, 72, '1-3 days after'),
               (72, 168, '3-7 days after'), (168, 336, '7-14 days after'), (336, 1e9, 'more than 14 days after')]

# Table name -> file name, exactly as the wrangler builds its paths (cell 5). The hourly table lives in paths.db.
CLIF_FILES = {
    'patient': 'clif_patient.parquet', 'hospitalization': 'clif_hospitalization.parquet', 'adt': 'clif_adt.parquet',
    'vitals': 'clif_vitals.parquet', 'labs': 'clif_labs.parquet', 'respiratory_support': 'clif_respiratory_support.parquet',
    'position': 'clif_position.parquet', 'provider': 'clif_provider.parquet', 'ecmo_mcs': 'clif_ecmo_mcs.parquet',
    'medication_admin_continuous': 'clif_medication_admin_continuous.parquet',
    'medication_admin_intermittent': 'clif_medication_admin_intermittent.parquet',
    'microbiology_nonculture': 'clif_microbiology_nonculture.parquet', 'code_status': 'clif_code_status.parquet',
}
MAIN_TS = ['recorded_dttm', 'lab_collect_dttm', 'admin_dttm', 'in_dttm', 'admission_dttm', 'start_dttm', 'collect_dttm', 'recorded_date']
STAY_COLS = ['hospitalizations_joined_id', 'hospitalization_id']
PATIENT_COLS = ['patient_id', 'mdm_link_id']
# Columns never written as values, whatever their name says
NEVER_VALUES = re.compile(r'(^|_)(id|ids|npi|name|names|dttm|date|code|zipcode|zip|census|fips|county|state|text|comment|value|dose|set|obs)($|_)|'
                          r'^(patient_id|hospitalization_id|hospitalizations_joined_id|hospital_id|mdm_link_id|birth_date)$', re.I)
CATEGORY_LIKE = re.compile(r'(_category|_group|_type|_unit|^tracheostomy|^vent_episode_id|^prn)$', re.I)
LOOKS_LIKE_ID = re.compile(r'\d{5,}|[0-9a-f]{8}-[0-9a-f]{4}', re.I)


# ---------------------------------------------------------------- small cells
def cnt(n):
    """A count for output: 0, >= 10 as is, 1-9 as '<10'."""
    if isinstance(n, str):
        return n
    if n is None or (isinstance(n, float) and pd.isna(n)):
        return ''
    n = int(n)
    return '<10' if 0 < n < SMALL else n


def pct(num, den):
    """A percentage only when the numerator and the rest are both 0 or >= 10."""
    num, den = int(num or 0), int(den or 0)
    if den == 0:
        return ''
    rest = den - num
    if (0 < num < SMALL) or (0 < rest < SMALL):
        return 'suppressed'
    return round(100.0 * num / den, 1)


def safe_value(v):
    if v is None or (isinstance(v, float) and pd.isna(v)):
        return '(missing)'
    s = str(v)
    if len(s) > 60 or LOOKS_LIKE_ID.search(s):
        return '[redacted: looks like an identifier or free text]'
    return s


def _n(n):
    """A raw count kept as an int until finalize() renders it (text passes through)."""
    if isinstance(n, str):
        return n
    if n is None or (isinstance(n, float) and pd.isna(n)):
        return None
    return int(n)


def _hide_mask(vals):
    """Small cells of one partition whose total is published: 1-9 are hidden, and when exactly one is, the smallest other non-zero cell too."""
    v = [x if isinstance(x, (int, float)) and not pd.isna(x) else None for x in vals]
    hide = [x is not None and 0 < x < SMALL for x in v]
    if sum(hide) == 1:
        others = [(x, i) for i, x in enumerate(v) if x is not None and x > 0 and not hide[i]]
        if others:
            hide[min(others)[1]] = True
    return hide


def finalize(df, count_cols, partitions=(), pct_of=None):
    """Render counts. partitions = (group columns, count column) pairs whose cells add up to a published total: they get the complementary rule."""
    df = df.copy().reset_index(drop=True)
    hidden = {c: pd.Series(False, index=df.index) for c in count_cols}
    for groups, col in partitions:
        if col not in df or col not in hidden:
            continue
        for _, g in df.groupby(list(groups), dropna=False):
            m = _hide_mask(g[col].tolist())
            hidden[col].loc[g.index[[k for k, h in enumerate(m) if h]]] = True
    for col, pcols in (pct_of or {}).items():   # a percentage of a hidden count would give it back
        for pc in pcols:
            if pc in df and col in hidden:
                df[pc] = df[pc].astype(object).where(~hidden[col], 'suppressed')
    for col in count_cols:
        if col in df:
            df[col] = [('suppressed' if (h and isinstance(x, (int, float)) and not pd.isna(x) and x >= SMALL) else cnt(x))
                       for x, h in zip(df[col].astype(object), hidden[col])]
    return df


# ---------------------------------------------------------------- tables
class Raw:
    def __init__(self, con, paths):
        self.con, self.paths = con, paths
        self.cols = {}
        for t, p in paths.items():
            if p and os.path.exists(p):
                d = con.sql(f"DESCRIBE SELECT * FROM read_parquet('{p}')").df()
                self.cols[t] = dict(zip(d['column_name'], d['column_type']))

    def has(self, t, *cols):
        return t in self.cols and all(c in self.cols[t] for c in cols)

    def src(self, t):
        return f"read_parquet('{self.paths[t]}')"

    def stay_col(self, t):
        return next((c for c in STAY_COLS if self.has(t, c)), None)

    def q(self, sql):
        return self.con.sql(sql).df()

    def one(self, sql):
        return self.con.sql(sql).fetchone()[0]


def local_ts(col, ctype, tz):
    """A naive local timestamp from a CLIF time column (UTC timestamptz, naive timestamp or date)."""
    if 'WITH TIME ZONE' in ctype.upper():
        return f"CAST({col} AT TIME ZONE '{tz}' AS TIMESTAMP)"
    return f"CAST({col} AS TIMESTAMP)"


# ---------------------------------------------------------------- 01-04: every table
def profile_tables(r, tz):
    t01, t02, t03, t04 = [], [], [], []
    for t, p in r.paths.items():
        if t not in r.cols:
            t01.append(dict(table=t, file=os.path.basename(p or ''), present=False))
            continue
        cols = r.cols[t]
        sc = r.stay_col(t)
        pc = next((c for c in PATIENT_COLS if c in cols), None)
        ts = next((c for c in MAIN_TS if c in cols), None)
        n = r.one(f"SELECT COUNT(*) FROM {r.src(t)}")
        row = dict(table=t, file=os.path.basename(p), present=True, rows=_n(n), n_columns=len(cols),
                   stays=_n(r.one(f"SELECT COUNT(DISTINCT {sc}) FROM {r.src(t)}")) if sc else '',
                   stay_id_column=sc or '(none)',
                   patients=_n(r.one(f"SELECT COUNT(DISTINCT {pc}) FROM {r.src(t)}")) if pc else '')
        if ts:
            lt = local_ts(ts, cols[ts], tz)
            y = r.q(f"SELECT MIN(YEAR({lt})) AS a, MAX(YEAR({lt})) AS b, "
                    f"AVG(CASE WHEN {ts} IS NULL THEN 1 ELSE 0 END) AS miss, "
                    f"AVG(CASE WHEN HOUR({lt}) = 0 AND MINUTE({lt}) = 0 AND SECOND({lt}) = 0 THEN 1.0 ELSE 0 END) AS midnight "
                    f"FROM {r.src(t)}").iloc[0]
            row.update(main_timestamp=ts, timestamp_type=cols[ts], first_year=y['a'], last_year=y['b'],
                       pct_timestamp_missing=round(100 * (y['miss'] or 0), 2), pct_at_local_midnight=round(100 * (y['midnight'] or 0), 2))
            by = r.q(f"SELECT YEAR({lt}) AS year, COUNT(*) AS n, " + (f"COUNT(DISTINCT {sc})" if sc else "NULL") +
                     f" AS s FROM {r.src(t)} GROUP BY 1 ORDER BY 1")
            for _, b in by.iterrows():
                t04.append(dict(table=t, year=b['year'], rows=_n(b['n']), stays=_n(b['s']) if sc else ''))
        t01.append(row)
        # 02: % missing per column, one pass
        names = list(cols)
        if n:
            exprs = ', '.join(f'COUNT("{c}") AS "c{i}"' for i, c in enumerate(names))
            nn = r.q(f"SELECT {exprs} FROM {r.src(t)}").iloc[0]
            for i, c in enumerate(names):
                t02.append(dict(table=t, column=c, type=cols[c], pct_missing=round(100 * (1 - nn[f'c{i}'] / n), 2)))
        # 03: category values
        for c in names:
            if NEVER_VALUES.search(c) and not CATEGORY_LIKE.search(c):
                continue
            if not CATEGORY_LIKE.search(c):
                continue
            v = r.q(f'SELECT "{c}" AS v, COUNT(*) AS n, ' + (f"COUNT(DISTINCT {sc})" if sc else "NULL") +
                    f' AS s FROM {r.src(t)} GROUP BY 1 ORDER BY n DESC LIMIT {TOP_VALUES}')
            for _, b in v.iterrows():
                t03.append(dict(table=t, column=c, value=safe_value(b['v']), rows=_n(b['n']), stays=_n(b['s']) if sc else ''))
    return pd.DataFrame(t01), pd.DataFrame(t02), pd.DataFrame(t03), pd.DataFrame(t04)


# ---------------------------------------------------------------- the cohort, rebuilt from the raw tables
def build_cohort(r, tz, hospital_map):
    """cohort_meta of the wrangler (cell 8) plus what each later exclusion needs, one row per stay. Temp table 'rp_cohort'."""
    H = 'hospitalizations_joined_id'
    hr = r.src('hourly')
    ts = "MAKE_TIMESTAMP(YEAR(recorded_date), MONTH(recorded_date), DAY(recorded_date), CAST(recorded_hour AS INT), 0, 0)"
    r.con.sql(f"""CREATE OR REPLACE TEMP TABLE rp_imv AS
        SELECT {H}, vent_episode_id, vent_episode_duration_hours, LOWER(location_category) AS loc, hospital_id, {ts} AS hour_ts
        FROM {hr} WHERE LOWER(device_category) = 'imv'""")
    r.con.sql(f"""CREATE OR REPLACE TEMP TABLE rp_cohort AS
        SELECT {H}, MIN(hour_ts) AS first_imv_hour, ARG_MIN(hospital_id, hour_ts) AS hospital_raw, MAX(vent_episode_duration_hours) AS ep1_hours,
               COUNT(*) AS n_imv_hours
        FROM rp_imv WHERE vent_episode_id = '1' AND vent_episode_duration_hours >= 24 AND loc = 'icu' GROUP BY 1""")
    r.con.register('rp_map', pd.DataFrame({'hospital_raw': list(hospital_map), 'label': list(hospital_map.values())}))
    r.con.sql("""CREATE OR REPLACE TEMP TABLE rp_cohort2 AS
        SELECT c.*, CASE WHEN c.hospital_raw IS NULL THEN '(missing)' WHEN m.label IS NULL THEN '(not in hospital_id_map)' ELSE m.label END AS hospital
        FROM rp_cohort c LEFT JOIN rp_map m ON m.hospital_raw = c.hospital_raw""")
    if r.has('hospitalization', H):
        hs = r.cols['hospitalization']
        adm = local_ts('admission_dttm', hs['admission_dttm'], tz) if 'admission_dttm' in hs else 'NULL'
        age = 'age_at_admission' if 'age_at_admission' in hs else 'NULL'
        adt_ = 'LOWER(admission_type_category)' if 'admission_type_category' in hs else 'NULL'
        r.con.sql(f"""CREATE OR REPLACE TEMP TABLE rp_hosp AS SELECT {H}, MIN({age}) AS age, YEAR(MIN({adm})) AS admit_year, ANY_VALUE({adt_}) AS admission_type
                      FROM {r.src('hospitalization')} GROUP BY 1""")
    else:
        r.con.sql(f"CREATE OR REPLACE TEMP TABLE rp_hosp AS SELECT {H}, NULL::DOUBLE AS age, NULL::INT AS admit_year, NULL AS admission_type FROM rp_cohort WHERE FALSE")
    r.con.sql(f"""CREATE OR REPLACE TEMP TABLE rp_stays AS SELECT c.*, h.age, h.admit_year, h.admission_type
                  FROM rp_cohort2 c LEFT JOIN rp_hosp h USING ({H})""")
    # first tracheostomy / ECMO record (the wrangler's queries: any tracheostomy = 1 record of the stay; ECMO ids with the trailing _suffix stripped)
    if r.has('respiratory_support', H, 'tracheostomy', 'recorded_dttm'):
        rt = local_ts('recorded_dttm', r.cols['respiratory_support']['recorded_dttm'], tz)
        r.con.sql(f"CREATE OR REPLACE TEMP TABLE rp_trach AS SELECT {H}, MIN({rt}) AS t FROM {r.src('respiratory_support')} WHERE tracheostomy = 1 GROUP BY 1")
    else:
        r.con.sql(f"CREATE OR REPLACE TEMP TABLE rp_trach AS SELECT {H}, NULL::TIMESTAMP AS t FROM rp_cohort WHERE FALSE")
    if r.has('ecmo_mcs', 'mcs_group', 'recorded_dttm') and r.stay_col('ecmo_mcs'):
        et = local_ts('recorded_dttm', r.cols['ecmo_mcs']['recorded_dttm'], tz)
        eid = "REGEXP_REPLACE(hospitalization_id, '_[^_]+$', '')" if r.has('ecmo_mcs', 'hospitalization_id') else H
        r.con.sql(f"CREATE OR REPLACE TEMP TABLE rp_ecmo AS SELECT {eid} AS {H}, MIN({et}) AS t FROM {r.src('ecmo_mcs')} WHERE LOWER(mcs_group) = 'ecmo' GROUP BY 1")
    else:
        r.con.sql(f"CREATE OR REPLACE TEMP TABLE rp_ecmo AS SELECT {H}, NULL::TIMESTAMP AS t FROM rp_cohort WHERE FALSE")
    # attending at every cohort IMV hour (provider table keyed by local date and hour, as in the wrangler)
    if r.has('provider', H, 'recorded_date', 'recorded_hour', 'prov_npi_shifted'):
        r.con.sql(f"""CREATE OR REPLACE TEMP TABLE rp_prov_hours AS
            SELECT i.{H}, i.hour_ts, ANY_VALUE(p.prov_npi_shifted) AS prov
            FROM rp_imv i JOIN rp_cohort c USING ({H})
            LEFT JOIN {r.src('provider')} p ON p.{H} = i.{H} AND CAST(p.recorded_date AS DATE) = CAST(i.hour_ts AS DATE)
                 AND CAST(p.recorded_hour AS INT) = HOUR(i.hour_ts)
            WHERE i.vent_episode_id = '1' AND i.loc = 'icu' GROUP BY 1, 2""")
    else:
        r.con.sql(f"CREATE OR REPLACE TEMP TABLE rp_prov_hours AS SELECT {H}, hour_ts, NULL AS prov FROM rp_imv WHERE FALSE")


def funnel(r):
    H = 'hospitalizations_joined_id'
    hr = r.src('hourly')
    rows = []

    def add(step, label, n, note=''):
        rows.append(dict(step=step, label=label, stays=_n(n), note=note))
    if r.has('hospitalization', H):
        add('hospitalization_table', 'Stays in the hospitalization table', r.one(f"SELECT COUNT(DISTINCT {H}) FROM {r.src('hospitalization')}"))
    add('hourly_any_row', 'Stays in the hourly respiratory table', r.one(f"SELECT COUNT(DISTINCT {H}) FROM {hr}"))
    add('imv_any', 'Stays with any IMV hour (cohort flow step 1)', r.one("SELECT COUNT(DISTINCT hospitalizations_joined_id) FROM rp_imv"))
    add('imv_episode_1', 'Stays with an IMV hour in vent episode 1', r.one("SELECT COUNT(DISTINCT hospitalizations_joined_id) FROM rp_imv WHERE vent_episode_id = '1'"))
    add('imv_episode_1_24h', 'Episode 1 lasted >= 24 h', r.one("SELECT COUNT(DISTINCT hospitalizations_joined_id) FROM rp_imv WHERE vent_episode_id = '1' AND vent_episode_duration_hours >= 24"))
    add('first_episode_24h_icu', 'Episode 1 >= 24 h with an IMV hour in an ICU (cohort flow step 2)', r.one("SELECT COUNT(*) FROM rp_stays"))
    ep = r.q("SELECT DISTINCT CAST(vent_episode_id AS VARCHAR) AS v FROM rp_imv ORDER BY 1 LIMIT 6")['v'].tolist()
    add('episode_id_values', 'vent_episode_id values among IMV hours (first 6, in the note)', '',
        'values: ' + '; '.join(safe_value(v) for v in ep) + " (the cohort needs '1' for the first episode)")
    s = r.q(f"""SELECT
          SUM(CASE WHEN age IS NULL THEN 1 ELSE 0 END) AS age_missing,
          SUM(CASE WHEN age < 18 THEN 1 ELSE 0 END) AS age_under_18,
          SUM(CASE WHEN hospital = '(missing)' THEN 1 ELSE 0 END) AS hosp_missing,
          SUM(CASE WHEN hospital = '(not in hospital_id_map)' THEN 1 ELSE 0 END) AS hosp_unmapped,
          SUM(CASE WHEN hospital = 'delete' THEN 1 ELSE 0 END) AS hosp_delete,
          SUM(CASE WHEN admit_year IS NULL THEN 1 ELSE 0 END) AS no_admission
        FROM rp_stays""").iloc[0]
    add('later_age_missing', 'Cohort stays with no age_at_admission (dropped later: age rule)', s['age_missing'])
    add('later_age_under_18', 'Cohort stays with age < 18 (dropped later)', s['age_under_18'])
    add('later_hospital_missing', 'Cohort stays with no hospital_id at the first ICU IMV hour', s['hosp_missing'])
    add('later_hospital_not_in_map', 'Cohort stays whose hospital (first ICU IMV hour) is not in hospital_id_map (dropped later)', s['hosp_unmapped'])
    add('later_hospital_delete', "Cohort stays whose hospital maps to 'delete' (dropped later)", s['hosp_delete'])
    add('later_no_hospitalization_row', 'Cohort stays with no row in the hospitalization table', s['no_admission'])
    p = r.q("""SELECT COUNT(DISTINCT hospitalizations_joined_id) FILTER (WHERE prov IS NOT NULL) AS with_any,
                      COUNT(DISTINCT hospitalizations_joined_id) AS all_ FROM rp_prov_hours""").iloc[0]
    add('later_no_attending_any_hour', 'Cohort stays with no attending at any ICU IMV hour of episode 1 (dropped later)', int(p['all_']) - int(p['with_any']))
    f = r.q("""SELECT COUNT(*) AS n FROM (SELECT hospitalizations_joined_id, ARG_MIN(prov, hour_ts) AS p0 FROM rp_prov_hours GROUP BY 1) WHERE p0 IS NULL""").iloc[0]
    add('first_imv_hour_no_attending', 'Cohort stays with no attending at the first ICU IMV hour (their first shift has none)', f['n'])
    tr = r.q("""SELECT SUM(CASE WHEN t.t IS NOT NULL THEN 1 ELSE 0 END) AS any_,
                       SUM(CASE WHEN t.t < c.first_imv_hour THEN 1 ELSE 0 END) AS before,
                       SUM(CASE WHEN t.t >= c.first_imv_hour AND t.t < c.first_imv_hour + INTERVAL 24 HOUR THEN 1 ELSE 0 END) AS d1
                FROM rp_stays c LEFT JOIN rp_trach t USING (hospitalizations_joined_id)""").iloc[0]
    add('later_trach_any', 'Cohort stays with any tracheostomy = 1 record (shifts from its shift on are dropped)', tr['any_'])
    add('later_trach_before_first_imv', '... first tracheostomy record BEFORE the first ICU IMV hour (whole stay dropped)', tr['before'],
        'arrived with a tracheostomy, or a flag charted before the episode')
    add('later_trach_first_24h', '... first tracheostomy record in the first 24 h of IMV (usually the whole stay)', tr['d1'],
        'an early tracheostomy is rare; many here suggest a charting / mapping issue')
    ec = r.q("""SELECT SUM(CASE WHEN e.t IS NOT NULL THEN 1 ELSE 0 END) AS any_,
                       SUM(CASE WHEN e.t < c.first_imv_hour + INTERVAL 24 HOUR THEN 1 ELSE 0 END) AS early
                FROM rp_stays c LEFT JOIN rp_ecmo e USING (hospitalizations_joined_id)""").iloc[0]
    add('later_ecmo_any', 'Cohort stays with an ECMO record (shifts from its shift on are dropped)', ec['any_'])
    add('later_ecmo_before_or_first_24h', '... first ECMO record before or within 24 h of the first ICU IMV hour', ec['early'])
    if r.has('ecmo_mcs', 'mcs_group'):
        ids = r.q("""SELECT COUNT(DISTINCT e.hospitalizations_joined_id) AS n_ecmo,
                            COUNT(DISTINCT CASE WHEN h.hospitalizations_joined_id IS NOT NULL THEN e.hospitalizations_joined_id END) AS n_match_hourly
                     FROM rp_ecmo e LEFT JOIN (SELECT DISTINCT hospitalizations_joined_id FROM rp_imv) h USING (hospitalizations_joined_id)""").iloc[0]
        add('ecmo_ids_total', 'Stays with ECMO records (ids after the wrangler strips the trailing _suffix)', ids['n_ecmo'])
        add('ecmo_ids_matching_imv_stays', '... of these, ids that match a stay with IMV hours', ids['n_match_hourly'],
            'a low share means the id stripping does not fit this site')
    # nested steps: a step that changes the count by 1-9 would publish a small cell by subtraction
    seq = ['hourly_any_row', 'imv_any', 'imv_episode_1', 'imv_episode_1_24h', 'first_episode_24h_icu']
    by = {x['step']: x for x in rows}
    raw = {k: v['stays'] for k, v in by.items()}
    for a, b in zip(seq, seq[1:]):
        if a in raw and b in raw and isinstance(raw[a], int) and isinstance(raw[b], int):
            if 0 < raw[a] - raw[b] < SMALL and raw[b] >= SMALL:
                by[b]['stays'] = 'suppressed'
                by[b]['note'] = (by[b]['note'] + '; ' if by[b]['note'] else '') + 'suppressed: differs from the step above by 1-9'
    return pd.DataFrame(rows)


def timing(r):
    out = []
    for what, tbl in (('first tracheostomy record', 'rp_trach'), ('first ECMO record', 'rp_ecmo')):
        d = r.q(f"""SELECT DATE_DIFF('minute', c.first_imv_hour, x.t) / 60.0 AS h FROM rp_stays c JOIN {tbl} x USING (hospitalizations_joined_id)""")
        tot = r.one("SELECT COUNT(*) FROM rp_stays")
        out.append(dict(event=what, window='none in the stay', stays=_n(tot - len(d)), pct_of_cohort=pct(tot - len(d), tot)))
        for lo, hi, lab in TIMING_BINS:
            k = int(((d['h'] >= lo) & (d['h'] < hi)).sum())
            out.append(dict(event=what, window=lab, stays=_n(k), pct_of_cohort=pct(k, tot)))
    # tracheostomy flag values on the cohort's IMV records: a site that charts 1 on every IMV row would show here
    if r.has('respiratory_support', 'tracheostomy', 'device_category'):
        v = r.q(f"""SELECT LOWER(rs.device_category) AS device, CAST(rs.tracheostomy AS VARCHAR) AS trach, COUNT(*) AS n
                    FROM {r.src('respiratory_support')} rs JOIN rp_stays c USING (hospitalizations_joined_id) GROUP BY 1, 2 ORDER BY 1, 2""")
        for _, b in v.iterrows():
            out.append(dict(event='tracheostomy value on cohort respiratory records', window=f"device={safe_value(b['device'])}; tracheostomy={safe_value(b['trach'])}",
                            stays='', records=_n(b['n'])))
    return pd.DataFrame(out)


# ---------------------------------------------------------------- 07: numeric ranges
def _quant(r, sql, label, table, unit='', plausible=None, n_extra=''):
    d = r.q(f"SELECT COUNT(v) AS n, " + ', '.join(f"QUANTILE_CONT(v, {q}) AS q{i}" for i, q in enumerate(QUANTILES)) +
            (f", SUM(CASE WHEN v < {plausible[0]} OR v > {plausible[1]} THEN 1 ELSE 0 END) AS out_" if plausible else ", NULL AS out_") +
            f" FROM ({sql}) WHERE v IS NOT NULL").iloc[0]
    row = dict(variable=label, table=table, unit=unit, n=_n(d['n']))
    if (d['n'] or 0) >= SMALL:
        row.update({f'p{q * 100:g}': round(float(d[f'q{i}']), 3) for i, q in enumerate(QUANTILES)})
    if plausible:
        row.update(plausible_range=f'{plausible[0]}-{plausible[1]}', n_outside=_n(d['out_']), pct_outside=pct(d['out_'], d['n']))
    return row


def numeric_ranges(r):
    out = []
    cohort = "JOIN rp_stays c USING (hospitalizations_joined_id)"
    if r.has('respiratory_support', 'device_category'):
        rs = r.src('respiratory_support')
        for col, rng in (('fio2_set', (0.21, 1)), ('peep_set', (0, 30)), ('tidal_volume_set', (100, 1200)), ('pressure_support_set', (0, 40))):
            if r.has('respiratory_support', col):
                out.append(_quant(r, f"SELECT x.{col} AS v FROM {rs} x {cohort} WHERE LOWER(x.device_category) = 'imv'", col, 'respiratory_support (cohort IMV rows)', '', rng))
    for col, rng in (('fio2_set', (0.21, 1)), ('peep_set', (0, 30))):
        if r.has('hourly', col):
            out.append(_quant(r, f"SELECT x.{col} AS v FROM {r.src('hourly')} x {cohort} WHERE LOWER(x.device_category) = 'imv'", col, 'hourly (cohort IMV hours)', '', rng))
    if r.has('labs', 'lab_category', 'lab_value_numeric'):
        lb = r.src('labs')
        unit = "ANY_VALUE(reference_unit)" if r.has('labs', 'reference_unit') else "NULL"
        cats = r.q(f"SELECT LOWER(lab_category) AS c, {unit} AS u FROM {lb} WHERE LOWER(lab_category) IN "
                   "('ph_arterial','ph_venous','pco2_arterial','pco2_venous','po2_arterial') OR LOWER(lab_category) LIKE '%glucose%' GROUP BY 1")
        rng = {'ph_arterial': (6.5, 7.8), 'ph_venous': (6.5, 7.8), 'pco2_arterial': (10, 150), 'pco2_venous': (10, 150), 'po2_arterial': (20, 700)}
        for _, b in cats.iterrows():
            out.append(_quant(r, f"SELECT x.lab_value_numeric AS v FROM {lb} x {cohort} WHERE LOWER(x.lab_category) = '{b['c']}'", b['c'], 'labs (cohort)',
                              safe_value(b['u']), rng.get(b['c'], (1, 2000))))
    if r.has('vitals', 'vital_category', 'vital_value'):
        for vc, rng in (('spo2', (50, 100)), ('weight_kg', (25, 350)), ('height_cm', (120, 230))):
            out.append(_quant(r, f"SELECT TRY_CAST(x.vital_value AS DOUBLE) AS v FROM {r.src('vitals')} x {cohort} WHERE LOWER(x.vital_category) = '{vc}'", vc, 'vitals (cohort)', '', rng))
    out.append(_quant(r, "SELECT age AS v FROM rp_stays", 'age_at_admission', 'hospitalization (cohort)', 'years', (18, 120)))
    out.append(_quant(r, "SELECT ep1_hours AS v FROM rp_stays", 'vent_episode_duration_hours', 'hourly (cohort, episode 1)', 'h', (24, 24 * 120)))
    out.append(_quant(r, "SELECT n_imv_hours AS v FROM rp_stays", 'icu_imv_hours_in_episode_1', 'hourly (cohort)', 'h', (1, 24 * 120)))
    return pd.DataFrame(out)


# ---------------------------------------------------------------- 08: data sources per year and hospital
def signals(r, tz):
    H = 'hospitalizations_joined_id'
    flags = {}
    window = "x.t >= c.first_imv_hour - INTERVAL 24 HOUR AND x.t <= c.first_imv_hour + INTERVAL 30 DAY"

    def flag(name, table, where, tcol):
        if not (r.has(table, H, tcol)):
            return
        lt = local_ts(tcol, r.cols[table][tcol], tz)
        flags[name] = f"""SELECT DISTINCT c.{H} FROM rp_stays c JOIN (SELECT {H}, {lt} AS t FROM {r.src(table)} WHERE {where}) x USING ({H}) WHERE {window}"""
    if r.has('position', 'position_category'):
        flag('any_position_record', 'position', "position_category IS NOT NULL", 'recorded_dttm')
        flag('any_prone_record', 'position', "LOWER(position_category) = 'prone'", 'recorded_dttm')
    if r.has('labs', 'lab_category'):
        flag('any_arterial_po2', 'labs', "LOWER(lab_category) = 'po2_arterial'", 'lab_collect_dttm')
        flag('any_arterial_ph', 'labs', "LOWER(lab_category) = 'ph_arterial'", 'lab_collect_dttm')
        flag('any_glucose', 'labs', "LOWER(lab_category) LIKE '%glucose%'", 'lab_collect_dttm')
    sup = ', '.join(f"'{m}'" for m in SUP_MED_CATEGORIES)
    for tb in ('medication_admin_intermittent', 'medication_admin_continuous'):
        if r.has(tb, 'med_category'):
            flag(f'any_sup_med_record_{tb.split("_")[-1]}', tb, f"LOWER(med_category) IN ({sup})", 'admin_dttm')
        if r.has(tb, 'med_group'):
            flag(f'any_paralytic_record_{tb.split("_")[-1]}', tb, "LOWER(med_group) = 'paralytics'", 'admin_dttm')
    if r.has('respiratory_support', 'mode_category'):
        flag('any_ps_cpap_mode', 'respiratory_support', "LOWER(mode_category) LIKE '%pressure support%' OR LOWER(mode_category) LIKE '%cpap%'", 'recorded_dttm')
    if r.has('vitals', 'vital_category'):
        flag('any_spo2', 'vitals', "LOWER(vital_category) = 'spo2'", 'recorded_dttm')
        flag('any_weight', 'vitals', "LOWER(vital_category) = 'weight_kg'", 'recorded_dttm')
    flags['any_tracheostomy_record'] = f"SELECT {H} FROM rp_trach"
    flags['any_ecmo_record'] = f"SELECT {H} FROM rp_ecmo"
    sel = ', '.join(f"MAX(CASE WHEN f{i}.{H} IS NOT NULL THEN 1 ELSE 0 END) AS \"{k}\"" for i, k in enumerate(flags))
    joins = ' '.join(f"LEFT JOIN ({q}) f{i} ON f{i}.{H} = c.{H}" for i, q in enumerate(flags.values()))
    d = r.q(f"SELECT c.{H}, c.admit_year, c.hospital, {sel} FROM rp_stays c {joins} GROUP BY 1, 2, 3")
    out = []
    groups = [(('all', 'all', 'all'), d)] + [((str(y), 'all', 'year'), g) for y, g in d.groupby(d['admit_year'].fillna(-1).astype(int))] + \
             [(('all', h, 'hospital'), g) for h, g in d.groupby('hospital')] + \
             [((str(int(y)), h, 'year_hospital'), g) for (y, h), g in d.dropna(subset=['admit_year']).groupby(['admit_year', 'hospital'])]
    for i, (keys, g) in enumerate(groups):
        lvl = keys[2]
        # partitions for the complementary rule: the years add up to all stays, the hospitals too, and the hospitals of a year add up to that year
        p1 = 'years' if lvl == 'year' else (f'year {keys[0]}' if lvl == 'year_hospital' else f'row{i}')
        p2 = 'hospitals' if lvl == 'hospital' else (f'hospital {keys[1]}' if lvl == 'year_hospital' else f'row{i}')
        row = dict(admit_year='(missing)' if keys[0] == '-1' else keys[0], hospital=keys[1], _p1=p1, _p2=p2, stays=_n(len(g)))
        for k in flags:
            row[f'pct_{k}'] = pct(int(g[k].sum()), len(g))
        out.append(row)
    return pd.DataFrame(out)


# ---------------------------------------------------------------- 09: attending coverage
def provider_coverage(r):
    out = []
    d = r.q("""SELECT YEAR(hour_ts) AS year, COUNT(*) AS hours, COUNT(prov) AS with_prov FROM rp_prov_hours GROUP BY 1 ORDER BY 1""")
    tot_h, tot_p = int(d['hours'].sum()), int(d['with_prov'].sum())
    out.append(dict(section='IMV hours of the cohort with an attending', key='all years', _hours_part='total', hours=_n(tot_h), pct_with_attending=pct(tot_p, tot_h)))
    for _, b in d.iterrows():
        out.append(dict(section='IMV hours of the cohort with an attending', key=str(b['year']), _hours_part='years', hours=_n(b['hours']), pct_with_attending=pct(b['with_prov'], b['hours'])))
    # first-shift encounters per attending: the attending at each stay's first ICU IMV hour (the wrangler's base rule counts first shifts)
    f = r.q("""SELECT p0, COUNT(*) AS n FROM (SELECT hospitalizations_joined_id, ARG_MIN(prov, hour_ts) AS p0 FROM rp_prov_hours GROUP BY 1)
               WHERE p0 IS NOT NULL GROUP BY 1""")
    bins = [(1, 4), (5, 9), (10, 24), (25, 49), (50, 99), (100, 199), (200, 10**9)]
    for lo, hi in bins:
        k = f[(f['n'] >= lo) & (f['n'] <= hi)]
        out.append(dict(section='attendings by first-shift encounters (approximate base rule; >= 25 passes)',
                        key=f'{lo}-{hi if hi < 10**9 else "more"}', attendings=_n(len(k)), stays=_n(int(k['n'].sum()))))
    passing = f[f['n'] >= BASE_RULE_MIN_FIRST_SHIFTS]
    out.append(dict(section='attendings passing the approximate base rule', key=f'>= {BASE_RULE_MIN_FIRST_SHIFTS}', attendings=_n(len(passing)),
                    stays=_n(int(passing['n'].sum())), note='the wrangler counts first SHIFTS (07:00 to 07:00), this counts the first IMV hour: close, not equal'))
    out.append(dict(section='distinct attendings at any cohort IMV hour', key='all', attendings=_n(r.one("SELECT COUNT(DISTINCT prov) FROM rp_prov_hours"))))
    if r.has('provider', 'prov_spec_shifted'):
        s = r.q(f"""SELECT LOWER(p.prov_spec_shifted) AS spec, COUNT(DISTINCT p.prov_npi_shifted) AS n_att
                    FROM {r.src('provider')} p JOIN (SELECT DISTINCT prov FROM rp_prov_hours WHERE prov IS NOT NULL) a ON a.prov = p.prov_npi_shifted
                    GROUP BY 1 ORDER BY n_att DESC LIMIT 30""")
        for _, b in s.iterrows():
            out.append(dict(section='attending specialty (prov_spec_shifted) of cohort attendings', key=safe_value(b['spec']), attendings=_n(b['n_att'])))
    return pd.DataFrame(out)


# ---------------------------------------------------------------- 10: SUP medications
def sup_meds(r):
    out = []
    sup = ', '.join(f"'{m}'" for m in SUP_MED_CATEGORIES)
    for tb in ('medication_admin_intermittent', 'medication_admin_continuous'):
        if not r.has(tb, 'med_category'):
            continue
        cols = r.cols[tb]
        route = 'LOWER(med_route_category)' if 'med_route_category' in cols else "'(no column)'"
        act = 'LOWER(mar_action_category)' if 'mar_action_category' in cols else "'(no column)'"
        dose = "TRY_CAST(med_dose AS DOUBLE) > 0" if 'med_dose' in cols else "NULL"
        d = r.q(f"""SELECT LOWER(x.med_category) AS med, {route} AS route, {act} AS action, ({dose}) AS dose_present,
                           COUNT(*) AS n, COUNT(DISTINCT x.hospitalizations_joined_id) AS s
                    FROM {r.src(tb)} x JOIN rp_stays c USING (hospitalizations_joined_id)
                    WHERE LOWER(x.med_category) IN ({sup}) GROUP BY 1, 2, 3, 4 ORDER BY n DESC""")
        for _, b in d.iterrows():
            out.append(dict(table=tb, med_category=b['med'], route=safe_value(b['route']), mar_action=safe_value(b['action']),
                            counted_as_given=(b['action'] not in SUP_NOT_GIVEN_ACTIONS), dose_present=b['dose_present'], records=_n(b['n']), stays=_n(b['s'])))
    return pd.DataFrame(out)


README = __doc__


def run(paths, hospital_map, tz, out_dir):
    os.makedirs(out_dir, exist_ok=True)
    con = duckdb.connect()
    con.execute(f"SET TimeZone = '{tz}'")
    r = Raw(con, paths)
    if 'hourly' not in r.cols:
        raise FileNotFoundError(f"the hourly respiratory table is missing: {paths.get('hourly')}")
    files = {}
    files['01_tables.csv'], files['02_columns.csv'], files['03_category_values.csv'], files['04_rows_by_year.csv'] = profile_tables(r, tz)
    build_cohort(r, tz, hospital_map)
    files['05_cohort_funnel_raw.csv'] = funnel(r)
    files['06_trach_ecmo_timing.csv'] = timing(r)
    files['07_numeric_ranges.csv'] = numeric_ranges(r)
    files['08_signals_by_year_hospital.csv'] = signals(r, tz)
    files['09_provider_coverage.csv'] = provider_coverage(r)
    files['10_sup_medications.csv'] = sup_meds(r)
    render = {
        '01_tables.csv': (['rows', 'stays', 'patients'], []),
        '03_category_values.csv': (['rows', 'stays'], [(['table', 'column'], 'rows')]),
        '04_rows_by_year.csv': (['rows', 'stays'], [(['table'], 'rows')]),
        '05_cohort_funnel_raw.csv': (['stays'], []),
        '06_trach_ecmo_timing.csv': (['stays', 'records'], [(['event'], 'stays'), (['event'], 'records')]),
        '07_numeric_ranges.csv': (['n', 'n_outside'], []),
        '08_signals_by_year_hospital.csv': (['stays'], [(['_p1'], 'stays'), (['_p2'], 'stays')]),
        '09_provider_coverage.csv': (['hours', 'attendings', 'stays'], [(['section'], 'attendings'), (['section'], 'stays'), (['_hours_part'], 'hours')]),
        '10_sup_medications.csv': (['records', 'stays'], []),
    }
    for name, df in files.items():
        if name in render:
            cols, parts = render[name]
            df = finalize(df, cols, parts, pct_of={'stays': ['pct_of_cohort']} if name.startswith('06') else None)
        df = df.drop(columns=[c for c in df.columns if c.startswith('_')])
        files[name] = df
        df.to_csv(os.path.join(out_dir, name), index=False)
        print(f'  {name}: {len(df):,} rows')
    with open(os.path.join(out_dir, 'README.txt'), 'w') as f:
        f.write(README)
    return files


def paths_from_config(cfg):
    clif, db = cfg['paths']['clif'], cfg['paths']['db']
    p = {t: os.path.join(clif, f) for t, f in CLIF_FILES.items()}
    p['hourly'] = os.path.join(db, 'clif_hourly_resp_support.parquet')
    return p


def main(argv=None):
    import argparse
    ap = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    ap.add_argument('--config', default='config.json')
    ap.add_argument('--out', default=os.path.join('output_to_box', 'raw_profile'))
    a = ap.parse_args(argv)
    with open(a.config, encoding='utf-8-sig') as f:
        cfg = json.load(f)
    print(f'Raw table profile -> {a.out}')
    run(paths_from_config(cfg), cfg['hospital_id_map'], cfg['R_timezone'], a.out)
    print('Done. Every file is aggregate (counts of 1-9 shown as <10); send the folder back as is.')


if __name__ == '__main__':
    sys.exit(main())
