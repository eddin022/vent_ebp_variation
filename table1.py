"""JAMA-style Table 1 helpers (stratified by in-hospital mortality, HTML output).

Moved here from the retired event-triggered prone wrangler (archive/) so every cohort table uses the same formatting
and tests: continuous variables are median (IQR) with the Wilcoxon rank-sum test; categorical variables are No. (%)
with the chi-square test (Fisher exact for 2x2 tables with an expected count < 5; Monte Carlo permutation chi-square
for larger tables with sparse cells); P values follow JAMA style. Rows treat each unit (day or hospitalization) as
independent, so P values are descriptive.
"""
import html

import numpy as np
import pandas as pd
from scipy import stats

# Hypothesis tests (scipy). Continuous: Wilcoxon rank-sum (Mann-Whitney U). Categorical: chi-square;
# Fisher exact for 2x2 tables with an expected count < 5; Monte Carlo chi-square (label permutation)
# for larger tables with sparse cells.
MC_PERMUTATIONS = 5000
MC_SEED = 20240501


def wilcoxon_rank_sum_p(x, y):
    x, y = np.asarray(x, float), np.asarray(y, float)
    if len(x) == 0 or len(y) == 0 or np.ptp(np.concatenate([x, y])) == 0:
        return np.nan
    return float(stats.mannwhitneyu(x, y, alternative='two-sided', method='asymptotic').pvalue)


def categorical_p(values, groups):
    # values: categorical Series; groups: boolean Series (same index). Missing values are ignored.
    ok = values.notna() & groups.notna()
    v, g = values[ok], groups[ok]
    tab = pd.crosstab(v, g)
    tab = tab.loc[tab.sum(axis=1) > 0, tab.sum(axis=0) > 0]
    if tab.shape[0] < 2 or tab.shape[1] < 2:
        return np.nan, 'n/a'
    chi2, p, dof, exp = stats.chi2_contingency(tab.values, correction=False)
    if tab.shape == (2, 2) and exp.min() < 5:
        return float(stats.fisher_exact(tab.values)[1]), 'Fisher'
    if (exp < 5).mean() > 0.2 or exp.min() < 1:
        codes_v, codes_g = pd.factorize(v)[0], pd.factorize(g)[0]
        nv, ng = codes_v.max() + 1, codes_g.max() + 1
        rng = np.random.default_rng(MC_SEED)
        hits = 0
        for _ in range(MC_PERMUTATIONS):
            t = np.bincount(codes_v * ng + rng.permutation(codes_g), minlength=nv * ng).reshape(nv, ng)
            e = t.sum(1, keepdims=True) * t.sum(0, keepdims=True) / t.sum()
            hits += (((t - e) ** 2) / e).sum() >= chi2 - 1e-9
        return (hits + 1) / (MC_PERMUTATIONS + 1), 'MC'
    return float(p), 'chi2'


def format_p(p):
    # JAMA style: no leading zero, <.001, 3 decimals below .01, otherwise 2, >.99
    if p is None or (isinstance(p, float) and np.isnan(p)):
        return '—'
    if p < 0.001:
        return '<.001'
    if p >= 0.99:
        return '>.99'
    return f"{p:.3f}".lstrip('0') if p < 0.01 else f"{p:.2f}".lstrip('0')


COL_LABELS = ['Overall', 'Survived to discharge', 'Died in hospital']
P_METHOD_NOTE = ("Wilcoxon rank-sum test for continuous variables; χ² test for categorical variables "
                 "(Fisher exact test for 2×2 tables with an expected count <5; Monte Carlo χ² permutation test, "
                 f"{MC_PERMUTATIONS:,} permutations, for larger tables with sparse cells).")


def _fmt_pct(n, total):
    if not total:
        return ''
    pct = 100.0 * n / total
    return f"{pct:.1f}" if 0 < pct < 1 else f"{pct:.0f}"


def _fmt_cont(s, decimals):
    s = s.dropna()
    if s.empty:
        return 'NA'
    f = lambda v: f"{v:.{decimals}f}"
    return f"{f(s.median())} ({f(s.quantile(0.25))}–{f(s.quantile(0.75))})"


def build_table1(df, spec, strat='mortality_inhospital', provider_col='prov_npi_shifted'):
    # spec items: ('section', title) | ('cont', col, label, decimals) |
    #             ('cat', col, label, {'order': [...]|'sort'|key function, 'labels': {raw: display}}) | ('providers',)
    groups = [df, df[~df[strat]], df[df[strat]]]
    ns = [len(g) for g in groups]
    rows, missing = [], []

    for item in spec:
        kind = item[0]
        if kind == 'section':
            rows.append(dict(kind='section', label=item[1], vals=['', '', ''], p=''))
        elif kind == 'cont':
            _, col, label, dec = item
            p = wilcoxon_rank_sum_p(df.loc[~df[strat], col].dropna(), df.loc[df[strat], col].dropna())
            rows.append(dict(kind='cont', label=label, vals=[_fmt_cont(g[col], dec) for g in groups], p=format_p(p)))
            if df[col].isna().any():
                missing.append((label.split(',')[0], int(df[col].isna().sum()), len(df)))
        elif kind == 'cat':
            _, col, label, opts = item
            labels = opts.get('labels', {})
            order = opts.get('order')
            cats = list(df[col].value_counts().index)
            if order == 'sort':
                cats = sorted(cats)
            elif callable(order):
                cats = sorted(cats, key=order)
            elif order:
                cats = [c for c in order if c in cats] + [c for c in cats if c not in order]
            p, _method = categorical_p(df[col], df[strat])
            rows.append(dict(kind='cat_header', label=label, vals=['', '', ''], p=format_p(p)))
            for c in cats:
                vals = []
                for g, n in zip(groups, ns):
                    k = int((g[col] == c).sum())
                    vals.append(f"{k:,} ({_fmt_pct(k, n)})" if n else '')
                rows.append(dict(kind='cat_level', label=str(labels.get(c, c)), vals=vals, p=''))
            if df[col].isna().any():
                vals = [f"{int(g[col].isna().sum()):,} ({_fmt_pct(int(g[col].isna().sum()), n)})" for g, n in zip(groups, ns)]
                rows.append(dict(kind='cat_level', label='Missing', vals=vals, p=''))
        elif kind == 'providers':
            per = [g.groupby(provider_col).size() for g in groups]
            rows.append(dict(kind='cont', label='Providers, No.', vals=[f"{p_.size:,}" for p_ in per], p=''))
            rows.append(dict(kind='cont', label='Opportunities per provider, median (IQR)', p='',
                             vals=[(f"{p_.median():.0f} ({p_.quantile(.25):.0f}–{p_.quantile(.75):.0f})" if p_.size else 'NA')
                                   for p_ in per]))
    return rows, ns, missing


