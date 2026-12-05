"""Validation of parsed rows before anything is written.

Any problem returned here blocks publishing for that series; the stored CSV
is left as it was (AGENTS.md hard rule 3).
"""
from __future__ import annotations

import numbers
from datetime import date, timedelta

import pandas as pd


def _valid_period(value: object) -> bool:
    """Accept real calendar dates written exactly as YYYY-MM-DD."""
    try:
        return date.fromisoformat(value).isoformat() == value
    except (TypeError, ValueError):
        return False


def validate(series_id: str, new: pd.DataFrame, spec: dict, *, panel: bool = False) -> list[str]:
    """Return a list of problems with the new rows for one series (empty = ok)."""
    problems = []
    if new.empty:
        return [f"{series_id}: parser returned no rows"]
    keys = ["entity", "period"] if panel else ["period"]
    missing = sorted(set(keys + ["value"]) - set(new.columns))
    if missing:
        return [f"{series_id}: parser missing columns {missing}"]
    if new.duplicated(keys).any():
        dups = new.loc[new.duplicated(keys), keys].astype(str).values.tolist()[:5]
        problems.append(f"{series_id}: duplicate {'(entity, period) rows' if panel else 'periods'} {dups}")
    for key in keys:
        if (new[key].isna() | new[key].astype(str).str.strip().eq("")).any():
            problems.append(f"{series_id}: missing {key}")
    invalid_periods = ~new["period"].map(_valid_period)
    if invalid_periods.any():
        sample = new.loc[invalid_periods, "period"].astype(str).head(3).tolist()
        problems.append(f"{series_id}: invalid periods (expected YYYY-MM-DD), e.g. {sample}")
    if spec.get("frequency") in ("D", "W", "F"):
        # Observed daily-to-fortnightly data cannot be dated after today; a day's slack because
        # bots run on UTC and some periods are IST dates. (Forecast series are Q or A.)
        latest_ok = (date.today() + timedelta(days=1)).isoformat()
        ahead = new.loc[~invalid_periods & (new["period"].astype(str) > latest_ok), "period"]
        if not ahead.empty:
            problems.append(f"{series_id}: periods after today, e.g. {ahead.astype(str).head(3).tolist()} "
                            "(a wrong date at the source?)")
    values = new["value"]
    if pd.api.types.is_bool_dtype(values):
        return problems + [f"{series_id}: boolean values are not numeric observations"]
    if not pd.api.types.is_numeric_dtype(values):
        # An object column is fine if every entry is a real number (e.g. ints mixed with floats
        # or Decimals); text, including numbers written as text ("5.2"), is not.
        is_num = values.map(lambda v: isinstance(v, numbers.Number) and not isinstance(v, bool))
        if not is_num.all():
            sample = values[~is_num].astype(str).head(3).tolist()
            return problems + [f"{series_id}: {int((~is_num).sum())} non-numeric values, e.g. {sample}"]
        values = values.astype(float)
    if values.isna().any():
        problems.append(f"{series_id}: {int(values.isna().sum())} missing values")
    lo, hi = spec["validation"]["range"]
    bad = new[(values < lo) | (values > hi)]
    if not bad.empty:
        sample = bad.head(3)[["period", "value"]].astype(str).values.tolist()
        problems.append(f"{series_id}: {len(bad)} values outside plausible range [{lo}, {hi}], e.g. {sample}")
    return problems


def is_provisional(note: str) -> bool:
    """A value its source marked as not final: a live FX quote, a Yahoo futures/US bar stored
    before the New York session closed (pipelines/sources/yahoo/markets.py), or a same-day
    snapshot of a page that changes during the day (pipelines/sources/rbi/home_rates.py)."""
    note = str(note).lower()
    return any(w in note for w in ("provisional", "live quote", "snapshot"))


def revisions(old: pd.DataFrame, new: pd.DataFrame, threshold_pct: float) -> pd.DataFrame:
    """Rows whose stored value changed by more than threshold_pct percent. A stored value
    marked provisional (`note`, if given) is expected to change, so it never alerts."""
    if old.empty:
        return old.iloc[0:0]
    if "note" in old.columns:
        final = ~old["note"].map(is_provisional).astype(bool)
        old = old.loc[final, ["period", "value"]]
    m = old.merge(new, on="period", suffixes=("_old", "_new"))
    changed = m[m["value_old"] != m["value_new"]].copy()
    base = changed["value_old"].abs().where(changed["value_old"] != 0, 1)
    changed["pct"] = (changed["value_new"] - changed["value_old"]).abs() / base * 100
    return changed[changed["pct"] > threshold_pct]
