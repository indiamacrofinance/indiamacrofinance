"""State government finances, from RBI's Handbook of Statistics on Indian States.

The Handbook page (AnnualPublications.aspx?head=Handbook+of+Statistics+on+Indian+States)
lists each table as "Table N: <title>" with XLSX and/or PDF links whose names change every
edition. Tables are found by title, not number: the 2025-26 edition (30 Nov 2026) renumbered
them (Gross Fiscal Deficit 164 -> 160, Revenue Deficit 165 -> 161, Interest Payments
170 -> 166, Outstanding Liabilities 176 -> 172) and was posted as PDF only (issue #84). The
XLSX is read when listed, otherwise the PDF: each PDF page holds one table laid out like one
XLSX sheet (pdf_sheets), so the same parser reads both. Tables used:
  Gross State Domestic Product (Current Prices), Rs lakh, base 2011-12
  State-wise Gross Fiscal Deficit, Rs crore   (minus = surplus)
  State-wise Revenue Deficit, Rs crore        (minus = surplus)
  State-wise Interest Payments, Rs crore
  State-wise Composition of Outstanding Liabilities, one pair of sheets/pages per end-March;
      the "(Concld.)" one has the "Outstanding Liabilities" total, Rs crore.
Year columns read "2022-23 (A)", "2023-24 (RE)", "2024-25 (BE)": the stage goes in the
note. Each table is split across sheets ("T_164(i)", "T_164(ii)") or pages; all are read.

Panels (entity = state; period = 1 April of the financial year; Rs lakh crore):
state_gsdp_current, state_gfd, state_revenue_deficit, state_interest, state_liabilities
(end-March of the year, so end-March 2025 -> 2024-04-01). "All States and UTs" is dropped
(registry/states.yaml aggregates) after checking that the states add up to it: a year
whose rows don't (e.g. end-March 2015 in Table 176, where a missing "Telangana" label shifts
every value below it by one row) is dropped with a message rather than repaired.
"""
from __future__ import annotations

import html
import io
import re

import pandas as pd
import pdfplumber

from pipelines.core import Raw, Source
from pipelines.core.http import fetch_raw, get
from pipelines.core.states import canonical

PAGE = "https://www.rbi.org.in/Scripts/AnnualPublications.aspx?head=Handbook+of+Statistics+on+Indian+States"
# series id -> (table title after "Table N: ", divisor to Rs lakh crore)
TABLES = {"state_gsdp_current": (r"Gross State Domestic Product \(Current Prices\)", 1e7),
          "state_gfd": (r"State-wise Gross Fiscal Deficit", 1e5),
          "state_revenue_deficit": (r"State-wise Revenue Deficit", 1e5),
          "state_interest": (r"State-wise Interest Payments", 1e5),
          "state_liabilities": (r"State-wise Composition of Outstanding Liabilities", 1e5)}
FY = re.compile(r"(\d{4})-\d{2}\s*(?:\((A|RE|BE|AE|PE|QE)\))?")
NUMBER = re.compile(r"-?[\d,]+(?:\.\d+)?")


def table_links(page: str) -> dict[str, str]:
    """{series id: URL} for each table used, its XLSX if listed, else its PDF. Works on both
    page layouts: the title as a link (to 2024-25) or as plain text in the row (2025-26)."""
    out = {}
    for row in re.split(r"<tr", page, flags=re.I):
        m = re.search(r"Table\s*(\d+)\s*:\s*([^<'\"]+)", html.unescape(row).replace("\xa0", " "))
        if not m:
            continue
        title = re.sub(r"\s+", " ", m.group(2)).strip()
        files = re.findall(r"href='(https://rbidocs[^']+\.(?:XLSX|PDF))'", row, re.I)
        files.sort(key=lambda u: not u.lower().endswith(".xlsx"))         # XLSX first
        for sid, (pattern, _) in TABLES.items():
            if files and re.fullmatch(pattern, title, re.I):
                out.setdefault(sid, files[0])
    return out


def _cell(v):
    """A PDF table cell as the XLSX would hold it: numbers as floats ("1,09,256" -> 109256),
    text with its line breaks collapsed, empty as NaN."""
    if v is None or str(v).strip() == "":
        return float("nan")
    text = re.sub(r"\s+", " ", str(v)).strip()
    return float(text.replace(",", "")) if NUMBER.fullmatch(text) else text


def pdf_sheets(content: bytes) -> list[pd.DataFrame]:
    """One frame per table per PDF page, shaped like an XLSX sheet (labels in column 1)."""
    frames = []
    with pdfplumber.open(io.BytesIO(content)) as pdf:
        for page in pdf.pages:
            for table in page.extract_tables():
                df = pd.DataFrame([[float("nan")] + [_cell(v) for v in row] for row in table])
                frames.append(df)
    return frames


def sheets(raw: Raw) -> list[pd.DataFrame]:
    if raw.content[:4] == b"%PDF":
        return pdf_sheets(raw.content)
    book = pd.ExcelFile(io.BytesIO(raw.content))
    return [pd.read_excel(book, s, header=None) for s in book.sheet_names]


