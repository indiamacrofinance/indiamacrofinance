"""RBI Weekly Statistical Supplement (WSS): FX reserves, bank business, ratios and rates.

Archive pages list every week's table as XLSX:
  https://www.rbi.org.in/Scripts/WSSViewDetail.aspx?TYPE=Section&PARAM1=<n>
  n=2 Foreign Exchange Reserves (weekly, "As on <Friday>")
  n=3 Scheduled Commercial Banks - Business in India (fortnightly "Outstanding as on <date>")
  n=4 Ratios and Rates (six "week ended" columns, the first a year earlier)
  n=7 Money Stock: Components and Sources (fortnightly; "Outstanding as on" Mar. 31 and the
      latest date, then variations, the last column year-on-year %)
  n=8 Reserve Money: Components and Sources (weekly; same layout)
  n=13 Certificates of Deposit, n=14 Commercial Paper (fortnightly rows: amount outstanding,
      amount issued in the fortnight, rate of interest as a range "5.50 - 6.92")
  n=25 Liquidity Operations by RBI (one row per day; the last column is net injection (+) /
      absorption (-), in Rs crore; "-" means none)
Files are printed tables, so rows are found by their label and dates by their header.
The first run backfills BACKFILL_WEEKS files per section; later runs take RECENT_WEEKS.
Overlapping weeks are harmless: publishing upserts by period.

Slow history backfill: each run also takes a few older files per section (TRICKLE: every
stride-th file, n per run), working back through the archive to April 2017, and records how
far it got in data/backfill/rbi_wss.json. RBI's file server answered heavy downloading with a
captcha in October 2026, so this stays small and stops at the first non-workbook response
(without waiting out a bot challenge, unlike this week's files; see pipelines/core/http.py).
The ledger is written only after parse() succeeds, so files from a failed run are fetched again.
A backfill file that cannot be parsed (older layouts) is skipped and never fails the run. Nor
does one that cannot be downloaded: a file RBI no longer serves (404/410; the archive still
lists 8T_14022020..., liquidity of 14 Feb 2020, which failed every run 28 Nov - 5 Dec 2026, issue
#72) is skipped and the bookmark moves past it; any other error stops the backfill for the day.
"""
from __future__ import annotations

import io
import json
import re
from datetime import date, datetime, timedelta

import httpx
import pandas as pd

from pipelines.core import Raw, Source
from pipelines.core.http import BotChallenge, fetch_raw, get
from pipelines.core.store import ROOT, load_series

ARCHIVE = "https://www.rbi.org.in/Scripts/WSSViewDetail.aspx?TYPE=Section&PARAM1={n}"
BACKFILL_WEEKS, RECENT_WEEKS = 60, 6
# section -> (stride, files per run). Fortnightly tables are repeated in the off week, so every
# second file covers them; the rates table carries six weeks per file; liquidity is daily.
TRICKLE = {2: (1, 4), 3: (2, 5), 4: (4, 3), 7: (2, 5), 8: (2, 4), 13: (2, 5), 14: (2, 5), 25: (1, 8)}
LEDGER = ROOT / "data" / "backfill" / "rbi_wss.json"
LINK = re.compile(r"https://rbidocs\.rbi\.org\.in/rdocs/Wss/DOCs/\d+T_[0-9A-F]+\.XLSX")


def link_date(url: str) -> str | None:
    """'.../6T_14042019...XLSX' -> '2019-04-14'. Files up to mid-2018 carry a two-digit year
    ('.../2T_220618C6E5...' -> '2018-06-22'); the name runs straight into a hex hash, so the
    eight-digit reading of those gives years like 1860 and is rejected. None if neither works."""
    name = url.rsplit("/", 1)[-1]
    for pat, century in ((r"T_(\d{2})(\d{2})(\d{4})", ""), (r"T_(\d{2})(\d{2})(\d{2})", "20")):
        m = re.match(r"\d+" + pat, name)
        if not m:
            continue
        try:
            d = date(int(century + m.group(3)), int(m.group(2)), int(m.group(1)))
        except ValueError:
            continue
        if 2017 <= d.year <= date.today().year + 1:
            return d.isoformat()
    return None


