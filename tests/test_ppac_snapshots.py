"""Reading PPAC's old monthly Snapshot reports, on tables saved from three real ones."""

import json
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path

import pytest

from openbb_vahan.client import IST
from openbb_vahan.ppac_snapshots import _column, describe, file_dates, links, read_pages, read_snapshot
from openbb_vahan.ppac_tables import PpacError

SAVED = Path(__file__).resolve().parent / "ppac"
LINK = "https://ppac.gov.in/download.php?file=rep_studies/"
TONNES, PRINTED = "thousand tonnes", "million tonnes (as printed)"
GAS = "million standard cubic metres"


def pages(month):
    return json.loads((SAVED / f"snapshot_{month}.json").read_text(encoding="utf-8"))


def read(content):
    """What the reader found: {(dataset: item, unit, frequency, period): value}, the report's month and its complaints."""
    counts, month, _, review = read_pages(content)
    numbers = {(c.name, c.unit, c.frequency, c.period_start): c.value for c in counts}
    assert len(numbers) == len(counts)
    return numbers, month, review


def cell(tables, title, name):
    """Where a value row is, for a test to change it."""
    at = next(i for i, table in enumerate(tables) for row in table if title in str(row[0]))
    return next(row for row in tables[at] if name in [str(c) for c in row[:2]])


def only(month, title):
    """The page of a report that has this table."""
    return [next(page for page in pages(month) if any(title in str(row[0]) for table in page for row in table))]


def test_a_report_of_2026():
    numbers, month, review = read(pages("2026-07"))
    july, last = date(2026, 7, 1), date(2025, 7, 1)
    assert (month, review) == (july, [])
    assert numbers["fuel_use: TOTAL", TONNES, "M", july] == 19917
    assert numbers["fuel_use: Petroleum coke", TONNES, "M", july] == 1658
    assert numbers["fuel_use: LPG", TONNES, "M", last] == 2810
    assert numbers["fuel_use: HSD", PRINTED, "M", july] == Decimal("8.1")
    assert numbers["fuel_produced: HSD", PRINTED, "A", date(2025, 4, 1)] == Decimal("120.8")
    assert numbers["crude_processed: BPCL-KOCHI, KERALA", PRINTED, "M", july] == Decimal("1.5")
    assert numbers["crude_processed: HRRL, PACHPADRA, RAJASTHAN", PRINTED, "M", july] == Decimal("0.1")
    assert numbers["crude_processed: GRAND TOTAL", PRINTED, "A", date(2023, 4, 1)] == Decimal("261.5")
    assert numbers["crude_produced: OALP", PRINTED, "M", july] == Decimal("0.001")
    assert numbers["gas_produced: Gross production: Total (A+B), incl. CBM", GAS, "M", july] == 2864
    assert numbers["lng_imports: LNG imports", f"{GAS} (as printed)", "M", july] == 2915
    assert numbers["lpg_use: Direct Private Imports", TONNES, "M", july] == Decimal("12.4")
    assert numbers["lpg_use: Total", TONNES, "A", date(2024, 4, 1)] == Decimal("31328.3")


def test_a_report_of_2016_with_other_words():
    numbers, month, review = read(pages("2016-10"))
    october = date(2016, 10, 1)
    assert (month, review) == (october, [])
    assert numbers["crude_processed: IOCL-KOYALI, GUJARAT", PRINTED, "M", october] == Decimal("1.1")
    assert numbers["crude_processed: IOCL-BARAUNI,BIHAR", PRINTED, "A", date(2015, 4, 1)] == Decimal("6.5")
    assert numbers["fuel_use: LPG", PRINTED, "M", october] == Decimal("1.9")
    assert numbers["lpg_use: LPG-Packed Domestic", TONNES, "M", october] == Decimal("1619.1")
    assert numbers["gas_produced: Gross production: Total (A+B), incl. CBM", GAS, "A", date(2014, 4, 1)] == 33657
    # "April-March 2016" does not say which April, so that column is left out.
    assert not any(name.startswith("fuel_use") and frequency == "A" for name, _, frequency, _ in numbers)


