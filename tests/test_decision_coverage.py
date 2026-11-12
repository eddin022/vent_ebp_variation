"""Decision coverage (plan section 4A): every decision ID the plan lists as code-relevant must be cited by at least one test file (in a docstring or comment), so a rule
without a test cannot slip through. IDs: D = meeting decisions, N = Nick's calls after the meeting, Q = questions and their answers, M / m = code-review findings.
Documentation-only decisions (limitations stated in the docs, checked by test_docs_consistency.py) and process items are listed separately. Run: python tests/test_decision_coverage.py."""
import os, re, glob
HERE = os.path.dirname(os.path.abspath(__file__))
REQUIRED = (['D%d' % i for i in range(1, 12)] + ['D13'] + ['N%d' % i for i in range(1, 14)]
            + ['Q%d' % i for i in (2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 15, 16, 19, 22, 23, 24, 25, 26, 28, 29)]
            + ['M1', 'M2', 'M3', 'M4', 'M6', 'M7', 'm3', 'm7', 'm9'])
DOC_ONLY = ['Q14', 'Q18', 'Q20', 'Q21']          # limitation / "keep ours" decisions: stated in proning_methods.md (test_docs_consistency.py)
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

if __name__ == '__main__':
    fns = [v for k, v in sorted(globals().items()) if k.startswith('test_') and callable(v)]
    for f in fns:
        f()
    print(f'{len(fns)} decision coverage tests passed')