def link_dates(links: list[str]) -> list[str]:
    """Dates of archive links (newest first), made usable for ordering. RBI mistypes a few names
    ('10032003' for 10 Mar 2023, '09032021' for 9 Apr 2021, '161022020', '1600420215'). The
    longest run of dates that never increases down the list is trusted; any other date (or none)
    is replaced by one day before the previous link's, so the file keeps its archive place."""
    raw = [link_date(u) for u in links]
    idx = [i for i, d in enumerate(raw) if d]
    # Longest non-increasing subsequence of the parsed dates (O(n^2); the archive has ~500 links).
    best, back = [1] * len(idx), [-1] * len(idx)
    for j in range(len(idx)):
        for k in range(j):
            if raw[idx[k]] >= raw[idx[j]] and best[k] + 1 > best[j]:
                best[j], back[j] = best[k] + 1, k
    trusted, j = set(), max(range(len(idx)), key=best.__getitem__, default=-1)
    while j >= 0:
        trusted.add(idx[j])
        j = back[j]
    out, prev = [], date.today() + timedelta(days=7)
    for i in range(len(links)):
        d = date.fromisoformat(raw[i]) if i in trusted else prev - timedelta(days=1)
        out.append(d.isoformat())
        prev = d
    return out


def trickle_picks(links: list[str], skip: int, oldest_done: str | None, stride: int, n: int) -> list[str]:
    """The next n backfill files: older than the recent files (links[:skip]) and than the oldest
    already attempted, every stride-th file by position in the archive (newest first)."""
    out = []
    for i, (url, day) in enumerate(zip(links, link_dates(links))):
        if i < skip or i % stride or (oldest_done and day >= oldest_done):
            continue
        out.append(url)
        if len(out) == n:
            break
    return out
SECTION = {2: "fx", 3: "banks", 4: "rates", 7: "money", 8: "reserve_money", 25: "liquidity", 13: "cd", 14: "cp"}

FX_ROWS = {"Total Reserves": "fx_reserves_total", "Foreign Currency Assets": "fx_reserves_fca",
           "Gold": "fx_reserves_gold"}
BANK_LEVELS = {"2.1 Aggregate Deposits": "scb_deposits", "7 Bank Credit": "scb_credit",
               "7a.2 Non-food credit": "scb_nonfood_credit"}
BANK_GROWTH = {"2.1a Growth": "scb_deposits_growth", "7.1a Growth": "scb_credit_growth"}
# Last column of the level rows: the year-on-year change in Rs crore, current year.
BANK_YOY_CHANGE = {"2.1 Aggregate Deposits": "scb_deposits_yoy_change", "7 Bank Credit": "scb_credit_yoy_change"}
RATE_ROWS = {
    "Cash Reserve Ratio": "crr", "Statutory Liquidity Ratio": "slr", "Policy Repo Rate": "repo_rate",
    "Standing Deposit Facility": "sdf_rate", "Marginal Standing Facility": "msf_rate",
    "Call Money Rate": "wacr", "91-Day Treasury Bill": "tbill_91d_weekly",
    "182-Day Treasury Bill": "tbill_182d_weekly", "364-Day Treasury Bill": "tbill_364d_weekly",
    "10-Year G-Sec Par Yield": "gsec_10y_par_fbil",
}
MONEY_ROWS = {"M3": ("m3", "m3_growth"), "1.1 Currency with the Public": (None, "currency_public_growth")}
RESERVE_ROWS = {"Reserve Money": ("reserve_money", "reserve_money_growth")}
MONTH = r"(Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)[a-z]*\.?"


def parse_date(text: str, year: int | None = None) -> str | None:
    """'October 16, 2026' / 'Oct. 15, 2026' / ('Sep. 18', 2026) -> ISO date."""
    m = re.search(MONTH + r"\s*(\d{1,2})(?:,?\s*(\d{4}))?", str(text))
    if not m:
        return None
    y = int(m.group(3)) if m.group(3) else year
    if y is None:
        return None
    return datetime.strptime(f"{m.group(1)} {m.group(2)} {y}", "%b %d %Y").date().isoformat()


def label(row) -> str:
    return " ".join(str(v) for v in row if isinstance(v, str)).strip()


