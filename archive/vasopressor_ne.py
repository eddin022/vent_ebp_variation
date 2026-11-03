"""Vasopressor / norepinephrine-equivalent helpers.

Copied as-is from the EoL project (/Users/eddin022/Documents Local/EoL/github/pyCLIF.py): the medication dose
conversion helpers (med_unit_info, check_dose_unit, has_per_hour_or_min, get_conversion_factor, convert_dose),
is_dose_within_range and merge_multiple_dfs. Imported as `pyCLIF` in vent_ebp_prone_wrangler.ipynb so the
EoL notebook code that calls pyCLIF.<function> is used unchanged. Formula: Goradia S et al., J Crit Care 2021;61:233-240.
"""
from functools import reduce
from typing import Union

import numpy as np
import pandas as pd

def is_dose_within_range(row, outlier_dict):
    '''
    Check if med_dose_converted is within the outlier-configured range for this med_category.
    Parameters:
        row (pd.Series): A row from a DataFrame, must include 'med_category' and 'med_dose_converted'.
        outlier_dict (dict): Dictionary of min/max pairs from outlier_config.json.
    Returns:
        bool: True if the dose is within range or if med_category is not found, False otherwise.
    '''
    med_category = row['med_category']
    med_dose_converted = row['med_dose_converted']
    dose_range = outlier_dict.get(med_category, None)
    if dose_range is None:
        return False
    min_dose, max_dose = dose_range
    return min_dose <= med_dose_converted <= max_dose

## meds dose conversion helpers

# Define medications and their unit conversion information
meds_list = [
    "norepinephrine", "epinephrine", "phenylephrine",
    "vasopressin", "dopamine", "angiotensin", "metaraminol", "dobutamine"
]

med_unit_info = {
    'norepinephrine': {
        'required_unit': 'mcg/kg/min',
        'acceptable_units': ['mcg/kg/min', 'mcg/kg/hr', 'mg/kg/hr', 'mcg/min', 'mg/hr'],
    },
    'epinephrine': {
        'required_unit': 'mcg/kg/min',
        'acceptable_units': ['mcg/kg/min', 'mcg/kg/hr', 'mg/kg/hr', 'mcg/min', 'mg/hr'],
    },
    'phenylephrine': {
        'required_unit': 'mcg/kg/min',
        'acceptable_units': ['mcg/kg/min', 'mcg/kg/hr', 'mg/kg/hr', 'mcg/min', 'mg/hr'],
    },
    'dopamine': {
        'required_unit': 'mcg/kg/min',
        'acceptable_units': ['mcg/kg/min', 'mcg/kg/hr', 'mg/kg/hr', 'mcg/min', 'mg/hr'],
    },
    'dobutamine': {
        'required_unit': 'mcg/kg/min',
        'acceptable_units': ['mcg/kg/min', 'mcg/kg/hr', 'mg/kg/hr', 'mcg/min', 'mg/hr'],
    },
    'metaraminol': {
        'required_unit': 'mcg/kg/min',
        'acceptable_units': ['mg/hr', 'mcg/min'],
    },
    'angiotensin': {
        'required_unit': 'mcg/kg/min',
        'acceptable_units': ['ng/kg/min', 'ng/kg/hr'],
    },
    'vasopressin': {
        'required_unit': 'units/min',
        'acceptable_units': ['units/min', 'units/hr', 'milliunits/min', 'milliunits/hr', 'milli-units/kg/hr',
                             'milli-units/min', 'milli-units/hr','milli-units/kg/h','milliunits/kg/h',
                             'milli-units/kg/min', 'milliunits/kg/min' ],
    },
}

def check_dose_unit(row):
    med_category = row['med_category']
    med_dose_unit = row['med_dose_unit']
    # Check if med_category exists in med_unit_info
    if med_category in med_unit_info:
        # Check if med_dose_unit is in the acceptable units
        if med_dose_unit in med_unit_info[med_category]['acceptable_units']:
            return "Valid"
        else:
            return "Not an acceptable unit"
    else:
        return "Not a vasoactive"
    
