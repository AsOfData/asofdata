"""Reading a company's results filing, on made-up ones."""

import sys
from datetime import date, datetime
from decimal import Decimal

import pytest

from openbb_vahan import company_results
from openbb_vahan.client import IST
from openbb_vahan.company_results import FilingError, describe, read_results
from pdf_maker import grid, pdf, picture, statement, words

GROUPS = [("QUARTER ENDED", 3), ("SIX MONTHS ENDED", 2), ("YEAR ENDED", 1)]
DATES = ["30.09.2026", "30.06.2026", "30.09.2025", "30.09.2026", "30.09.2025", "31.03.2026"]
ROWS = {
    "Revenue from Operations": ["2055.45", "9358.75", "33.62", "11414.20", "38716.98", "78610.66"],
    "Other Income": ["53.77", "17.70", "-", "71.47", "44.72", "94.58"],
    "Total Income (I+II)": ["2109.22", "9376.45", "33.62", "11485.67", "38761.70", "78705.24"],
    "Profit / (Loss) before tax (V+VI)": ["300.00", "100.00", "(80.10)", "400.00", "900.00", "4121.62"],
    "- Current Tax (including earlier years)": ["70.00", "30.00", "-", "100.00", "180.00", "1001.41"],
    "- Deferred Tax": ["10.00", "5.00", "(23.48)", "15.00", "50.00", "58.36"],
    "Profit / (Loss) for the period (VII - VIII)": ["220.00", "65.00", "(56.62)", "285.00", "670.00", "3061.85"],
    "- Crude Throughput ( in MMT)": ["2.590", "2.848", "3.013", "5.438", "5.994", "11.710"],
}
LETTER = words("CS:01:100/26-27 22.10.2026", "Dear Sir, the Board met on 22.10.2026. Quarter ended 30.09.2026.")
NOTES = words(
    "5. Average Gross Refining Margin (GRM) for the period April-Sep 2026 is US$ 14.34 per bbl (April-Sep 2025: US$ 6.17",
    "per barrel). GRM for the period Q2 2026-27 is US$20.41 per bbl (Q2 2025-26: US$ 9.04 per bbl) and includes inventory",
    "gain US$ 3.82 per bbl (Q2 2025-26: US$ 1.38 per bbl).")
QUARTER, HALF, YEAR = ("Q", date(2026, 7, 1)), ("H", date(2026, 4, 1)), ("A", date(2025, 4, 1))


def page(kind, **changed):
    rows = {**ROWS, **{label: numbers for label, numbers in ROWS.items() if label in changed}, **changed}
    return statement(f"STATEMENT OF AUDITED {kind} FINANCIAL RESULTS FOR THE QUARTER ENDED SEPTEMBER 30, 2026",
                     GROUPS, DATES, rows)


def read(*pages, quarter=date(2026, 7, 1)):
    reading = read_results("CPCL", quarter, pdf(pages))
    return {(c.name, c.frequency, c.period_start): (c.value, c.unit) for c in reading.counts}, reading


def filing():
    group = {k: v for k, v in ROWS.items() if "Crude" not in k}
    return [LETTER, page("STANDALONE"), NOTES,
            statement("STATEMENT OF AUDITED CONSOLIDATED FINANCIAL RESULTS", GROUPS, DATES, group)]


def test_it_reads_each_figure_for_the_quarter_the_half_year_and_the_year():
    numbers, reading = read(*filing())
    assert reading.needs_review == []
    crore = "crore rupees"
    assert numbers["revenue: CPCL, company only", *QUARTER] == (Decimal("2055.45"), crore)
    assert numbers["revenue: CPCL, company only", *HALF] == (Decimal("11414.2"), crore)
    assert numbers["revenue: CPCL, group", *YEAR] == (Decimal("78610.66"), crore)
    assert numbers["net_profit: CPCL, company only", "Q", date(2025, 7, 1)] == (Decimal("-56.62"), crore)
    assert numbers["crude_processed: CPCL", *QUARTER] == (Decimal("2.59"), "million tonnes")
    assert numbers["crude_processed: CPCL", "Q", date(2026, 4, 1)] == (Decimal("2.848"), "million tonnes")


def test_the_refining_margin_comes_from_the_notes():
    numbers, _ = read(*filing())
    margin = {key[1:]: value for key, (value, unit) in numbers.items()
              if key[0] == "refining_margin: CPCL" and unit == "US dollars a barrel"}
    assert margin == {HALF: Decimal("14.34"), ("H", date(2025, 4, 1)): Decimal("6.17"),
                      QUARTER: Decimal("20.41"), ("Q", date(2025, 7, 1)): Decimal("9.04")}