@pytest.mark.parametrize(("header", "period"), [
    ("october2016-17(actual)", ("M", date(2016, 10, 1))), ("jan2022-23(p)", ("M", date(2023, 1, 1))),
    ("crudeoilprocessingapril(p)2016", ("M", date(2016, 4, 1))), ("nov'23(p)cons", ("M", date(2023, 11, 1))),
    ("2016-2017(p)", ("A", date(2016, 4, 1))), ("april2016-march2017(p)prodn", ("A", date(2016, 4, 1))),
    ("april-march2022-23(p)", ("A", date(2022, 4, 1))), ("april-march2016", None), ("april-july2026-27(p)", None),
    ("april-march2022-23(target)", None), ("july2026-27(target)*", None), ("2016", None), ("2016-18", None),
    ("july2016-18", None), ("details", None), ("july%shareofjul-26", None), ("april2015-march2017", None),
])
def test_what_a_heading_says(header, period):
    column = _column(header)
    assert (column and column[0]) == period


def test_targets_growth_capacity_and_part_years_are_not_figures():
    numbers, *_ = read(pages("2026-07"))
    kochi = {(frequency, period): value for (name, _, frequency, period), value in numbers.items() if "KOCHI" in name}
    assert kochi == {("A", date(2024, 4, 1)): Decimal("17.2"), ("A", date(2025, 4, 1)): Decimal("17.6"),
                     ("M", date(2025, 7, 1)): Decimal("1.6"), ("M", date(2026, 7, 1)): Decimal("1.5")}


def test_a_row_that_meant_something_else_has_another_name():
    """PPAC counted petroleum coke in Others, and joint ventures in two totals, so later figures are not changes of these."""
    old, now = (read(pages(month))[0] for month in ("2016-10", "2026-07"))
    october, july = date(2016, 10, 1), date(2026, 7, 1)
    assert old["fuel_use: Others, with petroleum coke", PRINTED, "M", october] == Decimal("2.4")
    assert old["crude_processed: BPCL & NRL-TOTAL", PRINTED, "M", october] == Decimal("3.0")
    assert old["crude_processed: HPCL & JV-TOTAL", PRINTED, "A", date(2015, 4, 1)] == Decimal("27.9")
    assert old["crude_produced: ONGC, before July 2017", PRINTED, "M", date(2015, 10, 1)] == Decimal("1.6")
    assert now["fuel_use: Others", PRINTED, "M", july] == Decimal("0.8")
    assert now["crude_processed: BPCL-TOTAL", PRINTED, "M", july] == Decimal("3.6")
    assert now["crude_processed: HPCL-TOTAL", PRINTED, "M", july] == Decimal("2.1")
    assert not {name for name, *_ in old} & {"fuel_use: Others", "crude_processed: BPCL-TOTAL", "crude_processed: HPCL-TOTAL",
                                             "crude_produced: ONGC", "crude_produced: Condensate"}


@pytest.mark.parametrize(("ongc", "total", "name"), [("18.5", "33.1", "ONGC, before July 2017"), ("21.1", "35.7", "ONGC")])
def test_the_figures_show_whether_the_condensate_had_moved(ongc, total, name):
    """In May or June 2017, PPAC put ONGC's condensate in its crude oil, for past years too."""
    table = [["3. Indigenous crude oil production (Million Metric Tonne)", None, None], ["Details", "2015-16", "June 2017"],
             ["ONGC", ongc, "1.8"], ["Oil India Limited (OIL)", "3.2", "0.3"],
             ["Private / Joint Ventures (JVs)", "11.4", "0.8"], ["Total Crude Oil", total, "2.9"]]
    numbers, *_ = read([[table]])
    assert f"crude_produced: {name}" in {item for item, *_ in numbers}


def test_rounding_in_one_column_does_not_rename_a_total():
    """In July 0.9 + 0.9 + 0.9 is given as 2.9, which is nearer to the sum with Numaligarh. The year shows it is not in."""
    table = [["8. Refineries: Installed capacity and crude oil processing (MMTPA / MMT)", None, None, None],
             ["Sl. no.", "Refinery", "2025-26", "July 2026"], ["12", "Mumbai (1955)", "15.0", "0.9"],
             ["13", "Kochi (1966)", "17.0", "0.9"], ["14", "Bina (2011)", "7.0", "0.9"],
             ["", "BPCL-TOTAL", "39.0", "2.9"], ["15", "Numaligarh (1999)", "3.0", "0.2"]]
    numbers, *_ = read([[table]])
    assert "crude_processed: BPCL-TOTAL" in {name for name, *_ in numbers}


