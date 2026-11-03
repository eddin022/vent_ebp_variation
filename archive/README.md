# Archive

History only. Nothing here is part of the current pipeline and nothing imports it.

| File | What it was | Why it is archived |
|---|---|---|
| `vent_ebp_prone_wrangler.ipynb`, `vent_ebp_prone_regression.ipynb` | Event-triggered prone analysis (one row per 24 h prone opportunity, adapted from Barker et al.) | The 10/26 meeting dropped the trigger design for the day-level version in `vent_ebp_wrangler.ipynb` / `vent_ebp_regressions.ipynb`. The reusable pieces were ported: gas pairing, supine flag and episodes (`prone_day.py`), JAMA Table 1 (`table1.py`), pooled provider effects and adjusted rates, the sensitivity loop. The tested but unused `MIN_SUPINE_GAP_HOURS` filter (`filter_short_supine_gap_candidates`) is kept here in case a reviewer asks for a protocolized-re-proning sensitivity |
| `proning_criteria.md` | Window-based prone draft, already superseded by the trigger design | Superseded twice |
| `vasopressor_ne.py`, `outlier_config.json` | Norepinephrine-equivalent helper from the removed vasopressor covariate | Dead since the covariate was removed |

To run an archived notebook, copy it back to the repository root (paths such as `config.json` are relative to it).
