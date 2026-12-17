"""Docs and code consistency (plan section 4A, layer L7): every named constant the docs rely on exists in the code with the documented default, the tracked docs do not state
retired rules as current, and no code compares death_dttm to admission_dttm (CLIF death_dttm is 00:00 of the death day; mortality is death_dttm <= discharge_dttm only).
Covers Q14, Q18, Q20, Q21 (documentation-only decisions: the limitation text is in the docs), D13, N10. Run: python tests/test_docs_consistency.py (or pytest tests/)."""
import inspect, json, os, re, sys
ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..')
sys.path.insert(0, ROOT)
from ebp import prone_day as pdy, prone_shift as pse, shift_models as sm

def cells(nb):
    return [''.join(c['source']) for c in json.load(open(os.path.join(ROOT, nb)))['cells'] if c['cell_type'] == 'code']

def const(nb, name):
    """The value text after `NAME =` / `NAME <-` in any code cell of the notebook (first match); None when absent."""
    for s in cells(nb):
        m = re.search(r'^\s*' + re.escape(name) + r'\s*(?:=|<-)\s*([^#\n]+)', s, re.M)
        if m:
            return m.group(1).strip()
    return None

WRANGLER = {'SHIFT_START_HOUR': '7', 'PRONE_ENTRY_DESIGN': "'barker'", 'PRONE_SETTINGS_WINDOW': "'before_2h'", 'PRONE_EPISODE_MERGE_HOURS': '1',
            'PRONE_STATE_OFF_ON_LOW_FIO2': 'False', 'PRONE_ENTRY_PROCEDURAL_EXCLUDE': 'False', 'PRONE_TIME0_COVARIATE_ANCHOR': "'first_gas'",
            'GLUCOSE_MIN_VENT_HOURS_PER_SHIFT': '4', 'SBT_APPLY_PS_PEEP_LIMITS': 'False', 'PRONE_MIN_EXPOSURE_HOURS': '4', 'PRONE_INHERIT_MIN_HOURS': '4',
            'SBT_SCREEN_PEEP_MAX': '10', 'SBT_SCREEN_FIO2_MAX': '0.5', 'SBT_SCREEN_PH_MIN': '7.2', 'SBT_SCREEN_SPO2_MIN': '88', 'SUP_RUNWAY_HOURS': '48',
            'PRONE_ENTRY_BIN1_END_HOURS': '36', 'PRONE_ENTRY_BIN2_END_HOURS': '72', 'PRONE_ENTRY_PRONED_WITHIN_HOURS': '24', 'PRONE_HOLD_CAP_HOURS': '24',
            'PRONE_LATE_ONSET_MIN_HOURS': '12', 'PRONE_LATE_ONSET_MAX_HOURS': '48', 'PRONE_PF_MAX': '150', 'PRONE_FIO2_MIN': '0.6', 'PRONE_PEEP_MIN': '5',
            'HYPERGLYCEMIA_THRESHOLD_MGDL': '180', 'HYPOGLYCEMIA_THRESHOLD_MGDL': '50', 'HYPERGLYCEMIA_MAX_GAP_HOURS': '6', 'SBT_MIN_IMV_HOURS_BEFORE_ELIGIBLE': '24',
            'SBT_COMFORT_DEATH_HOURS': '12', 'SBT_PARALYTIC_LOOKBACK_HOURS': '2',
            # the 11/13 decisions (plans/261116.md): SBT non-PS screen hour, SUP dose present, prone timeout as a sensitivity only, the transfer definition
            'SBT_SCREEN_MIN_NON_PS_HOURS': '1', 'SUP_REQUIRE_DOSE': 'True', 'PRONE_STATE_TIMEOUT_HOURS': 'None', 'PRONE_SENS_TIMEOUT_HOURS': '48',
            'TRANSFER_VENT_WITHIN_HOURS': '2', 'TRANSFER_ADMISSION_TYPES': "('osh', 'facility')",
            # Nick 11/24: the 4-of-6 non-PS SBT sensitivity
            'SBT_SENS_MIN_NON_PS_HOURS': '4'}