def numbers(row) -> list[float]:
    """The numeric cells of a row. Older files print some as text: "–2,327.0" (en dash as
    minus, thousands commas)."""
    out = []
    for v in row:
        if isinstance(v, str):
            v = v.strip().replace("–", "-").replace("−", "-").replace(",", "")
            if not re.fullmatch(r"-?\d+(?:\.\d+)?", v):
                continue
        try:
            out.append(float(v))
        except (TypeError, ValueError):
            continue
    return [x for x in out if pd.notna(x)]


def to_lakh_crore(df: pd.DataFrame) -> float:
    """Divisor from the table's own unit to Rs lakh crore. Tables up to mid/late 2019 are in
    "(₹ Billion)" (CDs to Jul 2019, money and bank tables to Oct 2019), later ones "(₹ Crore)".
    Reading the old files as crore made them 100 times too small (issue #72): some failed
    validation (M3 2018, so its history was lost) and some were published (CDs, CP, the
    banks' year-on-year change, 2017-2019)."""
    head = " ".join(str(v) for v in df.head(8).values.ravel() if isinstance(v, str))
    return 1e3 if "Billion" in head else 1e5        # no unit printed: today's (crore)


def parse_fx(df: pd.DataFrame) -> list[dict]:
    as_on = next(d for d in (parse_date(v) for v in df.values.ravel() if isinstance(v, str)
                             and "As on" in v) if d)
    usd_col = next(c for c in df.columns if (df[c].astype(str).str.strip() == "US$ Mn.").any())
    rows = []
    for _, r in df.iterrows():
        text = label(r)
        sid = next((s for k, s in FX_ROWS.items() if re.match(r"^1(\.\d)?\s+" + k, text)), None)
        if sid and pd.notna(r[usd_col]):
            rows.append({"series_id": sid, "period": as_on, "value": float(r[usd_col]) / 1000})
    return rows


def parse_banks(df: pd.DataFrame) -> list[dict]:
    as_on = next(d for d in (parse_date(v) for v in df.values.ravel() if isinstance(v, str)
                             and "as on" in v.lower()) if d)
    rows, unit = [], to_lakh_crore(df)
    for _, r in df.iterrows():
        text, nums = label(r), numbers(r)
        for key, sid in BANK_LEVELS.items():
            if text.startswith(key) and nums:
                rows.append({"series_id": sid, "period": as_on, "value": nums[0] / unit})
        for key, sid in BANK_YOY_CHANGE.items():
            if text.startswith(key) and len(nums) >= 6:
                rows.append({"series_id": sid, "period": as_on, "value": nums[-1] / unit})
        for key, sid in BANK_GROWTH.items():
            if text.startswith(key) and nums:
                # Last column is year-on-year growth for the current year, as published.
                rows.append({"series_id": sid, "period": as_on, "value": nums[-1]})
    return rows


def parse_rates(df: pd.DataFrame) -> list[dict]:
    header = df.index[df.apply(lambda r: label(r).startswith("Item/Week Ended"), axis=1)][0]
    years, dates = df.loc[header], df.loc[header + 1]
    col_date, year = {}, None
    for c in df.columns:
        if pd.notna(years[c]) and str(years[c]).strip().isdigit():
            year = int(str(years[c]).strip())
        d = parse_date(dates[c], year) if pd.notna(dates[c]) else None
        if d:
            col_date[c] = d
    rows = []
    for _, r in df.loc[header + 2:].iterrows():
        text = label(r)
        sid = next((s for k, s in RATE_ROWS.items() if text.startswith(k)), None)
        if not sid:
            continue
        for c, d in col_date.items():
            try:
                rows.append({"series_id": sid, "period": d, "value": float(r[c])})
            except (TypeError, ValueError):
                continue
    return rows