@pytest.mark.parametrize(("quarter", "sentence", "expected"), [
    (date(2026, 4, 1), ("Average Gross Refining Margin (GRM) for the period April-June 2026 is US$ 8.78 per barrel "
                       "(April-June 2025: US$ 3.22 per barrel)."),
     {("Q", date(2026, 4, 1)): "8.78", ("Q", date(2025, 4, 1)): "3.22"}),
    (date(2025, 1, 1), ("Average Gross Refining Margin for the period April \u2013 March 2025 is US$ 4.22 per bbl "
                       "( April \u2013 March 2024: US$ 8.64 per bbl)"),
     {("A", date(2024, 4, 1)): "4.22", ("A", date(2023, 4, 1)): "8.64"}),
    (date(2022, 4, 1), ("Average Gross Refining Margin for the period April \u2013 Jun\u2019 2022 is USS 25.04 per bbl "
                       "( April \u2013 June \u20192021: US$ 5.68 per bbl)."),
     {("Q", date(2022, 4, 1)): "25.04", ("Q", date(2021, 4, 1)): "5.68"}),
    # Nine months are not a period we keep.
    (date(2023, 10, 1), ("Average Gross Refining Margin for the period April - Dec' 2023 is US$ 8.98 per bbl "
                        "( April - Dec '2022: US$ 11.70 per bbl)"), {}),
    # A note about another quarter, or one that compares two different periods, is not used.
    (date(2026, 7, 1), ("Average Gross Refining Margin for the period April-June 2026 is US$ 8.78 per barrel "
                       "(April-June 2025: US$ 3.22 per barrel)."), {}),
    (date(2026, 4, 1), ("Average Gross Refining Margin for the period April-June 2026 is US$ 8.78 per barrel "
                       "(April-June 2023: US$ 3.22 per barrel)."), {}),
    # The quarter can stand after the year so far. Of nine months and a quarter, only the quarter is kept.
    (date(2022, 7, 1), ("Average Gross Refining Margin for the period April \u2013 Sep\u20192022 is US$ 14.58 per bbl (April \u2013 Sep\u20192021: "
                       "US$ 5.75 per bbl) and for the period July - Sep\u20192022 is US$ 4.44 per bbl ( July \u2013 Sep\u20192021:US$ 5.83 per bbl)"),
     {("H", date(2022, 4, 1)): "14.58", ("H", date(2021, 4, 1)): "5.75",
      ("Q", date(2022, 7, 1)): "4.44", ("Q", date(2021, 7, 1)): "5.83"}),
    (date(2022, 10, 1), ("Average Gross Refining Margin for the period April - Dec'2022 is US$ 11.70 per bbl (April - Dec'2021: US$ 6.28 "
                        "per bbl) and for the period Oct - Dec'2022 is US$ 5.66 per bbl ( Oct- Dec'2021:US$ 7.25 per bbl)"),
     {("Q", date(2022, 10, 1)): "5.66", ("Q", date(2021, 10, 1)): "7.25"}),
    (date(2022, 1, 1), ("Average Gross Refining Margin for the period Quarter and year ended March 2022 is US$ 14.18 per bbl and US$ 8.85 per "
                       "bbl respectively. (Jan - March 2021: US$ 6.40 per bbl, April - Mar '2021: US$ 7,14 per bbl)."),
     {("Q", date(2022, 1, 1)): "14.18", ("Q", date(2021, 1, 1)): "6.40", ("A", date(2021, 4, 1)): "8.85", ("A", date(2020, 4, 1)): "7.14"}),
    # Here the company printed 2021 for the year to March 2022, so that pair is left out.
    (date(2023, 1, 1), ("Average Gross Refining Margin for the period Quarter and year ended March 2023 is US$ 12.48 per bbl and US$ 11.91 per "
                       "bbl respectively. (Jan - March 2022: US$ 14.18 per bbl, April \u2013 Mar '2021: US$ 8.85 per bbl)."),
     {("Q", date(2023, 1, 1)): "12.48", ("Q", date(2022, 1, 1)): "14.18"}),
    (date(2015, 7, 1), ("Average Gross Refining Margin for the period April -September 2015 is US$ 5.99 / bbl (April -September 2014: "
                       "US$ 2.11 /bbl)."), {("H", date(2015, 4, 1)): "5.99", ("H", date(2014, 4, 1)): "2.11"}),
    (date(2015, 4, 1), ("Gross Refining Margin for the quarter April - June 2015 is US$ 10.09 /bbl (corresponding quarter of previous "
                       "year US$ 1.88 / bbl), for the previous quarter January - March 2015 was US$ 5.85 / bbl"),
     {("Q", date(2015, 4, 1)): "10.09", ("Q", date(2014, 4, 1)): "1.88"}),
    (date(2016, 1, 1), "Average Gross Refining Margin for the financial year 2015-16 is US$ 5.27/bbl (2014-15: US$ 1.97/bbl).",
     {("A", date(2015, 4, 1)): "5.27", ("A", date(2014, 4, 1)): "1.97"}),
    (date(2017, 4, 1), ("Average Gross Refining Margin for the quarter ended June 2017 is US$ 3.81 per bbl (April- June'2016: US$ 8.02 per bbl)."),
     {("Q", date(2017, 4, 1)): "3.81", ("Q", date(2016, 4, 1)): "8.02"}),
    # Some files lose the dash between two months, and split a number.
    (date(2018, 4, 1), "Average Gross Refining Margin for the quarter ended June 2018 is US$ 7 .11 per bbl (April June'2017: US$ 3.81 per bbl).",
     {("Q", date(2018, 4, 1)): "7.11", ("Q", date(2017, 4, 1)): "3.81"}),
    # A quarter against a whole year is no pair, and which of the two is meant is not for us to guess.
    (date(2016, 4, 1), "Average Gross Refining Margin for the quarter ended June 2016 is US$ 8.02 per bbl (2015-16: US $ 10.09 per bbl)", {}),
    (date(2018, 1, 1), ("Average Gross Refining Margin for the Year ended Mar 2018 is US$ 6.42 per bbl (Year ended Mar 2017: US $ 6.05 per bbl)"),
     {("A", date(2017, 4, 1)): "6.42", ("A", date(2016, 4, 1)): "6.05"}),
    (date(2018, 7, 1), "Average Gross Refining Margin for the April \u2013 Sep\u20192018 is US$ 5.98 per bbl (April \u2013 Sep\u20192017: US$ 5.67 per bbl)",
     {("H", date(2018, 4, 1)): "5.98", ("H", date(2017, 4, 1)): "5.67"}),
    # Brackets mean below zero.
    (date(2020, 1, 1), "Average Gross Refining Margin for the period April \u2013 Mar\u20192020 is US$ (1.18) per bbl (April \u2013 Mar\u20192019: US$ 3.70 per bbl).",
     {("A", date(2019, 4, 1)): "-1.18", ("A", date(2018, 4, 1)): "3.70"}),
    (date(2017, 10, 1), "Average Gross Refining Margin for the nine months ended Dec 2017 is US$ 6.64 per bbl (Nine months ended Dec 2016: US $ 5.81 per bbl)", {}),
    # The auditor's words about the note are not the note.
    (date(2017, 4, 1), "Average Gross Refinery Margin stated in note no.4 to the statement which has been traced from the disclosures", {}),
    # So is a part of a note.
    (date(2026, 7, 1), ("Average Gross Refining Margin (GRM) for the period April-Sep 2026 is US$ 7.10 per bbl (April-Sep 2025: "
                       "US$ 5.00 per bbl). GRM for the period Q1 2026-27 is US$ 6.20 per bbl (Q2 2025-26: US$ 4.00 per bbl)"),
     {("H", date(2026, 4, 1)): "7.10", ("H", date(2025, 4, 1)): "5.00"}),
])
def test_the_ways_the_margin_is_worded(quarter, sentence, expected):
    assert {period: str(value) for period, value in company_results.margins(sentence, quarter).items()} == expected


