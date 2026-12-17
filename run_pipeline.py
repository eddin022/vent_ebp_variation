"""Run the whole Vent EBP pipeline: the Python/DuckDB wrangler, then the R regression notebook.

    python run_pipeline.py                    # wrangler, then regressions
    python run_pipeline.py --steps wrangler   # only step 1 (writes intermediate_outputs/LPV_final_data.parquet)
    python run_pipeline.py --steps regressions
    python run_pipeline.py --run-tests        # unit tests first (hand-built cases, no patient data), stop if any fail
    python run_pipeline.py --check            # preflight only: config, tools, kernels, inputs; runs nothing
    python run_pipeline.py --show-error       # after a failure: the failing cell, what it printed and its error message, from the saved copy

Each notebook is executed top to bottom in the repository root (the notebooks read `config.json` from the working directory), exactly as
"Run All" would. The source notebooks are never modified. The executed copies, with every cell's output, are written to
`intermediate_outputs/executed_notebooks/` (gitignored): if a cell fails, the copy up to that cell is saved there too, so you can see the
error in context. Those copies can contain patient-level printouts: keep them local, never send them.

Python comes from `uv sync` (pyproject.toml); R from the conda environment in r_requirements.yaml, ACTIVATED in the shell first:

    conda activate vent_ebp_r
    uv run python run_pipeline.py --run-tests

Activation puts that R and its DLLs on PATH for everything started from the shell (the R tests, the LAPS2 / ARDS .bat files, the R kernel).
The regression notebook's R kernel is started from that same R by this script (no `IRkernel::installspec` needed; any `ir` kernel registered
elsewhere on the machine is ignored). Preflight loads every R package the code uses and starts the R kernel once. One-time setup:

    conda env create -f r_requirements.yaml
"""
import argparse
import asyncio
import json
import os
import re
import shutil
import subprocess
import sys
import time
from datetime import datetime

ROOT = os.path.dirname(os.path.abspath(__file__))
EXECUTED_DIR = os.path.join('intermediate_outputs', 'executed_notebooks')
STEPS = {
    'wrangler': 'vent_ebp_wrangler.ipynb',
    'regressions': 'vent_ebp_regressions.ipynb',
}
UNIT_TESTS = 'tests/run_all.py'   # the one test list: every Python and R test file (no patient data)
# every R package the pipeline loads (regression notebook, sourced .R files, R tests, LAPS2 / ARDS scripts); preflight loads each one
R_PACKAGES = ['arm', 'arrow', 'broom', 'broom.mixed', 'collapse', 'data.table', 'DBI', 'dplyr', 'duckdb', 'forcats', 'fst', 'future', 'future.apply',
              'ggplot2', 'gt', 'gtsummary', 'IRkernel', 'jsonlite', 'lme4', 'lubridate', 'mice', 'mitml', 'parallelly', 'patchwork', 'performance',
              'pscl', 'readr', 'rlang', 'rvest', 'scales', 'tableone', 'tibble', 'tictoc', 'tidyr', 'tidyverse']
R_ENV_NAME = 'vent_ebp_r'   # the name in r_requirements.yaml
REQUIRED_CONFIG_KEYS = [('paths', 'clif'), ('paths', 'raw'), ('paths', 'db'), ('R_timezone',), ('hospital_id_map',), ('parallel',), ('data', 'file')]


def fmt(seconds):
    m, s = divmod(int(seconds), 60)
    h, m = divmod(m, 60)
    return f'{h}h{m:02d}m{s:02d}s' if h else f'{m}m{s:02d}s'


def read_config():
    path = os.path.join(ROOT, 'config.json')
    if not os.path.exists(path):
        sys.exit('config.json not found: copy config_template.json to config.json and fill in the site paths.')
    with open(path, encoding='utf-8-sig') as f:
        return json.load(f)