def test_crude_by_kind_of_field_must_add_up():
    [page] = only("2026-07", "Indigenous crude oil production")
    cell(page, "Indigenous crude oil production", "NELP")[2] = "9.54"
    with pytest.raises(PpacError, match="do not add up"):
        read([page])


def test_a_month_alone_on_its_line_is_still_a_heading():
    """April has no figures for the year so far, so nothing stands next to it."""
    table = [["8. Refineries: Installed capacity and crude oil processing (MMTPA / MMT)", None, None, None, None],
             ["Company", "Refinery", "Installed capacity", "2016-17(P)", "Crude oil processing"],
             [None, None, None, None, "April(P)"], [None, None, None, None, "2017"],
             ["IOCL", "Haldia (1975)", "7.5", "7.7", "0.7"]]
    numbers, month, _ = read([[table]])
    assert month == date(2017, 4, 1)
    assert set(numbers.values()) == {Decimal("7.7"), Decimal("0.7")}


def test_a_page_headed_with_another_month_needs_review():
    """The report for October 2022 has its second page of refineries headed September."""
    numbers, month, [problem] = read(pages("2022-10"))
    assert month == date(2022, 10, 1)
    assert "crude processed" in problem
    assert "2022-09" in problem
    assert numbers["crude_processed: BPCL-TOTAL", PRINTED, "A", date(2020, 4, 1)]
    assert not any("MRPL" in name for name, *_ in numbers)


def test_a_provisional_mark_that_slipped_into_a_number_is_not_part_of_it():
    numbers, *_ = read(pages("2022-10"))
    assert numbers["crude_produced: ONGC", PRINTED, "M", date(2021, 10, 1)] == Decimal("1.6")


def test_a_blank_is_not_a_zero():
    numbers, *_ = read(pages("2026-07"))
    assert ("crude_processed: HRRL, PACHPADRA, RAJASTHAN", PRINTED, "A", date(2024, 4, 1)) not in numbers
    assert numbers["crude_processed: CPCL-NARIMANAM,TAMILNADU", PRINTED, "M", date(2026, 7, 1)] == 0


def test_a_total_that_its_parts_do_not_make_needs_review():
    [page] = only("2026-07", "CONSUMPTION REPORT")
    cell(page, "CONSUMPTION REPORT", "HSD")[2] = "9093"
    with pytest.raises(PpacError, match="do not add up"):
        read([page])


def test_an_unknown_row_needs_review():
    [page] = only("2026-07", "CONSUMPTION REPORT")
    cell(page, "CONSUMPTION REPORT", "HSD")[0] = "Hydrogen"
    with pytest.raises(PpacError, match="unknown row: hydrogen"):
        read([page])


@pytest.mark.parametrize("wrong", ["2349 11.8", "2,34", "n/a", None])
def test_a_cell_that_is_not_a_number_needs_review(wrong):
    [page] = only("2026-07", "CONSUMPTION REPORT")
    cell(page, "CONSUMPTION REPORT", "LPG")[2] = wrong
    with pytest.raises(PpacError, match="lpg for 2026-07: (.* is not a number|no cell)"):
        read([page])


def test_one_bad_table_does_not_cost_the_others():
    tables = pages("2026-07")
    page = next(p for p in tables if any("CONSUMPTION REPORT" in str(row[0]) for t in p for row in t))
    cell(page, "CONSUMPTION REPORT", "HSD")[2] = "9093"
    numbers, _, [problem] = read(tables)
    assert "fuel used, exact" in problem
    assert not any(name.startswith("fuel_use") and unit == TONNES for name, unit, *_ in numbers)
    assert numbers["fuel_use: HSD", PRINTED, "M", date(2026, 7, 1)] == Decimal("8.1")