def rows_to_df(rows, ns):
    cols = [f"{c} (n = {n:,})" for c, n in zip(COL_LABELS, ns)]
    out = pd.DataFrame([[r['label']] + r['vals'] + [r['p']] for r in rows],
                       columns=['Characteristic'] + cols + ['P value'])
    return out


def render_table1_html(title, rows, ns, missing, abbreviations, notes, subtitle=''):
    # JAMA-style: bold title, thick top rule, thin rule under the header, thick bottom rule, footnotes below.
    # Returns an HTML fragment (<style> + <div>) whose CSS is scoped to .t1wrap.
    e = html.escape
    head = ''.join(f"<th class='num'>{e(c)}<br><span class='n'>(n = {n:,})</span></th>" for c, n in zip(COL_LABELS, ns))
    body = []
    for r in rows:
        cls = {'section': 'section', 'cat_header': 'cathead', 'cat_level': 'catlevel', 'cont': 'cont'}[r['kind']]
        if r['kind'] == 'section':
            body.append(f"<tr class='section'><td colspan='5'>{e(r['label'])}</td></tr>")
            continue
        cells = ''.join(f"<td class='num'>{e(v)}</td>" for v in r['vals'])
        body.append(f"<tr class='{cls}'><td class='label'>{e(r['label'])}</td>{cells}<td class='num p'>{e(r['p'])}</td></tr>")
    foot = []
    if abbreviations:
        foot.append("<p><b>Abbreviations:</b> " + e('; '.join(abbreviations)) + ".</p>")
    foot.append(f"<p><sup>a</sup> {e(P_METHOD_NOTE)}</p>")
    for n_ in notes:
        foot.append(f"<p>{e(n_)}</p>")
    if missing:
        items = '; '.join(f"{e(l)}, {k:,} ({_fmt_pct(k, tot)}%)" for l, k, tot in missing)
        foot.append(f"<p><b>Missing data</b> (overall; before imputation): {items}.</p>")
    # Every rule is scoped to .t1wrap so displaying the table inline cannot restyle the rest of the notebook
    css = """
    .t1wrap{font-family:Arial,Helvetica,sans-serif;background:#fff;color:#000;padding:12px 16px;max-width:980px}
    .t1wrap h1{font-size:14px;font-weight:bold;margin:0 0 4px 0;color:#000}
    .t1wrap .sub{font-size:11px;margin:0 0 8px 0}
    .t1wrap table{border-collapse:collapse;width:100%;font-size:11px;background:#fff;color:#000}
    .t1wrap thead th{border-top:2px solid #000;border-bottom:1px solid #000;padding:4px 6px;text-align:left;font-weight:bold;vertical-align:bottom;background:#fff;color:#000}
    .t1wrap thead th.num{text-align:center}
    .t1wrap th .n{font-weight:normal}
    .t1wrap td{padding:2px 6px;vertical-align:top;background:#fff;color:#000;border:0}
    .t1wrap td.num{text-align:center;white-space:nowrap}
    .t1wrap td.label{text-align:left}
    .t1wrap tr.section td{font-weight:bold;background:#f2f2f2;padding-top:5px;border-top:1px solid #bbb}
    .t1wrap tr.cathead td.label{padding-left:6px}
    .t1wrap tr.catlevel td.label{padding-left:22px}
    .t1wrap tr.cont td.label{padding-left:6px}
    .t1wrap tbody tr:last-child td{border-bottom:2px solid #000}
    .t1wrap .foot{font-size:10px;margin-top:6px;line-height:1.35}
    .t1wrap .foot p{margin:2px 0}
    """
    fragment = (f"<style>{css}</style><div class='t1wrap'><h1>{e(title)}</h1>"
                + (f"<p class='sub'>{e(subtitle)}</p>" if subtitle else '')
                + f"<table><thead><tr><th>Characteristic</th>{head}<th class='num'>P value<sup>a</sup></th></tr></thead>"
                  f"<tbody>{''.join(body)}</tbody></table><div class='foot'>{''.join(foot)}</div></div>")
    return fragment


def html_document(fragment, title):
    # Standalone .html file (the notebook displays the bare fragment, which carries its own scoped CSS)
    return (f"<!DOCTYPE html><html><head><meta charset='utf-8'><title>{html.escape(title)}</title></head>"
            f"<body style='margin:24px'>{fragment}</body></html>")