def preflight(cfg, steps):
    """Return (problems, r): an empty list means everything the chosen steps need is in place; r = check_r()'s result (which R, its Rscript)."""
    problems = []
    for key in REQUIRED_CONFIG_KEYS:
        node = cfg
        for k in key:
            node = node.get(k) if isinstance(node, dict) else None
        if node in (None, '', {}):
            problems.append(f"config.json is missing '{'.'.join(key)}'")
    try:
        import nbclient, nbformat  # noqa: F401
    except ImportError:
        problems.append('nbclient / nbformat are not installed (pip install nbclient nbformat)')
    r = check_r()
    problems += r['problems']
    if 'regressions' in steps and not r['problems']:
        problems += check_r_kernel(r['r_exe'])
    if 'wrangler' in steps:
        for sub in ('clif', 'db'):
            if not os.path.isdir(cfg.get('paths', {}).get(sub, '')):
                problems.append(f"paths.{sub} in config.json is not a directory: {cfg.get('paths', {}).get(sub)}")
        if not os.path.exists(os.path.join(cfg.get('paths', {}).get('db', ''), 'clif_hourly_resp_support.parquet')):
            problems.append('clif_hourly_resp_support.parquet not found in paths.db')
    if 'regressions' in steps and 'wrangler' not in steps:
        data_file = os.path.join(ROOT, cfg.get('data', {}).get('file', ''))
        if not os.path.exists(data_file):
            problems.append(f'{data_file} not found: run the wrangler first (--steps wrangler)')
    for name in steps:
        if not os.path.exists(os.path.join(ROOT, STEPS[name])):
            problems.append(f'{STEPS[name]} not found')
    return problems, r


def r_kernel_spec(r_exe):
    """The IRkernel launch command for this R (what IRkernel::installspec would write into kernel.json)."""
    return {'argv': [r_exe, '--slave', '-e', 'IRkernel::main()', '--args', '{connection_file}'], 'display_name': 'R', 'language': 'R'}


def r_kernel_manager(r_exe):
    """A kernel manager for the notebook's 'ir' kernel that runs this R, whatever 'ir' kernels are registered on the machine."""
    import tempfile
    from jupyter_client.kernelspec import KernelSpecManager
    from jupyter_client.manager import AsyncKernelManager
    kernels = tempfile.mkdtemp(prefix='vent_ebp_kernels_')
    os.makedirs(os.path.join(kernels, 'ir'))
    with open(os.path.join(kernels, 'ir', 'kernel.json'), 'w') as f:
        json.dump(r_kernel_spec(r_exe), f)
    return AsyncKernelManager(kernel_name='ir', kernel_spec_manager=KernelSpecManager(kernel_dirs=[kernels], ensure_native_kernel=False))


def check_r_kernel(r_exe, timeout=120):
    """Start the R kernel once and run one line, so a kernel that cannot start fails here and not after the wrangler's hours."""
    import nbformat
    from nbclient import NotebookClient
    from jupyter_core.utils import run_sync
    nb = nbformat.v4.new_notebook(cells=[nbformat.v4.new_code_cell("cat(R.version.string)")])
    client = NotebookClient(nb, kernel_name='ir', timeout=timeout, startup_timeout=timeout)
    client.km = km = r_kernel_manager(r_exe)   # assigned after construction, so nbclient owns it and shuts the kernel down (passing km= would not)
    try:
        if sys.platform == 'win32':
            asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())
        client.execute()
        text = ''.join(o.get('text', '') for o in nb.cells[0].outputs)
        if 'R version' not in text:
            return [f'the R kernel ({r_exe}) started but did not run R code: {text[-300:]!r}']
    except Exception as e:
        return [f'the R kernel ({r_exe}) did not start: {type(e).__name__}: {str(e)[-500:]}']
    finally:
        if km.has_kernel:   # a kernel left running holds the caller's output pipes open (tests/run_all.py then waits forever)
            run_sync(km.shutdown_kernel)(now=True)
    return []


R_CHECK = ("pk <- c(%s); "
           "err <- vapply(pk, function(p) tryCatch({ loadNamespace(p); '' }, error = function(e) gsub('[\\r\\n]+', ' ', conditionMessage(e))), character(1)); "
           "cat('R_HOME=', R.home(), '\\n', sep = ''); "
           "cat('RSCRIPT=', file.path(R.home('bin'), if (.Platform$OS.type == 'windows') 'Rscript.exe' else 'Rscript'), '\\n', sep = ''); "
           "cat('R_EXE=', file.path(R.home('bin'), if (.Platform$OS.type == 'windows') 'R.exe' else 'R'), '\\n', sep = ''); "
           "ver <- function(p) if (p %%in%% pk && !nzchar(err[[p]])) paste0('; ', p, ' ', packageVersion(p)) else ''; "
           "cat('VERSION=', R.version.string, ver('lme4'), ver('mice'), ver('mitml'), '\\n', sep = ''); "
           "for (p in pk[nzchar(err)]) cat('FAIL=', p, ': ', err[[p]], '\\n', sep = '')")


