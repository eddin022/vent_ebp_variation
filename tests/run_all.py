"""Run every Python and R test and print one line per file (plan section 4A). Needs no patient data. Optional: `--e2e` also runs the wrangler dry run first so that
test_exports.py and the parquet contract in test_regression_helpers.R have outputs to check; `--mutation` adds the mutation check.
    python tests/run_all.py [--e2e] [--mutation]
Versions are printed first (Nick's review could not run the SBT test on his machine: DuckDB / pandas version mismatch)."""
import os, shutil, subprocess, sys, time
HERE = os.path.dirname(os.path.abspath(__file__)); ROOT = os.path.abspath(os.path.join(HERE, '..'))
PY_TESTS = ['test_prone_day.py', 'test_prone_phase1.py', 'test_prone_shifts.py', 'test_prone_audit.py', 'test_sbt_shifts.py', 'test_sup_shifts.py', 'test_data_rules.py', 'test_r_packages.py', 'test_invariants.py',
            'test_oracle_shift_rows.py', 'test_oracle_sbt.py', 'test_oracle_time0.py', 'test_oracle_glucose.py', 'test_shift_table.py', 'test_covariates_anchor.py', 'test_glucose_view.py', 'test_waterfall_ffill.py', 'test_docs_consistency.py', 'test_exports.py', 'test_nick_outputs.py',
            'test_decision_coverage.py', 'test_ebp_diagnostics.py', 'test_table1.py', 'test_raw_table_profile.py']
R_TESTS = ['test_regression_helpers.R', 'test_pool_variance_ci.R']

def versions():
    import duckdb, pandas, numpy
    for mod in (duckdb, pandas, numpy):   # a half-removed install (files locked during `uv sync` on Windows) imports as an empty namespace package
        if getattr(mod, '__file__', None) is None or not hasattr(mod, '__version__'):
            sys.exit(f"'{mod.__name__}' is not a working install in {sys.executable} (found at {list(getattr(mod, '__path__', []))}). "
                     f"Close every Jupyter kernel / VS Code window using this .venv, then run: uv sync --reinstall-package {mod.__name__} "
                     f"(or delete .venv and run uv sync).")
    try:
        import clifpy; c = getattr(clifpy, '__version__', '?')
    except Exception:
        c = 'not installed'
    print(f'python {sys.version.split()[0]} | duckdb {duckdb.__version__} | pandas {pandas.__version__} | numpy {numpy.__version__} | clifpy {c}')

def main():
    versions()
    if '--e2e' in sys.argv:
        subprocess.run([sys.executable, os.path.join(HERE, 'e2e', 'make_mini_clif.py')], cwd=ROOT, capture_output=True)
        env = dict(os.environ, MPLBACKEND='Agg')
        r = subprocess.run([sys.executable, os.path.join(HERE, 'e2e', 'run_wrangler_dry_run.py')], cwd=ROOT, capture_output=True, text=True, env=env)
        print('wrangler dry run:', 'ok' if r.returncode == 0 else 'FAILED\n' + r.stdout[-1500:])
        if r.returncode:
            sys.exit(1)
    failed = []
    for t in PY_TESTS:
        t0 = time.time()
        r = subprocess.run([sys.executable, '-W', 'ignore', os.path.join(HERE, t)], cwd=ROOT, capture_output=True, text=True)
        ok = r.returncode == 0
        last = (r.stdout.strip().splitlines() or [''])[-1]
        print(f"{'PASS' if ok else 'FAIL'}  {t:34s} {last[:70]}  ({time.time() - t0:.0f}s)")
        if not ok:
            failed.append(t); print(r.stdout[-1200:], r.stderr[-1500:])
    rscript = os.environ.get('EBP_RSCRIPT') or shutil.which('Rscript')   # run_pipeline.py sets EBP_RSCRIPT to the R environment's Rscript
    if rscript:
        for t in R_TESTS:
            t0 = time.time()
            r = subprocess.run([rscript, os.path.join(HERE, t)], cwd=ROOT, capture_output=True, text=True)
            ok = r.returncode == 0
            print(f"{'PASS' if ok else 'FAIL'}  {t:34s} {(r.stdout.strip().splitlines() or [''])[-1][:70]}  ({time.time() - t0:.0f}s)")
            if not ok:
                failed.append(t)
                print(f'  ran: {rscript} {os.path.join(HERE, t)}  ->  exit code {r.returncode}')
                print(r.stdout[-1200:], r.stderr[-1500:])
                if not (r.stdout.strip() or r.stderr.strip()):
                    print('  (no output at all: run the line above by hand in the same shell to see the error)')
    else:
        print('SKIP  R tests (Rscript not found)')
    if '--mutation' in sys.argv:
        r = subprocess.run([sys.executable, os.path.join(HERE, 'mutation_check.py')], cwd=ROOT, capture_output=True, text=True)
        print(r.stdout[-2500:]);
        if r.returncode:
            failed.append('mutation_check.py')
    if failed:
        sys.exit(f'FAILED: {failed}')
    print(f'all {len(PY_TESTS) + len(R_TESTS)} test files passed')

if __name__ == '__main__':
    main()
