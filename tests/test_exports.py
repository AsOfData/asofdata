"""JSON and Excel made from the archive: every version of every number, and when we first saw it."""

import io
import json
from dataclasses import replace
from datetime import date, datetime
from decimal import Decimal

import openpyxl
import pytest

from archive_maker import FLIGHTS
from fake_hub import FakeHub
from openbb_vahan import collector, hf_upload, notify
from openbb_vahan.archive import ArchiveError
from openbb_vahan.client import IST
from openbb_vahan.collector import collect, main
from openbb_vahan.exports import export
from openbb_vahan.feed import Count, Item, Measure, Reading, Recovered
from openbb_vahan.feeds import FEEDS
from openbb_vahan.hf_upload import UploadError, upload
from openbb_vahan.ppac_feed import PPAC
from openbb_vahan.record_index import update

NOVEMBER = date(2026, 11, 1)
DATASET = "someone/archive"


def describe(table, name):
    return Item(table.removesuffix("_past"), name.replace("OLD NAME", "BIG AIR"), "BIG", name == "TOTAL")


BOATS = replace(
    FLIGHTS, id="boats", name="Boats", decimals=True, describe=describe, tables=lambda now: [("sailed", 2026)],
    printed_to={"tens of boats": Decimal("0.1")},
    measures={"sailed": Measure("boats sailed", "boats", url="https://boats.example/sailed"),
              "berths": Measure("berths", "berths", additive=False, frequency="D")})


@pytest.fixture
def day(monkeypatch, tmp_path):
    """Collect one table on a day of December 2026 and make the files. Returns what changed."""

    def on(number, *counts, table=("sailed", 2026), content=None, make=True, fails=None, hour=20, minute=0,
           printed=False, feed=BOATS, **said):
        if printed:
            counts = [replace(count, unit="tens of boats") for count in counts]
        when = datetime(2026, 12, number, hour, minute, tzinfo=IST)

        def fetch(dimension, year, keep):
            keep(content or repr((counts, said)).encode())
            if fails:
                raise RuntimeError(fails)
            return Reading(list(counts), **said)

        class Clock(datetime):
            @classmethod
            def now(cls, tz=None):
                return when

        with monkeypatch.context() as patch:
            patch.setattr(collector, "datetime", Clock)
            collect(tmp_path, replace(feed, fetch=fetch), [table], attempts=1)
        update(tmp_path)
        return export(tmp_path, feed) if make else None

    return on


def entries(root, dataset="sailed"):
    return [entry for path in sorted((root / "exports" / "boats" / dataset).glob("*.json"))
            for entry in json.loads(path.read_text(encoding="utf-8"))]


def sheet(root, name):
    """A sheet's rows, each as {heading: cell}."""
    book = openpyxl.load_workbook(root / "exports" / "boats" / "boats.xlsx")
    head, *rows = book[name].iter_rows(values_only=True)
    return [dict(zip(head, row, strict=True)) for row in rows]


def test_an_entry_says_what_where_and_when(day, tmp_path):
    day(20, Count("BIG AIR", NOVEMBER, 1524), modified=date(2026, 12, 15), status="provisional")
    [entry] = entries(tmp_path)
    fingerprint = entry.pop("raw_sha256")
    assert (tmp_path / "raw" / fingerprint[:2] / fingerprint).is_file()
    assert entry == {
        "source": "Boats", "dataset": "sailed", "company": "BIG", "item": "BIG AIR", "source_item": "BIG AIR",
        "is_total": False, "period_type": "month", "period": "2026-11", "financial_year": "2026-27", "value": 1524,
        "unit": "boats", "status": "provisional", "first_seen_at": "2026-12-20T20:00:00+05:30",
        "known_at": "2026-12-20T20:00:00+05:30", "source_report": None, "older_date_in_file_name": None,
        "source_modified": "2026-12-15", "known_on_basis": "our download", "version": 1, "previous_value": None,
        "difference": None, "only_digits_differ": None, "source_url": "https://boats.example/sailed",
    }


def test_the_same_number_again_adds_nothing(day, tmp_path):
    day(20, Count("BIG AIR", NOVEMBER, 5))
    before = (tmp_path / "exports" / "boats" / "sailed" / "2026-27.json").read_bytes()
    summary = day(20, Count("BIG AIR", NOVEMBER, 5), hour=21, content=b"another reply with the same number")
    assert (tmp_path / "exports" / "boats" / "sailed" / "2026-27.json").read_bytes() == before
    assert (summary.new, summary.changes) == (0, [])


def test_a_changed_number_keeps_both_with_their_dates(day, tmp_path):
    day(20, Count("BIG AIR", NOVEMBER, Decimal("1.37")))
    summary = day(21, Count("BIG AIR", NOVEMBER, Decimal("1.4")))
    old, new = entries(tmp_path)
    assert (old["version"], old["value"], old["first_seen_at"][:10]) == (1, 1.37, "2026-12-20")
    assert (new["version"], new["value"], new["first_seen_at"][:10]) == (2, 1.4, "2026-12-21")
    assert (new["previous_value"], new["difference"]) == (1.37, 0.03)
    assert summary.new == 0
    assert summary.changes == ["BIG AIR, sailed, 2026-11: 1.37 to 1.4 boats"]