def test_the_filing_stands_in_time_by_its_own_date():
    _, reading = read(*filing())
    assert reading.recovered.uploaded_at == datetime(2026, 10, 22, 23, 59, 59, tzinfo=IST)
    assert reading.recovered.report == date(2026, 9, 1)
    assert reading.from_scans == []
    assert reading.recovered.basis == "filing date"
    assert reading.modified == date(2026, 10, 22)


@pytest.mark.parametrize("letter", [
    ("CS:01:001 October 22nd, 2026", "In continuation to our letter no. CS:01:001 dated 09.10.2026, the results are enclosed.",
     "The Board approved them today, 22.10.2026."),
    ("In continuation to our letter no. CS:01:001 dated 09.10.2026, the results are enclosed.", "22 October 2026"),
])
def test_an_earlier_letter_that_the_filing_mentions_is_not_its_date(letter):
    _, reading = read(words(*letter), *filing()[1:])
    assert reading.modified == date(2026, 10, 22)


def scan(drawing):
    """The same page as a scanner makes it, with the words that a reader of pictures would see."""
    return picture() + drawing


@pytest.fixture
def eyes(monkeypatch):
    """Stands in for the reader of pictures. It sees the words we put under them. Returns how many pages it read."""
    seen = []

    def look(page):
        seen.append(page.page_number)
        return [company_results.Bit(w["x0"], w["x1"], (w["top"] + w["bottom"]) / 2, w["text"]) for w in page.extract_words()]

    monkeypatch.setattr(company_results, "recognise", look)
    return seen


