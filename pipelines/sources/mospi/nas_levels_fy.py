"""MoSPI real GDP levels, financial years, on both bases (eSankhyiki API, indicator 5).

For each base the API serves every estimate MoSPI has published for a year (First and Second
Advance, Provisional, First/Second/Third Revised, Final); the latest stage is kept and named in
the note. Constant prices, Rs crore -> Rs lakh crore.

  gdp_real_level_fy            base 2022-23, from 2022-23
  gdp_real_level_fy_2011base   base 2011-12, 2011-12 to the last year MoSPI estimated on it

Used by the population, labour force and growth analysis (pipelines/build/labour_growth.py),
which links the two bases through the old base's growth rates (02-conventions.md: never two
bases on one axis without linking them).
"""
from __future__ import annotations

import pandas as pd

from pipelines.core import Raw, Source
from pipelines.sources.mospi._api import pages, rows

ENDPOINT = "nas/getNASData"
BASES = {"2022-23": "gdp_real_level_fy", "2011-12": "gdp_real_level_fy_2011base"}
# MoSPI's estimate stages, earliest first; the latest one published for a year wins. Rows of
# the "Back" series (old-base estimates for 1950-51 to 2011-12, no stage) are not used.
STAGES = ["First Advance Estimates", "Second Advance Estimates", "Provisional Estimates",
          "First Revised Estimates", "Second Revised Estimates", "Third Revised Estimates",
          "Additional Revision",   # after the Third Revised for 2011-12 to 2013-14 (old base)
          "Final Estimates"]


def latest_estimates(records: list[dict], sid: str) -> list[dict]:
    best: dict[str, tuple[int, dict]] = {}
    for r in records:
        if r.get("indicator") != "Gross Domestic Product" or r.get("quarter") or r.get("constant_price") in (None, ""):
            continue
        if r.get("series") not in (None, "", "Current"):
            continue
        if r["revision"] not in STAGES:
            raise ValueError(f"unknown MoSPI estimate stage {r['revision']!r} for {r['year']}")
        if r.get("unit") != "₹ Crore":
            raise ValueError(f"unexpected unit {r.get('unit')!r} for GDP {r['year']}")
        rank = STAGES.index(r["revision"])
        if r["year"] not in best or rank > best[r["year"]][0]:
            best[r["year"]] = (rank, r)
    return [{"series_id": sid, "period": f"{year[:4]}-04-01", "value": round(float(r["constant_price"]) / 1e5, 5),
             "note": f"{r['revision']}, base {r['base_year']}"} for year, (_, r) in sorted(best.items())]


class MospiNASLevelsFY(Source):
    name = "mospi_nas_levels_fy"
    series_ids = tuple(BASES.values())

    def fetch(self) -> list[Raw]:
        return [raw for base in BASES for raw in pages(ENDPOINT, {"indicator_code": 5, "frequency_code": "Annually",
                                                                  "base_year": base})]

    def parse(self, raws: list[Raw]) -> pd.DataFrame:
        records = list(rows(raws))
        out = []
        for base, sid in BASES.items():
            found = latest_estimates([r for r in records if r.get("base_year") == base], sid)
            if not found:
                raise ValueError(f"MoSPI annual GDP: no rows for base {base}")
            out += found
        return pd.DataFrame(out)


SOURCE = MospiNASLevelsFY()
