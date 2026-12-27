"""Reading PPAC's replies and files, on real ones saved on 27 Dec 2026."""

import io
import json
from datetime import date
from decimal import Decimal
from pathlib import Path

import openpyxl
import pytest

from openbb_vahan.ppac_tables import (
    FILES,
    REPLIES,
    PpacError,
    company_of,
    find_link,
    is_total,
    read_file,
    read_reply,
)

SAVED = Path(__file__).resolve().parent / "ppac"
TODAY = date(2026, 12, 27)


def reply(name, year=2026):
    return (SAVED / f"{name}_{year}.json").read_bytes()


def edited(name, change, year=2026):
    """The real reply with its rows changed by a test."""
    data = json.loads(reply(name, year))
    rows = data["result"]
    if isinstance(rows, dict):
        rows = list(rows.values())
    change(rows)
    return json.dumps({"result": rows}).encode()


def row(rows, title):
    return next(r for r in rows if title in r["title"])


def numbers(reading):
    return {(c.name, c.period_start): c.value for c in reading.counts}


def crude(content=None, year=2026):
    return read_reply("crude_processed", year, content or reply("crude_processed", year), TODAY)


def test_november_matches_what_ppac_showed():
    november = {name: value for (name, month), value in numbers(crude()).items() if month == date(2026, 11, 1)}
    assert sum(november[n] for n in ("BPCL-MUMBAI, MAHARASHTRA", "BPCL-KOCHI, KERALA", "BPCL-BINA")) == 3220
    fuel = numbers(read_reply("fuel_use", 2026, reply("fuel_use"), TODAY))
    assert fuel["TOTAL", date(2026, 11, 1)] == 19752


@pytest.mark.parametrize("name", REPLIES)
def test_every_reply_can_be_read(name):
    reading = read_reply(name, 2026, reply(name), TODAY)
    assert reading.counts
    assert reading.modified.year == 2026
    assert max(c.period_start for c in reading.counts) <= date(2026, 12, 1)


def test_a_blank_stays_blank_and_a_zero_stays_zero():
    crude_values = numbers(crude())
    assert ("CPCL-NARIMANAM,TAMILNADU", date(2026, 4, 1)) not in crude_values
    assert ("BPCL-BINA", date(2026, 12, 1)) not in crude_values
    trade = numbers(read_reply("trade_quantity", 2026, reply("trade_quantity"), TODAY))
    assert trade["Import: MS", date(2026, 6, 1)] == 0
    assert ("Import: MS", date(2026, 4, 1)) not in trade


def test_january_to_march_belong_to_the_year_the_financial_year_ends_in():
    months = {c.period_start for c in crude(year=2023).counts}
    assert (min(months), max(months), len(months)) == (date(2023, 4, 1), date(2024, 3, 1), 12)


def test_a_total_that_held_a_joint_venture_in_some_years_is_accepted_both_ways():
    """PPAC's HPCL total has HMEL in it for 2023-24 and not for 2026-27."""
    then, now = numbers(crude(year=2023)), numbers(crude())
    assert then["HPCL-TOTAL", date(2023, 4, 1)] == 837 + 845 + 1073
    assert now["HPCL-TOTAL", date(2026, 11, 1)] == 802 + 1345 + 1


def test_headings_and_notes_are_not_data():
    names = {c.name for c in crude().counts}
    assert not [n for n in names if "Corporation" in n or "Note" in n or "Source" in n]
    assert "IOCL-DIGBOI,ASSAM" in names


def test_the_same_name_in_two_parts_of_a_table_is_kept_apart():
    trade = numbers(read_reply("trade_quantity", 2026, reply("trade_quantity"), TODAY))
    april = date(2026, 4, 1)
    assert (trade["Import: LPG", april], trade["Export: LPG", april], trade["NET IMPORT", april]) == (678, 35, 16680)
    gas = numbers(read_reply("gas_produced", 2026, reply("gas_produced"), TODAY))
    assert (gas["Gross production: Assam", april], gas["Net production: Assam", april]) == (287, 274)


