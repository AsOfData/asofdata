"""Infosys's quarterly results from Form 6-K. The pages are made up in the shape of the real ones, with a few of its numbers."""

from datetime import date, datetime
from decimal import Decimal

import pytest

from openbb_vahan.client import IST
from openbb_vahan.feed import Filing
from openbb_vahan.sec_results import IFRS, IND_AS, SecError, board_day, papers, read_results

FILING = Filing("0001067491-26-000042", "6-K", date(2026, 10, 23), datetime(2026, 10, 23, 21, 15, tzinfo=IST), "https://sec.example", "Infosys",
                "DISCLOSURE OF RESULTS OF OPERATIONS AND FINANCIAL CONDITION", date(2026, 9, 30))
HEADS = ["Particulars", "Quarter ended September 30,", "Quarter ended June 30,", ("Half-year ended September 30,", 2), "Year ended March 31,"]
YEARS = ["", "2026", "2026", "2026", "2025", "2026"]
GROUP = ("Statement of Consolidated Audited Results of Infosys Limited and its subsidiaries for the quarter and half-year ended September 30, 2026 "
         "prepared in compliance with the Indian Accounting Standards (Ind-AS)</p><p>(in <img src='rupee.gif'> crore, except per equity share data)")
ALONE = "6. Audited financial results of Infosys Limited (Standalone Information)</p><p>(in \u20b9 crore)"
DOLLARS = "Extracted from the Condensed Consolidated Statement of Comprehensive Income under IFRS for:</p><p>(In $ million except per equity share data)"
MONTHS = ["Particulars", "3 months ended September 30, 2026", "3 months ended September 30, 2025", "6 months ended September 30, 2026"]


def grid(before, *rows):
    def cell(one):
        text, wide, high = (*one, 1)[:3] if isinstance(one, tuple) else (one, 1, 1)
        return f'<td colspan="{wide}" rowspan="{high}">{text}</td>'

    return f"<p>{before}</p><table>{''.join('<tr>' + ''.join(map(cell, row)) + '</tr>' for row in rows)}</table>"


def group(*more, heads=HEADS, years=YEARS, before=GROUP, revenue=("49,244", "48,211", "97,454", "86,769", "178,650")):
    return grid(before, heads, years, ["", *["Audited"] * 5], ["Revenue from operations", *revenue],
                ["Profit for the period", "7,838", "7,775", "15,613", "14,300", "29,474"], ["Profit attributable to:", *[""] * 5],
                ["Owners of the company", "7,823", "7,769", "15,592", "14,285", "29,440"], ["Total comprehensive income attributable to:", *[""] * 5],
                ["Owners of the company", "7,733", "8,142", "15,875", "16,165", "32,750"], ["Earnings per equity share (par value \u20b9 5/- each)**", *[""] * 5],
                ["Basic (in \u20b9 per share)", "19.32", "19.19", "38.51", "34.47", "71.58"], ["Diluted (in \u20b9 per share)", "19.30", "19.17", "38.46", "34.41", "71.46"], *more)


def alone():
    return grid(ALONE, HEADS, YEARS, ["Revenue from operations", "40,719", "39,957", "80,676", "72,182", "148,819"],
                ["Profit for the period (Refer note (i) below)", "7,893", "7,249", "15,142", "13,874", "29,211"])


def dollars(heads=MONTHS, profit="Net profit (after non-controlling interest)"):
    return grid(DOLLARS, heads, ["Revenues", "5,145", "5,076", "10,227"], ["Net profit (before non-controlling interest)", "819", "840", "1,639"],
                [profit, "817", "839", "1,637"], ["Basic EPS ($)", "0.20", "0.20", "0.40"])


BOARD = "<p>The statements have been taken on record by the Board of Directors at its meeting\nheld on October 23, 2026.</p>"


def attached(subject, body, kind="EX-99.3", file="exv99w03.htm"):
    return f"<DOCUMENT>\n<TYPE>{kind}\n<SEQUENCE>4\n<FILENAME>{file}\n<DESCRIPTION>{subject}\n<TEXT>\n<html><body>{body}</body></html>\n</TEXT>\n</DOCUMENT>\n"


def whole(*some):
    some = some or (attached("IFRS USD PRESS RELEASE", dollars(), "EX-99.2"), attached("FORM OF RELEASE TO STOCK EXCHANGES", group() + BOARD + alone()))
    return ("<SEC-DOCUMENT>x.txt\n" + attached("DISCLOSURE OF RESULTS", "index", "6-K", "index.htm") + "".join(some)
            + "<DOCUMENT>\n<TYPE>GRAPHIC\n<FILENAME>logo.gif\n<DESCRIPTION>LOGO\n<TEXT>\nbegin 644\n</TEXT>\n</DOCUMENT>\n</SEC-DOCUMENT>").encode()