def check_r(packages=R_PACKAGES):
    """Load every R package in the R on PATH (the activated conda environment). Returns r_home, rscript, version and a list of problems."""
    out = dict(r_home=None, rscript=None, r_exe=None, version=None, problems=[])
    activate = f'activate the R environment first: conda activate {R_ENV_NAME}  (one-time setup: see the top of run_pipeline.py)'
    rscript = shutil.which('Rscript')
    if rscript is None:
        out['problems'].append(f'Rscript not found on PATH: {activate}')
        return out
    r = subprocess.run([rscript, '-e', R_CHECK % ', '.join(f"'{p}'" for p in packages)], capture_output=True, text=True)
    lines = dict((l.split('=', 1)[0], l.split('=', 1)[1]) for l in r.stdout.splitlines() if '=' in l and l.split('=', 1)[0] in ('R_HOME', 'RSCRIPT', 'R_EXE', 'VERSION'))
    if r.returncode != 0 or 'R_HOME' not in lines:
        out['problems'].append(f'R at {rscript} did not start (exit code {r.returncode}): {activate}. {(r.stderr or r.stdout).strip()[-400:]}')
        return out
    out.update(r_home=lines['R_HOME'], rscript=lines.get('RSCRIPT'), r_exe=lines.get('R_EXE'), version=lines.get('VERSION'))
    fails = [l[5:] for l in r.stdout.splitlines() if l.startswith('FAIL=')]
    if fails:
        out['problems'].append(f"R packages that do not load in {lines['R_HOME']} (install them from conda-forge into the environment, never from CRAN):\n      "
                               + '\n      '.join(fails))
    env = os.environ.get('CONDA_DEFAULT_ENV')
    if env and env != R_ENV_NAME:
        print(f"note: the active conda environment is '{env}', not '{R_ENV_NAME}' from r_requirements.yaml", flush=True)
    return out


def run_unit_tests():
    """Every Python and R test through tests/run_all.py (the same list the project tests with), in the shell's environment (R from the activated conda env)."""
    print('== unit tests ==', flush=True)
    result = subprocess.run([sys.executable, UNIT_TESTS], cwd=ROOT)
    if result.returncode != 0:
        sys.exit(f'{UNIT_TESTS} failed: fix this before running on real data.')
    print('unit tests passed\n', flush=True)


def _plain(text):
    return re.sub(r'\x1b\[[0-9;]*m', '', text)   # drop the ANSI colours of tracebacks


def describe_failure(nb, n_text=2500, n_trace=800):
    """The failing cell of an executed notebook: its index and first line, the end of what it printed (e.g. which sensitivity was being fitted),
    the ERROR MESSAGE itself, then the end of the traceback (an R call stack alone is long and does not say what went wrong)."""
    for i, cell in enumerate(nb.cells):
        errs = [o for o in cell.get('outputs', []) if o.get('output_type') == 'error']
        if not errs:
            continue
        err = errs[0]
        printed = _plain(''.join(o.get('text', '') for o in cell.outputs if o.get('output_type') == 'stream'))
        first = (cell.source.strip().splitlines() or [''])[0][:100]
        trace = _plain('\n'.join(err.get('traceback', [])))
        return (f'failing cell {i}: {first}\n'
                f'--- end of what the cell printed ---\n{printed[-n_text:].rstrip()}\n'
                f'--- error ---\n{err.get("ename", "")}: {_plain(err.get("evalue", ""))}\n'
                f'--- end of the traceback ---\n{trace[-n_trace:]}')
    return 'no cell with an error output was found'