def test_a_number_that_goes_back_is_a_third_version(day, tmp_path):
    for number, value in ((20, 5), (21, 6), (22, 5)):
        day(number, Count("BIG AIR", NOVEMBER, value))
    assert [(e["version"], e["value"]) for e in entries(tmp_path)] == [(1, 5), (2, 6), (3, 5)]


def test_a_number_the_source_takes_back_is_recorded_as_blank_not_zero(day, tmp_path):
    october = Count("BIG AIR", date(2026, 10, 1), 4)
    day(20, october, Count("BIG AIR", NOVEMBER, 5))
    day(21, october)
    blank = entries(tmp_path)[-1]
    assert (blank["period"], blank["value"], blank["previous_value"], blank["difference"]) == ("2026-11", None, 5, None)


def test_an_empty_table_takes_nothing_back(day, tmp_path):
    day(20, Count("BIG AIR", NOVEMBER, 5))
    day(21)
    assert [e["value"] for e in entries(tmp_path)] == [5]


def test_a_file_that_moves_on_to_a_new_year_takes_nothing_back(day, tmp_path):
    day(20, Count("BIG AIR", date(2026, 3, 1), 5))
    day(21, Count("BIG AIR", date(2026, 4, 1), 6))
    assert [(e["financial_year"], e["value"]) for e in entries(tmp_path)] == [("2025-26", 5), ("2026-27", 6)]


def test_a_failed_table_changes_nothing(day, tmp_path):
    day(20, Count("BIG AIR", NOVEMBER, 5))
    day(21, Count("BIG AIR", NOVEMBER, 9), fails="layout changed")
    assert [e["value"] for e in entries(tmp_path)] == [5]


def test_an_item_that_was_renamed_is_one_item(day, tmp_path):
    day(20, Count("OLD NAME", NOVEMBER, 5))
    day(21, Count("BIG AIR", NOVEMBER, 6))
    assert [(e["item"], e["source_item"], e["version"]) for e in entries(tmp_path)] == [
        ("BIG AIR", "OLD NAME", 1), ("BIG AIR", "BIG AIR", 2)]


def test_two_tables_can_fill_one_dataset(day, tmp_path):
    day(20, Count("BIG AIR", NOVEMBER, 5))
    day(20, Count("BIG AIR", date(2025, 11, 1), 4), table=("sailed_past", 2026), hour=21)
    assert [(e["financial_year"], e["value"]) for e in entries(tmp_path)] == [("2025-26", 4), ("2026-27", 5)]


def test_the_same_item_in_two_units_is_two_numbers(day, tmp_path):
    day(20, Count("BIG AIR", NOVEMBER, 5, unit="tonnes"), Count("BIG AIR", NOVEMBER, 9, unit="rupees"))
    assert [(e["unit"], e["value"], e["version"]) for e in entries(tmp_path)] == [("rupees", 9, 1), ("tonnes", 5, 1)]


def test_a_dated_number_has_its_whole_date(day, tmp_path):
    day(20, Count("BIG AIR", date(2026, 4, 1), 5), table=("berths", 2026))
    [entry] = entries(tmp_path, "berths")
    assert (entry["period_type"], entry["period"], entry["financial_year"]) == ("date", "2026-04-01", "2026-27")


def test_a_table_missing_from_this_pc_leaves_the_files_alone(day, tmp_path):
    """Files made without it would lose old values."""
    day(20, Count("BIG AIR", NOVEMBER, 5))
    before = (tmp_path / "exports" / "boats" / "sailed" / "2026-27.json").read_bytes()
    day(21, Count("BIG AIR", NOVEMBER, 6), make=False)
    next(tmp_path.glob("table/**/boats-20261220*.parquet")).unlink()
    with pytest.raises(ArchiveError, match="missing"):
        export(tmp_path, BOATS)
    assert (tmp_path / "exports" / "boats" / "sailed" / "2026-27.json").read_bytes() == before


# History recovered from old reports


def report(month, uploaded, older=None):
    """An old report about a month of 2026, whose file name says when it was put up."""
    return Recovered(datetime(2026, *uploaded, tzinfo=IST), date(2026, month, 1),
                     older and date(2026, *older))


def recovered(day, number, value, about, period=NOVEMBER, **more):
    return day(number, Count("BIG AIR", period, value, unit="boats"), table=("sailed_past", int(about.uploaded_at.timestamp())),
               recovered=about, **more)


def test_a_recovered_number_is_older_than_our_download_and_says_how_it_is_known(day, tmp_path):
    day(20, Count("BIG AIR", NOVEMBER, 6))
    recovered(day, 21, 5, report(11, (12, 10), older=(12, 5)))
    old, new = entries(tmp_path)
    assert (old["version"], old["value"], old["known_on_basis"]) == (1, 5, "from file name")
    assert (old["known_at"], old["first_seen_at"]) == ("2026-12-10T00:00:00+05:30", "2026-12-21T20:00:00+05:30")
    assert (old["source_report"], old["older_date_in_file_name"]) == ("2026-11", "2026-12-05")
    assert (new["version"], new["value"], new["previous_value"], new["difference"]) == (2, 6, 5, 1)
    assert (new["known_on_basis"], new["known_at"]) == ("our download", "2026-12-20T20:00:00+05:30")