def test_a_scanned_table_is_read_and_marked(eyes):
    pages = filing()
    pages[1] = scan(pages[1])
    numbers, reading = read(*pages)
    assert numbers["revenue: CPCL, company only", *QUARTER][0] == Decimal("2055.45")
    assert set(reading.from_scans) == {"revenue: CPCL, company only", "net_profit: CPCL, company only", "crude_processed: CPCL"}


def test_a_page_that_lay_crooked_in_the_scanner_is_straightened(monkeypatch):
    def crooked(page):
        return [company_results.Bit(w["x0"], w["x1"], (w["top"] + w["bottom"]) / 2 - 0.05 * w["x0"], w["text"])
                for w in page.extract_words()]

    monkeypatch.setattr(company_results, "recognise", crooked)
    numbers, reading = read(*map(scan, filing()))
    assert reading.needs_review == []
    assert numbers["net_profit: CPCL, group", *HALF][0] == 285


def test_labels_with_misread_letters_are_still_known(eyes):
    rows = dict(zip(["I Revenue fram Operations", "II Other Incame", "III Totai Income (1+II)", "VII Frafit / (Loss) before tax",
                     "- Current Tax (including earfier", "- Defered Tax", "IX Proft / (Loss) for the period (VII - VIII)",
                     "- Crude Throughput ( in MMT)"], ROWS.values(), strict=True))
    rows = {"V Profit / (Loss) before exceptional items": ["1.00"] * 6, **rows}
    pages = [scan(LETTER), scan(statement("STATEMENT OF AUDITED STANDALONE FINANCIAL RESULTS", GROUPS, DATES, rows))]
    numbers, _ = read(*pages)
    assert numbers["net_profit: CPCL, company only", *QUARTER][0] == 220


@pytest.mark.parametrize("seen", ["(80.10]", "(80.10}", "|(80.10)", "(80.10)!"])
def test_a_bracket_that_looks_like_another_is_a_bracket(eyes, seen):
    label = "Profit / (Loss) before tax (V+VI)"
    pages = [LETTER, scan(page("STANDALONE", **{label: [*ROWS[label][:2], seen, *ROWS[label][3:]]}))]
    assert read(*pages)[0]["net_profit: CPCL, company only", "Q", date(2025, 7, 1)][0] == Decimal("-56.62")


def test_text_that_a_scanner_added_is_not_trusted(monkeypatch):
    """It has mistakes that nobody can see. We look at the picture ourselves."""
    monkeypatch.setattr(company_results, "recognise", lambda page: [])
    pages = [scan(page) for page in filing()]
    assert read(*pages)[0] == {}


def test_a_page_whose_letters_have_no_meaning_is_looked_at_as_a_picture(eyes, monkeypatch):
    monkeypatch.setattr(company_results, "_has_text", lambda page: page.page_number != 2)
    _, reading = read(*filing())
    assert eyes == [2]
    assert "revenue: CPCL, company only" in reading.from_scans


def test_a_page_with_only_its_number_as_text_is_looked_at_as_a_picture(eyes):
    """Some files draw every letter of a table as a shape."""
    read(LETTER, words("5"), *filing()[1:])
    assert eyes == [2]


def test_the_third_quarters_margin_for_nine_months_is_not_missed():
    """It is a period we do not keep, so nobody needs to look."""
    dates = ["31.12.2026", "30.09.2026", "31.12.2025", "31.12.2026", "31.12.2025", "31.03.2026"]
    groups = [("QUARTER ENDED", 3), ("NINE MONTHS ENDED", 2), ("YEAR ENDED", 1)]
    numbers, reading = read(words("CS:01:100/26-27 22.01.2027"), *(statement(
        f"STATEMENT OF UNAUDITED {kind} FINANCIAL RESULTS", groups, dates, ROWS) for kind in ("STANDALONE", "CONSOLIDATED")),
        quarter=date(2026, 10, 1))
    assert reading.needs_review == []
    assert {kind for _, kind, _ in numbers} == {"Q", "A"}


