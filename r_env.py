"""The project's R: the conda environment defined in r_requirements.yaml (its `name:`, or `r_conda_env` in config.json).

run_pipeline.py uses it for everything that runs R: the R tests, the LAPS2 / ARDS .bat files (they read RSCRIPT) and the `ir` kernel of the
regression notebook. A conda R on Windows exits at once with no message (0xC0000135, a missing DLL) unless the environment's DLL folders are on
PATH, which `activate` adds. It also drops R_HOME / R_LIBS and points R_LIBS_USER at a folder that does not exist, so only the packages and
versions installed from r_requirements.yaml are loaded (never a user library from another R install).

    uv run python run_pipeline.py --setup-r     # create or update the environment from r_requirements.yaml, check the packages, register it as `ir`
"""
import json
import os
import re
import shutil
import subprocess
import sys

ROOT = os.path.dirname(os.path.abspath(__file__))
YAML = os.path.join(ROOT, 'r_requirements.yaml')
# every R package the pipeline loads (notebook, sourced .R files, tests, LAPS2 / ARDS scripts); --setup-r checks that each one loads
R_PACKAGES = ['arm', 'arrow', 'broom', 'broom.mixed', 'collapse', 'data.table', 'DBI', 'dplyr', 'duckdb', 'forcats', 'fst', 'future', 'future.apply',
              'ggplot2', 'gt', 'gtsummary', 'IRkernel', 'jsonlite', 'lme4', 'lubridate', 'mice', 'mitml', 'parallelly', 'patchwork', 'performance',
              'pscl', 'readr', 'rlang', 'rvest', 'scales', 'tableone', 'tibble', 'tictoc', 'tidyr', 'tidyverse']


def env_name(cfg=None, yaml_path=YAML):
    if cfg and cfg.get('r_conda_env'):
        return cfg['r_conda_env']
    with open(yaml_path, encoding='utf-8') as f:
        for line in f:
            m = re.match(r'\s*name:\s*(\S+)', line)
            if m:
                return m.group(1)
    raise ValueError(f'no name: line in {yaml_path}')


def find_conda(cfg=None):
    """conda.exe / conda: config `conda_path`, then CONDA_EXE (set by conda init), then the usual install folders, then PATH."""
    cands = [(cfg or {}).get('conda_path'), os.environ.get('CONDA_EXE')]
    for base in [os.path.expanduser('~'), os.environ.get('LOCALAPPDATA', ''), os.environ.get('ProgramData', ''), '/opt', '/usr/local']:
        for d in ['miniconda3', 'anaconda3', 'miniforge3', 'mambaforge']:
            cands += [os.path.join(base, d, 'Scripts', 'conda.exe'), os.path.join(base, d, 'bin', 'conda')]
    cands += [shutil.which('conda')]
    for c in cands:
        if c and os.path.isfile(c):
            return c
    return None


def env_prefix(conda, name):
    """Folder of the conda environment called `name`, or None."""
    out = subprocess.run([conda, 'env', 'list', '--json'], capture_output=True, text=True, check=True).stdout
    for p in json.loads(out).get('envs', []):
        if os.path.basename(os.path.normpath(p)).lower() == name.lower():
            return p
    return None


def _windows(windows):
    return sys.platform == 'win32' if windows is None else windows


def rscript_in(prefix, windows=None):
    if _windows(windows):
        cands = [os.path.join(prefix, 'Lib', 'R', 'bin', 'x64', 'Rscript.exe'), os.path.join(prefix, 'lib', 'R', 'bin', 'x64', 'Rscript.exe'),
                 os.path.join(prefix, 'Lib', 'R', 'bin', 'Rscript.exe'), os.path.join(prefix, 'Scripts', 'Rscript.exe')]
    else:
        cands = [os.path.join(prefix, 'bin', 'Rscript')]
    return next((c for c in cands if os.path.isfile(c)), None)


def dll_dirs(prefix, windows=None):
    if _windows(windows):
        return [os.path.join(prefix, *p) for p in (('Library', 'bin'), ('Library', 'mingw-w64', 'bin'), ('Library', 'usr', 'bin'), ('Scripts',), ('bin',),
                                                  ('Lib', 'R', 'bin', 'x64'))]
    return [os.path.join(prefix, 'bin')]


def activate(prefix, environ=None, windows=None, pathsep=os.pathsep):
    """A copy of environ in which R runs from the conda environment at `prefix` with only its own packages."""
    env = dict(os.environ if environ is None else environ)
    dirs = [d for d in dll_dirs(prefix, windows) if os.path.isdir(d)]
    env['PATH'] = pathsep.join(dirs + ([env['PATH']] if env.get('PATH') else []))
    for k in ('R_HOME', 'R_LIBS', 'R_LIBS_SITE'):
        env.pop(k, None)
    env['R_LIBS_USER'] = os.path.join(prefix, 'no-user-library')   # does not exist, so R adds no user library
    rs = rscript_in(prefix, windows)
    if rs:
        env['RSCRIPT'] = rs          # read by run_laps2.bat / run_ards.bat
        env['EBP_RSCRIPT'] = rs      # read by tests/run_all.py
    env['EBP_R_PREFIX'] = prefix
    return env


def kernel_uses_prefix(argv0, prefix):
    """True when a kernel's R executable lives inside the environment."""
    norm = lambda p: os.path.normcase(os.path.normpath(p)).replace('\\', '/').lower()
    return bool(argv0) and norm(argv0).startswith(norm(prefix).rstrip('/') + '/')