def test_decimals_are_exact():
    price = read_reply("crude_price", 2026, reply("crude_price"), TODAY)
    assert numbers(price)["Indian basket", date(2026, 4, 1)] == Decimal("114.48")


def test_a_reply_says_when_ppac_changed_it_and_whether_it_is_provisional():
    assert (crude().modified, crude().status) == (date(2026, 12, 15), "provisional")
    assert read_reply("crude_price", 2026, reply("crude_price"), TODAY).status is None


def test_a_new_name_stops_the_table():
    def rename(rows):
        row(rows, "BPCL-KOCHI")["title"] = "BPCL-COCHIN"

    with pytest.raises(PpacError, match="new names: BPCL-COCHIN; missing: BPCL-KOCHI, KERALA"):
        crude(edited("crude_processed", rename))


def test_a_name_that_only_some_years_have_may_be_missing():
    def drop(rows):
        rows.remove(row(rows, "HRRL"))
        for month in ("june", "july", "august", "september", "october", "november"):
            row(rows, "GRAND TOTAL")[month] = ""

    with pytest.raises(PpacError, match="do not add up"):  # the name is fine, the emptied total is not
        crude(edited("crude_processed", drop))


def test_a_repeated_name_stops_the_table():
    with pytest.raises(PpacError, match="BPCL-BINA is there twice"):
        crude(edited("crude_processed", lambda rows: rows.append(dict(row(rows, "BPCL-BINA")))))


def test_parts_that_do_not_add_up_stop_the_table():
    def change(rows):
        row(rows, "BPCL-KOCHI")["november"] = 1624

    with pytest.raises(PpacError, match="BPCL-TOTAL for 2026-11 is 3220, but its parts do not add up: 3320"):
        crude(edited("crude_processed", change))


def test_a_difference_from_rounding_is_fine():
    def change(rows):
        row(rows, "BPCL-KOCHI")["november"] = 1525

    assert numbers(crude(edited("crude_processed", change)))["BPCL-KOCHI, KERALA", date(2026, 11, 1)] == 1525


def test_a_cell_that_is_not_a_number_stops_the_table():
    def change(rows):
        row(rows, "BPCL-KOCHI")["november"] = "N.A."

    with pytest.raises(PpacError, match="'N.A.' is not a number"):
        crude(edited("crude_processed", change))


def test_numbers_for_months_to_come_mean_it_is_another_year():
    with pytest.raises(PpacError, match="has numbers for 2027-01, which has not started"):
        crude(reply("crude_processed", 2023))


def test_a_price_row_of_another_year_is_refused():
    with pytest.raises(PpacError, match="new names: 2026-27; missing: 2025-26"):
        read_reply("crude_price", 2025, reply("crude_price"), TODAY)


@pytest.mark.parametrize("content", [b"<html>busy</html>", b"[]", b'{"result": "x"}', b'{"result": [{"a": 1}]}', b"\xff"])
def test_something_that_is_not_a_table_is_refused(content):
    with pytest.raises(PpacError, match="not a table"):
        crude(content)


def test_an_empty_table_is_normal_only_at_the_start_of_its_year():
    empty = b'{"result":[],"token":"x"}'
    assert read_reply("crude_processed", 2027, empty, date(2027, 5, 2)).counts == []
    for today in (date(2027, 8, 1), date(2028, 5, 2)):
        with pytest.raises(PpacError, match="empty"):
            read_reply("crude_processed", 2027, empty, today)


# Files


def file(name):
    return next(SAVED.glob(f"{name}.xls*")).read_bytes()


def workbook(name, change):
    """The real file with its first sheet changed by a test."""
    book = openpyxl.load_workbook(io.BytesIO(file(name)))
    change(book.worksheets[0])
    out = io.BytesIO()
    book.save(out)
    return out.getvalue()


