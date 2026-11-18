"""r_env.py: finding the R conda environment and running R inside it (DLL folders on PATH, only its own packages). Hand-built folder layouts for
Windows and macOS / Linux; no conda or R needed. Run: python tests/test_r_env.py"""
import os, sys, tempfile
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
import r_env


def _touch(*parts):
    p = os.path.join(*parts)
    os.makedirs(os.path.dirname(p), exist_ok=True)
    open(p, 'w').close()
    return p


def _win_env(root, name='myR_new'):
    pre = os.path.join(root, 'envs', name)
    rs = _touch(pre, 'Lib', 'R', 'bin', 'x64', 'Rscript.exe')
    for d in (('Library', 'bin'), ('Library', 'mingw-w64', 'bin'), ('conda-meta',)):
        os.makedirs(os.path.join(pre, *d), exist_ok=True)
    return pre, rs


def test_env_name_comes_from_the_yaml_unless_config_overrides():
    assert r_env.env_name() == 'myR_new'
    assert r_env.env_name({'r_conda_env': 'other'}) == 'other'
    assert r_env.env_name({'r_conda_env': ''}) == 'myR_new'


def test_windows_layout_rscript_and_prefix():
    with tempfile.TemporaryDirectory() as t:
        pre, rs = _win_env(t)
        assert r_env.rscript_in(pre, windows=True) == rs
        assert os.path.normcase(r_env.prefix_from_rscript(rs)) == os.path.normcase(os.path.normpath(pre))   # four folders up, like the .bat files


def test_an_rscript_outside_a_conda_environment_is_not_taken_for_one():
    with tempfile.TemporaryDirectory() as t:
        rs = _touch(t, 'Program Files', 'R', 'R-4.4.1', 'bin', 'x64', 'Rscript.exe')                    # main R: no conda-meta
        assert r_env.prefix_from_rscript(rs) is None
        assert r_env.prefix_from_rscript(os.path.join(t, 'missing.exe')) is None


def test_activate_puts_the_dll_folders_first_and_isolates_the_packages():
    with tempfile.TemporaryDirectory() as t:
        pre, rs = _win_env(t)
        env = r_env.activate(pre, environ={'PATH': 'C:/Windows', 'R_HOME': 'C:/Program Files/R/R-4.4.1', 'R_LIBS': 'x', 'R_LIBS_USER': 'C:/Users/me/R'},
                             windows=True, pathsep=';')
        parts = env['PATH'].split(';')
        assert parts[0] == os.path.join(pre, 'Library', 'bin') and parts[1] == os.path.join(pre, 'Library', 'mingw-w64', 'bin') and parts[-1] == 'C:/Windows'
        assert os.path.join(pre, 'Library', 'usr', 'bin') not in parts                                    # only folders that exist
        assert 'R_HOME' not in env and 'R_LIBS' not in env
        assert env['R_LIBS_USER'].startswith(pre) and not os.path.exists(env['R_LIBS_USER'])            # no user library from another R
        assert env['RSCRIPT'] == rs == env['EBP_RSCRIPT'] and env['EBP_R_PREFIX'] == pre


def test_activate_does_not_change_the_callers_environment():
    with tempfile.TemporaryDirectory() as t:
        pre, _ = _win_env(t)
        base = {'PATH': 'C:/Windows', 'R_HOME': 'keep'}
        r_env.activate(pre, environ=base, windows=True, pathsep=';')
        assert base == {'PATH': 'C:/Windows', 'R_HOME': 'keep'}


def test_the_kernel_check_compares_folders_not_text():
    pre = 'C:\\Users\\me\\miniconda3\\envs\\myR_new'
    assert r_env.kernel_uses_prefix('C:/Users/me/miniconda3/envs/myR_new/Lib/R/bin/x64/R', pre)
    assert r_env.kernel_uses_prefix('c:\\users\\me\\MINICONDA3\\envs\\myR_new\\lib\\R\\bin\\x64\\R.exe', pre)
    assert not r_env.kernel_uses_prefix('C:/Users/me/miniconda3/envs/myR_new2/Lib/R/bin/x64/R', pre)    # a sibling environment is not inside
    assert not r_env.kernel_uses_prefix('C:/Program Files/R/R-4.4.1/bin/x64/R', pre)
    assert not r_env.kernel_uses_prefix('', pre)


def test_resolve_prefers_rscript_path_when_it_is_inside_a_conda_environment():
    with tempfile.TemporaryDirectory() as t:
        pre, rs = _win_env(t, 'myR')
        if sys.platform != 'win32':                                                                         # the posix layout of the same idea
            rs = _touch(pre, 'bin', 'Rscript')
        got_pre, got_rs, note = r_env.resolve({'rscript_path': rs})
        assert os.path.normcase(got_pre) == os.path.normcase(os.path.normpath(pre)) and got_rs == rs and 'rscript_path' in note


def test_every_r_package_the_code_loads_is_checked_by_setup():
    import json, re
    root = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..')
    src = ''.join(''.join(c['source']) for c in json.load(open(os.path.join(root, 'vent_ebp_regressions.ipynb')))['cells'] if c['cell_type'] == 'code')
    for f in ['pool_variance_ci.R', 'interval_benchmark.R', 'ebp_model_diagnostics.R', 'laps2_date.R', 'laps2_wrangler.R', 'ards_classifier.R',
              'tests/test_regression_helpers.R', 'tests/test_pool_variance_ci.R']:
        if os.path.exists(os.path.join(root, f)):
            src += open(os.path.join(root, f), encoding='utf-8').read()
    used = set(re.findall(r'(?:library|require|requireNamespace)\(\s*["\']?([A-Za-z][A-Za-z0-9.]+)', src)) | set(re.findall(r'\b([A-Za-z][A-Za-z0-9.]+)::', src))
    base = {'stats', 'utils', 'grid', 'methods', 'grDevices', 'graphics', 'tools', 'parallel', 'package', 'base', 'compiler', 'splines'}
    missing = sorted(used - base - set(r_env.R_PACKAGES))
    assert not missing, f'add to r_env.R_PACKAGES (and r_requirements.yaml): {missing}'


if __name__ == '__main__':
    fns = [v for k, v in sorted(globals().items()) if k.startswith('test_') and callable(v)]
    for f in fns:
        f()
    print(f'{len(fns)} r_env tests passed')