def test_no_more_pictures_are_read_than_needed(eyes):
    read(*map(scan, filing()), scan(words("An annex")), scan(words("Another annex")))
    assert eyes == [1, 2, 3, 4]


def test_without_a_reader_of_pictures_a_scanned_filing_is_an_error(monkeypatch):
    """So that it is tried again once there is one."""
    monkeypatch.setitem(sys.modules, "rapidocr", None)
    company_results.reader.cache_clear()
    with pytest.raises(FilingError, match="openbb-vahan\\[scans\\]"):
        read(scan(LETTER))


def test_a_date_in_words_or_with_slashes_is_a_date(eyes):
    for line in ("Dated: October 22, 2026", "Date: 22/10/2026", "held on 22nd October 2026."):
        _, reading = read(*filing()[1:], scan(words(line)))
        assert reading.modified == date(2026, 10, 22), line


def test_a_filing_without_a_date_gives_no_numbers():
    numbers, reading = read(*filing()[1:])
    assert numbers == {}
    assert "date" in reading.needs_review[0]


@pytest.mark.parametrize(("label", "why"), [
    ("Total Income (I+II)", "total income"), ("Profit / (Loss) for the period (VII - VIII)", "profit")])
def test_a_table_whose_sums_do_not_hold_gives_no_numbers(label, why):
    wrong = ["9.99", *ROWS[label][1:]]
    pages = filing()
    pages[1] = page("STANDALONE", **{label: wrong})
    numbers, reading = read(*pages)
    assert not any("company only" in name for name, *_ in numbers)
    assert any(why in problem for problem in reading.needs_review)


def test_a_number_that_was_split_is_joined_only_if_the_sums_hold():
    pages = filing()
    pages[1] = page("STANDALONE", **{"- Current Tax (including earlier years)": ["7 0.00", "3 0.00", "-", "100.00", "180.00", "1001.41"]})
    numbers, _ = read(*pages)
    assert numbers["net_profit: CPCL, company only", *QUARTER][0] == 220


def test_a_filing_about_another_quarter_gives_no_numbers():
    pages = [words("CS:01:100/26-27 22.09.2026"), *filing()[1:]]
    numbers, reading = read(*pages, quarter=date(2026, 4, 1))
    assert numbers == {}
    assert any("another quarter" in problem for problem in reading.needs_review)


def test_a_file_that_is_not_a_pdf_is_refused():
    with pytest.raises(FilingError, match="not a PDF"):
        read_results("CPCL", date(2026, 7, 1), b"<html>")


def test_a_row_says_which_company_it_is():
    item = describe("CPCL", "revenue: CPCL, group")
    assert (item.dataset, item.name, item.company, item.is_total) == ("revenue", "CPCL, group", "CPCL", False)


# Other companies, whose tables look different

LEFTS = [260, 312, 364, 416, 468, 520]
SIGNED = words("Mumbai, November 13, 2026")
FULL_DATES = [
    [(300, "Quarter Ended"), (430, "Half Year Ended"), (516, "Year Ended")],
    [(44, "Sr. PARTICULARS"), *zip(LEFTS, ["30-09-2026", "30-06-2026", "30-09-2025", "30-09-2026", "30-09-2025", "31-03-2026"],
                                   strict=True)]]
TOP = {
    "1 Revenue from operations": ["1,729.92", "1,591.05", "815.47", "3,320.97", "1,560.91", "3,422.56"],
    "2 Other Income": ["3.58", "3.42", "3.52", "7.00", "6.73", "21.44"],
    "3 Total Income (1+2)": ["1,733.50", "1,594.47", "818.99", "3,327.97", "1,567.64", "3,444.00"],
    "5 Profit / (Loss) before exceptional items": ["246.13", "236.36", "43.53", "482.48", "75.36", "180.93"],
    "9 Profit/ (Loss) before tax (7-8)": ["224.84", "236.36", "43.53", "461.19", "75.36", "180.93"]}
PROFIT = ["163.11", "178.82", "32.22", "341.93", "58.45", "138.39"]
TAX = ["61.73", "57.54", "11.31", "119.26", "16.91", "42.54"]


def small(*pages, **more):
    reading = read_results("Oil Co", date(2026, 7, 1), pdf(pages), refiner=False, **more)
    return {(c.name, c.frequency, c.period_start): (str(c.value), c.unit) for c in reading.counts}, reading


