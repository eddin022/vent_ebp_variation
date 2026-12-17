"""Mutation check (Tier 2, plan section 4A): flip each key rule on purpose in a TEMPORARY copy of the code and confirm that at least one test fails. A rule whose mutation
passes every test is a rule without a test. Run: python tests/mutation_check.py (about a minute). The repository files are never changed."""
import os, shutil, subprocess, sys, tempfile
ROOT = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
MODULES = ['ebp/prone_day.py', 'ebp/prone_shift.py', 'ebp/shift_logic.py', 'ebp/shift_models.py', 'ebp/prone_audit.py']
PY_TESTS = ['test_prone_phase1.py', 'test_prone_shifts.py', 'test_prone_audit.py', 'test_sbt_shifts.py', 'test_sup_shifts.py', 'test_data_rules.py', 'test_invariants.py']
# (module, old text, new text, what the mutation breaks)
MUTATIONS = [
    ('ebp/prone_day.py', 'bin1_end_hours=36', 'bin1_end_hours=37', 'Barker bin 1 ends at 36 h'),
    ('ebp/prone_day.py', 'bin2_end_hours=72', 'bin2_end_hours=73', 'Barker bin 2 ends at 72 h'),
    ('ebp/prone_day.py', "g['meets_physiology'] = (g['pf_ratio'] <= pf_max)", "g['meets_physiology'] = (g['pf_ratio'] < pf_max)", 'PF <= 150 is inclusive'),
    ('ebp/prone_day.py', "def pair_gases_with_vent_hour(po2, hourly, window='before_2h', hours=2):", "def pair_gases_with_vent_hour(po2, hourly, window='before_2h', hours=3):", 'settings window is 2 h'),
    ('ebp/prone_day.py', "wk = [k for k in ks if (k <= 0 or window == 'both_2h')]", "wk = [k for k in ks]", 'FiO2 / PEEP only from the draw hour and the 2 h before'),
    ('ebp/prone_shift.py', 'if merged and (s - merged[-1][1]) < gap:', 'if merged and (s - merged[-1][1]) <= gap:', 'a supine stretch of exactly 1 h does not merge'),
    ('ebp/prone_shift.py', 'opp = credit or n_expo >= min_exposure_hours', 'opp = credit or n_expo > min_exposure_hours', 'the 4 h rule is inclusive'),
    ('ebp/prone_shift.py', "& (g['pf_ratio'].to_numpy(dtype=float) > 150)) & ~on", "& (g['pf_ratio'].to_numpy(dtype=float) >= 150)) & ~on", 'the state ends at PF > 150, not >= 150'),
    ('ebp/prone_shift.py', "who = start[1]", "who = gr['provider'].iloc[ii[ins][0]]", 'credit goes to the provider at the start hour'),
    ('ebp/prone_shift.py', "                if not arrived and not carried:", "                if False:", 'a different attending who proned gets the row'),
    ('ebp/shift_logic.py', 'SHIFT_START_HOUR = 7', 'SHIFT_START_HOUR = 8', 'shifts start at 07:00'),
    ('ebp/shift_models.py', "peep < c['screen_peep_max']", "peep <= c['screen_peep_max']", 'the SBT screen is strict (PEEP < 10)'),
    ('ebp/shift_models.py', "in1 = (ts >= S) & (ts < c1)", "in1 = (ts >= S) & (ts <= c1)", 'chance 1 ends before 13:00'),
    ('ebp/shift_models.py', "d = d[(d['ts'] >= d['intubation_local']) & (d['ts'] < d['hour48'])]", "d = d[(d['ts'] >= d['intubation_local']) & (d['ts'] <= d['hour48'])]", 'a dose at exactly hour 48 is a ding'),
    ('ebp/shift_models.py', "c = c[c['hour48'] <= c['ep1_end_local']]", "c = c[c['hour48'] < c['ep1_end_local']]", 'on IMV at hour 48 is inclusive'),
    ('ebp/prone_day.py', "g['supine'] = (lp == 'not_prone') | stale | (lp.isna() & (first != 'prone'))", "g['supine'] = (lp == 'not_prone') | stale", "no earlier position record means supine"),
    # the 11/13 rules (plans/261116.md Phase 6)
    ('ebp/shift_models.py', "if non_ps_min > np.timedelta64(0, 's') and cov_non_ps < non_ps_min:", "if False:", 'SBT: PS/CPAP the whole screen window takes the shift out'),
    ('ebp/shift_models.py', "cov_non_ps = held[~is_ps | is_t].sum()", "cov_non_ps = held[~is_ps].sum()", 'SBT: a T-piece record counts as non-PS time'),
    ('ebp/shift_models.py', "ok &= (d > 0) if require_dose else (d.isna() | (d > 0))", "ok &= d.isna() | (d > 0)", 'SUP: a dose must be present (a missing dose never credits)'),
    ('ebp/shift_logic.py', "CASE WHEN x > {float(max_fraction)} THEN NULL ELSE x END", "x", 'FiO2 above 1 is read as missing (SQL)'),
    ('ebp/shift_logic.py', "return s.where(~(s > max_fraction))", "return s", 'FiO2 above 1 is read as missing (pandas)'),
    ('ebp/prone_shift.py', "if timeout is not None and state and hts[i] >= last_on + timeout:", "if timeout is not None and state and hts[i] > last_on + timeout:", 'the 48 h timeout fires at exactly 48 h'),
    ('ebp/prone_shift.py', "                    last_on = events[k][0] - HOUR", "                    pass", 'a qualifying gas restarts the timeout clock'),
    ('ebp/shift_models.py', "& (h <= within_hours)).astype(bool)", "& (h <= within_hours) & (h >= 0)).astype(bool)", 'transfer: a first IMV record charted before admission counts'),
    ('ebp/shift_models.py', "t.isin([x.lower() for x in transfer_types])", "t.isin(transfer_types)", 'transfer: the admission type matches case-insensitively'),
]