def parse_outstanding(df: pd.DataFrame, wanted: dict[str, tuple[str | None, str]]) -> list[dict]:
    """Money stock / reserve money: the level on the latest "Outstanding as on" date
    (Rs crore or billion -> lakh crore) and RBI's year-on-year growth (the last column)."""
    unit = to_lakh_crore(df)
    head = df.index[df.apply(lambda r: "Outstanding as on" in label(r), axis=1)][0]
    level_col = next(c for c in df.columns if "Outstanding as on" in str(df.loc[head, c]))
    # The two "Outstanding as on" columns are Mar. 31 and the latest date. Below the header:
    # a row with the year (sometimes one row lower), and the "Mar. 31" row with the dates. Excel sometimes
    # stores the day as a date with the wrong year ("May 1" -> 2015-05-01): keep its month
    # and day only.
    last_col = level_col + 1
    year_row = next(i for i in range(head + 1, head + 4)
                    if any(str(df.loc[i, c]).strip()[:4].isdigit() for c in (level_col, last_col)))
    year = int(next(str(df.loc[year_row, c]).strip()[:4] for c in (last_col, level_col)
                    if str(df.loc[year_row, c]).strip()[:4].isdigit()))
    date_row = next(i for i in range(head + 1, head + 6) if str(df.loc[i, level_col]).startswith("Mar"))
    cell = df.loc[date_row, last_col]
    if isinstance(cell, (datetime, pd.Timestamp)):
        as_on = date(year, cell.month, cell.day).isoformat()
    else:
        as_on = parse_date(cell, year)
    if as_on is None:
        raise ValueError(f"no 'Outstanding as on' date in {cell!r}")
    rows = []
    for _, r in df.loc[date_row + 1:].iterrows():
        # The row's label is its first text cell. Older files print negative numbers as text
        # ("–1,615.2"), so joining every text cell gave "M3 –1,615.2 –1.3 ..." and missed the
        # M3 row whenever a variation was negative (32 fortnights of 2017-2020 lost).
        text = next((v.strip() for v in r if isinstance(v, str)), "")
        for key, (level_id, growth_id) in wanted.items():
            if text == key or text.startswith(key + " ") and key[0].isdigit():
                nums = numbers(r)
                if level_id and pd.notna(r[last_col]):
                    rows.append({"series_id": level_id, "period": as_on, "value": float(r[last_col]) / unit})
                if growth_id and nums:
                    rows.append({"series_id": growth_id, "period": as_on, "value": nums[-1]})
    return rows


def parse_money(df: pd.DataFrame) -> list[dict]:
    return parse_outstanding(df, MONEY_ROWS)


def parse_reserve_money(df: pd.DataFrame) -> list[dict]:
    return parse_outstanding(df, RESERVE_ROWS)


def parse_liquidity(df: pd.DataFrame) -> list[dict]:
    """Daily net liquidity. Published as net injection (+) / absorption (-); stored with the
    sign flipped, as the system's surplus (+) or deficit (-), in Rs lakh crore."""
    head = df.index[df.apply(lambda r: "Net Injection" in label(r), axis=1)][0]
    net_col = next(c for c in df.columns if "Net Injection" in str(df.loc[head, c]))
    unit = to_lakh_crore(df)
    date_col = next((c for c in df.columns if str(df.loc[head, c]).strip() == "Date"), df.columns[0])
    rows = []
    for _, r in df.loc[head + 1:].iterrows():
        # The date is an Excel date in recent files and text ("May 25, 2026", "Jan. 3, 2022") in
        # older ones. Only a Date cell that is a date and nothing else counts: footnotes below the
        # table mention dates too ("for the period December 16, 2019 to ...", "dated April 8,
        # 2022"), and reading them as days gave blank values that failed the run (issue #50).
        v = r[date_col]
        if isinstance(v, (datetime, pd.Timestamp)):
            day = pd.Timestamp(v).date().isoformat()
        elif isinstance(v, str) and re.fullmatch(r"\s*" + MONTH + r"\s*\d{1,2},\s*\d{4}\s*", v):
            day = parse_date(v)
        else:
            continue
        v = r[net_col]
        if isinstance(v, str):          # "-" for nil; 2017 files print "–2,470.91" (en dash as minus)
            v = v.strip().replace("–", "-").replace("−", "-").replace(",", "")
            v = 0.0 if v == "-" else float(v)
        else:
            v = float(v)
        rows.append({"series_id": "liquidity_surplus", "period": day,
                     "value": round(-v / unit, 4)})
    return rows