def prefix_from_rscript(rscript):
    """The conda environment that holds this Rscript (...\\envs\\<name>\\Lib\\R\\bin\\x64\\Rscript.exe, or .../envs/<name>/bin/Rscript), or None."""
    if not rscript or not os.path.isfile(rscript):
        return None
    parts = os.path.normpath(rscript).replace('\\', '/').split('/')
    low = [p.lower() for p in parts]
    for tail in (['lib', 'r', 'bin', 'x64', 'rscript.exe'], ['lib', 'r', 'bin', 'rscript.exe'], ['scripts', 'rscript.exe'], ['bin', 'rscript']):
        if low[-len(tail):] == tail:
            prefix = '/'.join(parts[:-len(tail)]) or '/'
            if os.path.isdir(os.path.join(prefix, 'conda-meta')):                  # every conda environment has it
                return os.path.normpath(prefix)
    return None


def resolve(cfg):
    """(prefix, rscript, note). The environment is config.json's rscript_path when it lies inside a conda environment, else the conda environment
    named in r_requirements.yaml (or r_conda_env). prefix is None when neither is found; note then says why and what to run."""
    rp = (cfg or {}).get('rscript_path')
    pre = prefix_from_rscript(rp) if rp and rp != 'RSCRIPT_PATH' else None
    if pre:
        return pre, rp, f'R environment from config.json rscript_path: {pre}'
    name = env_name(cfg)
    conda = find_conda(cfg)
    if conda is None:
        return None, None, f"conda not found (set conda_path in config.json); the R environment '{name}' from r_requirements.yaml cannot be located"
    try:
        prefix = env_prefix(conda, name)
    except Exception as e:                                                       # a broken conda: say so, the caller decides
        return None, None, f'`conda env list` failed ({type(e).__name__}: {e})'
    if prefix is None:
        return None, None, f"R environment '{name}' not found: run  uv run python run_pipeline.py --setup-r  (creates it from r_requirements.yaml)"
    rs = rscript_in(prefix)
    if rs is None:
        return None, None, f"no Rscript inside the R environment {prefix}: run  uv run python run_pipeline.py --setup-r"
    return prefix, rs, f"R environment '{name}' (r_requirements.yaml): {prefix}"


def setup(cfg):
    """Create (or update to) the environment in r_requirements.yaml, check that every package loads, register its R as the `ir` kernel."""
    name = env_name(cfg)
    conda = find_conda(cfg)
    if conda is None:
        sys.exit('conda not found: install Miniconda / Miniforge, or set conda_path in config.json to conda.exe')
    prefix = env_prefix(conda, name)
    cmd = ([conda, 'env', 'create', '-f', YAML] + (['-n', name] if cfg.get('r_conda_env') else []) if prefix is None
           else [conda, 'env', 'update', '-n', name, '-f', YAML, '--prune'])
    print(('Creating' if prefix is None else 'Updating'), f"the R environment '{name}' from r_requirements.yaml:\n  {' '.join(cmd)}", flush=True)
    if subprocess.run(cmd).returncode != 0:
        sys.exit('conda could not build the environment from r_requirements.yaml (see the messages above)')
    prefix = env_prefix(conda, name)
    rs = rscript_in(prefix) if prefix else None
    if rs is None:
        sys.exit(f"the environment '{name}' was built but no Rscript was found in it ({prefix})")
    env = activate(prefix)
    pk = ', '.join(f'"{p}"' for p in R_PACKAGES)
    check = (f'pk <- c({pk}); '
             'err <- vapply(pk, function(p) tryCatch({ loadNamespace(p); "" }, error = function(e) conditionMessage(e)), character(1)); '
             'for (p in pk[nzchar(err)]) cat(sprintf("  %s: %s\\n", p, err[[p]])); '
             'if (any(nzchar(err))) stop("these packages do not load in ", R.home(), ": ", paste(pk[nzchar(err)], collapse = ", ")); '
             'cat(R.version.string, "\\n"); for (p in c("lme4", "mice", "mitml", "IRkernel", "arrow", "duckdb")) cat(sprintf("  %-9s %s\\n", p, packageVersion(p))); '
             'cat("library:", .libPaths(), "\\n")')
    if subprocess.run([rs, '-e', check], env=env).returncode != 0:
        sys.exit('some R packages do not load (R\'s reason for each is printed above). If one is missing, install it into the environment, e.g.\n'
                 f'  conda install -n {name} -c conda-forge r-fst r-fstcore\n'
                 'then run --setup-r again (add any new package to r_requirements.yaml too).')
    if subprocess.run([rs, '-e', 'IRkernel::installspec(user = TRUE, name = "ir", displayname = "R")'], env=env).returncode != 0:
        sys.exit('IRkernel::installspec failed: the regression notebook needs the `ir` kernel')
    print(f"R environment ready: {prefix}\n  Rscript {rs}\n  registered as the Jupyter kernel 'ir'", flush=True)
    rp = cfg.get('rscript_path')
    other = prefix_from_rscript(rp) if rp and rp != 'RSCRIPT_PATH' else None
    if other and os.path.normcase(os.path.normpath(other)) != os.path.normcase(os.path.normpath(prefix)):
        print(f"NOTE: config.json rscript_path points to another R environment ({other}), and the pipeline uses that one first.\n"
              f"      Set rscript_path to {rs} (or remove the key) so the pipeline uses the environment just built.", flush=True)