def run(tmp, tests):
    fails = []
    for t in tests:
        r = subprocess.run([sys.executable, '-W', 'ignore', os.path.join(tmp, 'tests', t)], capture_output=True, text=True, cwd=tmp)
        if r.returncode != 0:
            fails.append(t)
    return fails

def main():
    survived = []
    for mod, old, new, why in MUTATIONS:
        tmp = tempfile.mkdtemp()
        os.makedirs(os.path.join(tmp, 'tests'))
        shutil.copytree(os.path.join(ROOT, 'ebp'), os.path.join(tmp, 'ebp'), ignore=shutil.ignore_patterns('__pycache__'))   # the whole package (MODULES are its mutated files)
        for t in PY_TESTS:
            shutil.copy(os.path.join(ROOT, 'tests', t), os.path.join(tmp, 'tests', t))
        shutil.copy(os.path.join(ROOT, 'vent_ebp_wrangler.ipynb'), os.path.join(tmp, 'vent_ebp_wrangler.ipynb'))   # test_data_rules reads it; without it every mutation is a false kill
        src = open(os.path.join(tmp, mod)).read()
        if src.count(old) != 1:
            print(f'!! cannot apply ({src.count(old)} matches): {mod}: {old[:60]}'); survived.append(why); continue
        open(os.path.join(tmp, mod), 'w').write(src.replace(old, new))
        failed = run(tmp, PY_TESTS)
        print(('killed  ' if failed else 'SURVIVED'), f'{why} -> {failed if failed else "no test failed"}', flush=True)
        if not failed:
            survived.append(why)
        shutil.rmtree(tmp, ignore_errors=True)
    if survived:
        sys.exit(f'{len(survived)} mutation(s) survived: {survived}')
    print(f'all {len(MUTATIONS)} mutations were caught')

if __name__ == '__main__':
    main()
