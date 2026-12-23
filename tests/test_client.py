"""Reading the dashboard: the Excel export, and clear errors when something changes."""

import io

import openpyxl
import pytest

from conftest import EXPORT, EXPORT_ROWS
from openbb_vahan.client import MONTHS, VahanError, fetch_month_wise


def use_edited_export(site, edit):
    """Serve the first 20 makers of the saved export, with one change made to the sheet."""
    book = openpyxl.Workbook()
    saved = openpyxl.load_workbook(EXPORT, read_only=True).active
    for row in saved.iter_rows(max_row=24, values_only=True):
        book.active.append(row)
    edit(book.active)
    out = io.BytesIO()
    book.save(out)
    site.export, site.panel = out.getvalue(), "rowCount:20"


def test_every_row_and_month_is_read(site):
    table = fetch_month_wise("maker", 2026)
    assert table.title == "Maker Month Wise Data  For All State (2026)"
    assert len(table.rows) == EXPORT_ROWS * 12
    assert {r["month"] for r in table.rows} == set(MONTHS)


def test_months_add_up_to_the_exports_own_total(site):
    """The export has a TOTAL column that the client ignores, so it checks our reading."""
    ours: dict[str, int] = {}
    for r in fetch_month_wise("maker", 2026).rows:
        ours[r["name"]] = ours.get(r["name"], 0) + r["value"]

    theirs: dict[str, int] = {}
    for row in openpyxl.load_workbook(EXPORT, read_only=True).active.iter_rows(values_only=True):
        if row[0] and str(row[0]).isdigit():
            name = " ".join(str(row[1]).split())
            theirs[name] = theirs.get(name, 0) + int(str(row[14]).replace(",", ""))
    assert ours == theirs


def test_edited_export_reads_normally_before_the_edit(site):
    use_edited_export(site, lambda ws: None)
    assert len(fetch_month_wise("maker", 2026).rows) == 20 * 12


def test_known_value(site):
    rows = fetch_month_wise("maker", 2026).rows
    nov = [r["value"] for r in rows if r["name"] == "MARUTI SUZUKI INDIA LTD" and r["month"] == "NOV"]
    assert nov == [196542]


def test_choices_are_sent_and_the_page_state_is_carried_forward(site):
    fetch_month_wise("fuel", 2025, "MH")
    export = site.posts[-1]
    assert export["yaxisVar_input"] == "Fuel"
    assert export["selectedYear_input"] == "2025"
    assert export["j_idt36_input"] == "MH"
    assert export["javax.faces.ViewState"] == f"state-{len(site.posts) - 1}"


def test_second_read_comes_from_the_cache(site):
    first = fetch_month_wise("maker", 2026)
    posts = len(site.posts)
    assert fetch_month_wise("maker", 2026) is first
    assert len(site.posts) == posts
    fetch_month_wise("maker", 2026, use_cache=False)
    assert len(site.posts) == posts * 2


def test_bad_dimension_and_state(site):
    with pytest.raises(ValueError, match="dimension must be one of"):
        fetch_month_wise("colour", 2026)
    with pytest.raises(VahanError, match="unknown state code 'ZZ'"):
        fetch_month_wise("maker", 2026, "ZZ")


@pytest.mark.parametrize(
    ("old", "new", "message"),
    [
        ('id="masterLayout_formlogin"', 'id="other"', "report form not found"),
        ('value="A"', 'value="X"', "no dropdown offers option 'A'; page layout changed"),
        ('value="MH"', 'value="X"', "no dropdown offers option 'MH'; page layout changed"),
        ("groupingTable", "other", "Refresh button not found; page layout changed"),
    ],
)
def test_changed_page_gives_a_clear_error(site, old, new, message):
    site.replace_in_page(old, new)
    with pytest.raises(VahanError, match=message):
        fetch_month_wise("maker", 2026)


def test_missing_results_table(site):
    site.panel = None
    with pytest.raises(VahanError, match="did not return the results table"):
        fetch_month_wise("maker", 2026)


def test_error_reply_from_the_dashboard(site):
    site.panel = "<error>"
    with pytest.raises(VahanError, match="dashboard returned an error"):
        fetch_month_wise("maker", 2026)


def test_export_that_is_not_excel(site):
    site.export = b"<html>Session expired</html>"
    with pytest.raises(VahanError, match="did not return an Excel file"):
        fetch_month_wise("maker", 2026)


def test_export_without_month_names(site):
    use_edited_export(site, lambda ws: ws.delete_rows(4))
    with pytest.raises(VahanError, match="no month header row"):
        fetch_month_wise("maker", 2026)


def test_export_with_a_missing_row(site):
    use_edited_export(site, lambda ws: ws.delete_rows(10))
    with pytest.raises(VahanError, match="table says 20 rows, export had 19"):
        fetch_month_wise("maker", 2026)


def test_a_test_that_uses_the_network_fails(no_network):
    """The guard itself: a request must be stopped, and noted even if the code hides the error."""
    import requests

    with pytest.raises(pytest.fail.Exception, match="tried to use the network"):
        requests.get("https://vahan.parivahan.gov.in/", timeout=5)
    assert no_network == ["vahan.parivahan.gov.in"]
    no_network.clear()