def parse_paper(df: pd.DataFrame, prefix: str) -> list[dict]:
    """CD / CP: per fortnight, outstanding (Rs lakh crore) and the low and high of the rate
    range on issues during the fortnight."""
    rows, unit = [], to_lakh_crore(df)
    for _, r in df.iterrows():
        cells = [v for v in r if pd.notna(v)]
        if len(cells) < 4:
            continue
        if isinstance(cells[0], (datetime, pd.Timestamp)):     # 2018 files: Excel dates
            day = pd.Timestamp(cells[0]).date().isoformat()
        elif isinstance(cells[0], str):
            day = parse_date(cells[0])
        else:
            continue
        rate = re.match(r"\s*(\d+(?:\.\d+)?)\s*[-–]\s*(\d+(?:\.\d+)?)", str(cells[-1]))
        out = pd.to_numeric(cells[1], errors="coerce")
        if not (day and rate) or pd.isna(out):
            continue
        rows += [{"series_id": f"{prefix}_outstanding", "period": day, "value": round(float(out) / unit, 4)},
                 {"series_id": f"{prefix}_rate_low", "period": day, "value": float(rate.group(1))},
                 {"series_id": f"{prefix}_rate_high", "period": day, "value": float(rate.group(2))}]
    return rows


PARSERS = {2: parse_fx, 3: parse_banks, 4: parse_rates, 7: parse_money, 8: parse_reserve_money,
           25: parse_liquidity, 13: lambda df: parse_paper(df, "cd"), 14: lambda df: parse_paper(df, "cp")}
# Table titles printed in each file (the section is read from the file, not its name).
TITLES = {"Foreign Exchange Reserves": 2, "Scheduled Commercial Banks - Business in India": 3,
          "Ratios and Rates": 4, "Money Stock: Components and Sources": 7,
          "Reserve Money: Components and Sources": 8, "Liquidity Operations by RBI": 25,
          "Certificates of Deposit": 13, "Commercial Paper": 14}


def section_of(df: pd.DataFrame) -> int:
    text = " ".join(str(v) for v in df.head(4).values.ravel() if isinstance(v, str))
    text = text.replace("–", "-").replace("—", "-")    # 2018 titles: "Banks – Business in India"
    for title, n in TITLES.items():
        if title in text:
            return n
    raise ValueError(f"unrecognised WSS table: {text[:80]!r}")
# Series per section: if any has little history yet, that section backfills.
MIN_HISTORY = 20
SECTION_SERIES = {2: list(FX_ROWS.values()),
                  3: [*BANK_LEVELS.values(), *BANK_GROWTH.values(), *BANK_YOY_CHANGE.values()],
                  4: list(dict.fromkeys(RATE_ROWS.values())),
                  7: ["m3", "m3_growth", "currency_public_growth"],
                  8: ["reserve_money", "reserve_money_growth"],
                  25: ["liquidity_surplus"],
                  13: ["cd_outstanding", "cd_rate_low", "cd_rate_high"],
                  14: ["cp_outstanding", "cp_rate_low", "cp_rate_high"]}