def test_the_day_we_first_saw_a_number_does_not_move_when_an_old_report_has_it_too(day, tmp_path):
    day(20, Count("BIG AIR", NOVEMBER, 5))
    summary = recovered(day, 25, 5, report(11, (12, 10)))
    [entry] = entries(tmp_path)
    assert (entry["known_at"][:10], entry["first_seen_at"][:10]) == ("2026-12-10", "2026-12-20")
    assert summary.recovered == 1


def test_old_reports_are_in_the_order_of_their_months_not_of_their_uploads(day, tmp_path):
    """PPAC put March's report up again in October. Its numbers did not come back then."""
    january = date(2026, 1, 1)
    recovered(day, 20, 5, report(3, (10, 29)), january)
    recovered(day, 21, 7, report(4, (7, 17)), january)
    recovered(day, 22, 7, report(5, (7, 18)), january)
    day(23, Count("BIG AIR", january, 8))
    assert [(e["version"], e["value"], e["source_report"]) for e in entries(tmp_path)] == [
        (1, 5, "2026-03"), (2, 7, "2026-04"), (3, 8, None)]


def test_two_uploads_of_one_report_are_in_the_order_they_were_put_up(day, tmp_path):
    recovered(day, 20, 6, report(11, (12, 12)))
    recovered(day, 21, 5, report(11, (12, 10)))
    assert [e["value"] for e in entries(tmp_path)] == [5, 6]


def test_a_report_put_up_after_our_download_is_a_later_version(day, tmp_path):
    day(1, Count("BIG AIR", NOVEMBER, 6))
    recovered(day, 21, 5, report(11, (12, 10)))
    assert [(e["value"], e["known_on_basis"]) for e in entries(tmp_path)] == [(6, "our download"), (5, "from file name")]


def test_every_number_is_kept_with_the_decimals_it_was_printed_with(day, tmp_path):
    """Nothing is rounded or left out. A difference that is only fewer digits says so, and is no revision."""
    for number, month, value in ((20, 9, "0.28"), (21, 10, "0.3"), (22, 11, "0.4"), (23, 12, "0.41")):
        recovered(day, number, Decimal(value), report(month, (12, month)), period=date(2026, 9, 1), printed=True)
    assert [(e["value"], e["only_digits_differ"]) for e in entries(tmp_path)] == [
        (0.28, None), (0.3, True), (0.4, False), (0.41, True)]
    assert [(r["New value"], r["Only digits differ"]) for r in sheet(tmp_path, "Changes")] == [
        (0.3, "yes"), (0.4, "no"), (0.41, "yes")]


def test_a_small_change_with_as_many_digits_is_a_change(day, tmp_path):
    for number, month, value in ((20, 9, "0.28"), (21, 10, "0.31"), (22, 11, "8"), (23, 12, "8.3")):
        recovered(day, number, Decimal(value), report(month, (12, month)), period=date(2026, 9, 1), printed=True)
    assert [e["only_digits_differ"] for e in entries(tmp_path)] == [None, False, False, False]


def test_a_whole_number_printed_with_a_decimal_keeps_it(day, tmp_path):
    recovered(day, 20, Decimal("8.0"), report(11, (12, 10)), printed=True)
    text = (tmp_path / "exports" / "boats" / "sailed" / "2026-27.json").read_text()
    assert '"value": 8.0' in text
    book = openpyxl.load_workbook(tmp_path / "exports" / "boats" / "boats.xlsx")
    head, row = book["Latest values"].iter_rows()
    assert row[[c.value for c in head].index("Value")].number_format == "0.0#########"


def test_a_financial_year_is_one_number(day, tmp_path):
    day(20, Count("BIG AIR", date(2025, 4, 1), 60, frequency="A"), Count("BIG AIR", date(2025, 4, 1), 5))
    assert [(e["period_type"], e["period"], e["financial_year"], e["value"]) for e in entries(tmp_path)] == [
        ("month", "2025-04", "2025-26", 5), ("financial year", "2025-26", "2025-26", 60)]
    rows = sheet(tmp_path, "Latest values")
    assert [(r["Period type"], r["Period"], r["Value"]) for r in rows] == [
        ("month", datetime(2025, 4, 1), 5), ("financial year", datetime(2025, 4, 1), 60)]
    assert [r["Value"] for r in sheet(tmp_path, "PPAC monthly")] == [5]


def test_recovered_numbers_are_not_news(day, tmp_path):
    """They are old. The run log and the email say how many there are, and the runs before keep their lines."""
    day(20, Count("BIG AIR", NOVEMBER, 6))
    summary = recovered(day, 21, 5, report(11, (12, 10)), needs_review=["fuel use: no such table"])
    assert (summary.new, summary.changes, summary.recovered) == (0, [], 1)
    assert [(r["New values"], r["Changed values"], r["Recovered values"], r["Result"]) for r in sheet(tmp_path, "Run log")] == [
        (1, 0, 0, "1 new, 0 changed"), (0, 0, 1, "1 recovered")]


