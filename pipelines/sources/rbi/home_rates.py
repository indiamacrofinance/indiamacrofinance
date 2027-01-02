"""Daily snapshot of the rates panel on the RBI home page (https://www.rbi.org.in/).

The page shows the current policy corridor, reserve ratios, FBIL reference
exchange rates (as at 1 pm today), and "Market Trends": benchmark G-sec yields,
T-bill cut-offs and the Sensex and Nifty 50 closes (each "as on" a stated date).
It has no history, so each run upserts one observation per series. History builds
up from daily runs; older history comes from other sources (e.g. FBIL, DBIE).

Period conventions:
- policy rates and ratios: the IST date the page was read (the rate in force that day);
- exchange rates: the date in "(As at 1.00pm of <date>)";
- G-sec yields, Sensex, Nifty: the date in the "# as on" / "* as on" footnote;
- T-bills: the cut-off at the last auction, recorded against the read date.
Rows recorded against the read date are a "snapshot ... at HH:MM IST": the page changes during
the day (the MPC decision at 10:00 on 4 Dec 2026; the Wednesday T-bill auction result on
2 Dec), so a later run that day can replace the value. pipelines/core/validate.py treats a
snapshot like a provisional value and raises no revision alert for it (issues #102-#105).
"""
from __future__ import annotations

import html
import json
import re
from datetime import datetime
from zoneinfo import ZoneInfo

import pandas as pd

from pipelines.core import Raw, Source
from pipelines.core.http import fetch_raw

URL = "https://www.rbi.org.in/"
NUM = r"([0-9][0-9,]*\.?[0-9]*)"


def page_text(content: bytes) -> str:
    """Collapse the HTML into ' | '-separated text cells."""
    t = content.decode("utf-8", errors="ignore")
    t = re.sub(r"<(script|style)[^>]*>.*?</\1>", "", t, flags=re.S)
    t = html.unescape(re.sub(r"<[^>]+>", " | ", t))
    t = re.sub(r"\s+", " ", t)
    return re.sub(r"(\|\s*)+", "| ", t)


def _date(s: str) -> str:
    return datetime.strptime(s.strip(), "%B %d, %Y").date().isoformat()


def _value(text: str, label: str) -> float:
    m = re.search(re.escape(label) + r"\s*\|\s*:\s*" + NUM, text)
    if not m:
        raise ValueError(f"label not found on RBI home page: {label!r}")
    return float(m.group(1).replace(",", ""))


def ten_year_benchmark(text: str, year: int) -> tuple[str, float]:
    """The listed G-sec whose maturity year is closest to `year` + 10."""
    secs = re.findall(r"(\d+\.\d+% GS (\d{4}))\s*\|\s*:\s*" + NUM + "%", text)
    if not secs:
        raise ValueError("no G-sec yields found on RBI home page")
    name, _, value = min(secs, key=lambda s: abs(int(s[1]) - (year + 10)))
    return name, float(value)


NG_STATE_RE = re.compile(
    r'<script[^>]*\bid="ng-state"[^>]*>(.*?)</script>', re.DOTALL)


def _current_rates_widget(content: bytes) -> dict | None:
    """The "Current Rates" panel of the rebuilt home page (late 2026).

    The rebuilt page renders the panel client-side; the server HTML only
    carries the policy-rate tab, and the full panel (reserve ratios, exchange
    rates, market trends, with their dates) is in the Angular state block
    <script id="ng-state" type="application/json">. Returns None for the old
    server-rendered page, which has no such block.
    """
    m = NG_STATE_RE.search(content.decode("utf-8", errors="ignore"))
    if not m:
        return None
    try:
        state = json.loads(m.group(1))
    except json.JSONDecodeError:
        return None

    def walk(node):
        if isinstance(node, dict):
            if node.get("widget") == "current_rates" and isinstance(node.get("data"), dict):
                return node["data"]
            for v in node.values():
                found = walk(v)
                if found is not None:
                    return found
        elif isinstance(node, list):
            for v in node:
                found = walk(v)
                if found is not None:
                    return found
        return None

    return walk(state)


def _num(value: str) -> float:
    m = re.search(NUM, str(value))
    if not m:
        raise ValueError(f"no number in RBI home page value: {value!r}")
    return float(m.group(1).replace(",", ""))


def _note_date(notes, pattern: str) -> str:
    for note in notes or []:
        m = re.search(pattern, note)
        if m:
            return _date(m.group(1))
    raise ValueError("date footnotes not found on RBI home page (layout changed?)")