REGRESSION = {'MIN_PROVIDER_OPPORTUNITY_DAYS': '1', 'PRONE_PRIMARY_SAMPLE': '"time0"', 'PROFILE_LEVEL': '0.95', 'PROFILE_MAX_SD': '5',
              'SUP_ERA_SPLIT_YEAR': '2022', 'SBT_SENS_MIN_NON_PS_HOURS': '4'}     # Nick 11/24: Prone: Initial is the primary; SUP in two eras; SBT 4-of-6

def test_wrangler_constants_exist_with_the_documented_defaults():
    for name, want in WRANGLER.items():
        got = const('vent_ebp_wrangler.ipynb', name)
        assert got is not None, f'{name} is missing from the wrangler'
        assert got == want or got.split()[0] == want, f'{name}: documented {want}, code {got}'

def test_regression_constants_exist_with_the_documented_defaults():
    for name, want in REGRESSION.items():
        got = const('vent_ebp_regressions.ipynb', name)
        assert got is not None and got.split()[0] == want, f'{name}: documented {want}, code {got}'

def test_the_attending_minimum_is_the_same_everywhere():
    # the 261119 run: Nick 11/13 dropped the 10-row rule in the models, but the prone Table 1 and the diagnostics funnel still used 10
    from ebp import ebp_diagnostics
    model = const('vent_ebp_regressions.ipynb', 'MIN_PROVIDER_OPPORTUNITY_DAYS').split()[0]
    assert const('vent_ebp_wrangler.ipynb', 'PRONE_MIN_PROVIDER_DAYS').split()[0] == model, 'wrangler PRONE_MIN_PROVIDER_DAYS (prone Table 1) != the model minimum'
    assert str(ebp_diagnostics.MIN_PROVIDER_DAYS) == model, 'ebp_diagnostics.MIN_PROVIDER_DAYS (funnel) != the model minimum'

def test_the_sensitivity_gate_is_a_plain_switch():
    got = const('vent_ebp_regressions.ipynb', 'run_sensitivity_analyses')     # a run switch, not a rule: either value is valid (Casey turns it on for a run)
    assert got is not None and got.split()[0] in ('TRUE', 'FALSE'), got

def test_python_function_defaults_match_the_docs():
    sig = lambda f: {k: v.default for k, v in inspect.signature(f).parameters.items() if v.default is not inspect.Parameter.empty}
    g = sig(pdy.time0_gate)
    assert (g['bin1_end_hours'], g['bin2_end_hours'], g['proned_within_hours'], g['window_hours'], g['after_criteria_hours'], g['procedural_hours'], g['procedural_exclude']) == (36, 72, 24, 72, 24, 48, False)
    e = sig(pse.build_prone_episodes_v2)
    assert (e['merge_gap_hours'], e['hold_cap_hours']) == (1.0, 24.0)
    s = sig(pse.shift_rows)
    assert (s['min_exposure_hours'], s['off_on_low_fio2'], s['inherit_min_hours']) == (4, False, 4)
    p = sig(pdy.pair_gases_with_vent_hour)
    assert (p['window'], p['hours']) == ('before_2h', 2)
    assert sig(pdy.flag_gases)['supine_rule'] == 'first_documented'
    d = sm.SBT_DEFAULTS
    assert (d['screen_peep_max'], d['screen_fio2_max'], d['screen_ph_min'], d['screen_spo2_min'], d['apply_limits'], d['min_hours_since_intubation']) == (10, 0.5, 7.2, 88, False, 24)
    assert sig(sm.sup_rows)['runway_hours'] == 48
    assert d['screen_min_non_ps_hours'] == 1 and s['state_timeout_hours'] is None                       # 11/13: the non-PS rule is on; the timeout is a sensitivity only
    assert sig(sm.given_doses)['require_dose'] is True and sig(sm.transfer_flag)['within_hours'] == 2 and sig(sm.transfer_flag)['transfer_types'] == ('osh', 'facility')
    from ebp import shift_logic as sl
    assert sl.FIO2_MAX_FRACTION == 1.0
    from ebp import ebp_diagnostics
    assert ebp_diagnostics.SUP_ERA_SPLIT_YEAR == int(const('vent_ebp_regressions.ipynb', 'SUP_ERA_SPLIT_YEAR').split()[0]), 'the diagnostics SUP eras != the regression eras'
    assert int(const('vent_ebp_wrangler.ipynb', 'SBT_SENS_MIN_NON_PS_HOURS').split()[0]) == int(const('vent_ebp_regressions.ipynb', 'SBT_SENS_MIN_NON_PS_HOURS').split()[0])

