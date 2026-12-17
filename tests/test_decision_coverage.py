"""Decision coverage (plan section 4A): every decision ID the plan lists as code-relevant must be cited by at least one test file (in a docstring or comment), so a rule
without a test cannot slip through. IDs: D = meeting decisions, N = Nick's calls after the meeting, Q = questions and their answers, M / m = code-review findings.
Documentation-only decisions (limitations stated in the docs, checked by test_docs_consistency.py) and process items are listed separately. Run: python tests/test_decision_coverage.py."""
import os, re, glob
HERE = os.path.dirname(os.path.abspath(__file__))
REQUIRED = (['D%d' % i for i in range(1, 12)] + ['D13'] + ['N%d' % i for i in range(1, 14)]
            + ['Q%d' % i for i in (2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 15, 16, 19, 22, 23, 24, 25, 26, 28, 29)]
            + ['M1', 'M2', 'M3', 'M4', 'M6', 'M7', 'm3', 'm7', 'm9'])
DOC_ONLY = ['Q14', 'Q18', 'Q20', 'Q21']          # limitation / "keep ours" decisions: stated in docs/proning_methods.md (test_docs_consistency.py)
PROCESS = ['D12', 'N14', 'Q1', 'Q17', 'Q27', 'Q30', 'Q31', 'Q32']          # scope, answers, server checks

def corpus():
    files = [p for p in glob.glob(os.path.join(HERE, '*')) if p.endswith(('.py', '.R')) and os.path.basename(p) != os.path.basename(__file__)]
    return {os.path.basename(p): open(p, encoding='utf-8', errors='ignore').read() for p in files}

def test_every_required_decision_id_is_cited_by_a_test():
    texts = corpus()
    missing = [i for i in REQUIRED if not any(re.search(r'(?<![A-Za-z0-9])' + re.escape(i) + r'(?![0-9])', t) for t in texts.values())]
    assert not missing, f'decision IDs with no test citing them: {missing}'

def test_the_lists_do_not_overlap_and_documentation_only_ids_are_in_the_docs():
    assert not set(REQUIRED) & set(DOC_ONLY) and not set(REQUIRED) & set(PROCESS)
    texts = corpus()
    assert any('Q14' in t for t in texts.values())             # test_docs_consistency.py cites the documentation-only decisions in its docstring

# ---- the 11/13 decisions that need NO code change still hold (plans/261116.md Phase 6) -----------------------------------------------------------------------------------
import json
ROOT = os.path.join(HERE, '..')
def _src(nb):
    return '\n'.join(''.join(c['source']) for c in json.load(open(os.path.join(ROOT, nb)))['cells'] if c['cell_type'] == 'code')

def test_decisions_kept_unchanged_on_11_13_still_hold():
    w, r = _src('vent_ebp_wrangler.ipynb'), _src('vent_ebp_regressions.ipynb')
    assert re.search(r'^GLUCOSE_MIN_VENT_HOURS_PER_SHIFT\s*=\s*4\b', w, re.M), 'glucose needs >= 4 h on the ventilator per shift'
    assert 'HAVING count >= 25' in w, 'the base rule keeps attendings with >= 25 first-shift encounters'
    assert 'trach_first_date' in w, 'the tracheostomy exclusion (every shift from the first trach record on) is still applied'
    assert re.search(r'^PRONE_LATE_ONSET_MIN_HOURS\s*=\s*12\b', w, re.M) and 'late_onset' in w, 'late-onset entry stays in the primary'
    assert 'list(label = "Prone: All sensitivity: 48 h timeout' in r and 'prone_opportunity_", sfx' in r, 'the 48 h timeout runs next to Prone: All, not instead of it (Nick 11/24)'
    assert re.search(r'^PRONE_STATE_TIMEOUT_HOURS\s*=\s*None\b', w, re.M), 'no timeout stays the main version of Prone: All (Nick 11/24)'
    for smp in ('"time0"', '"shift"', '"pooled"'):
        assert f'build_prone_dataset(completed_prone_list[[i]], {smp})' in r, f'the three prone models are built from the one prone sample ({smp}; Nick 11/24)'
    assert re.search(r're_terms <- paste0\("\(1 \| ", random_effect, "\)"', r), 'attending-only random intercept (no hospitalization term)'

def test_nonsustained_time0_rows_are_still_credited():
    import sys; sys.path.insert(0, ROOT)
    from ebp import prone_shift as ps; import pandas as pd
    H = 'hospitalizations_joined_id'
    gate = pd.DataFrame([dict(hospitalizations_joined_id='a', prone_cohort_entry=True, criteria_met_dttm=pd.Timestamp('2020-03-02 10:00'), time0_window_end=pd.Timestamp('2020-03-05 00:00'),
                              entry_path='nonsustained', criteria_met_hours=10.0, first_qualifying_gas_dttm=pd.Timestamp('2020-03-02 10:00'))])
    intub = pd.DataFrame([dict(hospitalizations_joined_id='a', intubation_local=pd.Timestamp('2020-03-02 00:00'))])
    eps = pd.DataFrame([dict(hospitalizations_joined_id='a', episode_start=pd.Timestamp('2020-03-02 14:00'), episode_end=pd.Timestamp('2020-03-02 22:00'), arrived_prone=False)])
    prov = pd.DataFrame([dict(hospitalizations_joined_id='a', hour_ts=pd.Timestamp('2020-03-02 00:00') + pd.Timedelta(hours=i), provider='A') for i in range(72)])
    r = ps.time0_rows(gate, intub, eps, prov).iloc[0]
    assert r['prone_entry_path'] == 'nonsustained' and r['prone_credit'] and r['prone_opportunity']      # Nick 11/13: "if you're proned, you met criteria"


if __name__ == '__main__':
    fns = [v for k, v in sorted(globals().items()) if k.startswith('test_') and callable(v)]
    for f in fns:
        f()
    print(f'{len(fns)} decision coverage tests passed')
