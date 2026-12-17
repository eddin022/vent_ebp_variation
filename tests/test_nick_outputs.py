"""The files for Nick are clearly labeled, in a document and in the files themselves (nick_outputs.py; plan section 4A).
Static: every step name the wrangler records (prone_fc / sup_fc / sbt / glucose) has a written meaning, so a new count cannot be added without saying what it is.
Dry run (skipped when the e2e outputs are missing): every Nick CSV sits in output_to_box/for_nick/, count tables carry a `meaning` for every row (never the fallback text),
the attending table says REAL IDs / for Nick only, and FOR_NICK.txt lists every file, flags the real-ID file and says which questions the files answer.
Run: python tests/test_nick_outputs.py (or pytest tests/)."""
import json, os, re, sys, tempfile
import pandas as pd
ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..')
sys.path.insert(0, ROOT)
from ebp import nick_outputs as no
OUT = os.path.join(ROOT, 'tests', 'e2e', '_work', 'wrangler_out', 'output_to_box', 'for_nick')

def wrangler_source():
    return '\n'.join(''.join(c['source']) for c in json.load(open(os.path.join(ROOT, 'vent_ebp_wrangler.ipynb')))['cells'] if c['cell_type'] == 'code')

def test_every_recorded_step_has_a_meaning():
    src = wrangler_source()
    prone = set(re.findall(r"prone_fc\['(\w+)'\]", src))
    sup = set(re.findall(r"sup_fc\['(\w+)'\]", src))
    assert len(prone) > 30 and len(sup) >= 9, (len(prone), len(sup))
    for k in prone:
        assert no.meaning_for(k, no.PRONE_FLOW, no.PRONE_PREFIX) != 'NO MEANING WRITTEN: see docs/proning_methods.md', f'prone step without a meaning: {k}'
    for k in sup:
        assert k in no.SUP_FLOW, f'sup step without a meaning: {k}'
    m = re.search(r'sbt_fc = dict\((.*?)\n_rows', src, re.S)
    sbt = set(re.findall(r'(\w+)=', m.group(1)))
    for k in sbt:
        assert k in no.SBT_FLOW, f'sbt step without a meaning: {k}'
    glu = set(re.findall(r'(\w+)=', re.search(r'glu_fc = dict\((.*?)\)\n_gl', src, re.S).group(1)))
    assert glu == set(no.GLUCOSE_FLOW), glu ^ set(no.GLUCOSE_FLOW)

def test_every_nick_writer_goes_to_the_for_nick_folder():
    src = wrangler_source()
    for f in ['base_rule_attending_before_after', 'sbt_flowchart_counts', 'sup_flowchart_counts', 'prone_flowchart_counts', 'prone_drop_reason_counts', 'prone_gas_criteria_counts',
              'prone_rule_ladder', 'glucose_flowchart_counts']:
        assert f"{{nick_path}}/{f}.csv" in src, f'{f}.csv is not written to the for_nick folder'
    assert 'write_manifest(output_box_path)' in src

def test_the_manifest_lists_every_file_flags_the_real_id_file_and_names_the_questions():
    with tempfile.TemporaryDirectory() as d:
        os.makedirs(os.path.join(d, 'for_nick'))
        open(os.path.join(d, 'for_nick', 'prone_flowchart_counts.csv'), 'w').write('x')
        p = no.write_manifest(d, run_label='test')
        t = open(p, encoding='utf-8').read()
    for f, *_ in no.FILES:
        assert f in t, f
    assert 'REAL attending IDs' in t and 'for Nick ONLY' in t and no.REAL_IDS_FILE in t
    assert '[present]' in t and 'NOT WRITTEN' in t and 'regression notebook' in t                         # present / missing / written later by R
    for q in ['Q16', 'Q22', 'Q26', 'Q28', 'Q29']:
        assert q in t, q
    assert os.path.basename(p) == no.MANIFEST

def test_dry_run_files_are_labeled_in_the_files_and_in_the_manifest():
    if not os.path.isdir(OUT):
        print('(skipped: run tests/e2e/run_wrangler_dry_run.py first)'); return
    for f in ['sbt_flowchart_counts.csv', 'sup_flowchart_counts.csv', 'prone_flowchart_counts.csv', 'glucose_flowchart_counts.csv', 'prone_gas_criteria_counts.csv']:
        df = pd.read_csv(os.path.join(OUT, f), dtype=str)
        assert 'meaning' in df.columns and df['meaning'].notna().all() and not df['meaning'].str.contains('NO MEANING WRITTEN').any(), f
        assert df['meaning'].str.len().min() > 15, f
    dr = pd.read_csv(os.path.join(OUT, 'prone_drop_reason_counts.csv'), dtype=str)
    assert {'step_meaning', 'reason_meaning'} <= set(dr.columns) and not dr['step_meaning'].str.contains('NO MEANING WRITTEN').any()
    lad = pd.read_csv(os.path.join(OUT, 'prone_rule_ladder.csv'), dtype=str)
    assert list(lad.columns[:2]) == ['scenario', 'description'] and lad['description'].notna().all()
    att = pd.read_csv(os.path.join(OUT, no.REAL_IDS_FILE), dtype=str)
    assert att['note'].str.contains('REAL attending IDs').all() and 'prov_npi_shifted' in att.columns
    t = open(os.path.join(OUT, no.MANIFEST), encoding='utf-8').read()
    for f in os.listdir(OUT):
        if f.endswith('.csv'):
            assert f in t, f'{f} is in the folder but not in FOR_NICK.txt'
    assert not [l for l in t.splitlines() if 'present]' in l and 'not here' in l]
    g = pd.read_csv(os.path.join(OUT, 'glucose_flowchart_counts.csv'), dtype=str).set_index('step')['n']
    assert 'shifts_under_4_vent_hours' in g.index and 'shifts_under_4_vent_hours_with_a_reading' in g.index        # Q28

if __name__ == '__main__':
    fns = [v for k, v in sorted(globals().items()) if k.startswith('test_') and callable(v)]
    for f in fns:
        f()
    print(f'{len(fns)} nick output tests passed')