def execute_notebook(name, timeout, r_exe=None):
    """Execute one notebook in place of Run All and save the executed copy. Returns the elapsed seconds; exits on a cell error.
    r_exe: the R that runs an R ('ir') notebook (the activated environment's)."""
    import nbformat
    from nbclient import NotebookClient
    from nbclient.exceptions import CellExecutionError

    source = os.path.join(ROOT, name)
    nb = nbformat.read(source, as_version=4)
    kernel = nb.metadata.get('kernelspec', {}).get('name', 'python3')
    code_cells = [i for i, c in enumerate(nb.cells) if c.cell_type == 'code']
    total = len(code_cells)
    done = {'n': 0}
    started = time.time()

    async def on_start(cell, cell_index):
        if cell.cell_type != 'code':   # nbclient calls this for markdown cells too (they repeated the counter)
            return
        first = (cell.source.strip().splitlines() or [''])[0][:80]
        print(f'  [{done["n"] + 1}/{total}] cell {cell_index}: {first}', flush=True)

    async def on_done(cell, cell_index, execute_reply):
        done['n'] += 1

    client = NotebookClient(nb, kernel_name=kernel, timeout=timeout, resources={'metadata': {'path': ROOT}}, allow_errors=False)
    if kernel == 'python3':
        # run the wrangler in the interpreter that launched this script, so it sees the same installed packages
        from jupyter_client.manager import AsyncKernelManager
        km = AsyncKernelManager(kernel_name='python3')
        km.kernel_cmd = [sys.executable, '-m', 'ipykernel_launcher', '-f', '{connection_file}']
        client.km = km
    elif kernel == 'ir':
        if not r_exe:
            sys.exit(f'{name} needs R: activate the R environment (conda activate {R_ENV_NAME}) and rerun.')
        client.km = r_kernel_manager(r_exe)
    client.on_cell_start = on_start
    client.on_cell_executed = on_done

    os.makedirs(os.path.join(ROOT, EXECUTED_DIR), exist_ok=True)
    out = os.path.join(ROOT, EXECUTED_DIR, os.path.basename(name))
    print(f'== {name} ({total} code cells, kernel {kernel}) ==', flush=True)
    try:
        if sys.platform == 'win32':
            asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())   # required by the zmq kernel client on Windows
        client.execute()
    except CellExecutionError:
        nbformat.write(nb, out)
        print(f'\n!! {name} failed after {fmt(time.time() - started)} at code cell {done["n"]}/{total}.', flush=True)
        print(describe_failure(nb), flush=True)
        print(f'The executed copy up to the failing cell is saved in {out} (show this again: python run_pipeline.py --show-error)', flush=True)
        sys.exit(1)
    nbformat.write(nb, out)
    elapsed = time.time() - started
    print(f'{name} finished in {fmt(elapsed)}; executed copy: {out}\n', flush=True)
    return elapsed


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('--steps', nargs='+', choices=list(STEPS) + ['all'], default=['all'],
                    help="which notebooks to run, in pipeline order (default: all = wrangler, then regressions)")
    ap.add_argument('--run-tests', action='store_true', help='run every Python and R test (tests/run_all.py) first; stop if any fail')
    ap.add_argument('--check', action='store_true', help='preflight checks only; run nothing')
    ap.add_argument('--timeout', type=int, default=-1, help='per-cell timeout in seconds (default: none; the MICE and glmer cells take a long time)')
    ap.add_argument('--show-error', action='store_true', help='print the failing cell, its output and its error from the executed copies; run nothing')
    args = ap.parse_args()

    if args.show_error:
        import nbformat
        for name in STEPS.values():
            path = os.path.join(ROOT, EXECUTED_DIR, name)
            if os.path.exists(path):
                print(f'== {path} (saved {datetime.fromtimestamp(os.path.getmtime(path)):%Y-%m-%d %H:%M}) ==')
                print(describe_failure(nbformat.read(path, as_version=4)), '\n')
        return
    steps = list(STEPS) if 'all' in args.steps else [s for s in STEPS if s in args.steps]   # always wrangler before regressions
    os.chdir(ROOT)
    cfg = read_config()
    problems, r = preflight(cfg, steps)
    if problems:
        print('Preflight problems:')
        for p in problems:
            print('  -', p)
        sys.exit(1)
    print(f'Preflight OK ({", ".join(steps)}). R: {r["version"]} at {r["r_home"]}', flush=True)
    if args.check:
        return
    os.environ['RSCRIPT'] = r['rscript']   # the LAPS2 / ARDS .bat files use this R (the wrangler keeps it over config.json rscript_path)

    if args.run_tests:
        run_unit_tests()
    t0 = time.time()
    print(f'Started {datetime.now():%Y-%m-%d %H:%M}\n', flush=True)
    timings = {}
    for name in steps:
        timings[name] = execute_notebook(STEPS[name], None if args.timeout < 0 else args.timeout, r_exe=r['r_exe'])
        if name == 'wrangler':
            data_file = os.path.join(ROOT, cfg['data']['file'])
            if not os.path.exists(data_file):
                sys.exit(f"The wrangler finished but {data_file} (config data.file) was not written: the regression notebook would fail on it.")
    if 'regressions' in steps:
        # the regression notebook writes files into output_to_box/for_nick/ after the wrangler wrote FOR_NICK.txt: rebuild it so they are listed (11/20 review)
        from ebp import nick_outputs
        print(f'Manifest rebuilt: {nick_outputs.write_manifest(os.path.join(ROOT, "output_to_box"))}')
    print('Pipeline finished: ' + ', '.join(f'{k} {fmt(v)}' for k, v in timings.items()) + f' (total {fmt(time.time() - t0)})')
    print('Review output_to_box/ (including ebp_diagnostics/) before sending anything outside the site.')


if __name__ == '__main__':
    main()