def test_the_sources_say_which_report_and_what_needs_review(day, tmp_path):
    recovered(day, 21, 5, report(11, (12, 10)), needs_review=["fuel use: no such table"])
    [row] = sheet(tmp_path, "Sources")
    assert (row["Financial year"], row["Report"], row["Date in file name (IST)"], row["Needs review"]) == (
        None, "2026-11", datetime(2026, 12, 10), "fuel use: no such table")


def test_the_sheets_show_when_a_recovered_number_was_known(day, tmp_path):
    recovered(day, 21, 5, report(11, (12, 10)))
    [row] = sheet(tmp_path, "Latest values")
    assert (row["Known on (IST)"], row["Date known from"], row["First seen (IST)"], row["Report"]) == (
        datetime(2026, 12, 10), "from file name", datetime(2026, 12, 21, 20), "2026-11")


# Filings of companies


def filed(day, number, value, quarter_end, on, scanned=False, table=None, start=date(2026, 7, 1), frequency="Q", **more):
    about = Recovered(datetime(2026, *on, 23, 59, 59, tzinfo=IST), date(2026, quarter_end, 1), basis="filing date")
    return day(number, Count("BIG AIR", start, value, unit="boats", frequency=frequency),
               table=table or ("sailed", 10000 + number), recovered=about, from_scans=["BIG AIR"] if scanned else [], **more)


def test_a_filed_number_is_news_with_the_date_of_its_filing(day, tmp_path):
    summary = filed(day, 20, 5, 9, (10, 22), address="https://boats.example/q2.pdf")
    [entry] = entries(tmp_path)
    assert (entry["period_type"], entry["period"], entry["financial_year"]) == ("quarter", "2026-07 to 2026-09", "2026-27")
    assert (entry["known_on_basis"], entry["known_at"]) == ("from filing date", "2026-10-22T23:59:59+05:30")
    assert (entry["source_url"], entry["status"]) == ("https://boats.example/q2.pdf", None)
    assert (summary.new, summary.recovered) == (1, 0)


def test_an_older_filing_read_later_does_not_replace_a_newer_one(day, tmp_path):
    filed(day, 20, 6, 9, (10, 22))
    filed(day, 21, 5, 6, (7, 23))
    assert [(e["version"], e["value"]) for e in entries(tmp_path)] == [(1, 5), (2, 6)]


def test_a_number_we_had_from_a_later_filing_keeps_the_day_we_first_had_it(day, tmp_path):
    """The older filing, read later, only shows that the number was known earlier."""
    filed(day, 20, 5, 9, (10, 22))
    filed(day, 21, 5, 6, (7, 23))
    [entry] = entries(tmp_path)
    assert (entry["known_at"][:10], entry["first_seen_at"][:10]) == ("2026-07-23", "2026-12-20")


def test_a_half_year_is_named_by_its_months(day, tmp_path):
    """Companies' years differ, so a name such as Q2 would mean different months."""
    filed(day, 20, 5, 9, (10, 22), start=date(2026, 4, 1), frequency="H")
    assert [(e["period_type"], e["period"]) for e in entries(tmp_path)] == [("half year", "2026-04 to 2026-09")]


def test_a_half_year_that_an_early_reader_named_wrongly_is_left_out(day, tmp_path):
    """The archive keeps what was read then. Those numbers were of a whole year, or of another half."""
    filed(day, 20, 5, 9, (10, 22), start=date(2026, 4, 1), frequency="H")
    filed(day, 21, 9, 9, (10, 22), start=date(2026, 10, 1), frequency="H")
    assert [(e["period"], e["value"]) for e in entries(tmp_path)] == [("2026-04 to 2026-09", 5)]


def test_a_number_from_a_scan_needs_review_until_a_later_filing_has_it_as_text(day, tmp_path):
    filed(day, 20, 5, 6, (7, 23), scanned=True)
    assert [e["status"] for e in entries(tmp_path)] == ["needs review"]
    filed(day, 22, 5, 12, (12, 5))
    assert [e["status"] for e in entries(tmp_path)] == ["confirmed by a later filing"]


def test_a_scan_is_checked_by_another_filing_and_later_confirmed_by_text(day, tmp_path):
    filed(day, 20, 5, 6, (7, 23), scanned=True)
    filed(day, 21, 5, 9, (10, 22), scanned=True)
    assert [e["status"] for e in entries(tmp_path)] == ["checked: another filing agrees"]
    filed(day, 22, 5, 12, (12, 5))
    assert [e["status"] for e in entries(tmp_path)] == ["confirmed by a later filing"]


def test_the_same_file_at_another_address_is_not_another_filing(day, tmp_path):
    filed(day, 20, 5, 6, (7, 23), scanned=True, content=b"one scan")
    filed(day, 21, 5, 6, (7, 23), scanned=True, content=b"one scan")
    assert [e["status"] for e in entries(tmp_path)] == ["needs review"]


def test_another_filing_with_another_number_checks_nothing(day, tmp_path):
    filed(day, 20, 5, 6, (7, 23), scanned=True)
    filed(day, 21, 6, 9, (10, 22), scanned=True)
    assert [e["status"] for e in entries(tmp_path)] == ["needs review", "needs review"]


