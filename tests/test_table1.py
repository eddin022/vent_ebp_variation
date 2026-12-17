"""table1.py (plan 261214): the one-column "who is in it" Table 1 (strat=None, no P values) and small-cell suppression (min_cell) that every table written to
output_to_box/ uses. Run: python tests/test_table1.py (or pytest tests/)."""
import os, sys
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
import pandas as pd
from ebp import table1 as t1


def _df():
    return pd.DataFrame(dict(sex=['F'] * 30 + ['M'] * 25 + ['X'] * 5, race=['W'] * 40 + ['B'] * 15 + [None] * 5, in_model=[True] * 55 + [False] * 5,
                             rare=[True] * 4 + [False] * 56, age=range(60), died=[True, False] * 30))


SPEC = [('section', 'S'), ('cont', 'age', 'Age', 0), ('cat', 'sex', 'Sex', {}), ('cat', 'race', 'Race', {}),
        ('flag', 'in_model', 'In model'), ('flag', 'rare', 'Rare'), ('value', 'Attendings, No.', '12')]


def test_overall_column_without_p_values():
    rows, ns, miss = t1.build_table1(_df(), SPEC, strat=None, min_cell=10)
    out = t1.rows_to_df(rows, ns)
    assert list(out.columns) == ['Characteristic', 'Overall (n = 60)'] and ns == [60]
    h = t1.render_table1_html('T', rows, ns, miss, ['x'], ['note'])
    assert 'P value' not in h and "colspan='2'" in h


def test_small_cells_are_suppressed_with_the_complementary_level():
    rows, ns, _ = t1.build_table1(_df(), SPEC, strat=None, min_cell=10)
    v = {r['label']: r['vals'][0] for r in rows}
    assert v['X'] == '<10' and v['M'] == 'suppressed' and v['F'] == '30 (50)'          # X (5) is small; M is hidden so X cannot follow from the total
    assert v['Missing'] == '<10' and v['B'] == 'suppressed' and v['W'] == '40 (67)'
    assert v['In model'] == 'suppressed' and v['Rare'] == '<10' and v['Attendings, No.'] == '12'   # 5 stays not in the model is a small cell


def test_stratified_table_unchanged_without_min_cell():
    rows, ns, _ = t1.build_table1(_df(), SPEC[:4], strat='died')
    v = {r['label']: r['vals'] for r in rows}
    assert ns == [60, 30, 30] and v['X'] == ['5 (8)', '3 (10)', '2 (7)'] and 'P value' in t1.rows_to_df(rows, ns).columns


if __name__ == '__main__':
    fns = [v for k, v in sorted(globals().items()) if k.startswith('test_') and callable(v)]
    for f in fns:
        f()
    print(f'{len(fns)} table1 tests passed')
