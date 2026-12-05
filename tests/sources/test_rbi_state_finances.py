"""RBI Handbook of States: fiscal tables by state, checked against the all-states total."""
from pathlib import Path

from pipelines.sources.rbi.state_finances import SOURCE, table_links

FIXTURES = Path(__file__).parents[1] / "fixtures" / "rbi" / "handbook"
# 2024-25 edition fixtures (XLSX), by their table numbers then.
SID = {21: "state_gsdp_current", 164: "state_gfd", 176: "state_liabilities"}


def parse(raw_from, *names, file="{n}T_x.XLSX"):
    raws = []
    for n in names:
        raw = raw_from(f"rbi/handbook/{file.format(n=n)}")
        ext = raw.suffix.lower()
        raws.append(raw.__class__(content=raw.content, url=f"https://rbidocs.rbi.org.in/x/{n}T_x{ext}",
                                  fetched_at=raw.fetched_at, sha256=raw.sha256, suffix=f".{SID.get(n, 'state_gfd')}{ext}"))
    return SOURCE.parse(raws)


def at(df, sid, state, period):
    return df[(df.series_id == sid) & (df.entity == state) & (df.period == period)].value.item()


def test_gfd_and_stage(raw_from):
    df = parse(raw_from, 164)
    assert at(df, "state_gfd", "Andhra Pradesh", "2022-04-01") == 0.52508           # Rs 52,508 crore
    note = df[(df.series_id == "state_gfd") & (df.period == "2023-04-01")].note.unique().tolist()
    assert note == ["Revised Estimates"]
    assert "Delhi" in set(df.entity)                                                 # "NCT Delhi" alias


def test_misaligned_year_dropped(raw_from, capsys):
    df = parse(raw_from, 176)
    liab = df[df.series_id == "state_liabilities"]
    assert "2014-04-01" not in set(liab.period)                                      # end-March 2015 sheet
    assert "rows misaligned" in capsys.readouterr().out
    assert "2023-04-01" in set(liab.period)


def test_gsdp_units(raw_from):
    df = parse(raw_from, 21)
    assert at(df, "state_gsdp_current", "Andhra Pradesh", "2024-04-01") == 15.93062   # Rs lakh -> lakh crore


def test_tables_found_by_title_in_2025_26_edition():
    # Issue #84: the 2025-26 edition (30 Nov 2026) renumbered the tables (Table 164 is now Own
    # Tax Revenue) and lists PDFs only.
    links = table_links((FIXTURES / "hsi_page_2025-26.html").read_text())
    assert set(links) == {"state_gsdp_current", "state_gfd", "state_revenue_deficit", "state_interest",
                          "state_liabilities"}
    assert "/160T_" in links["state_gfd"] and links["state_gfd"].endswith(".PDF")
    assert "/172T_" in links["state_liabilities"]
    assert "/21T_" in links["state_gsdp_current"]        # not Table 22 (constant prices)


def test_gfd_from_pdf(raw_from):
    df = parse(raw_from, 160, file="{n}T_HSI2025-26.PDF")
    assert at(df, "state_gfd", "Andhra Pradesh", "2023-04-01") == 0.6272            # Rs 62,720 crore (A)
    assert at(df, "state_gfd", "Andhra Pradesh", "2025-04-01") == 0.79927           # (BE)
    assert at(df, "state_gfd", "Maharashtra", "2007-04-01") == -0.02821             # surplus
    assert df[df.period == "2024-04-01"].note.unique().tolist() == ["Revised Estimates"]
    assert df.entity.nunique() == 31 and "Delhi" in set(df.entity)