def scanned_year(day, *figures):
    """Figures of one item in one scanned filing, as start, frequency and value."""
    about = Recovered(datetime(2026, 5, 20, tzinfo=IST), date(2026, 3, 1), basis="filing date")
    day(20, *(Count("BIG AIR", start, Decimal(value), unit="crore rupees", frequency=frequency) for start, frequency, value in figures),
        recovered=about, from_scans=["BIG AIR"])


Q1, Q2, Q3, Q4 = date(2025, 4, 1), date(2025, 7, 1), date(2025, 10, 1), date(2026, 1, 1)
AGREE, WAITS = "checked: sums agree", "needs review"


@pytest.mark.parametrize(("figures", "expected"), [
    ([(Q1, "Q", "1.10"), (Q2, "Q", "2.20"), (Q3, "Q", "3.30"), (Q4, "Q", "4.40"), (Q1, "A", "11.00")], [AGREE] * 5),
    ([(Q1, "Q", "1.10"), (Q2, "Q", "2.20"), (Q1, "H", "3.30")], [AGREE] * 3),
    ([(Q1, "H", "3.30"), (Q3, "Q", "3.30"), (Q4, "Q", "4.40"), (Q1, "A", "11.00")], [AGREE] * 4),
    ([(Q1, "Q", "1.10"), (Q2, "Q", "2.21"), (Q1, "H", "3.30")], [WAITS] * 3),  # one digit off
    ([(Q1, "Q", "1.10"), (Q1, "H", "3.30")], [WAITS] * 2),  # a quarter is missing
])
def test_scans_are_checked_by_sums_only_if_every_digit_agrees(day, tmp_path, figures, expected):
    scanned_year(day, *figures)
    assert [e["status"] for e in entries(tmp_path)] == expected


def test_a_refining_margin_is_never_checked_by_a_sum(day, tmp_path):
    """It is an average, so quarters do not add up to a half year."""
    about = Recovered(datetime(2026, 5, 20, tzinfo=IST), date(2026, 3, 1), basis="filing date")
    feed = replace(BOATS, describe=lambda table, name: Item("refining_margin", name, None, False))
    day(20, *(Count("BIG AIR", start, Decimal(value), unit="dollars", frequency=f) for start, f, value in (
        (Q1, "Q", "1"), (Q2, "Q", "2"), (Q1, "H", "3"))), feed=feed, recovered=about, from_scans=["BIG AIR"])
    held = json.loads((tmp_path / "exports" / "boats" / "refining_margin" / "2025-26.json").read_text())
    assert {e["status"] for e in held} == {WAITS}


def test_a_feed_can_leave_its_sheets_to_another(day, tmp_path, monkeypatch):
    day(20, Count("BIG AIR", NOVEMBER, 5), make=False)
    export(tmp_path, replace(BOATS, workbook=False))
    assert entries(tmp_path)
    assert not (tmp_path / "exports" / "boats" / "boats.xlsx").exists()


@pytest.fixture
def beside(day, tmp_path):
    """Crude processed by a company, each quarter as it filed, next to the monthly figures of PPAC."""

    def both(quarters, year=None, months=(1000, 900, 690), table="crude"):
        company = replace(BOATS, id="filers", name="Company filings", workbook=False, describe=lambda table, name: Item(
            name.split(": ")[0], name.split(": ")[1], "CPCL"))
        about = Recovered(datetime(2026, 12, 1, tzinfo=IST), date(2026, 9, 1), basis="filing date")
        starts = [date(2025, 4, 1), date(2025, 7, 1), date(2025, 10, 1), date(2026, 1, 1)]
        counts = [Count("crude_processed: CPCL", start, Decimal(v), unit="million tonnes", frequency="Q")
                  for start, v in zip(starts, quarters, strict=False)]
        if year:
            counts.append(Count("crude_processed: CPCL", date(2025, 4, 1), Decimal(year), unit="million tonnes", frequency="A"))
        day(20, *counts, feed=company, recovered=about, make=False)
        ppac = replace(BOATS, beside=company, describe=lambda table, name: Item("crude_processed", name, "CPCL", name == "TOTAL"))
        day(21, *(Count("CPCL-MANALI", date(2025, 4 + i, 1), v, unit="thousand tonnes") for i, v in enumerate(months)),
            Count("TOTAL", date(2025, 4, 1), 7777, unit="thousand tonnes"), feed=ppac, make=False)
        export(tmp_path, ppac)

    return both


def test_the_official_figure_stands_next_to_the_companys_own(beside, tmp_path):
    """From the refineries' rows, not from the total. Without all three months there is nothing to compare."""
    beside(["2.592", "3.0"])
    [row] = sheet(tmp_path, "PPAC against company")
    assert (row["Company"], row["Period type"], row["Period"], row["PPAC"], row["Company's own"], row["Difference"], row["Unit"]) == (
        "CPCL", "quarter", "2025-04 to 2025-06", 2590, 2592, -2, "thousand tonnes")
    assert row["PPAC link"] == row["Company link"] == "https://boats.example/sailed"