def test_a_report_with_none_of_the_tables_is_refused():
    with pytest.raises(PpacError, match="none of its tables"):
        read_pages([[[["Something else", "1"]]]])


# The file


NAME = "1670301973_201611191042427662597SnapshotofIhdia'sOil&Gasdata_October2016.pdf"


def test_a_real_page_is_read_from_the_file():
    reading = read_snapshot(NAME, (SAVED / "snapshot_page.pdf").read_bytes())
    assert reading.recovered.report == date(2016, 10, 1)
    assert reading.recovered.uploaded_at == datetime(2022, 12, 6, 10, 16, 13, tzinfo=IST)
    assert reading.recovered.older_date == date(2016, 11, 19)
    assert {(c.name, c.frequency, c.period_start): c.value for c in reading.counts}[
        "crude_processed: IOCL-HALDIA, WEST BENGAL", "A", date(2014, 4, 1)] == Decimal("7.7")


def test_a_file_that_is_not_a_pdf_is_refused():
    with pytest.raises(PpacError, match="not a PDF"):
        read_snapshot(NAME, b"<html>moved</html>")


def test_a_file_dated_before_the_month_it_is_about_is_refused():
    with pytest.raises(PpacError, match="before"):
        read_snapshot("1470301973_October2016.pdf", (SAVED / "snapshot_page.pdf").read_bytes())


@pytest.mark.parametrize(("name", "uploaded", "older"), [
    ("1789642325_Snapshot_of_India_Oil_and_Gas_Data_July_26_V2.pdf", date(2026, 9, 17), None),
    ("1787060700_1786353946_Snapshot_of_India_Oil_and_Gas-June.pdf", date(2026, 8, 18), date(2026, 8, 10)),
    ("1670474978_202204220153070371202SnapshotofIndiasOilandGasdataMarch2022upload.pdf", date(2022, 12, 8), date(2022, 4, 22)),
    ("1670303712_2016122010041340517911SnapshotofIndia'sOilandGasdata_November2016(1).pdf", date(2022, 12, 6), date(2016, 12, 20)),
])
def test_the_dates_in_a_file_name(name, uploaded, older):
    first, second = file_dates(name)
    assert (first.date(), second) == (uploaded, older)


def test_the_archive_page_gives_the_snapshots_only():
    def row(name, title):
        return f'<tr><td><h3><a href="{LINK}{name}" target="_blank">{title}</a></h3></td><td>1 Jan 2026</td></tr>'

    page = "".join([
        row("1797924560_Final_Oct_2026.pdf", "Monthly Ready Reckoner - October, 2026"),
        row("1734093646_Nov-2024.pdf", "भारत के तेल और गैस डेटा का स्नैपशॉट, नवंबर 2024"),
        row("1670474978_March2022.pdf", "Snapshot of India&#039;s Oil and Gas data, March 2022"),
        row("1670474978_March2022.pdf", "Snapshot of India&#039;s Oil and Gas data, March 2022"),
        row("1753597096_States.pdf", "Oil & Gas Snapshot of States"),
        row("1784899305_RR.pdf", "India&#039;s Oil & Gas Ready Reckoner"),
        row("1670474878_Gas.pdf", "Monthly Report on Natural Gas, February 2022"),
        row("Snapshot_without_a_date.pdf", "Snapshot of India&#039;s Oil and Gas Data, May 2024"),
    ])
    assert links(page) == {1797924560: "rep_studies/1797924560_Final_Oct_2026.pdf",
                           1734093646: "rep_studies/1734093646_Nov-2024.pdf",
                           1670474978: "rep_studies/1670474978_March2022.pdf"}


def test_a_page_without_snapshots_has_changed():
    with pytest.raises(PpacError, match="no Snapshot"):
        links("<html></html>")


# What the rows are


def test_a_row_is_described_as_the_same_thing_as_on_the_site():
    refinery = describe("crude_processed: BPCL-BINA")
    assert (refinery.dataset, refinery.name, refinery.company, refinery.is_total) == (
        "crude_processed", "BPCL-BINA", "BPCL", False)
    assert describe("crude_processed: GRAND TOTAL").is_total
    assert describe("lpg_use: Sub-Total (PSU Sales)").is_total