def read(content, standard=IND_AS):
    found = read_results("Infosys", standard, content, FILING)
    return {(count.name.split(" in ")[0], count.frequency, count.period_start): (count.value, count.unit) for count in found.counts}, found


def test_every_paper_is_listed_with_its_subject_and_pictures_are_not():
    assert [(p.kind, p.file, p.subject) for p in papers(whole())] == [
        ("6-K", "index.htm", "DISCLOSURE OF RESULTS"), ("EX-99.2", "exv99w03.htm", "IFRS USD PRESS RELEASE"),
        ("EX-99.3", "exv99w03.htm", "FORM OF RELEASE TO STOCK EXCHANGES")]


@pytest.mark.parametrize("content", [b"", b"<html>Sorry</html>"])
def test_a_file_without_papers_is_refused(content):
    with pytest.raises(SecError, match="no papers"):
        papers(content)


def test_group_and_company_only_figures_are_kept_apart():
    found, _ = read(whole())
    quarter = ("Q", date(2026, 7, 1))
    assert found["revenue | Infosys, group, Ind AS", *quarter] == (Decimal(49244), "crore rupees")
    assert found["net_profit | Infosys, group, Ind AS", *quarter] == (Decimal(7823), "crore rupees")
    assert found["earnings_per_share | Infosys, group, Ind AS", *quarter] == (Decimal("19.32"), "rupees a share")
    assert found["revenue | Infosys, company only, Ind AS", *quarter] == (Decimal(40719), "crore rupees")
    assert found["net_profit | Infosys, company only, Ind AS", *quarter] == (Decimal(7893), "crore rupees")


def test_each_column_has_its_own_period():
    found, _ = read(whole())
    revenue = {key[1:]: value for key, (value, _) in found.items() if key[0] == "revenue | Infosys, group, Ind AS"}
    assert revenue == {("Q", date(2026, 7, 1)): 49244, ("Q", date(2026, 4, 1)): 48211, ("H", date(2026, 4, 1)): 97454,
                       ("H", date(2025, 4, 1)): 86769, ("A", date(2025, 4, 1)): 178650}


def test_dollar_figures_come_from_the_press_release():
    found, reading = read(whole(), IFRS)
    quarter = ("Q", date(2026, 7, 1))
    assert {key[0]: value for key, value in found.items() if key[1:] == quarter} == {
        "revenue | Infosys, group, IFRS": (Decimal(5145), "million US dollars"), "net_profit | Infosys, group, IFRS": (Decimal(817), "million US dollars"),
        "earnings_per_share | Infosys, group, IFRS": (Decimal("0.20"), "US dollars a share")}
    assert reading.needs_review == []


def test_the_press_release_of_earlier_years_names_the_owners_apart():
    table = grid("Infosys Limited and subsidiaries</p><p>Audited Condensed Consolidated Statement of Comprehensive Income for the</p><p>"
                 "(Dollars in millions except equity share and per equity share data)",
                 ["", "Three months ended September 30, 2026", "Nine months ended December 31, 2025"], ["Revenues", "2,921", "5,753"], ["Net profit", "582", "1,116"],
                 ["Profit attributable to:", "", ""], ["Owners of the Company", "581", "1,115"], ["Earnings per equity share (5)", "", ""],
                 ["Basic ($)", "0.13", "0.26"], ["Weighted average equity shares", "", ""], ["Basic", "4,347,055,177", "4,346,857,296"])
    found, reading = read(whole(attached("IFRS USD PRESS RELEASE", table)), IFRS)
    assert [value for value, _ in found.values()] == [2921, 581, Decimal("0.13")]
    assert reading.odd_periods == 3  # nine months


def test_the_standard_and_the_boards_day_go_with_the_filing():
    for standard in (IND_AS, IFRS):
        [filing] = read(whole(), standard)[1].filings
        assert (filing.standard, filing.board_time, filing.number) == (standard, None, FILING.number)
        assert filing.board_day == date(2026, 10, 23)


@pytest.mark.parametrize(("text", "day"), [
    (BOARD, date(2026, 10, 23)), ("<p>nothing</p>", None), ("taken on record by the Board of Directors at its meeting held on Octember 3, 2026", None)])
def test_the_boards_day_is_taken_only_if_printed(text, day):
    assert board_day(text) == day


def test_the_same_table_twice_counts_once():
    found, _ = read(whole(attached("FORM OF RELEASE TO STOCK EXCHANGES AND ADVERTISEMENT", group() + group() + alone())))
    assert len(found) == 25


