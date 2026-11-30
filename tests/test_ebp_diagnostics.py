"""Gates of the aggregate diagnostics (ebp_diagnostics.ebp_definitions) match the regression notebook's samples (Nick 11/24).
Run: python tests/test_ebp_diagnostics.py (or pytest tests/)."""
import os, sys
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
import pandas as pd
import ebp_diagnostics as ebpd


def _df():
    return pd.DataFrame(dict(
        hyperglycemia=[True, False, True, False, True],
        glucose_n_readings=[1, 2, 1, 0, 3],
        glucose_shift_eligible=[True, True, False, True, True],          # row 2 has a reading but under 4 h on the ventilator
        on_or_after_first_glucose_le180=[True, True, True, True, False],
        hypoglycemia=False, sup=[True, False, True, True, False], sup_row=[True, True, True, False, True], sup_provider='A',
        sup_daily=[False, True, True, False, True], sup_daily_eligible=[True, False, True, True, True],
        admit_year=[2015, 2021, 2022, 2023, 2025],
        prone_credit=False, prone_opportunity=[True, True, True, False, True], prone_phase=['time0', 'shift', 'time0', 'shift', 'shift'], prone_provider='A'))


def test_hyperglycemia_first_controlled_is_a_subset_of_the_hyperglycemia_model():
    defs, _ = ebpd.ebp_definitions(_df())
    main, fc = defs['hyperglycemia']['gate'], defs['hyperglycemia_first_controlled']['gate']
    assert main.tolist() == [True, True, False, False, True]
    assert fc.tolist() == [True, True, False, False, False]          # Nick 11/24: the 4 h rule applies (103,353 vs 100,995 in 261119)
    assert not (fc & ~main).any()


def test_sup_eras_split_the_all_years_sample_at_2022():
    defs, _ = ebpd.ebp_definitions(_df())
    allg, e, l = defs['sup']['gate'], defs['sup_2011_2021']['gate'], defs['sup_2022_2025']['gate']
    assert e.tolist() == [True, True, False, False, False] and l.tolist() == [False, False, True, False, True]
    assert ((e | l) == allg).all() and not (e & l).any()



def test_sup_daily_eras_are_the_primary_sup_samples():
    # 11/25 (Casey; plan 261125 B1): the daily model after hour 48, split at SUP_ERA_SPLIT_YEAR
    defs, _ = ebpd.ebp_definitions(_df())
    allg, e, l = defs['sup_daily_after_48']['gate'], defs['sup_daily_2011_2021']['gate'], defs['sup_daily_2022_2025']['gate']
    assert e.tolist() == [True, False, False, False, False] and l.tolist() == [False, False, True, True, True]
    assert ((e | l) == allg).all() and not (e & l).any() and defs['sup_daily_2011_2021']['modeled_name'] == 'sup_daily'


def test_the_three_prone_samples():
    defs, _ = ebpd.ebp_definitions(_df())
    i, s, a = defs['prone_initial']['gate'], defs['prone_subsequent']['gate'], defs['prone_all']['gate']
    assert i.tolist() == [True, False, True, False, False] and s.tolist() == [False, True, False, False, True] and ((i | s) == a).all()


if __name__ == '__main__':
    fns = [v for k, v in sorted(globals().items()) if k.startswith('test_') and callable(v)]
    for f in fns:
        f()
    print(f'{len(fns)} diagnostics gate tests passed')
