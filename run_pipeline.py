"""Run the whole Vent EBP pipeline: the Python/DuckDB wrangler, then the R regression notebook.

    python run_pipeline.py                    # wrangler, then regressions
    python run_pipeline.py --steps wrangler   # only step 1 (writes intermediate_outputs/LPV_final_data.parquet)
    python run_pipeline.py --steps regressions
    python run_pipeline.py --run-tests        # unit tests first (hand-built cases, no patient data), stop if any fail
    python run_pipeline.py --check            # preflight only: config, tools, kernels, inputs; runs nothing

Each notebook is executed top to bottom in the repository root (the notebooks read `config.json` from the working directory), exactly as
"Run All" would. The source notebooks are never modified. The executed copies, with every cell's output, are written to
`intermediate_outputs/executed_notebooks/` (gitignored): if a cell fails, the copy up to that cell is saved there too, so you can see the
error in context. Those copies can contain patient-level printouts: keep them local, never send them.

Needs: nbclient and nbformat (`pip install nbclient nbformat`), the `ir` Jupyter kernel and Rscript for step 2 (`Rscript setup.R`), and
Rscript for the LAPS2 / ARDS subprocesses in step 1 (set `rscript_path` in config.json if it is not on PATH).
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
UNIT_TESTS = ['tests/test_prone_day.py', 'tests/test_prone_phase1.py', 'tests/test_prone_shifts.py', 'tests/test_prone_audit.py', 'tests/test_sbt_shifts.py', 'tests/test_sup_shifts.py',
              'tests/test_invariants.py', 'tests/test_oracle_shift_rows.py', 'tests/test_oracle_sbt.py', 'tests/test_oracle_time0.py', 'tests/test_oracle_glucose.py', 'tests/test_shift_table.py', 'tests/test_covariates_anchor.py', 'tests/test_glucose_view.py', 'tests/test_waterfall_ffill.py',
              'tests/test_docs_consistency.py', 'tests/test_nick_outputs.py', 'tests/test_decision_coverage.py']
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
    """Return a list of problems; an empty list means everything the chosen steps need is in place."""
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
    rscript = cfg.get('rscript_path') or 'Rscript'
    if rscript == 'RSCRIPT_PATH' or shutil.which(rscript) is None:
        problems.append(f"Rscript not found ('{rscript}'): set rscript_path in config.json or put Rscript on PATH")
    try:
        from jupyter_client.kernelspec import KernelSpecManager
        kernels = set(KernelSpecManager().find_kernel_specs())
        if 'regressions' in steps and 'ir' not in kernels:
            problems.append("Jupyter kernel 'ir' not found (needed by vent_ebp_regressions.ipynb): install.packages('IRkernel'); IRkernel::installspec()")
    except ImportError:
        problems.append('jupyter_client is not installed (pip install ipykernel)')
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
    return problems


def run_unit_tests():
    print('== unit tests ==', flush=True)
    for test in UNIT_TESTS:
        result = subprocess.run([sys.executable, test], cwd=ROOT)
        if result.returncode != 0:
            sys.exit(f'{test} failed: fix this before running on real data.')
    print('unit tests passed\n', flush=True)


def execute_notebook(name, timeout):
    """Execute one notebook in place of Run All and save the executed copy. Returns the elapsed seconds; exits on a cell error."""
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
    client.on_cell_start = on_start
    client.on_cell_executed = on_done

    os.makedirs(os.path.join(ROOT, EXECUTED_DIR), exist_ok=True)
    out = os.path.join(ROOT, EXECUTED_DIR, os.path.basename(name))
    print(f'== {name} ({total} code cells, kernel {kernel}) ==', flush=True)
    try:
        if sys.platform == 'win32':
            asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())   # required by the zmq kernel client on Windows
        client.execute()
    except CellExecutionError as e:
        nbformat.write(nb, out)
        print(f'\n!! {name} failed after {fmt(time.time() - started)} at code cell {done["n"]}/{total}.', flush=True)
        print(re.sub(r'\x1b\[[0-9;]*m', '', str(e))[-1800:], flush=True)   # drop the ANSI colours of the traceback
        print(f'The executed copy up to the failing cell is saved in {out}', flush=True)
        sys.exit(1)
    nbformat.write(nb, out)
    elapsed = time.time() - started
    print(f'{name} finished in {fmt(elapsed)}; executed copy: {out}\n', flush=True)
    return elapsed


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('--steps', nargs='+', choices=list(STEPS) + ['all'], default=['all'],
                    help="which notebooks to run, in pipeline order (default: all = wrangler, then regressions)")
    ap.add_argument('--run-tests', action='store_true', help='run the unit tests (tests/test_prone_day.py, tests/test_sbt_view.py) first')
    ap.add_argument('--check', action='store_true', help='preflight checks only; run nothing')
    ap.add_argument('--timeout', type=int, default=-1, help='per-cell timeout in seconds (default: none; the MICE and glmer cells take a long time)')
    args = ap.parse_args()

    steps = list(STEPS) if 'all' in args.steps else [s for s in STEPS if s in args.steps]   # always wrangler before regressions
    os.chdir(ROOT)
    cfg = read_config()
    problems = preflight(cfg, steps)
    if problems:
        print('Preflight problems:')
        for p in problems:
            print('  -', p)
        sys.exit(1)
    print(f'Preflight OK ({", ".join(steps)}).', flush=True)
    if args.check:
        return

    if args.run_tests:
        run_unit_tests()
    t0 = time.time()
    print(f'Started {datetime.now():%Y-%m-%d %H:%M}\n', flush=True)
    timings = {}
    for name in steps:
        timings[name] = execute_notebook(STEPS[name], None if args.timeout < 0 else args.timeout)
        if name == 'wrangler':
            data_file = os.path.join(ROOT, cfg['data']['file'])
            if not os.path.exists(data_file):
                sys.exit(f"The wrangler finished but {data_file} (config data.file) was not written: the regression notebook would fail on it.")
    print('Pipeline finished: ' + ', '.join(f'{k} {fmt(v)}' for k, v in timings.items()) + f' (total {fmt(time.time() - t0)})')
    print('Review output_to_box/ (including ebp_diagnostics/) before sending anything outside the site.')


if __name__ == '__main__':
    main()