@pytest.mark.parametrize(("year", "says"), [("11.710", "yes"), ("11.810", "no, they make 11.71")])
def test_the_quarters_are_added_up_to_the_year(beside, tmp_path, year, says):
    beside(["2.981", "3.013", "2.786", "2.930"], year)
    rows = {r["Period"]: r for r in sheet(tmp_path, "Company results")}
    assert len(rows) == 5
    assert rows["2025-26"]["Quarters add up"] == says
    assert rows["2025-04 to 2025-06"]["Quarters add up"] is None
    assert rows["2025-26"]["Value"] == float(year)


def test_quarters_in_another_unit_are_not_added_up_to_the_year(day, tmp_path):
    """A company can begin to count in crore after years of millions."""
    company = replace(BOATS, id="filers", workbook=False, describe=lambda table, name: Item("revenue", name, "Oil Co"))
    quarters = [Count("Oil Co, group", date(2025 + (m > 12), (m - 1) % 12 + 1, 1), Decimal(10), unit="million rupees", frequency="Q")
                for m in (4, 7, 10, 13)]
    years = [Count("Oil Co, group", date(2025, 4, 1), Decimal(v), unit=unit, frequency="A")
             for v, unit in (("40", "million rupees"), ("4", "crore rupees"))]
    day(20, *quarters, *years, feed=company, make=False)
    ppac = replace(BOATS, beside=company)
    day(21, Count("BIG AIR", NOVEMBER, 1), feed=ppac, make=False)
    export(tmp_path, ppac)
    assert {r["Unit"]: r["Quarters add up"] for r in sheet(tmp_path, "Company results") if r["Period type"] == "financial year"} == {
        "million rupees": "yes", "crore rupees": None}


@pytest.fixture
def fuels(day, tmp_path):
    """What a company sold for in a quarter and a half year, next to PPAC's monthly fuel use."""

    def both(months):
        company = replace(BOATS, id="filers", name="Company filings", workbook=False, sells={"Oil Co": "Bitumen"},
                          describe=lambda table, name: Item(name.split(": ")[0], name.split(": ")[1], name.split(": ")[1].split(",")[0]))
        about = Recovered(datetime(2026, 12, 1, tzinfo=IST), date(2026, 9, 1), basis="filing date")
        day(20, *(Count(f"{dataset}: {name}", date(2026, 4, 1), Decimal(value), unit="lakh rupees", frequency=frequency)
                  for dataset, name, value, frequency in (
                      ("revenue", "Oil Co, group", "100.10", "Q"), ("net_profit", "Oil Co, group", "9.50", "Q"),
                      ("revenue", "Oil Co, group", "300.00", "H"), ("revenue", "CPCL, group", "7", "Q"))),
            feed=company, recovered=about, from_scans=["revenue: Oil Co, group"], make=False)
        ppac = replace(BOATS, beside=company, describe=lambda table, name: Item("fuel_use", name, None, False))
        day(21, *(Count("Bitumen", date(2026, 4 + i, 1), Decimal(v), unit="thousand tonnes") for i, v in enumerate(months)),
            Count("LPG", date(2026, 4, 1), 5555, unit="thousand tonnes"), feed=ppac, make=False)
        export(tmp_path, ppac)
        return sheet(tmp_path, "Company beside fuel use")

    return both


def test_a_company_stands_beside_the_fuel_use_of_all_india(fuels):
    """It is not the company's own sales, so the sheet says whose it is. Without all the months there is no row."""
    [row] = fuels(["700.5", "800", "900"])
    assert {name: row[name] for name in ("Company", "Item", "Period type", "Period", "Revenue", "Net profit", "Unit", "Status",
                                         "PPAC product", "Fuel use is for", "Fuel use", "Fuel use unit")} == {
        "Company": "Oil Co", "Item": "Oil Co, group", "Period type": "quarter", "Period": "2026-04 to 2026-06",
        "Revenue": 100.1, "Net profit": 9.5, "Unit": "lakh rupees", "Status": "needs review", "PPAC product": "Bitumen",
        "Fuel use is for": "All India", "Fuel use": 2400.5, "Fuel use unit": "thousand tonnes"}
    assert row["PPAC link"] == row["Company link"] == "https://boats.example/sailed"


def test_a_half_year_stands_beside_six_months_of_fuel_use(fuels):
    rows = {row["Period type"]: row for row in fuels(["700", "800", "900", "1", "2", "3"])}
    assert (rows["half year"]["Fuel use"], rows["half year"]["Net profit"]) == (2406, None)


# Excel


def test_the_workbook_has_its_sheets_in_order(day, tmp_path):
    day(20, Count("BIG AIR", NOVEMBER, 5))
    book = openpyxl.load_workbook(tmp_path / "exports" / "boats" / "boats.xlsx")
    assert book.sheetnames == ["Latest values", "Changes", "PPAC monthly", "Company results", "Promises",
                               "Government statements", "PPAC against company", "Company beside fuel use", "Sources", "Run log"]