def test_lng_has_four_units_for_each_month():
    reading = read_file("lng_imports", file("lng_imports"), TODAY)
    april = {c.unit: c.value for c in reading.counts if c.period_start == date(2026, 4, 1)}
    assert april == {
        "million tonnes": Decimal("1.860820883"), "million standard cubic metres": Decimal("2465.587669975"),
        "million US dollars": Decimal("1189.07706"), "crore rupees": Decimal("11123.8396954"),
    }
    assert {c.name for c in reading.counts} == {"LNG imports"}
    assert (reading.modified, reading.status) == (date(2026, 11, 27), "provisional")
    assert max(c.period_start for c in reading.counts) == date(2026, 10, 1)


def test_the_past_lng_file_gives_each_years_months():
    reading = read_file("lng_imports_past", file("lng_imports_past"), TODAY)
    tonnes = {c.period_start: c.value for c in reading.counts if c.unit == "million tonnes"}
    assert tonnes[date(2011, 4, 1)] == Decimal("0.842367")
    assert tonnes[date(2026, 3, 1)] == Decimal("1.633956819")
    assert len(tonnes) == 36


def test_a_blank_row_left_over_in_the_lng_file_is_not_a_second_one():
    """PPAC's sheet for 2024-25 ends with an empty copy of the rupee row."""
    reading = read_file("lng_imports_past", file("lng_imports_past"), TODAY)
    rupees = [c for c in reading.counts if c.unit == "crore rupees" and c.period_start == date(2024, 4, 1)]
    assert [c.value for c in rupees] == [Decimal("8173.1013311")]


def test_a_second_lng_row_with_numbers_is_refused():
    def change(sheet):
        sheet["A14"], sheet["B14"] = "Total LNG Imports (Long Term, Spot) in Rs Crore", 5

    with pytest.raises(PpacError, match="twice"):
        read_file("lng_imports", workbook("lng_imports", change), TODAY)


def test_gas_use_leaves_out_months_that_have_only_empty_totals():
    """PPAC's Total row shows 0 for months to come, because it is a formula."""
    reading = read_file("gas_use", file("gas_use"), TODAY)
    assert max(c.period_start for c in reading.counts) == date(2026, 10, 1)
    values = numbers(reading)
    assert values["Power: Domestic", date(2026, 4, 1)] == Decimal("460.7610619200")
    assert values["Agriculture(Tea Plantation): RLNG", date(2026, 4, 1)] == 0
    assert values["Total: Total", date(2026, 4, 1)] == Decimal("5111.6142057926")


def test_outlets_are_counts_on_the_first_of_april():
    reading = read_file("fuel_outlets", file("fuel_outlets"), TODAY)
    values = numbers(reading)
    assert values["ALL INDIA TOTAL", date(2026, 4, 1)] == 103023
    assert values["Region total: NORTH", date(2012, 4, 1)] == 14971
    assert ("LADAKH", date(2012, 4, 1)) not in values
    assert type(values["DELHI", date(2026, 4, 1)]) is int


def test_capacity_is_by_refinery():
    values = numbers(read_file("refinery_capacity", file("refinery_capacity"), TODAY))
    assert values["IOC, Digboi", date(2026, 4, 1)] == 650
    assert values["CPCL, Cauvery Basin", date(2026, 4, 1)] == 0
    assert values["ALL INDIA TOTAL", date(2026, 4, 1)] == 267116


@pytest.mark.parametrize("name", FILES)
def test_a_file_without_its_table_is_refused(name):
    book = openpyxl.Workbook()
    book.active["A1"] = "Page under construction"
    out = io.BytesIO()
    book.save(out)
    with pytest.raises(PpacError):
        read_file(name, out.getvalue(), TODAY)