def test_two_values_for_one_period_are_refused():
    twice = group() + group(revenue=("1", "48,211", "97,454", "86,769", "178,650")) + alone()
    with pytest.raises(SecError, match="two values"):
        read(whole(attached("FORM OF RELEASE TO STOCK EXCHANGES", twice)))


def test_a_filing_without_the_paper_says_so():
    found, reading = read(whole(attached("IFRS USD PRESS RELEASE", dollars())))
    assert (found, reading.needs_review) == ({}, ["no paper in this filing has the results in Ind AS"])


def test_a_missing_row_stays_blank_and_is_reported():
    found, reading = read(whole(attached("IFRS USD PRESS RELEASE", dollars(profit="Net profit (adjusted)"))), IFRS)
    assert not any(key[0].startswith("net_profit") for key in found)
    assert reading.needs_review == ["Infosys, group, IFRS: no net_profit in the paper"]


def test_a_dash_is_blank_and_not_zero():
    found, _ = read(whole(attached("FORM OF RELEASE TO STOCK EXCHANGES", group(revenue=("49,244", "\u2013", "97,454", "-", "178,650")) + alone())))
    assert [value for key, (value, _) in found.items() if key[0] == "revenue | Infosys, group, Ind AS"] == [49244, 97454, 178650]


@pytest.mark.parametrize("change", [
    {"heads": ["Particulars", *(f"{head} Audited" for head in (
        "Quarter ended September 30, 2026", "Quarter ended June 30, 2026", "Half-year ended September 30, 2026", "Half-year ended September 30, 2025", "Year ended March 31, 2026"))],
     "years": [""] * 6},
    {"heads": [("Particulars", 1, 2), *HEADS[1:]], "years": YEARS[1:]}])
def test_headings_may_say_audited_or_reach_over_two_rows(change):
    release = "FORM OF RELEASE TO STOCK EXCHANGES"
    assert read(whole(attached(release, group(**change) + alone())))[0] == read(whole(attached(release, group() + alone())))[0]


def test_audited_and_unaudited_may_stand_above_the_periods():
    plain = dollars()
    marked = plain.replace("<table><tr>", '<table><tr><td></td><td colspan="2">Unaudited</td><td>Audited</td></tr><tr>')
    release = "IFRS USD PRESS RELEASE"
    assert read(whole(attached(release, marked)), IFRS)[0] == read(whole(attached(release, plain)), IFRS)[0]


def test_indian_commas_and_footnotes_are_understood():
    body = group(revenue=("49,244", "48,211", "97,454", "86,769", "1,78,650")) + alone()
    assert Decimal(178650) in [value for value, _ in read(whole(attached("FORM OF RELEASE TO STOCK EXCHANGES", body)))[0].values()]
    noted = dollars().replace("Basic EPS ($)", "Basic EPS ($) (4)").replace("under IFRS for:", "for the period:")
    assert read(whole(attached("IFRS USD PRESS RELEASE", noted)), IFRS)[1].needs_review == []


def test_a_table_without_its_title_stays_blank_and_the_others_are_read():
    found, reading = read(whole(attached("FORM OF RELEASE TO STOCK EXCHANGES", group() + grid("(in crore)", HEADS, YEARS, ["Revenue from operations", *["1"] * 5]))))
    assert {key[0].split(" | ")[1] for key in found} == {"Infosys, group, Ind AS"}
    assert reading.needs_review == ["no table has the heading of Infosys, company only, Ind AS"]


@pytest.mark.parametrize(("body", "why"), [
    (grid("Something else", HEADS, YEARS), "no table"),
    (group(before=GROUP.replace("crore", "lakh")) + alone(), "Infosys, group"),
    (group(before=GROUP.replace("(Ind-AS)", "(IFRS)")) + alone(), "Infosys, group"),
    (group(revenue=("49,2444", "48,211", "97,454", "86,769", "178,650")) + alone(), "not a number"),
    (group(heads=["Particulars", *["As at September 30,"] * 5]) + alone(), "heading"),
    (group(years=["", "2026", "2026", "2026", "2025"]) + alone(), "columns"),
    (group(years=["", "2024", "2024", "2024", "2023", "2024"]) + alone(), "newest"),
    (group(years=["", "2027", "2026", "2026", "2025", "2026"]) + alone(), "newest"),
    (group(revenue=("49,244", "48,211", "97,454", "86,769")) + alone(), "columns"),
    (group(revenue=("49,244 (1)", "48,211", "97,454", "86,769", "178,650")) + alone(), "not a number"),
])
def test_another_layout_stops_the_table(body, why):
    with pytest.raises(SecError, match=why):
        read(whole(attached("FORM OF RELEASE TO STOCK EXCHANGES", body)))