def test_json_and_excel_hold_the_same_values(day, tmp_path):
    day(20, Count("BIG AIR", NOVEMBER, Decimal("1.37")), Count("TOTAL", NOVEMBER, 0))
    day(21, Count("BIG AIR", NOVEMBER, Decimal("1.4")), Count("TOTAL", NOVEMBER, 0))
    all_entries = entries(tmp_path)
    latest = {(e["item"], e["period"]): e["value"] for e in all_entries}
    assert {(r["Item"], f"{r['Period']:%Y-%m}"): r["Value"] for r in sheet(tmp_path, "Latest values")} == latest
    assert {(r["Item"], f"{r['Month']:%Y-%m}"): r["Value"] for r in sheet(tmp_path, "PPAC monthly")} == latest
    assert [(r["Item"], r["Old value"], r["New value"], r["Difference"]) for r in sheet(tmp_path, "Changes")] == [
        (e["item"], e["previous_value"], e["value"], e["difference"]) for e in all_entries if e["version"] > 1]


def test_every_value_row_has_a_link_and_a_real_date(day, tmp_path):
    day(20, Count("BIG AIR", NOVEMBER, 5), modified=date(2026, 12, 15))
    day(21, Count("BIG AIR", NOVEMBER, 6), modified=date(2026, 12, 21))
    for name in ("Latest values", "Changes", "PPAC monthly", "Sources"):
        for row in sheet(tmp_path, name):
            assert row["Source link"] == "https://boats.example/sailed"
            assert isinstance(row["First seen (IST)"], datetime), name
    assert sheet(tmp_path, "Latest values")[0]["Source changed on"] == datetime(2026, 12, 21)


def test_text_from_a_source_is_never_a_formula(day, tmp_path):
    day(20, Count("=1+1", NOVEMBER, 5))
    book = openpyxl.load_workbook(io.BytesIO((tmp_path / "exports" / "boats" / "boats.xlsx").read_bytes()))
    [cell] = [c for row in book["Latest values"].iter_rows() for c in row if c.value == "=1+1"][:1]
    assert cell.data_type == "s"


def test_each_run_is_one_line_in_the_log(day, tmp_path):
    day(20, Count("BIG AIR", NOVEMBER, 5))
    day(21, Count("BIG AIR", NOVEMBER, 5))
    day(22, Count("BIG AIR", NOVEMBER, 6))
    day(23, Count("BIG AIR", NOVEMBER, 6), fails="layout changed")
    assert [(r["Tables saved"], r["New values"], r["Changed values"], r["Result"]) for r in sheet(tmp_path, "Run log")] == [
        (1, 1, 0, "1 new, 0 changed"), (1, 0, 0, "Nothing changed"), (1, 0, 1, "0 new, 1 changed"),
        (0, 0, 0, "Failed: sailed 2026: RuntimeError: layout changed")]


def test_two_runs_soon_after_each_other_are_two_lines(day, tmp_path):
    day(20, Count("BIG AIR", NOVEMBER, 5))
    summary = day(20, Count("BIG AIR", NOVEMBER, 5), minute=5)
    assert (summary.new, summary.changes) == (0, [])
    assert [r["Result"] for r in sheet(tmp_path, "Run log")] == ["1 new, 0 changed", "Nothing changed"]


# In a run of the collector


@pytest.fixture
def boats(monkeypatch):
    def fetch(dimension, year, keep):
        keep(b"original")
        return [Count("BIG AIR", NOVEMBER, 5)]

    mails = []
    monkeypatch.setitem(FEEDS, "boats", replace(BOATS, fetch=fetch))
    monkeypatch.setattr(notify, "send", mails.append)
    return mails


def test_a_run_makes_the_files_and_the_email_says_what_changed(tmp_path, boats):
    assert main(["--data-dir", str(tmp_path), "--feed", "boats"]) == 0
    assert entries(tmp_path)[0]["value"] == 5
    assert "Values: 1 new, 0 changed" in boats[0].get_content()


def test_files_that_cannot_be_made_do_not_cost_the_data(tmp_path, boats, monkeypatch, capsys):
    def full(root, feed):
        raise OSError("disk full")

    monkeypatch.setattr(collector, "export", full)
    assert main(["--data-dir", str(tmp_path), "--feed", "boats"]) == 5
    assert "JSON AND EXCEL NOT MADE: OSError: disk full" in capsys.readouterr().err
    assert "Values: FAILED" in boats[0].get_content()
    assert boats[0]["Subject"].startswith("Boats collector JSON AND EXCEL FAILED")
    assert list(tmp_path.glob("table/**/*.parquet"))


def test_a_feed_without_descriptions_makes_no_files(tmp_path, monkeypatch):
    def fetch(dimension, year, keep):
        keep(b"original")
        return [Count("BIG AIR", NOVEMBER, 5)]

    mails = []
    monkeypatch.setitem(FEEDS, "flights", replace(FLIGHTS, fetch=fetch))
    monkeypatch.setattr(notify, "send", mails.append)
    assert main(["--data-dir", str(tmp_path), "--feed", "flights"]) == 0
    assert not (tmp_path / "exports").exists()
    assert "Values:" not in mails[0].get_content()


# The copy on Hugging Face


@pytest.fixture
def hub(monkeypatch):
    fake = FakeHub()
    monkeypatch.setattr(hf_upload, "HfApi", lambda token: fake)
    return fake


JSON = "exports/boats/sailed/2026-27.json"
EXCEL = "exports/boats/boats.xlsx"


