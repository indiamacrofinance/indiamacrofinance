"""Population, the labour force and growth: how much of India's real GDP growth comes from more
people working, and how much from more output per worker.

Used by the Analysis page /analysis/labour-and-growth/ and the Jobs page (via site_data.py ->
labour_growth.json). Method: docs/guidebook/08-original-measures.md, "Population, the labour force
and growth". Choices (window, alignment): registry/analysis/labour_growth.yaml. Every number is
computed from stored series (INPUTS).

  1. Real GDP, financial years, linked: MoSPI's 2022-23 base from 2022-23; earlier years carried
     back with the growth rates of the 2011-12 base (02-conventions.md: two bases are linked,
     never put side by side).
  2. Population (World Bank / UN WPP, 1 July) interpolated to the middle of each period. Working
     age = 15 and over, the age group PLFS reports for.
  3. People: labour force = population 15+ x LFPR; employed = population 15+ x LFPR x (1 - UR)
     (PLFS annual, usual status PS+SS, agricultural years July-June).
  4. An exact identity, in logs:
       ln GDP = ln population + ln (population 15+ / population) + ln LFPR + ln (1 - UR)
                + ln (GDP / employed)
     so 100 x the change in ln GDP splits, with nothing left over, into population growth, the
     working-age share, participation, the employment rate and output per worker. Log points
     are close to percentage points at these growth rates; the page says so.
  5. The longer view (from 2012-13, no PLFS needed): population growth, the working-age share
     and output per person aged 15+.
"""
from __future__ import annotations

import math

import pandas as pd
import yaml

from pipelines.core import store

CHOICES = store.ROOT / "registry" / "analysis" / "labour_growth.yaml"
INPUTS = ["pop_total", "pop_0_14", "pop_15_64", "pop_65plus", "plfs_lfpr_usual_ay", "plfs_ur_usual_ay",
          "plfs_lfpr_female_usual_ay", "gdp_real_level_fy", "gdp_real_level_fy_2011base"]
PARTS = {"population": "More people (population growth)",
         "working_age": "Larger share of working age (15+)",
         "participation": "Higher labour force participation",
         "employment_rate": "Lower unemployment",
         "productivity": "More output per worker"}
LONG_PARTS = {"population": PARTS["population"], "working_age": PARTS["working_age"],
              "per_working_age": "More output per person aged 15+"}


def annual(sid: str) -> pd.Series:
    """Stored values by year (int: the calendar year the period starts in)."""
    df = store.load_series(sid)
    if df.empty:
        raise ValueError(f"no data for {sid}")
    s = pd.Series(df["value"].astype(float).values, index=[int(p[:4]) for p in df["period"]])
    return s[~s.index.duplicated(keep="last")].sort_index()


def linked_gdp() -> pd.Series:
    """Real GDP by financial year (start year), Rs lakh crore at 2022-23 prices, linked back."""
    new, old = annual("gdp_real_level_fy"), annual("gdp_real_level_fy_2011base")
    out = new.copy()
    first = int(new.index.min())
    for y in range(first - 1, int(old.index.min()) - 1, -1):
        if y in old.index and y + 1 in old.index:
            out[y] = out[y + 1] * old[y] / old[y + 1]
    return out.sort_index()


def population() -> pd.DataFrame:
    """Million persons on 1 July of each year: total, 0-14, 15-64, 65+, 15+."""
    df = pd.DataFrame({"total": annual("pop_total"), "young": annual("pop_0_14"),
                       "working": annual("pop_15_64"), "old": annual("pop_65plus")}).dropna()
    df["adult"] = df["working"] + df["old"]
    return df


def at(pop: pd.DataFrame, year: int, w_next: float) -> pd.Series | None:
    """Population between 1 July `year` (weight 1 - w_next) and 1 July `year`+1."""
    if year not in pop.index or year + 1 not in pop.index:
        return None
    return pop.loc[year] * (1 - w_next) + pop.loc[year + 1] * w_next