class RbiHomeRates(Source):
    name = "rbi_home_rates"
    series_ids = ("repo_rate", "sdf_rate", "msf_rate", "crr", "slr", "usdinr_ref",
                  "gsec_10y_yield", "tbill_91d", "sensex_close", "nifty50_close")

    def fetch(self) -> list[Raw]:
        return [fetch_raw(URL, suffix=".html")]

    def parse(self, raws: list[Raw]) -> pd.DataFrame:
        widget = _current_rates_widget(raws[0].content)
        if widget is not None:
            return self._parse_widget(raws[0], widget)
        text = page_text(raws[0].content)
        read_at = raws[0].fetched_at.astimezone(ZoneInfo("Asia/Kolkata"))
        read_date = read_at.date().isoformat()
        snap = f"snapshot of RBI's home page at {read_at:%H:%M} IST"

        fx = re.search(r"As at 1\.00\s*pm of ([A-Za-z]+ \d{1,2}, \d{4})", text)
        markets = re.search(r"Government Securities Market.*?# \| as on \| ([A-Za-z]+ \d{1,2}, \d{4})", text)
        equities = re.search(r"Capital Market.*?\* \| as on \| ([A-Za-z]+ \d{1,2}, \d{4})", text)
        if not (fx and markets and equities):
            raise ValueError("date footnotes not found on RBI home page (layout changed?)")
        fx_date, mkt_date, eq_date = (_date(m.group(1)) for m in (fx, markets, equities))
        bench_name, bench_yield = ten_year_benchmark(text, int(mkt_date[:4]))

        rows = [
            ("repo_rate", read_date, _value(text, "Policy Repo Rate"), snap),
            ("sdf_rate", read_date, _value(text, "Standing Deposit Facility Rate"), snap),
            ("msf_rate", read_date, _value(text, "Marginal Standing Facility Rate"), snap),
            ("crr", read_date, _value(text, "CRR"), snap),
            ("slr", read_date, _value(text, "SLR"), snap),
            ("usdinr_ref", fx_date, _value(text, "INR / 1 USD"), "FBIL reference rate via RBI"),
            ("gsec_10y_yield", mkt_date, bench_yield, f"benchmark {bench_name}"),
            ("tbill_91d", read_date, _value(text, "91 day T-bills"), f"cut-off at the last auction; {snap}"),
            ("sensex_close", eq_date, _value(text, "S&P BSE Sensex"), ""),
            ("nifty50_close", eq_date, _value(text, "Nifty 50"), ""),
        ]
        return pd.DataFrame(rows, columns=["series_id", "period", "value", "note"])

    def _parse_widget(self, raw: Raw, data: dict) -> pd.DataFrame:
        read_at = raw.fetched_at.astimezone(ZoneInfo("Asia/Kolkata"))
        read_date = read_at.date().isoformat()
        snap = f"snapshot of RBI's home page at {read_at:%H:%M} IST"

        tabs = {t.get("key"): t for t in data.get("tabs", [])}

        def rows_of(tab_key: str) -> list[dict]:
            tab = tabs.get(tab_key) or {}
            rows = list(tab.get("rows") or [])
            for group in tab.get("groups") or []:
                rows.extend(group.get("rows") or [])
            return rows

        def value(tab_key: str, *labels: str) -> float:
            for row in rows_of(tab_key):
                if (row.get("label") or "").strip() in labels:
                    return _num(row.get("value", ""))
            raise ValueError(f"label not found on RBI home page: {labels[0]!r}")

        fx_tab = tabs.get("exchange-rates") or {}
        stamp = (fx_tab.get("stamp") or {}).get("lastUpdated") or ""
        fx_m = re.search(r"of ([A-Za-z]+ \d{1,2}, \d{4})", stamp)
        fx_date = _date(fx_m.group(1)) if fx_m else _note_date(
            fx_tab.get("notes"), r"As at [\d.]+\s*[ap]m of ([A-Za-z]+ \d{1,2}, \d{4})")

        groups = {g.get("label"): g for g in (tabs.get("market-trends") or {}).get("groups") or []}
        mkt_date = _note_date((groups.get("Government Securities Market") or {}).get("notes"),
                              r"as on ([A-Za-z]+ \d{1,2}, \d{4})")
        eq_date = _note_date((groups.get("Capital Market") or {}).get("notes"),
                             r"as on ([A-Za-z]+ \d{1,2}, \d{4})")

        secs = []
        for row in (groups.get("Government Securities Market") or {}).get("rows") or []:
            m = re.match(r"\d+\.\d+% GS (\d{4})$", (row.get("label") or "").strip())
            if m:
                secs.append(((row["label"]).strip(), int(m.group(1)), _num(row.get("value", ""))))
        if not secs:
            raise ValueError("no G-sec yields found on RBI home page")
        bench_name, _, bench_yield = min(secs, key=lambda s: abs(s[1] - (int(mkt_date[:4]) + 10)))

        rows = [
            ("repo_rate", read_date, value("policy-rates", "Policy Repo Rate"), snap),
            ("sdf_rate", read_date, value("policy-rates", "Standing Deposit Facility (SDF) Rate",
                                          "Standing Deposit Facility Rate"), snap),
            ("msf_rate", read_date, value("policy-rates", "Marginal Standing Facility (MSF) Rate",
                                          "Marginal Standing Facility Rate"), snap),
            ("crr", read_date, value("reserve-ratios", "CRR"), snap),
            ("slr", read_date, value("reserve-ratios", "SLR"), snap),
            ("usdinr_ref", fx_date, value("exchange-rates", "INR / 1 USD"), "FBIL reference rate via RBI"),
            ("gsec_10y_yield", mkt_date, bench_yield, f"benchmark {bench_name}"),
            ("tbill_91d", read_date, value("market-trends", "91 day T-bills"),
             f"cut-off at the last auction; {snap}"),
            ("sensex_close", eq_date, value("market-trends", "S&P BSE Sensex"), ""),
            ("nifty50_close", eq_date, value("market-trends", "Nifty 50"), ""),
        ]
        return pd.DataFrame(rows, columns=["series_id", "period", "value", "note"])


SOURCE = RbiHomeRates()