def test_both_files_are_uploaded_and_replaced_as_they_grow(day, tmp_path, hub):
    day(20, Count("BIG AIR", NOVEMBER, 5))
    upload(tmp_path, DATASET, "boats")
    assert {JSON, EXCEL} <= hub.files.keys()
    day(21, Count("BIG AIR", NOVEMBER, 6))
    upload(tmp_path, DATASET, "boats")
    for name in (JSON, EXCEL):
        assert hub.files[name] == (tmp_path / name).read_bytes()


def test_another_feeds_files_are_left_to_that_feed(day, tmp_path, hub):
    day(20, Count("BIG AIR", NOVEMBER, 5))
    other = tmp_path / "exports" / "cars" / "cars.xlsx"
    other.parent.mkdir()
    other.write_bytes(b"PK")
    upload(tmp_path, DATASET, "boats")
    assert "exports/cars/cars.xlsx" not in hub.files


def test_values_only_the_copy_has_are_never_overwritten(day, tmp_path, hub):
    """This PC may have lost its old files. The archive files still go up."""
    day(20, Count("BIG AIR", NOVEMBER, 5))
    upload(tmp_path, DATASET, "boats")
    held = json.loads(hub.files[JSON])
    older = json.dumps([{**held[0], "value": 4, "first_seen_at": "2026-12-01T20:00:00+05:30"}, *held]).encode()
    hub.change(JSON, older)
    day(21, Count("BIG AIR", NOVEMBER, 6))
    with pytest.raises(UploadError, match="has values this PC does not"):
        upload(tmp_path, DATASET, "boats")
    assert hub.files[JSON] == older
    assert any("boats-20261221" in name for name in hub.files)


@pytest.mark.parametrize(("period", "replaced"), [("2026-10 to 2027-03", True), ("2026-04 to 2026-09", False)])
def test_only_half_years_we_leave_out_may_disappear_from_the_copy(day, tmp_path, hub, period, replaced):
    """The copy got the wrongly named ones before we left them out. A right one that only it has is still kept."""
    day(20, Count("BIG AIR", NOVEMBER, 5))
    upload(tmp_path, DATASET, "boats")
    held = json.loads(hub.files[JSON])
    hub.change(JSON, json.dumps([*held, {**held[0], "period_type": "half year", "period": period, "value": 9}]).encode())
    if replaced:
        upload(tmp_path, DATASET, "boats")
    else:
        with pytest.raises(UploadError, match="has values this PC does not"):
            upload(tmp_path, DATASET, "boats")
    assert (hub.files[JSON] == (tmp_path / JSON).read_bytes()) is replaced


def test_recovered_history_replaces_the_files_in_the_copy(day, tmp_path, hub):
    """The number we saw is still there, now known from an earlier day, and so is no longer news on ours."""
    day(20, Count("BIG AIR", NOVEMBER, 5))
    upload(tmp_path, DATASET, "boats")
    recovered(day, 21, 5, report(11, (12, 10)))
    upload(tmp_path, DATASET, "boats")
    assert hub.files[JSON] == (tmp_path / JSON).read_bytes()


def test_files_from_before_known_at_was_added_are_replaced(day, tmp_path, hub):
    day(20, Count("BIG AIR", NOVEMBER, 5))
    upload(tmp_path, DATASET, "boats")
    [held] = json.loads(hub.files[JSON])
    del held["known_at"]
    hub.change(JSON, json.dumps([held]).encode())
    day(21, Count("BIG AIR", NOVEMBER, 6))
    upload(tmp_path, DATASET, "boats")
    assert hub.files[JSON] == (tmp_path / JSON).read_bytes()


def test_an_earlier_date_only_the_copy_has_is_never_overwritten(day, tmp_path, hub):
    day(20, Count("BIG AIR", NOVEMBER, 5))
    upload(tmp_path, DATASET, "boats")
    [held] = json.loads(hub.files[JSON])
    hub.change(JSON, json.dumps([{**held, "known_at": "2026-12-01T20:00:00+05:30"}]).encode())
    day(21, Count("BIG AIR", NOVEMBER, 6))
    with pytest.raises(UploadError, match="has values this PC does not"):
        upload(tmp_path, DATASET, "boats")


# PPAC


def test_bina_is_one_refinery_under_both_names():
    assert PPAC.describe("crude_processed", "BORL-BINA") == Item("crude_processed", "BPCL-BINA", "BPCL", False)
    assert PPAC.describe("lng_imports_past", "LNG imports").dataset == "lng_imports"


@pytest.mark.parametrize("damaged", [b"{not json", b'["text"]', b"5"])
def test_a_damaged_file_in_the_copy_does_not_hold_back_the_archive(day, tmp_path, hub, damaged):
    day(20, Count("BIG AIR", NOVEMBER, 5))
    upload(tmp_path, DATASET, "boats")
    hub.change(JSON, damaged)
    day(21, Count("BIG AIR", NOVEMBER, 6))
    with pytest.raises(UploadError, match="on Hugging Face is damaged"):
        upload(tmp_path, DATASET, "boats", wait=0)
    assert any("boats-20261221" in name for name in hub.files)