def dlog(a: float, b: float) -> float:
    return 100 * (math.log(b) - math.log(a))


def r(v: float | None, n: int = 2) -> float | None:
    return None if v is None or (isinstance(v, float) and math.isnan(v)) else round(float(v), n)


def plfs_years(cfg: dict, gdp: pd.Series, pop: pd.DataFrame) -> list[dict]:
    lfpr, ur, flfpr = annual("plfs_lfpr_usual_ay"), annual("plfs_ur_usual_ay"), annual("plfs_lfpr_female_usual_ay")
    first = int(cfg["plfs_first_year"][:4])
    rows = []
    for y in sorted(set(lfpr.index) & set(ur.index)):
        p = at(pop, y, cfg["weight_next_july_ay"])
        if y < first or p is None or y not in gdp.index:
            continue
        wpr = lfpr[y] * (1 - ur[y] / 100)
        employed = p["adult"] * wpr / 100
        rows.append({"year": y, "label": f"{y}-{str(y + 1)[2:]}", "period": f"{y}-07-01",
                     "population": p["total"], "adult": p["adult"], "adult_share": 100 * p["adult"] / p["total"],
                     "lfpr": lfpr[y], "lfpr_female": flfpr.get(y), "ur": ur[y], "wpr": wpr,
                     "labour_force": p["adult"] * lfpr[y] / 100, "employed": employed,
                     "gdp": gdp[y], "gdp_per_worker": gdp[y] * 10 / employed,             # Rs lakh a worker
                     "gdp_per_person": gdp[y] * 1e3 / p["total"]})                     # Rs thousand a person
    return rows


def decompose(a: dict, b: dict) -> dict:
    """Log-point contributions to real GDP growth from year a to year b (exact; they add up)."""
    parts = {"population": dlog(a["population"], b["population"]),
             "working_age": dlog(a["adult_share"], b["adult_share"]),
             "participation": dlog(a["lfpr"], b["lfpr"]),
             "employment_rate": dlog(100 - a["ur"], 100 - b["ur"]),
             "productivity": dlog(a["gdp_per_worker"], b["gdp_per_worker"])}
    total = dlog(a["gdp"], b["gdp"])
    assert abs(sum(parts.values()) - total) < 1e-9, "decomposition does not add up"
    return {"parts": parts, "total": total, "growth_pct": 100 * (b["gdp"] / a["gdp"] - 1),
            "employment": parts["population"] + parts["working_age"] + parts["participation"] + parts["employment_rate"],
            "labour_force": parts["population"] + parts["working_age"] + parts["participation"]}


def long_run(cfg: dict, gdp: pd.Series, pop: pd.DataFrame) -> list[dict]:
    first = int(cfg["long_run_first_fy"][:4])
    rows, prev = [], None
    for y in gdp.index:
        p = at(pop, int(y), cfg["weight_next_july_fy"])
        if y < first - 1 or p is None:
            continue
        cur = {"year": int(y), "label": f"{y}-{str(y + 1)[2:]}", "gdp": gdp[y], "population": p["total"],
               "adult_share": 100 * p["adult"] / p["total"], "per_adult": gdp[y] / p["adult"]}
        if prev is not None and y >= first:
            parts = {"population": dlog(prev["population"], cur["population"]),
                     "working_age": dlog(prev["adult_share"], cur["adult_share"]),
                     "per_working_age": dlog(prev["per_adult"], cur["per_adult"])}
            cur |= {"parts": parts, "total": dlog(prev["gdp"], cur["gdp"]), "growth_pct": 100 * (cur["gdp"] / prev["gdp"] - 1)}
            rows.append(cur)
        prev = cur
    return rows


def summary(steps: list[dict], keys: dict) -> dict:
    """Average annual contribution of each part over the steps, and its share of growth."""
    n = len(steps)
    avg = {k: sum(s["parts"][k] for s in steps) / n for k in keys}
    total = sum(s["total"] for s in steps) / n
    return {"years": n, "avg": {k: r(v) for k, v in avg.items()}, "total": r(total),
            "share": {k: r(100 * v / total, 0) for k, v in avg.items()}}