def company_only(rows, heading=FULL_DATES, unit="(Rs. in Crore)", title="STANDALONE UNAUDITED FINANCIAL RESULTS"):
    return grid([title], unit, heading, rows, LEFTS)


def check_profit(rows, **more):
    numbers, reading = small(SIGNED, company_only(rows, **more), kinds=("standalone",))
    assert reading.needs_review == []
    assert [numbers["net_profit: Oil Co, company only", *period][0] for period in (
        QUARTER, ("Q", date(2026, 4, 1)), ("Q", date(2025, 7, 1)), HALF, ("H", date(2025, 4, 1)), YEAR)] == [
        "163.11", "178.82", "32.22", "341.93", "58.45", "138.39"]
    return numbers


def test_a_table_with_a_row_for_the_total_tax():
    check_profit({**TOP, "Current Tax": ["56.30"], "Short/ (Excess) provision": ["(0.02)"], "Total Tax Expense": TAX,
                  "11 Profit/(Loss) for the period (9-10)": PROFIT})


def test_a_table_with_one_row_for_tax():
    check_profit({**TOP, "VI. Tax expense": TAX, "a) Current tax": [], "b) Deferred tax": [],
                  "VII. Net Profit for the period (V-VI)": PROFIT})


def test_a_table_that_also_has_the_tax_of_earlier_years():
    check_profit({**TOP, "VIII Income Tax Expense:": [],
                  "(1) Current Tax": ["60.00", "57.00", "11.00", "119.00", "16.00", "42.00"],
                  "(2) Current Tax in relation to earlier years": ["2.00", "0.54", "", "", "", "1.00"],
                  "(3) Deferred Tax": ["(0.27)", "", "0.31", "0.26", "0.91", "(0.46)"],
                  "IX Profit for the Period (VII-VIII)": PROFIT})


def test_dates_over_two_lines_and_a_heading_over_each_column():
    ends = [("Quarter ended", "September 30,", "2026"), ("Quarter ended", "June 30,", "2026"),
            ("Quarter ended", "September 30,", "2025"), ("Half year", "September 30,", "2026"),
            ("Half year", "September 30,", "2025"), ("Year ended", "March 31,", "2026")]
    heading = [[(x + 20 - 1.6 * len(end[i]), end[i]) for x, end in zip(LEFTS, ends, strict=True)] for i in range(3)]  # centered
    check_profit({**TOP, "Total Tax Expense": TAX, "Profit for the Period": PROFIT}, heading=heading)


def test_dates_with_the_day_first_over_two_lines():
    days = ["30 Sept", "30 June", "30 Sept", "30 Sept", "30 Sept", "31 March"]
    years = ["2026", "2026", "2025", "2026", "2025", "2026"]
    heading = [FULL_DATES[0], [(44, "Sr. PARTICULARS"), *zip(LEFTS, days, strict=True)],
               [(44, "No."), *zip(LEFTS, years, strict=True)]]
    check_profit({**TOP, "Total tax expenses": TAX, "5 Profit/(loss) for the period/year (3-4)": PROFIT}, heading=heading)


def test_headings_with_misread_letters_are_still_known(eyes):
    heading = [[(300, "Quartor Ende"), (430, "Slx Months Ended"), (516, "Yoar Ended")], FULL_DATES[1]]
    rows = {**TOP, "Total Tax Expense": TAX, "Net Proflt for the perlod": PROFIT}
    numbers, _ = small(scan(SIGNED), scan(company_only(rows, heading=heading)))
    assert numbers["net_profit: Oil Co, company only", *HALF][0] == "341.93"


@pytest.mark.parametrize(("printed", "unit"), [
    ("(Rs. in Lakhs)", "lakh rupees"), ("( in Lakha)", "lakh rupees"), ("Rs. in Lacs", "lakh rupees"),
    ("(Rs. in crores)", "crore rupees"), ("(Rs. In Millions)", "million rupees")])
def test_numbers_keep_the_unit_they_are_printed_in(printed, unit):
    numbers = check_profit({**TOP, "Total Tax Expense": TAX, "Profit for the period": PROFIT}, unit=printed)
    assert numbers["revenue: Oil Co, company only", *QUARTER] == ("1729.92", unit)


def test_a_table_that_does_not_say_its_unit_gives_no_numbers():
    numbers, reading = small(SIGNED, company_only({**TOP, "Total Tax Expense": TAX, "Profit for the period": PROFIT}, unit=""),
                             kinds=("standalone",))
    assert numbers == {}
    assert "unit" in reading.needs_review[0]


