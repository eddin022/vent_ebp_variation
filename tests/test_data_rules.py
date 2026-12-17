"""Ground truth for the 11/13 data rules (plans/261116.md, 1a and 1e): FiO2 above 1 is read as missing (shift_logic.fio2_clean / clean_fio2) and the
transfer flag (shift_models.transfer_flag). Expected values are worked out by hand. Run: python tests/test_data_rules.py (or pytest tests/)."""
import os, sys
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
import duckdb
import numpy as np
import pandas as pd
from ebp import shift_logic as sl
from ebp import shift_models as sm

H = 'hospitalizations_joined_id'

# ------------------------------------------------------------------ FiO2 above 1 -> missing (Nick 11/13)
def test_sql_macro_sets_values_above_1_to_null_and_keeps_the_rest():
    con = duckdb.connect()
    sl.register_fio2_clean(con)
    got = con.sql("SELECT fio2_clean(x::DOUBLE) AS y FROM (VALUES (0.21), (0.5), (1.0), (1.01), (5.0), (60.0), (NULL)) t(x)").df()['y'].tolist()
    assert got[:3] == [0.21, 0.5, 1.0] and all(pd.isna(v) for v in got[3:]), got

def test_sql_macro_aggregates_ignore_the_cleaned_values():
    con = duckdb.connect()
    sl.register_fio2_clean(con)
    r = con.sql("SELECT MIN(fio2_clean(x::DOUBLE)), MAX(fio2_clean(x::DOUBLE)) FROM (VALUES (0.4), (5.0), (0.6)) t(x)").fetchone()
    assert r == (0.4, 0.6)                                                       # vent_fio2_max no longer reports 5

def test_pandas_helper_matches_the_macro():
    s = sl.clean_fio2([0.3, 1.0, 1.5, 40, np.nan, '0.5'])
    assert s.iloc[0] == 0.3 and s.iloc[1] == 1.0 and s.iloc[2:5].isna().all() and s.iloc[5] == 0.5

def test_a_cleaned_fio2_behaves_like_a_blank_fio2_in_the_sbt_screen():
    # Nick's screen passes a missing FiO2, so a raw 5 (a data-entry error) set to missing passes like any blank value, while a real 0.6 fails
    c = sm.SBT_DEFAULTS
    t = np.datetime64('2020-03-03T07:00')
    blank = sm._screen_ok(5., float(sl.clean_fio2([5.0]).iloc[0]), t, None, None, c)
    assert blank == sm._screen_ok(5., np.nan, t, None, None, c) == True
    assert not sm._screen_ok(5., 0.6, t, None, None, c)

def test_the_cleaned_value_does_not_reach_an_sf_ratio():
    fio2 = sl.clean_fio2([0.5, 5.0])
    sf = pd.Series([95., 95.]) / fio2
    assert sf.iloc[0] == 190 and pd.isna(sf.iloc[1])                             # 95 / 5 = 19 would have looked like severe hypoxemia

# ------------------------------------------------------------------ transfers admitted already ventilated (Nick 11/13; definition Casey 11/17)
def adm(rows):
    return pd.DataFrame(rows, columns=[H, 'admission_type_category', 'hours_admit_to_first_imv'])

def test_transfer_flag_cases():
    out = sm.transfer_flag(adm([('a', 'osh', 1.0), ('b', 'osh', -1.0), ('c', 'osh', 3.0), ('d', 'ed', 1.0), ('e', 'Facility', 2.0),
                                ('f', 'osh', np.nan), ('g', None, 0.5), ('h', 'facility', 2.01)])).set_index(H)['arrived_ventilated_transfer']
    assert out.to_dict() == dict(a=True, b=True, c=False, d=False, e=True, f=False, g=False, h=False)

def test_transfer_flag_constants_are_respected():
    out = sm.transfer_flag(adm([('a', 'osh', 3.0), ('b', 'direct', 0.0)]), transfer_types=('osh', 'direct'), within_hours=4).set_index(H)['arrived_ventilated_transfer']
    assert out.to_dict() == dict(a=True, b=True)
    up = sm.transfer_flag(adm([('a', 'osh', 1.0), ('b', 'FACILITY', 1.0)]), transfer_types=('OSH', 'Facility')).set_index(H)['arrived_ventilated_transfer']
    assert up.to_dict() == dict(a=True, b=True)                                  # the constants and the site values match case-insensitively


# ------------------------------------------------------------------ CLIF categories match whatever their case (older CLIF builds use 'IMV', 'Prone', ...)
def _wrangler_sql_lines():
    import json, re
    nb = json.load(open(os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'vent_ebp_wrangler.ipynb')))
    for i, c in enumerate(nb['cells']):
        if c['cell_type'] == 'code':
            for l in ''.join(c['source']).split('\n'):
                if not l.lstrip().startswith('#'):
                    yield i, l

def test_no_case_sensitive_category_comparison_in_the_wrangler():
    import re
    bare = re.compile(r"(?<![\w(])(\w+\.)?\w+_(category|group)\s*(=\s*'|IN\s*\()")      # e.g. device_category = 'imv' without LOWER( ) or ILIKE
    bad = [(i, l.strip()) for i, l in _wrangler_sql_lines() if bare.search(l)]
    assert not bad, bad

def test_lower_matches_old_upper_case_values():
    con = duckdb.connect()
    n = con.sql("SELECT COUNT(*) FROM (VALUES ('IMV'), ('imv'), ('Imv'), ('NIPPV')) t(device_category) WHERE LOWER(device_category) = 'imv'").fetchone()[0]
    assert n == 3


if __name__ == '__main__':
    fns = [v for k, v in sorted(globals().items()) if k.startswith('test_') and callable(v)]
    for f in fns:
        f()
    print(f'{len(fns)} data rule tests passed')
