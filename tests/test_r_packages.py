"""Every R package the code loads is (a) loaded by run_pipeline.py's preflight (R_PACKAGES) and (b) installed by r_requirements.yaml, directly or as a
dependency of a listed package; and the preflight's R check works on the local R. Run: python tests/test_r_packages.py"""
import json, os, re, shutil, sys
ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..')
sys.path.insert(0, ROOT)
import run_pipeline as rp

BASE = {'stats', 'utils', 'grid', 'methods', 'grDevices', 'graphics', 'tools', 'parallel', 'package', 'base', 'compiler', 'splines'}
COMES_WITH = {'dplyr': 'tidyverse', 'forcats': 'tidyverse', 'ggplot2': 'tidyverse', 'tibble': 'tidyverse', 'tidyr': 'tidyverse', 'readr': 'tidyverse',
              'scales': 'tidyverse', 'future': 'future.apply', 'parallelly': 'future.apply'}


def _used():
    src = ''.join(''.join(c['source']) for c in json.load(open(os.path.join(ROOT, 'vent_ebp_regressions.ipynb')))['cells'] if c['cell_type'] == 'code')
    for f in ['R/pool_variance_ci.R', 'R/interval_benchmark.R', 'R/ebp_model_diagnostics.R', 'laps2_date.R', 'laps2_wrangler.R', 'ards_classifier.R',
              'tests/test_regression_helpers.R', 'tests/test_pool_variance_ci.R']:
        if os.path.exists(os.path.join(ROOT, f)):
            src += open(os.path.join(ROOT, f), encoding='utf-8').read()
    src = '\n'.join(l for l in src.splitlines() if not l.lstrip().startswith('#'))      # commented-out package lists are not loaded
    used = set(re.findall(r'(?:library|require|requireNamespace)\(\s*["\']?([A-Za-z][A-Za-z0-9.]+)', src)) | set(re.findall(r'\b([A-Za-z][A-Za-z0-9.]+)::', src))
    for m in re.finditer(r'packages\s*<-\s*c\(([^)]*)\)', src):                    # the LAPS2 / ARDS scripts list their packages in a vector
        used |= set(re.findall(r'"([A-Za-z][A-Za-z0-9.]+)"', m.group(1)))
    return used - BASE


def _yaml_packages():
    txt = open(os.path.join(ROOT, 'r_requirements.yaml'), encoding='utf-8').read()
    return {m.lower() for m in re.findall(r'^\s*-\s*r-([A-Za-z0-9.]+)', txt, re.M)}


def test_every_package_the_code_loads_is_checked_by_preflight():
    missing = sorted(_used() - set(rp.R_PACKAGES))
    assert not missing, f'add to run_pipeline.R_PACKAGES: {missing}'


def test_every_checked_package_is_installed_by_the_yaml():
    y = _yaml_packages()
    missing = [p for p in rp.R_PACKAGES if p.lower() not in y and COMES_WITH.get(p, '').lower() not in y]
    assert not missing, f'add to r_requirements.yaml (as r-<name>): {missing}'


def test_the_yaml_environment_name_matches_the_pipeline():
    txt = open(os.path.join(ROOT, 'r_requirements.yaml'), encoding='utf-8').read()
    assert re.search(r'^name:\s*(\S+)', txt, re.M).group(1) == rp.R_ENV_NAME


def test_the_r_kernel_runs_the_given_r_whatever_is_registered():
    km = rp.r_kernel_manager('C:/envs/vent_ebp_r/Lib/R/bin/x64/R.exe')
    assert km.kernel_name == 'ir' and km.kernel_spec.argv[0] == 'C:/envs/vent_ebp_r/Lib/R/bin/x64/R.exe'
    assert km.kernel_spec.argv[-1] == '{connection_file}' and 'IRkernel::main()' in km.kernel_spec.argv
    assert set(km.kernel_spec_manager.find_kernel_specs()) == {'ir'}      # only this spec: a machine-wide 'ir' kernel is never used


def test_a_failure_report_leads_with_the_error_message_not_the_call_stack():
    import nbformat
    cell = nbformat.v4.new_code_cell('fit_all()')
    cell.outputs = [nbformat.v4.new_output('stream', name='stdout', text='SUP sensitivity: hospital 7 only: 812 rows\n'),
                    nbformat.v4.new_output('error', ename='ERROR', evalue='glmer fitted 800 of 812 rows', traceback=['\x1b[31m1. f()\x1b[0m'] + ['. long R call stack'] * 400)]
    nb = nbformat.v4.new_notebook(cells=[nbformat.v4.new_markdown_cell('# x'), nbformat.v4.new_code_cell('ok'), cell])
    rep = rp.describe_failure(nb)
    assert rep.startswith('failing cell 2: fit_all()') and 'hospital 7 only' in rep and 'ERROR: glmer fitted 800 of 812 rows' in rep
    assert rep.index('glmer fitted') < rep.index('long R call stack') and len(rep) < 4000 and '\x1b' not in rep
    assert rp.describe_failure(nbformat.v4.new_notebook(cells=[nbformat.v4.new_code_cell('ok')])) == 'no cell with an error output was found'


def test_the_r_check_reports_which_r_and_names_a_package_that_does_not_load():
    if shutil.which('Rscript') is None:
        print('  (no Rscript on PATH: R check skipped)'); return
    r = rp.check_r(['stats', 'jsonlite', 'notapkg'])
    assert r['r_home'] and r['rscript'] and os.path.basename(r['rscript']).lower().startswith('rscript')
    assert r['r_exe'] and os.path.exists(r['r_exe'])
    assert len(r['problems']) == 1 and 'notapkg' in r['problems'][0] and 'jsonlite' not in r['problems'][0]
    assert rp.check_r(['stats'])['problems'] == []


def test_the_r_kernel_starts_and_runs_r():
    if shutil.which('Rscript') is None:
        print('  (no Rscript on PATH: kernel check skipped)'); return
    r = rp.check_r(['IRkernel'])
    if r['problems']:
        print('  (IRkernel not installed in this R: kernel check skipped)'); return
    import subprocess
    # in a child process with captured output, as tests/run_all.py runs it: a kernel left running keeps the pipe open and this never returns
    code = (f"import sys; sys.path.insert(0, {ROOT!r}); import run_pipeline as rp; "
            f"assert rp.check_r_kernel({r['r_exe']!r}) == []; p = rp.check_r_kernel('/no/such/R'); assert p and 'did not start' in p[0]; print('ok')")
    try:
        out = subprocess.run([sys.executable, '-c', code], capture_output=True, text=True, timeout=180)
    except subprocess.TimeoutExpired:
        raise AssertionError('check_r_kernel left the R kernel running (the output pipe never closed)')
    assert out.returncode == 0 and 'ok' in out.stdout, out.stdout + out.stderr


if __name__ == '__main__':
    fns = [v for k, v in sorted(globals().items()) if k.startswith('test_') and callable(v)]
    for f in fns:
        f()
    print(f'{len(fns)} R package tests passed')