def test_a_day_that_does_not_end_its_month_was_misread():
    heading = [FULL_DATES[0], [(x, text.replace("30-06", "20-06")) for x, text in FULL_DATES[1]]]
    numbers, reading = small(SIGNED, company_only({**TOP, "Total Tax Expense": TAX, "Profit for the period": PROFIT},
                                                  heading=heading), kinds=("standalone",))
    assert numbers == {}
    assert reading.needs_review != []


def test_a_file_with_only_the_groups_results_is_complete():
    page = company_only({**TOP, "Total Tax Expense": TAX, "Profit for the period": PROFIT},
                        title="STATEMENT OF UNAUDITED CONSOLIDATED FINANCIAL RESULTS")
    numbers, reading = small(SIGNED, page, kinds=("consolidated",))
    assert reading.needs_review == []
    assert {name for name, *_ in numbers} == {"revenue: Oil Co, group", "net_profit: Oil Co, group"}


def test_an_auditors_letter_about_the_results_is_not_their_table():
    letter = words("Review report on the standalone unaudited financial results", "Particulars of the revenue from operations")
    numbers, reading = small(SIGNED, letter, company_only({**TOP, "Total Tax Expense": TAX, "Profit for the period": PROFIT}),
                             kinds=("standalone",))
    assert reading.needs_review == []
    assert numbers["revenue: Oil Co, company only", *QUARTER][0] == "1729.92"


def test_a_date_that_stands_a_line_lower_than_the_others_is_a_column_too():
    low = FULL_DATES[1][1]
    heading = [FULL_DATES[0], [FULL_DATES[1][0], *FULL_DATES[1][2:]], [(44, "No."), low]]
    check_profit({**TOP, "Total Tax Expense": TAX, "Profit for the period": PROFIT}, heading=heading)


def test_a_long_label_that_runs_into_the_first_column_is_not_a_number():
    long = "1 Revenue from operations (including every other kind of operating revenue)"
    rows = {long if "Revenue" in label else label: numbers for label, numbers in TOP.items()}
    page = grid(["STANDALONE UNAUDITED FINANCIAL RESULTS"], "(Rs. in Crore)", FULL_DATES,
                {**rows, "Total Tax Expense": TAX, "Profit for the period": PROFIT}, [x + 24 for x in LEFTS])
    numbers, reading = small(SIGNED, page, kinds=("standalone",))
    assert reading.needs_review == []
    assert numbers["revenue: Oil Co, company only", *QUARTER][0] == "1729.92"


def test_a_heading_about_tax_is_not_the_row_of_its_total():
    check_profit({**TOP, "4 Tax Expense": [], "(a) Current tax": TAX, "(b) Deferred tax": ["0.00"], "Total tax expenses": TAX,
                  "5 Profit/(loss) for the period/year (3-4)": PROFIT})


def test_one_date_over_two_years_is_for_both():
    ends = [(260, "31 March"), (312, "31 December"), (364, "31 March"), (442, "31 March")]
    heading = [[(300, "Quarter Ended"), (440, "Year Ended")], [(44, "Sr. PARTICULARS"), *ends],
               [(44, "No."), *zip(LEFTS[:5], ["2026", "2025", "2025", "2026", "2025"], strict=True)]]
    rows = {label: numbers[:5] for label, numbers in {**TOP, "Total Tax Expense": TAX, "Profit for the period": PROFIT}.items()}
    reading = read_results("Oil Co", date(2026, 1, 1), pdf([words("Mumbai, May 29, 2026"), company_only(rows, heading=heading)]),
                           kinds=("standalone",), refiner=False)
    assert reading.needs_review == []
    assert {(c.frequency, c.period_start): str(c.value) for c in reading.counts if c.name.startswith("net_profit")} == {
        ("Q", date(2026, 1, 1)): "163.11", ("Q", date(2025, 10, 1)): "178.82", ("Q", date(2025, 1, 1)): "32.22",
        ("A", date(2025, 4, 1)): "341.93", ("A", date(2024, 4, 1)): "58.45"}


def test_a_revenue_row_whose_label_cannot_be_read_is_known_by_its_place(eyes):
    """It is the row over other income, and the sum proves it."""
    rows = {"I. Rcve tons" if "Revenue" in label else label: numbers for label, numbers in TOP.items()}
    rows |= {"Total Tax Expense": TAX, "Profit for the period": PROFIT}
    numbers, reading = small(scan(SIGNED), scan(company_only(rows)), kinds=("standalone",))
    assert reading.needs_review == []
    assert numbers["revenue: Oil Co, company only", *QUARTER][0] == "1729.92"