def state_of(label) -> str | None:
    text = re.sub(r"\s+", " ", str(label)).strip()
    if not text or text == "nan" or len(text) > 45:          # notes and sources run long
        return None
    try:
        return canonical(text)
    except ValueError:
        # Footnotes ("-: Not Available.", "Notes: ...") are skipped; anything that reads like
        # a place name must be in registry/states.yaml, so fail loudly.
        if re.fullmatch(r"[A-Za-z][A-Za-z &.'()-]*", text) and not re.match(r"(Notes?|Source|Sources)\b", text):
            raise
        return None


def is_total(label) -> bool:
    return re.sub(r"\s+", " ", str(label)).strip().lower().startswith("all states")


def adds_up(states: list[float], total: float | None) -> bool:
    """The publisher's own check: states add up to the "All States and UTs" row (1% slack
    for rounding). A column that fails has misaligned rows and is dropped."""
    return total is None or abs(sum(states) - total) <= max(0.01 * abs(total), 2)


def year_columns(df: pd.DataFrame) -> tuple[int, dict]:
    """(row after the header, {column: (period, stage)}) from the first rows with FY labels."""
    for i in range(min(10, len(df))):
        cols = {c: FY.fullmatch(str(v).strip()) for c, v in df.loc[i].items()}
        cols = {c: (f"{m.group(1)}-04-01", m.group(2) or "") for c, m in cols.items() if m}
        if len(cols) >= 3:
            return i + 1, cols
    raise ValueError("no financial-year header row")


def parse_years(frames: list[pd.DataFrame], sid: str, divisor: float) -> list[dict]:
    rows = []
    for df in frames:
        start, cols = year_columns(df)
        label_col = 1 if df.shape[1] > 1 else 0
        for c, (period, stage) in cols.items():
            found, total = [], None
            for i in range(start, len(df)):
                v = pd.to_numeric(df.loc[i, c], errors="coerce")
                if is_total(df.iloc[i, label_col]):
                    total = None if pd.isna(v) else float(v)
                    continue
                st = state_of(df.iloc[i, label_col])
                if st and pd.notna(v):
                    found.append((st, float(v)))
            if not adds_up([v for _, v in found], total):
                print(f"  {sid} {period}: states add to {sum(v for _, v in found):.0f}, total row {total:.0f}; year dropped (rows misaligned in the source)")
                continue
            rows += [{"series_id": sid, "entity": st, "period": period, "value": round(v / divisor, 5),
                      "note": {"A": "Accounts", "RE": "Revised Estimates", "BE": "Budget Estimates"}.get(stage, stage)}
                     for st, v in found]
    return rows


def parse_liabilities(frames: list[pd.DataFrame], divisor: float) -> list[dict]:
    rows = []
    for df in frames:
        title = " ".join(str(v) for v in df.head(4).values.ravel() if isinstance(v, str))
        year = re.search(r"OUTSTANDING LIABILITIES\s*-\s*(\d{4})", title)
        head = next((i for i in range(8) if df.loc[i].astype(str).str.contains("Outstanding Liabilities").any()), None)
        if not year or head is None:
            continue                                        # the first sheet of each pair has no total
        col = next(c for c in df.columns if "Outstanding Liabilities" in str(df.loc[head, c]))
        period = f"{int(year.group(1)) - 1}-04-01"          # end-March 2025 closes FY 2024-25
        found, total = [], None
        for i in range(head + 1, len(df)):
            v = pd.to_numeric(df.loc[i, col], errors="coerce")
            if is_total(df.iloc[i, 1]):
                total = None if pd.isna(v) else float(v)
                continue
            st = state_of(df.iloc[i, 1])
            if st and pd.notna(v):
                found.append((st, float(v)))
        if not adds_up([v for _, v in found], total):
            print(f"  state_liabilities end-March {year.group(1)}: states add to {sum(v for _, v in found):.0f}, "
                  f"total row {total:.0f}; year dropped (rows misaligned in the source)")
            continue
        rows += [{"series_id": "state_liabilities", "entity": st, "period": period, "value": round(v / divisor, 5),
                  "note": "end-March"} for st, v in found]
    return rows


class StateFinances(Source):
    name = "rbi_state_finances"
    panel = True
    series_ids = tuple(TABLES)

    def fetch(self) -> list[Raw]:
        links = table_links(get(PAGE).text)
        missing = set(TABLES) - set(links)
        if missing:
            raise RuntimeError(f"Handbook tables not found on the page: {sorted(missing)}")
        # The series id rides in the suffix (".state_gfd.pdf"): table numbers change by edition.
        return [fetch_raw(url, suffix=f".{sid}.{url.rsplit('.', 1)[1].lower()}") for sid, url in sorted(links.items())]

    def parse(self, raws: list[Raw]) -> pd.DataFrame:
        rows = []
        for raw in raws:
            sid = raw.suffix.split(".")[1]
            divisor = TABLES[sid][1]
            frames = sheets(raw)
            rows += parse_liabilities(frames, divisor) if sid == "state_liabilities" else parse_years(frames, sid, divisor)
        out = pd.DataFrame(rows)
        # A year printed on two sheets (or as A and RE) keeps the later sheet's value.
        return out.drop_duplicates(["series_id", "entity", "period"], keep="last")


SOURCE = StateFinances()