def has_per_hour_or_min(unit):
    if pd.isnull(unit):
        return False
    unit = unit.lower()
    return '/hr' in unit or '/min' in unit

import numpy as np
import pandas as pd          # <- make sure this was imported

def get_conversion_factor(med_category: str,
                          med_dose_unit: str,
                          weight_kg: Union[float, None]) -> Union[float, None]:
    """
    Return a multiplier that converts *med_dose* from its current unit
    to the **required** unit for that medication.

    For units that need weight (mcg/min  → mcg/kg/min, mg/hr → mcg/kg/min …)
    we return *None* when weight_kg is missing so that the caller can decide
    what to do (keep the row with NaN, drop it, etc.).
    """
    med_info = med_unit_info.get(med_category)
    if med_info is None:
        return None                          # not a vaso we care about

    med_dose_unit = (med_dose_unit or "").lower()

    # ── helpers ───────────────────────────────────────────────
    has_weight = weight_kg is not None and not pd.isna(weight_kg)
    def w_needed(factor_if_known):
        return factor_if_known if has_weight else None
    # ──────────────────────────────────────────────────────────

    if med_category in ["norepinephrine", "epinephrine",
                        "phenylephrine", "dopamine",
                        "dobutamine", "metaraminol"]:
        if med_dose_unit == "mcg/kg/min": return 1.0
        elif med_dose_unit == "mcg/kg/hr": return 1/60
        elif med_dose_unit == "mg/kg/hr": return 1000/60
        elif med_dose_unit == "mg/kg/min": return 1000
        elif med_dose_unit == "mcg/min": return w_needed(1/weight_kg)
        elif med_dose_unit == "mg/hr": return w_needed(1000/60/weight_kg)
    elif med_category == "angiotensin":
        if med_dose_unit == "ng/kg/min": return 1/1_000
        elif med_dose_unit == "ng/kg/hr": return 1/1_000/60
        elif med_dose_unit == "mcg/kg/min": return 1.0
    elif med_category == "vasopressin":
        if med_dose_unit == "units/min": return 1.0
        elif med_dose_unit in ["units/hr", "units/hour"]: return 1/60
        elif med_dose_unit == "milliunits/min": return 1/1_000
        elif med_dose_unit == "milli-units/min": return 1/1_000
        elif med_dose_unit == "milliunits/hr": return 1/1_000/60
        elif med_dose_unit == "milli-units/hr": return 1/1_000/60
        elif med_dose_unit == "milliunits/kg/hr": return w_needed(1/1_000/60/weight_kg)
        elif med_dose_unit == "milli-units/kg/hr": return w_needed(1/1_000/60/weight_kg)
        elif med_dose_unit == "milliunits/kg/min": return w_needed(1/1_000/weight_kg)
        elif med_dose_unit == "milli-units/kg/min": return w_needed(1/1_000/weight_kg)
    return None                               # unit not recognised


def convert_dose(row: pd.Series) -> Union[float, None]:
    """
    Convert `row.med_dose` to the medication's **required** unit.

    Returns `np.nan` when:
    * the unit is unrecognised
    * weight is required but missing
    """
    factor = get_conversion_factor(
        row["med_category"],
        row["med_dose_unit"],
        row["weight_kg"]
    )
    return np.nan if factor is None else round(row["med_dose"] * factor, 5)

def merge_multiple_dfs(*dfs, on=None, how='outer'):
    """
    Merge multiple DataFrames on specified columns.
    Args:
        *dfs: Variable number of DataFrames to merge
        on: Column(s) to merge on
        how: Type of merge to perform
    Returns:
        Merged DataFrame
    """
    return reduce(lambda left, right: pd.merge(left, right, on=on, how=how), dfs)