def test_a_row_over_other_income_that_does_not_add_up_is_not_revenue(eyes):
    rows = {"I. Rcve tons" if "Revenue" in label else label: numbers for label, numbers in TOP.items()}
    rows["I. Rcve tons"] = ["9.99", *rows["I. Rcve tons"][1:]]
    rows |= {"Total Tax Expense": TAX, "Profit for the period": PROFIT}
    assert small(scan(SIGNED), scan(company_only(rows)))[0] == {}


FULL = {**TOP, "Total Tax Expense": TAX, "Profit for the period": PROFIT}


@pytest.mark.parametrize("title", ["STATEMENT OF STANDALONE UNAUDITED RESULTS FOR THE QUARTER",
                                   "PART I : AUDITED FINANCIAL RESULTS FOR THE QUARTER"])
def test_a_title_in_other_words(title):
    """The company's own link says whose results the file has."""
    check_profit(FULL, title=title)


def test_a_table_that_does_not_say_whose_it_is_counts_only_in_a_file_with_one():
    numbers, reading = small(SIGNED, company_only(FULL, title="AUDITED FINANCIAL RESULTS FOR THE QUARTER"))
    assert numbers == {}
    assert len(reading.needs_review) == 2


def test_a_unit_in_bold_letters_that_are_printed_four_times():
    numbers = check_profit(FULL, unit="((((iiiinnnn LLLLaaaakkkkhhhhssss))))")
    assert numbers["revenue: Oil Co, company only", *QUARTER][1] == "lakh rupees"


def test_headings_that_stand_on_different_lines():
    lefts = [260, 330, 400, 470]
    heading = [[(400, "Half Year")], [(44, "PARTICULARS"), (290, "Quarter Ended"), (470, "Year Ended")], [(404, "Ended")],
               [*zip(lefts, ["30-09-2026", "30-06-2026", "30-09-2026", "31-03-2026"], strict=True)]]
    rows = {label: [numbers[i] for i in (0, 1, 3, 5)] for label, numbers in FULL.items()}
    numbers, reading = small(SIGNED, grid(["STANDALONE UNAUDITED FINANCIAL RESULTS"], "(Rs. in Crore)", heading, rows, lefts),
                             kinds=("standalone",))
    assert reading.needs_review == []
    assert numbers["net_profit: Oil Co, company only", *HALF][0] == "341.93"
    assert numbers["net_profit: Oil Co, company only", *YEAR][0] == "138.39"


def test_two_headings_that_nearly_touch_are_two():
    """CPCL's scans have them so close that the year was taken for a second half year."""
    heading = [[(300, "Quarter Ended"), (440, "Six Months Ended"), (505, "Year Ended")], FULL_DATES[1]]
    check_profit(FULL, heading=heading)


def test_a_date_whose_lines_have_another_columns_between_them():
    """The headings of Veedol's group results, where the reader of pictures saw them. One column had another's date."""
    seen = {
        226: "417 Quarter 456 461 ended 489 590 Quarter 629 635 ended 663 673 Half 693 698 year 719 724 ended 750 "
             "758 Half 780 785 year 806 811 ended 837",
        232: "504 Quarter 543 549 ended 577 589 September 640 645 30, 662 675 September 725 730 30, 747 761 September 812 "
             "818 30, 835 864 Year 887 892 ended 921",
        243: "417 September 467 472 30, 489 504 June 526 532 30, 548 553 2026 575 852 March 881 886 31, 903 909 2026 932",
        249: "439 2026 469 612 2025 641 696 2026 727 783 2025 813"}
    lines = [[company_results.Bit(float(left), float(right), float(height), word)
              for left, word, right in zip(*[iter(text.split())] * 3, strict=True)] for height, text in seen.items()]
    at, columns = company_results._columns(lines)
    assert company_results._periods(lines, at, columns) == [
        QUARTER, ("Q", date(2026, 4, 1)), ("Q", date(2025, 7, 1)), HALF, ("H", date(2025, 4, 1)), YEAR]


def test_a_half_year_that_does_not_end_in_september_was_misread():
    heading = [FULL_DATES[0], [*FULL_DATES[1][:5], (468, "31-03-2026"), (520, "31-03-2026")]]
    numbers, reading = small(SIGNED, company_only(FULL, heading=heading), kinds=("standalone",))
    assert numbers == {}
    assert len(reading.needs_review) == 1
