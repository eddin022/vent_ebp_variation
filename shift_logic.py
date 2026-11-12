"""Shift backbone for the vent EBP models (plans/261110_plan.md, Phase 2).

Every model now works on 7 AM to 7 AM shifts, attributed to the shifted provider (prov_npi_shifted), instead of calendar days. All
timestamps here are NAIVE LOCAL wall-clock time (as everywhere in the wrangler). `shift_start` is the 07:00 at or before a time;
`shift_date` is the local date on which that shift starts (the column `date` of the shift table keeps its old name and now means this).
SHIFT_START_HOUR = 0 reproduces calendar days (the regression test for the re-keying).

DST: membership uses wall-clock subtraction, so a shift on a DST night is 23 or 25 elapsed hours long. Durations that matter (glucose time
weights, SBT windows) are computed from UTC-aware times in SQL; pandas hour counts are hourly rows and are off by at most one hour on those
two nights a year.
"""
import numpy as np
import pandas as pd

HOSP = 'hospitalizations_joined_id'
SHIFT_START_HOUR = 7


def shift_start(ts, start_hour=None):
    """The shift start (naive local Timestamp) containing each time: 06:59 belongs to the previous day's 07:00 shift, 07:00 starts a new one.
    Works on a Timestamp, a Series or an Index of naive datetimes."""
    h = SHIFT_START_HOUR if start_hour is None else start_hour
    if isinstance(ts, pd.Timestamp):
        return (ts - pd.Timedelta(hours=h)).normalize() + pd.Timedelta(hours=h)
    s = pd.Series(ts) if not isinstance(ts, pd.Series) else ts
    out = (s - pd.Timedelta(hours=h)).dt.normalize() + pd.Timedelta(hours=h)
    return out if isinstance(ts, pd.Series) else out.to_numpy()


def shift_date(ts, start_hour=None):
    """Local date (midnight Timestamp) on which the shift containing `ts` starts."""
    h = SHIFT_START_HOUR if start_hour is None else start_hour
    if isinstance(ts, pd.Timestamp):
        return (ts - pd.Timedelta(hours=h)).normalize()
    s = pd.Series(ts) if not isinstance(ts, pd.Series) else ts
    out = (s - pd.Timedelta(hours=h)).dt.normalize()
    return out if isinstance(ts, pd.Series) else out.to_numpy()


def next_shift_start(ts, start_hour=None):
    """The first shift boundary AT OR AFTER `ts` (exactly 07:00 returns itself). Used for Time 1 = the first 07:00 at or after the window end."""
    h = SHIFT_START_HOUR if start_hour is None else start_hour
    s = shift_start(ts, h)
    if isinstance(ts, pd.Timestamp):
        return s if s == ts else s + pd.Timedelta(days=1)
    s = pd.Series(s, index=getattr(ts, 'index', None))
    t = pd.Series(ts) if not isinstance(ts, pd.Series) else ts
    out = s.where(s.values == t.values, s + pd.Timedelta(days=1))
    return out if isinstance(ts, pd.Series) else out.to_numpy()
