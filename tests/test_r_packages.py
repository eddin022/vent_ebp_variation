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
    for f in ['pool_variance_ci.R', 'interval_benchmark.R', 'ebp_model_diagnostics.R', 'laps2_date.R', 'laps2_wrangler.R', 'ards_classifier.R',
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


def test_the_kernel_check_compares_folders_not_text():
    home = 'C:\\Users\\me\\miniconda3\\envs\\vent_ebp_r\\Lib\\R'
    assert rp.same_r('C:/Users/me/miniconda3/envs/vent_ebp_r/Lib/R/bin/x64/R', home)
    assert rp.same_r('c:\\users\\me\\MINICONDA3\\envs\\vent_ebp_r\\lib\\R\\bin\\x64\\R.exe', home)
    assert not rp.same_r('C:/Users/me/miniconda3/envs/myR_new/Lib/R/bin/x64/R', home)
    assert not rp.same_r('C:/Program Files/R/R-4.4.1/bin/x64/R', home) and not rp.same_r('', home)


def test_the_r_check_reports_which_r_and_names_a_package_that_does_not_load():
    if shutil.which('Rscript') is None:
        print('  (no Rscript on PATH: R check skipped)'); return
    r = rp.check_r(['stats', 'jsonlite', 'notapkg'])
    assert r['r_home'] and r['rscript'] and os.path.basename(r['rscript']).lower().startswith('rscript')
    assert len(r['problems']) == 1 and 'notapkg' in r['problems'][0] and 'jsonlite' not in r['problems'][0]
    assert rp.check_r(['stats'])['problems'] == []


if __name__ == '__main__':
    fns = [v for k, v in sorted(globals().items()) if k.startswith('test_') and callable(v)]
    for f in fns:
        f()
    print(f'{len(fns)} R package tests passed')
