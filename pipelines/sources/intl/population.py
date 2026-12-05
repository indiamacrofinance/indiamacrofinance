"""India's population by broad age group, annual mid-year estimates (World Bank WDI).

The World Bank republishes the UN Population Division's World Population Prospects (the
estimates behind most international comparisons; CC BY 4.0). India has had no census since
2011, so every annual population figure is a model estimate; MoSPI's own per-capita figures use
the Technical Group's 2020 projections, which differ somewhat (see the analysis page).

  https://api.worldbank.org/v2/country/IND/indicator/<code>?format=json&per_page=200

Series (period = 1 January of the year; values are 1 July estimates; million persons):
  pop_total   SP.POP.TOTL       pop_0_14    SP.POP.0014.TO
  pop_15_64   SP.POP.1564.TO    pop_65plus  SP.POP.65UP.TO
The age groups are checked to add up to the total (within 0.01%) before anything is kept.
"""
from __future__ import annotations

import json

import pandas as pd

from pipelines.core import Raw, Source
from pipelines.core.http import fetch_raw

URL = "https://api.worldbank.org/v2/country/IND/indicator/{code}"
CODES = {"SP.POP.TOTL": "pop_total", "SP.POP.0014.TO": "pop_0_14",
         "SP.POP.1564.TO": "pop_15_64", "SP.POP.65UP.TO": "pop_65plus"}
NOTE = "World Bank WDI (UN World Population Prospects), 1 July estimate"


class WorldBankPopulation(Source):
    name = "worldbank_population"
    series_ids = tuple(CODES.values())

    def fetch(self) -> list[Raw]:
        return [fetch_raw(URL.format(code=code), params={"format": "json", "per_page": 200})
                for code in CODES]

    def parse(self, raws: list[Raw]) -> pd.DataFrame:
        out = []
        for raw in raws:
            body = json.loads(raw.content)
            if not isinstance(body, list) or len(body) < 2 or not body[1]:
                raise ValueError(f"World Bank returned no data: {str(body)[:200]}")
            for r in body[1]:
                if r["value"] is None:
                    continue
                if r["country"]["id"] != "IN":
                    raise ValueError(f"expected India, got {r['country']}")
                out.append({"series_id": CODES[r["indicator"]["id"]], "period": f"{int(r['date'])}-01-01",
                            "value": round(r["value"] / 1e6, 4), "note": NOTE})
        df = pd.DataFrame(out)
        wide = df.pivot(index="period", columns="series_id", values="value").dropna()
        gap = (wide[["pop_0_14", "pop_15_64", "pop_65plus"]].sum(axis=1) / wide["pop_total"] - 1).abs()
        if (gap > 1e-4).any():
            raise ValueError(f"age groups do not add up to the total in {list(gap[gap > 1e-4].index[:3])}")
        return df


SOURCE = WorldBankPopulation()