def test_tracked_docs_do_not_state_retired_rules_as_current():
    banned = ["Anna's windows", "owns the whole day", "prone_cohort_entry", "prone_day_one", "sup72", "day-level prone", "5 h after intubation on day 1",
              "procedural location in the 48 h before meeting criteria", "`MIN_PROVIDER_OPPORTUNITY_DAYS = 10`", "MIN_PROVIDER_OPPORTUNITY_DAYS = 10 rows",
              "Wald intervals for MOR",
              # retired 11/24 (Nick): Time 0 became the primary prone model; the per-hospital SUP fits and the "from 2022" sensitivity are gone
              "Prone, Time 0 only", "Time 0 only model", "fits for hospitals with >= 20 attendings", "SUP_HOSPITAL_MIN_EACH_OUTCOME"]
    for f in ['docs/proning_methods.md', 'docs/prone_method_summary.md', 'README.md', 'no_push/ask_nick.md', 'CLAUDE.md']:
        if f in ('CLAUDE.md', 'no_push/ask_nick.md') and not os.path.exists(os.path.join(ROOT, f)):
            continue                                                            # gitignored: only on the development machine, not at the site
        txt = open(os.path.join(ROOT, f), encoding='utf-8').read()
        for b in banned:
            assert b not in txt, f'{f} still says {b!r}'

def test_the_docs_state_the_limitations_that_were_decided_not_to_fix():
    txt = open(os.path.join(ROOT, 'docs', 'proning_methods.md'), encoding='utf-8').read() + open(os.path.join(ROOT, 'docs', 'prone_method_summary.md'), encoding='utf-8').read()
    for needle in ['LAPS2', 'code status', 'ARDS classifier', 'Barker', '24 h ventilation minimum', 'criteria-met']:
        assert needle in txt or needle.replace('24 h ventilation', '24-hour ventilation') in txt, needle      # Q14 (not re-timed), Q18, Q20, Q21, N10

def test_no_code_compares_death_dttm_to_admission_dttm():
    """User rule: CLIF death_dttm is 00:00 of the day of death, so any comparison with admission_dttm excludes same-day deaths. Mortality is death_dttm <= discharge_dttm only."""
    bad = []
    files = [os.path.join(ROOT, f) for f in os.listdir(ROOT) if f.endswith(('.py', '.R'))]
    for nb in ('vent_ebp_wrangler.ipynb', 'vent_ebp_regressions.ipynb'):
        for i, s in enumerate(cells(nb)):
            for ln, l in enumerate(s.split('\n'), 1):
                if re.search(r'death', l, re.I) and re.search(r'admission_(dttm|date)', l) and re.search(r'[<>]=?', l) and not l.strip().startswith('#'):
                    bad.append((nb, i, ln, l.strip()[:120]))
    for f in files:
        for ln, l in enumerate(open(f, encoding='utf-8', errors='ignore'), 1):
            if re.search(r'death', l, re.I) and re.search(r'admission_(dttm|date)', l) and re.search(r'[<>]=?', l) and not l.strip().startswith(('#', '"""')):
                bad.append((os.path.basename(f), ln, l.strip()[:120]))
    assert not bad, bad

if __name__ == '__main__':
    fns = [v for k, v in sorted(globals().items()) if k.startswith('test_') and callable(v)]
    for f in fns:
        f()
    print(f'{len(fns)} docs consistency tests passed')