class RbiWSS(Source):
    name = "rbi_wss"
    series_ids = (*FX_ROWS.values(), *BANK_LEVELS.values(), *BANK_GROWTH.values(), *BANK_YOY_CHANGE.values(),
                  *dict.fromkeys(RATE_ROWS.values()), *SECTION_SERIES[7], *SECTION_SERIES[8],
                  *SECTION_SERIES[25], *SECTION_SERIES[13], *SECTION_SERIES[14])

    def fetch(self) -> list[Raw]:
        raws, links_by = [], {}
        self.pending_ledger = None
        for n in SECTION:
            page = get(ARCHIVE.format(n=n)).text
            links = list(dict.fromkeys(LINK.findall(page)))
            if not links:
                raise RuntimeError(f"no WSS XLSX links on section {n} archive page")
            short = any(len(load_series(s)) < MIN_HISTORY for s in SECTION_SERIES[n])
            take = BACKFILL_WEEKS if short else RECENT_WEEKS
            links_by[n] = (links, take)
            for url in links[:take]:
                raw = fetch_raw(url, suffix=".xlsx")   # waits out a bot challenge, then raises
                if not raw.content.startswith(b"PK"):
                    raise RuntimeError(f"{url} answered with something other than a workbook")
                raws.append(raw)
        self.backfill_urls = set()
        raws += self.trickle(links_by)
        return raws

    def trickle(self, links_by: dict[int, tuple[list[str], int]]) -> list[Raw]:
        ledger = json.loads(LEDGER.read_text()) if LEDGER.exists() else {}
        raws = []
        for n, (stride, per_run) in TRICKLE.items():
            links, take = links_by[n]
            if str(n) not in ledger:                     # start below what is already stored
                firsts = [load_series(sid)["period"].min() for sid in SECTION_SERIES[n]]
                firsts = [f for f in firsts if isinstance(f, str)]
                if firsts:
                    ledger[str(n)] = min(firsts)
            day_of = dict(zip(links, link_dates(links)))
            for url in trickle_picks(links, take, ledger.get(str(n)), stride, per_run):
                try:   # the backfill never waits out a bot challenge: it stops for today
                    raw = fetch_raw(url, suffix=".xlsx", challenge_waits=())
                except BotChallenge:
                    raw = None
                except Exception as e:  # noqa: BLE001 - old files must never fail this week's data
                    cause = e.__cause__
                    if isinstance(cause, httpx.HTTPStatusError) and cause.response.status_code in (404, 410):
                        print(f"  WSS backfill: section {n} {day_of[url]} is no longer served ({url}); skipped")
                        ledger[str(n)] = day_of[url]
                        continue
                    print(f"  WSS backfill: section {n} failed ({e}); stopping until the next run")
                    raw = None
                if raw is None or not raw.content.startswith(b"PK"):
                    print(f"  WSS backfill: section {n} answered with a non-workbook; stopping until the next run")
                    self.pending_ledger = ledger
                    return raws
                raws.append(raw)
                self.backfill_urls.add(raw.url)
                ledger[str(n)] = day_of[url]
        self.pending_ledger = ledger
        if raws:
            print(f"  WSS backfill: {len(raws)} older files; reached " +
                  ", ".join(f"s{k} {v}" for k, v in sorted(ledger.items(), key=lambda x: int(x[0]))))
        return raws

    def parse(self, raws: list[Raw]) -> pd.DataFrame:
        rows, skipped = [], 0
        backfill = getattr(self, "backfill_urls", set())
        for raw in raws:
            try:
                df = pd.read_excel(io.BytesIO(raw.content), header=None).dropna(how="all").dropna(axis=1, how="all")
                df = df.reset_index(drop=True)
                df.columns = range(df.shape[1])
                rows += PARSERS[section_of(df)](df)
            except Exception:  # noqa: BLE001 - an old layout must not fail today's data
                if raw.url not in backfill:
                    raise
                skipped += 1
        if skipped:
            print(f"  WSS backfill: {skipped} older file(s) could not be parsed (older layout); skipped")
        out = pd.DataFrame(rows)
        # Several files cover the same week (the rates table repeats recent weeks), and RBI
        # revises earlier prints. Raws arrive newest publication first, so keep the first
        # value seen for each week: the latest published one.
        conflicts = out.groupby(["series_id", "period"])["value"].nunique()
        conflicts = conflicts[conflicts > 1]
        if len(conflicts):
            print(f"  WSS: {len(conflicts)} week(s) revised between prints; keeping the latest print: "
                  f"{[f'{s} {p}' for s, p in conflicts.index[:5]]}")
        out = out.drop_duplicates(subset=["series_id", "period"], keep="first")
        out["note"] = "RBI WSS"
        # The backfill bookmark moves only once its files have parsed: on 17 Nov 2026 it was
        # written in fetch(), a failed parse threw the 39 files away, and the next run would
        # have started below them (issue #55).
        ledger = getattr(self, "pending_ledger", None)
        if ledger is not None:
            LEDGER.parent.mkdir(parents=True, exist_ok=True)
            LEDGER.write_text(json.dumps(ledger, indent=2, sort_keys=True) + "\n")
            self.pending_ledger = None
        return out[out["period"] <= date.today().isoformat()]


SOURCE = RbiWSS()