def analyse() -> dict:
    cfg = yaml.safe_load(CHOICES.read_text())
    gdp, pop = linked_gdp(), population()
    years = plfs_years(cfg, gdp, pop)
    if len(years) < 2:
        raise ValueError("fewer than two PLFS years with GDP and population")
    steps = []
    for a, b in zip(years, years[1:]):
        d = decompose(a, b)
        # Charted as yearly bars: 1 January of the year the period starts, so each bar spans one
        # labelled year (2018 = 2018-19).
        steps.append({"label": b["label"], "period": f"{b['year']}-01-01", "from": a["label"], **d})
    whole = summary(steps, PARTS)
    whole["employment"] = r(sum(s["employment"] for s in steps) / len(steps))
    whole["labour_force"] = r(sum(s["labour_force"] for s in steps) / len(steps))
    whole["employment_share"] = r(100 * whole["employment"] / whole["total"], 0)
    whole["labour_force_share"] = r(100 * whole["labour_force"] / whole["total"], 0)
    first, last = years[0], years[-1]
    whole |= {"from": first["label"], "to": last["label"],
              "added_workers": r(last["employed"] - first["employed"], 1),
              "added_labour_force": r(last["labour_force"] - first["labour_force"], 1),
              "added_adults": r(last["adult"] - first["adult"], 1),
              "gdp_growth_avg_pct": r(100 * ((last["gdp"] / first["gdp"]) ** (1 / len(steps)) - 1))}

    lr = long_run(cfg, gdp, pop)
    lr_sum = summary(lr, LONG_PARTS)
    lr_sum |= {"from": lr[0]["label"], "to": lr[-1]["label"]}

    demo = []
    for y, p in pop.iterrows():
        prev = pop.loc[y - 1] if y - 1 in pop.index else None
        demo.append({"period": f"{y}-01-01", "total": r(p["total"], 1), "adult": r(p["adult"], 1),
                     "working_share": r(100 * p["working"] / p["total"]),
                     "dependency": r(100 * (p["young"] + p["old"]) / p["working"], 1),
                     "pop_growth": r(dlog(prev["total"], p["total"])) if prev is not None else None,
                     "working_growth": r(dlog(prev["working"], p["working"])) if prev is not None else None})
    peak = max((d for d in demo if d["working_share"] is not None), key=lambda d: d["working_share"])

    stacked = [{"period": s["period"], "component": PARTS[k], "pp": r(v, 3)} for s in steps for k, v in s["parts"].items()]
    stacked_lr = [{"period": f"{s['year']}-01-01", "component": LONG_PARTS[k], "pp": r(v, 3)}
                  for s in lr for k, v in s["parts"].items()]
    return {
        "inputs": INPUTS,
        "years": [{k: (r(v, 2) if isinstance(v, float) else v) for k, v in y.items()} for y in years],
        "steps": [{"label": s["label"], "from": s["from"], "period": s["period"], "total": r(s["total"]),
                   "growth_pct": r(s["growth_pct"]), "employment": r(s["employment"]),
                   "parts": {k: r(v) for k, v in s["parts"].items()}} for s in steps],
        "summary": whole,
        "long_run": {"steps": [{"label": s["label"], "total": r(s["total"]), "growth_pct": r(s["growth_pct"]),
                                "parts": {k: r(v) for k, v in s["parts"].items()}} for s in lr], "summary": lr_sum},
        "demography": demo, "working_share_peak": peak, "latest_demography": demo[-1],
        "gdp_linked": [[f"{y}-04-01", r(v, 3)] for y, v in gdp.items()],
        "labels": PARTS, "long_labels": LONG_PARTS,
        "charts": {"stacked": stacked, "total": [[s["period"], r(s["total"])] for s in steps],
                   "stacked_long": stacked_lr, "total_long": [[f"{s['year']}-01-01", r(s["total"])] for s in lr]},
        "choices": cfg,
    }
