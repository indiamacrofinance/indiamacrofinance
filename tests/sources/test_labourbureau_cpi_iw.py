

def test_press_link_both_names():
    from pipelines.sources.labourbureau.cpi_iw import press_link
    base = "https://labourbureau.gov.in/uploads/public/notice/"
    old = f'<a href="{base}Press-Release-CPI-IW-August-2026pdf-1a.pdf">'
    new = f'<a href="{base}MIL-CPI-IW-Sept-2026Epdf-d4.pdf"><a href="{base}Press-ReleaseCPIIWSept-2026Epdf-da.pdf">'
    assert press_link(old).endswith("Press-Release-CPI-IW-August-2026pdf-1a.pdf")
    assert press_link(new).endswith("Press-ReleaseCPIIWSept-2026Epdf-da.pdf")     # not the MIL leaflet


def test_api_note_picks_cpi_iw():
    """Since Dec 2026 the note is listed by the content API (issue #131)."""
    import json
    from pathlib import Path
    from pipelines.sources.labourbureau.cpi_iw import API, api_note
    listing = json.loads(Path("tests/fixtures/labourbureau/press_releases_2026-12.json").read_text())
    # Not the CPI-AL/RL note listed first, nor the Sep-2020 linking-factor letter.
    assert api_note(listing) == f"{API}/media/13bc4c99-0947-4252-bbe1-4b90c77cf4ff"
    assert api_note({"data": {"items": []}}) is None


def test_october_2026_note_parses(raw_from):
    from pipelines.sources.labourbureau.cpi_iw import SOURCE
    df = SOURCE.parse([raw_from("labourbureau/cpi_iw_2026-10.pdf")])
    got = {(r.series_id, r.period): r.value for r in df.itertuples()}
    assert got[("cpi_iw_index", "2026-10-01")] == 156.7
    assert got[("cpi_iw_index", "2026-09-01")] == 155.5
    assert got[("cpi_iw_inflation", "2026-10-01")] == 6.09
    assert got[("cpi_iw_inflation", "2025-10-01")] == 2.21