@pytest.mark.parametrize("content", [b"<html>", b"PK broken", b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1 broken"])
def test_something_that_is_not_a_workbook_is_refused(content):
    with pytest.raises(PpacError, match="not an Excel file"):
        read_file("gas_use", content, TODAY)


def test_a_state_that_is_new_stops_the_outlets():
    def rename(sheet):
        sheet["C6"] = "IOC, Dibrugarh"

    with pytest.raises(PpacError, match="new names: IOC, Dibrugarh; missing: IOC, Digboi"):
        read_file("refinery_capacity", workbook("refinery_capacity", rename), TODAY)


def test_a_capacity_that_does_not_add_up_is_refused():
    def change(sheet):
        sheet["E6"] = 6500

    with pytest.raises(PpacError, match="do not add up"):
        read_file("refinery_capacity", workbook("refinery_capacity", change), TODAY)


def test_a_new_lng_unit_is_refused():
    def change(sheet):
        sheet["A10"] = "Total LNG Imports (Long Term, Spot) in TBtu"

    with pytest.raises(PpacError, match="TBtu"):
        read_file("lng_imports", workbook("lng_imports", change), TODAY)


PAGE = ('<a href="https://ppac.gov.in/uploads/page-images/1781164918_NG-H_LNG_Import.xlsx">old</a>'
        '<a href="https://ppac.gov.in/uploads/page-images/1796111519_2_NG-C-LNG-Import.xls">new</a>')


def test_the_current_link_is_found_on_the_page():
    base = "https://ppac.gov.in/uploads/page-images/"
    assert find_link("lng_imports", PAGE) == base + "1796111519_2_NG-C-LNG-Import.xls"
    assert find_link("lng_imports_past", PAGE) == base + "1781164918_NG-H_LNG_Import.xlsx"


@pytest.mark.parametrize("page", ["", PAGE.replace("ppac.gov.in", "elsewhere.example"),
                                  PAGE + PAGE.replace("1796111519", "1796111520")])
def test_no_link_or_two_or_one_to_another_site_is_refused(page):
    with pytest.raises(PpacError, match="one link"):
        find_link("lng_imports", page)


# Who and what a row is


@pytest.mark.parametrize(("table", "name", "company"), [
    ("crude_processed", "BPCL-KOCHI, KERALA", "BPCL"),
    ("crude_processed", "BORL-BINA", "BPCL"),
    ("crude_processed", "RIL,JAMNAGAR,GUJARAT", "RIL"),
    ("crude_processed", "MRPL-MANGALORE,KARNATAKA", "MRPL"),
    ("crude_processed", "HRRL, PACHPADRA, RAJASTHAN", "HRRL"),
    ("crude_processed", "HMEL-GGSR, BATHINDA, PUNJAB", "HMEL"),
    ("crude_processed", "NRL-NUMALIGARH, ASSAM", "NRL"),
    ("crude_processed", "ONGC TOTAL", None),
    ("refinery_capacity", "BPC, Bina", "BPCL"),
    ("refinery_capacity", "RPL (SEZ), Jamnagar", "RIL"),
    ("refinery_capacity", "CPCL,Manali", "CPCL"),
    ("crude_produced", "OIL (Nomination)", "OIL"),
    ("crude_produced", "Nomination Blocks-ONGC", "ONGC"),
    ("crude_produced", "PSC/RSC Regime", None),
    ("fuel_use", "LPG", None),
])
def test_the_company_of_a_row(table, name, company):
    assert company_of(table, name) == company


@pytest.mark.parametrize(("name", "total"), [
    ("IOCL TOTAL", True), ("Import: PRODUCT IMPORT", True), ("NET IMPORT", True), ("Region total: NORTH", True),
    ("Power: Total", True), ("REFINERIES", True), ("Power: RLNG", False), ("BPCL-BINA", False), ("Import: LPG", False),
])
def test_totals_are_marked_so_nobody_adds_them_twice(name, total):
    assert is_total(name) is total


@pytest.mark.parametrize(("name", "row_name"), [
    ("crude_processed", "HPCL & JV-TOTAL"), ("crude_produced", "Nomination Blocks-ONGC")])
def test_the_names_ppac_used_only_for_2024_25_are_known(name, row_name):
    reading = read_reply(name, 2024, reply(name, 2024), TODAY)
    assert len({c.period_start for c in reading.counts}) == 12
    assert row_name in {c.name for c in reading.counts}


def test_a_table_without_any_total_for_a_company_is_refused():
    """HPCL's total has two names, and one of them has to be there."""
    def drop(rows):
        rows.remove(row(rows, "HPCL-TOTAL"))

    with pytest.raises(PpacError, match="HPCL"):
        crude(edited("crude_processed", drop))
