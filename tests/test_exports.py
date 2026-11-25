"""Export hygiene (plan section 4A): every CSV the new code writes to output_to_box/ shows no count between 1 and 9 and no attending identifier, except the before/after
attending table that goes to Nick (Q16, real IDs and exact counts by decision of 11/11). Reads the outputs of the wrangler dry run (tests/e2e/run_wrangler_dry_run.py); skipped
when they are not there. Run: python tests/test_exports.py (or pytest tests/)."""
import glob, os, re, sys
import pandas as pd
ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..')
OUT = os.path.join(ROOT, 'tests', 'e2e', '_work', 'wrangler_out', 'output_to_box', 'for_nick')       # every file for Nick lives in output_to_box/for_nick/
ALLOWED_IDS = {'base_rule_attending_before_after.csv'}
NEW = ['prone_drop_reason_counts.csv', 'prone_gas_criteria_counts.csv', 'prone_rule_ladder.csv', 'prone_flowchart_counts.csv', 'sbt_flowchart_counts.csv', 'sup_flowchart_counts.csv',
       'sbt_race_counts.csv']      # Nick 11/24: SBT by race

def test_new_csvs_have_no_small_counts_and_no_identifiers():
    if not os.path.isdir(OUT):
        print('(skipped: run tests/e2e/run_wrangler_dry_run.py first)'); return
    for f in NEW:
        p = os.path.join(OUT, f)
        assert os.path.exists(p), f'{f} was not written'
        df = pd.read_csv(p, dtype=str)
        assert not [c for c in df.columns if re.search(r'prov|npi|attending|patient|hospitalizations_joined_id|mdm', c, re.I)], (f, list(df.columns))
        for c in df.columns:
            for v in df[c].dropna():
                if re.fullmatch(r'\d+', v.strip()) and 1 <= int(v) <= 9 and c not in ('limits_applied_in_primary',) and not re.search(r'min_rows|hour|level', c):
                    raise AssertionError(f'{f}: column {c} shows the count {v}')

def test_the_attending_table_for_nick_has_real_ids_and_the_other_csvs_do_not():
    if not os.path.isdir(OUT):
        print('(skipped: run tests/e2e/run_wrangler_dry_run.py first)'); return
    t = pd.read_csv(os.path.join(OUT, 'base_rule_attending_before_after.csv'))
    assert {'prov_npi_shifted', 'n_first_encounters_old_rule', 'n_first_encounters_new_rule', 'status'} <= set(t.columns)
    for p in glob.glob(os.path.join(OUT, '*.csv')):
        if os.path.basename(p) in ALLOWED_IDS:
            continue
        head = pd.read_csv(p, nrows=3)
        assert 'prov_npi_shifted' not in head.columns and 'hospitalizations_joined_id' not in head.columns, os.path.basename(p)

if __name__ == '__main__':
    fns = [v for k, v in sorted(globals().items()) if k.startswith('test_') and callable(v)]
    for f in fns:
        f()
    print(f'{len(fns)} export tests passed')
