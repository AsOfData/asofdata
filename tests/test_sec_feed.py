"""US filings of Indian companies, with a stand-in for the SEC's site. The numbers are Infosys's own, from its filings."""

import io
import json
from datetime import UTC, date, datetime
from decimal import Decimal
from types import SimpleNamespace

import keyring
import openpyxl
import pytest
import requests
from keyring.errors import KeyringError

from openbb_vahan import collector, notify, polite, schedule, sec_feed
from openbb_vahan.archive import ArchiveError
from openbb_vahan.client import IST
from openbb_vahan.collector import collect, main
from openbb_vahan.exports import export
from openbb_vahan.feed import SourceRefused
from openbb_vahan.feeds import FEEDS
from openbb_vahan.record_index import update
from openbb_vahan.sec_feed import SecError, made_public
from openbb_vahan.tables import Tables

CONTACT = "Made Up Company someone@example.com"
LIST, FIGURES = "Infosys list of filings", "Infosys ready-made figures"
LIST_PAGE = "https://data.sec.gov/submissions/CIK0001067491.json"
FACTS_PAGE = "https://data.sec.gov/api/xbrl/companyfacts/CIK0001067491.json"
Y2018, Y2019, Y2026 = "0001564590-18-016985", "0001564590-19-022837", "0001193125-26-270520"
FRIDAY = datetime(2027, 1, 1, 6, tzinfo=IST)
FILED = [  # number, form, filing date, accepted, period, words
    ("0001067491-26-000044", "6-K", "2026-10-28", "2026-10-28T14:04:45.000Z", "2026-09-30", "DISCLOSURE OF RESULTS"),
    ("0000950103-26-000001", "144", "2026-09-01", "2026-09-01T14:00:00.000Z", "", "A PERSON SELLS"),
    (Y2026, "20-F", "2026-06-15", "2026-06-15T15:03:56.000Z", "2026-03-31", "20-F"),
    ("0000000000-25-000001", "UPLOAD", "2025-01-01", "2025-01-01T14:00:00.000Z", "", "A LETTER"),
    ("0001067491-24-000001", "6-K/A", "2024-01-12", "2024-01-11T23:30:00.000Z", "2023-12-31", "CORRECTED"),
    (Y2019, "20-F", "2019-06-19", "2019-06-19T16:38:08.000Z", "2019-03-31", "20-F"),
    (Y2018, "20-F", "2018-07-19", "2018-07-19T13:02:58.000Z", "2018-03-31", "20-F"),
]


def listing(filed=FILED, cik="0001067491", older=()):
    columns = zip(*filed, strict=True)
    names = ("accessionNumber", "form", "filingDate", "acceptanceDateTime", "reportDate", "primaryDocDescription")
    return {"cik": cik, "name": "Infosys Ltd", "filings": {"recent": dict(zip(names, map(list, columns), strict=True)), "files": [{"name": name} for name in older]}}


def fact(value, end, filing, start=None, form="20-F"):
    # The SEC's own year and period are about the filing, so they are wrong for older numbers in it.
    return {**({"start": start} if start else {}), "end": end, "val": value, "accn": filing, "fy": 2019, "fp": "FY", "form": form}


def facts():
    y17, y18, y19 = (("2016-04-01", "2017-03-31"), ("2017-04-01", "2018-03-31"), ("2018-04-01", "2019-03-31"))
    return {"entityName": "INFOSYS LIMITED", "cik": 1067491, "facts": {"dei": {}, "ifrs-full": {
        "RevenueFromContractsWithCustomers": {"units": {"USD": [
            fact(10208000000, y17[1], Y2019, y17[0]), fact(10939000000, y18[1], Y2019, y18[0]), fact(11799000000, y19[1], Y2019, y19[0])]}},
        "BasicEarningsLossPerShare": {"units": {"USD/shares": [
            fact(0.94, y17[1], Y2018, y17[0]), fact(0.47, y17[1], Y2019, y17[0]), fact(0.51, y19[1], Y2019, y19[0])]}},
        "Assets": {"units": {"USD": [fact(12255000000, y18[1], Y2018), fact(12255000000, y18[1], Y2019), fact(12252000000, y19[1], Y2019)]}},
        "ProfitLossAttributableToOwnersOfParent": {"units": {"USD": [
            fact(2199000000, y19[1], Y2019, y19[0]), fact(1600000000, "2018-12-31", Y2019, "2018-04-01")]}},
        "SomethingElse": {"units": {"USD": [fact(5, y19[1], Y2019, y19[0])]}}}}}


@pytest.fixture
def sec(monkeypatch):
    """Serves the list and the figures, on a day that can move, and notes what it was asked and how long we waited."""
    fake = SimpleNamespace(asked=[], sent=[], waits=[], status=200, day=FRIDAY, contact=CONTACT,
                           answers={LIST_PAGE: listing(), FACTS_PAGE: facts()})

    class Clock(datetime):
        @classmethod
        def now(cls, tz=None):
            return fake.day

    def request(method, url, data=None, headers=None, timeout=None, allow_redirects=True):
        fake.asked.append(url)
        fake.sent.append(headers)
        reply = requests.Response()
        reply.status_code, reply._content = fake.status if url in fake.answers else 404, json.dumps(fake.answers.get(url)).encode()
        return reply

    monkeypatch.setattr(keyring, "get_password", lambda service, name: fake.contact if (service, name) == ("asofdata-collector", "sec-contact") else None)
    monkeypatch.setattr(polite.requests, "request", request)
    monkeypatch.setattr(polite.time, "sleep", fake.waits.append)
    monkeypatch.setattr(sec_feed, "datetime", Clock)
    monkeypatch.setattr(sec_feed, "COMPANIES", {"Infosys": sec_feed.COMPANIES["Infosys"]})
    monkeypatch.setattr(collector, "datetime", Clock)
    fake.new_run = sec_feed.new_run
    fake.new_run()
    yield fake
    fake.new_run()


@pytest.fixture
def run(sec, tmp_path):
    """A run of the feed on a day, which makes its files."""

    def on(day=FRIDAY):
        sec.day = day
        sec.new_run()
        records = collect(tmp_path, FEEDS["sec"], FEEDS["sec"].tables(day), attempts=1)
        assert [r["error"] for r in records if r["error"]] == []
        update(tmp_path)
        return export(tmp_path, FEEDS["sec"])

    return on


def held(root, dataset):
    return [entry for path in sorted((root / "exports" / "sec" / dataset).glob("*.json"))
            for entry in json.loads(path.read_text(encoding="utf-8"))]


def sheet(root, name):
    book = openpyxl.load_workbook(io.BytesIO((root / "exports" / "sec" / "sec.xlsx").read_bytes()))
    head, *rows = book[name].iter_rows(values_only=True)
    return [dict(zip(head, row, strict=True)) for row in rows]


# The contact line


def test_every_question_carries_the_saved_contact_line(sec, run):
    run()
    assert sec.asked == [LIST_PAGE, FACTS_PAGE]
    assert [sent["User-Agent"] for sent in sec.sent] == [CONTACT, CONTACT]


@pytest.mark.parametrize("saved", [None, "", "  ", "A Company without an address", "a@b", "two@example.com\nlines"])
def test_without_a_contact_line_nothing_is_sent_and_it_says_how_to_save_one(sec, saved):
    sec.contact = saved
    with pytest.raises(SecError, match="keyring set asofdata-collector sec-contact") as told:
        FEEDS["sec"].tables(FRIDAY)
    assert sec.asked == []
    assert not saved or not saved.strip() or saved not in str(told.value)


def test_a_password_store_that_cannot_be_read_counts_as_no_contact_line(sec, monkeypatch):
    def locked(service, name):
        raise KeyringError("locked")

    monkeypatch.setattr(keyring, "get_password", locked)
    with pytest.raises(SecError, match="keyring set"):
        FEEDS["sec"].tables(FRIDAY)
    assert sec.asked == []


def test_the_contact_line_is_in_no_file_and_no_email(sec, tmp_path, monkeypatch, capsys):
    mails = []
    monkeypatch.setattr(notify, "send", mails.append)
    assert main(["--data-dir", str(tmp_path), "--feed", "sec", "--one-email"]) == 0
    assert mails
    everything = b"".join(path.read_bytes() for path in tmp_path.rglob("*") if path.is_file())
    assert b"someone@example.com" not in everything
    assert "someone@example.com" not in mails[0].get_content() + "".join(capsys.readouterr())


# How the site is asked


def test_it_asks_at_most_twice_a_second(sec, run):
    run()
    assert min(sec.waits) >= 0.5


def test_a_refusal_stops_the_feed(sec):
    sec.status = 403
    with pytest.raises(SourceRefused):
        FEEDS["sec"].tables(FRIDAY)
    assert len(sec.asked) == 1


def test_a_company_that_is_not_found_does_not_stop_the_others(sec, monkeypatch):
    monkeypatch.setitem(sec_feed.COMPANIES, "Another", sec_feed.COMPANIES["Infosys"]._replace(cik=5))
    assert [name for name, _ in FEEDS["sec"].tables(FRIDAY)] == [LIST, FIGURES, "Another list of filings"]
    with pytest.raises(SecError, match="the SEC answered 404"):
        FEEDS["sec"].fetch("Another list of filings", 20270101, lambda content: None)


@pytest.mark.parametrize("changed", [listing(cik="0000000001"), {"cik": "0001067491"}, listing([FILED[0]]) | {"filings": {"recent": {"form": ["6-K"]}}}])
def test_a_list_of_another_company_or_shape_is_kept_but_not_used(sec, changed):
    sec.answers[LIST_PAGE] = changed
    [table] = FEEDS["sec"].tables(FRIDAY)
    kept = []
    with pytest.raises(SecError):
        FEEDS["sec"].fetch(*table, kept.append)
    assert len(kept) == 1


# When the figures are asked for


@pytest.mark.parametrize(("day", "number"), [
    (FRIDAY, 20261227), (datetime(2027, 1, 3, 6, tzinfo=IST), 20270103),
    (datetime(2026, 6, 16, 6, tzinfo=IST), 20260615), (datetime(2026, 6, 21, 6, tzinfo=IST), 20260621)])
def test_ready_made_figures_are_looked_at_on_sundays_and_after_a_yearly_filing(sec, day, number):
    sec.day = day
    assert FEEDS["sec"].tables(day) == [(LIST, int(f"{day:%Y%m%d}")), (FIGURES, number)]
    assert sec.asked == [LIST_PAGE]


def test_a_second_run_asks_only_for_the_list(sec, tmp_path, monkeypatch):
    monkeypatch.setattr(notify, "send", lambda message: None)
    for _ in range(2):
        sec.new_run()
        assert main(["--data-dir", str(tmp_path), "--feed", "sec"]) == 0
    assert sec.asked == [LIST_PAGE, FACTS_PAGE, LIST_PAGE]


# When the public could read it


@pytest.mark.parametrize(("filed", "accepted", "public"), [
    ("2026-10-28", "2026-10-28T14:04:45", "2026-10-28T19:34:45"),  # its exact time
    ("2005-04-26", "2005-04-26T01:15:37", "2005-04-26T15:30:00"),  # too late in New York, so 6 am on the filing date, in summer
    ("2024-01-12", "2024-01-11T23:30:00", "2024-01-12T16:30:00"),  # the same in winter
    ("2001-05-04", "2001-05-04T04:00:00", "2001-05-05T09:29:59"),  # midnight means only the date is known
    ("2002-01-24", "2002-01-24T05:00:00", "2002-01-25T10:29:59"),  # the same in winter
])
def test_when_a_filing_became_public(filed, accepted, public):
    when = made_public(date.fromisoformat(filed), datetime.fromisoformat(accepted).replace(tzinfo=UTC))
    assert when == datetime.fromisoformat(public).replace(tzinfo=IST)


@pytest.mark.parametrize(("moment", "hour"), [
    ("2026-03-08T06:59", 1), ("2026-03-08T07:00", 3), ("2026-11-01T05:59", 1), ("2026-11-01T06:00", 1),
    ("2006-04-02T06:59", 1), ("2006-04-02T07:00", 3), ("2006-10-29T07:00", 2), ("2006-03-20T12:00", 7)])
def test_new_york_changes_its_clocks_on_the_right_days(moment, hour):
    assert sec_feed.in_new_york(datetime.fromisoformat(moment).replace(tzinfo=UTC)).hour == hour


# The figures


def test_figures_have_the_period_of_the_number_not_of_the_filing(run, tmp_path):
    run()
    assert [(e["period"], e["period_type"], e["value"], e["unit"]) for e in held(tmp_path, "revenue")] == [
        ("2016-17", "financial year", 10208, "million US dollars"), ("2017-18", "financial year", 10939, "million US dollars"),
        ("2018-19", "financial year", 11799, "million US dollars")]


def test_a_level_belongs_to_the_year_it_ends(run, tmp_path):
    run()
    assert [(e["period"], e["value"], e["version"]) for e in held(tmp_path, "total_assets")] == [("2017-18", 12255, 1), ("2018-19", 12252, 1)]


def test_both_versions_stay_each_with_its_filing(run, tmp_path):
    run()
    first, second = [e for e in held(tmp_path, "earnings_per_share") if e["period"] == "2016-17"]
    assert (first["value"], first["filing_number"], second["value"], second["filing_number"]) == (0.94, Y2018, 0.47, Y2019)
    assert (second["previous_value"], second["form"], second["accounting_standard"], second["board_time"]) == (0.94, "20-F", "IFRS", None)
    assert second["unit"] == "US dollars a share"


def test_the_day_the_sec_had_it_is_not_the_day_we_first_saw_it(run, tmp_path):
    run()
    entry = held(tmp_path, "revenue")[0]
    assert (entry["known_at"], entry["first_seen_at"]) == ("2019-06-19T22:08:08+05:30", FRIDAY.isoformat())


def test_an_older_day_is_answered_with_what_was_public_then(run, tmp_path):
    run()
    tables = Tables(tmp_path, FEEDS["sec"])

    def earnings(day):
        rows = tables.figures("earnings_per_share", "US dollars a share", day)["rows"]
        return next(row["value"] for row in rows if row["period"] == "2016-17")

    assert earnings(datetime(2018, 12, 1, tzinfo=IST)) == 0.94
    assert earnings(datetime(2019, 12, 1, tzinfo=IST)) == 0.47


def test_a_later_look_adds_nothing_twice(run, sec, tmp_path):
    run()
    before = held(tmp_path, "earnings_per_share")
    sec.answers[FACTS_PAGE] |= {"more": 1}  # another file with the same figures
    assert run(datetime(2027, 1, 3, 6, tzinfo=IST)).new == 0
    assert held(tmp_path, "earnings_per_share") == before


def test_figures_of_a_new_filing_come_after_the_old_ones(run, sec, tmp_path):
    run()
    new = fact(0.52, "2019-03-31", Y2026, "2018-04-01")
    sec.answers[FACTS_PAGE]["facts"]["ifrs-full"]["BasicEarningsLossPerShare"]["units"]["USD/shares"].append(new)
    sunday = datetime(2027, 1, 3, 6, tzinfo=IST)
    summary = run(sunday)
    assert (summary.new, len(summary.changes)) == (0, 1)
    last = [e for e in held(tmp_path, "earnings_per_share") if e["period"] == "2018-19"][-1]
    assert (last["value"], last["previous_value"], last["first_seen_at"]) == (0.52, 0.51, sunday.isoformat())


def reading(sec):
    FEEDS["sec"].tables(FRIDAY)
    return FEEDS["sec"].fetch(FIGURES, 20261227, lambda content: None)


def test_nine_months_are_left_out_and_counted(sec, run, tmp_path):
    assert reading(sec).odd_periods == 1
    run()
    assert [e["value"] for e in held(tmp_path, "net_profit")] == [2199]
    assert sheet(tmp_path, "Run log")[0]["Odd periods left out"] == 1


def test_a_name_that_is_missing_is_reported_and_left_blank(sec):
    told = reading(sec).needs_review
    assert "revenue: no RevenueFromContractsWithCustomers in 1 filing: 20-F of 2018-07-19" in told
    assert "the 20-F filed on 2026-06-15 has no ready-made figures" in told


def test_a_number_given_twice_with_two_values_is_refused(sec):
    rows = sec.answers[FACTS_PAGE]["facts"]["ifrs-full"]["Assets"]["units"]["USD"]
    rows.append(rows[0] | {"val": 1})
    with pytest.raises(SecError, match="two values"):
        reading(sec)


def test_an_unknown_unit_is_refused(sec):
    units = sec.answers[FACTS_PAGE]["facts"]["ifrs-full"]["Assets"]["units"]
    units["EUR"] = units.pop("USD")
    with pytest.raises(SecError, match="EUR"):
        reading(sec)


@pytest.mark.parametrize(("start", "end", "period"), [
    (None, "2026-06-30", ("Q", date(2026, 4, 1))), (None, "2026-06-15", None), ("2026-04-01", "2026-09-30", ("H", date(2026, 4, 1))),
    ("2026-07-01", "2026-09-30", ("Q", date(2026, 7, 1))), ("2025-04-01", "2025-12-31", None)])
def test_a_period_is_a_quarter_a_half_year_or_a_year(start, end, period):
    assert sec_feed._period(start, end, year_ends=3) == period


def test_figures_of_another_company_are_refused(sec):
    sec.answers[FACTS_PAGE]["cik"] = 1
    with pytest.raises(SecError, match="another company"):
        reading(sec)


def test_every_digit_is_kept(sec):
    sec.answers[FACTS_PAGE]["facts"]["ifrs-full"]["Assets"]["units"]["USD"][0]["val"] = 12255000001
    assert Decimal("12255.000001") in [count.value for count in reading(sec).counts]


def test_only_this_feed_may_have_quarters_that_start_in_any_month():
    assert [feed.id for feed in FEEDS.values() if feed.own_years] == ["sec"]


# The Excel file


def test_the_excel_file_has_the_sheets_we_agreed(run, tmp_path):
    run()
    book = openpyxl.load_workbook(tmp_path / "exports" / "sec" / "sec.xlsx")
    assert book.sheetnames == ["Latest values", "Changes", "Quarterly results", "Yearly results", "Filings", "Sources", "Run log"]
    assert sheet(tmp_path, "Quarterly results") == []
    assert sheet(tmp_path, "Yearly results")[0]["Filing number"] == Y2019
    assert {row["Credit"] for row in sheet(tmp_path, "Sources")} == {
        "Source: US Securities and Exchange Commission filings. Compiled by AsOfData."}


def test_the_list_of_filings_leaves_out_people_and_letters(run, tmp_path):
    run()
    rows = sheet(tmp_path, "Filings")
    assert [row["Form"] for row in rows] == ["6-K", "20-F", "6-K/A", "20-F", "20-F"]
    assert (rows[0]["Company"], rows[0]["Filing number"], rows[0]["About"]) == ("Infosys", "0001067491-26-000044", "DISCLOSURE OF RESULTS")
    assert (rows[0]["Public since (IST)"], rows[0]["First seen (IST)"]) == (datetime(2026, 10, 28, 19, 34, 45), datetime(2027, 1, 1, 6))


def test_a_filing_keeps_the_day_we_first_saw_it(run, sec, tmp_path):
    run()
    new = ("0001067491-27-000001", "6-K", "2027-01-01", "2027-01-01T14:00:00.000Z", "2026-12-31", "NEW")
    sec.answers[LIST_PAGE] = listing([new, *FILED])
    run(datetime(2027, 1, 2, 6, tzinfo=IST))
    assert [row["First seen (IST)"].day for row in sheet(tmp_path, "Filings")][:2] == [2, 1]


def test_the_excel_file_is_not_made_without_the_saved_lists(run, tmp_path):
    run()
    for path in (tmp_path / "raw").rglob("*"):
        if path.is_file():
            path.unlink()
    with pytest.raises(ArchiveError, match="list of filings is missing"):
        export(tmp_path, FEEDS["sec"])


# In the Workbench


def test_it_is_feed_five_of_the_morning_in_the_one_workbench(run, tmp_path):
    feed = FEEDS["sec"]
    assert (feed.number, feed.run, feed.page["workbench"], feed.time_limit) == (5, "morning", "tables", 20 * 60)
    assert feed.page["credit"] == "Source: US Securities and Exchange Commission filings. Compiled by AsOfData."
    run()
    tables = Tables(tmp_path, feed)
    status = tables.status(FRIDAY)
    assert (status["first_month"], status["last_month"], status["complete"]) == ("2016-04", "2019-03", True)
    assert status["companies"] == [{"symbol": "INFY", "name": "Infosys Limited"}]
    shown = tables.overview(FRIDAY)
    assert [d["id"] for d in shown["datasets"]] == ["revenue", "net_profit", "earnings_per_share", "total_assets"]
    revenue = shown["headlines"][0]
    assert (revenue["period"], revenue["period_type"], revenue["value"], round(revenue["on_year"], 4)) == (
        "2018-19", "financial year", 11799, 0.0786)


def test_the_page_gets_no_link_file_name_or_fingerprint(run, tmp_path):
    run()
    tables = Tables(tmp_path, FEEDS["sec"])
    rows = tables.figures("revenue", "million US dollars", FRIDAY)
    sent = json.dumps([rows, tables.overview(FRIDAY), tables.changes(FRIDAY), tables.runs()]) + tables.export(FRIDAY)
    assert not any(word in sent for word in ("http", "sec.gov", "raw_sha256", "source_url", ".json", Y2019))
    assert rows["rows"][0]["known_from"] == "the SEC’s filing time"


# Other companies. Each has the shape of the real one's figures, with a few of its numbers

REAL = dict(sec_feed.COMPANIES)


def serve(sec, name, filed, figures, older=None):
    """Make the feed have one company, with these filings and figures."""
    company = REAL[name]
    sec_feed.COMPANIES.clear()
    sec_feed.COMPANIES[name] = company
    page = f"CIK{company.cik:010}"
    sec.answers = {f"https://data.sec.gov/submissions/{page}.json": listing(filed, str(company.cik), older=[f"{page}-submissions-001.json"] if older else [])}
    if older:
        sec.answers[f"https://data.sec.gov/submissions/{page}-submissions-001.json"] = listing(older)["filings"]["recent"]
    if figures:
        forms = {filing[0]: filing[1] for filing in [*filed, *(older or [])]}
        for row in (row for units in figures.values() for rows in units.values() for row in rows):
            row["form"] = forms.get(row["accn"], row["form"])
        sec.answers[f"https://data.sec.gov/api/xbrl/companyfacts/{page}.json"] = {"cik": company.cik, "facts": {company.names: {
            concept: {"units": units} for concept, units in figures.items()}}}
    return list(sec.answers)


def shown(root, dataset):
    return {(e["item"], e["unit"], e["period_type"], e["period"]): e["value"] for e in held(root, dataset)}


def test_every_company_we_agreed_is_there_with_its_forms():
    assert {name: (company.cik, company.forms) for name, company in REAL.items()} == {
        "Infosys": (1067491, ("6-K", "20-F")), "Wipro": (1123799, ("6-K", "20-F")), "HDFC Bank": (1144967, ("6-K", "20-F")),
        "Dr. Reddy's": (1135951, ("6-K", "20-F")),
        "Novelis": (1304280, ("8-K", "10-Q", "10-K")), "Tata Motors": (926042, ("6-K", "20-F")), "Vedanta": (1370431, ("6-K", "20-F")),
        "Accenture": (1467373, ("8-K", "10-Q", "10-K")), "Cognizant": (1058290, ("8-K", "10-Q", "10-K")),
        "EPAM": (1352010, ("8-K", "10-Q", "10-K")), "Genpact": (1398659, ("8-K", "10-Q", "10-K"))}


def test_rupees_stay_apart_from_the_companys_own_conversion(sec, run, tmp_path):
    filing = "0000950170-25-000001"
    year = {"filing": filing, "end": "2025-03-31", "start": "2024-04-01"}
    serve(sec, "Wipro", [(filing, "20-F", "2025-05-22", "2025-05-22T14:00:00.000Z", "2025-03-31", "20-F")], {
        "Revenue": {"INR": [fact(890884000000, **year)], "USD": [fact(10428000000, **year)]},
        "BasicEarningsLossPerShare": {"INR/shares": [fact(12.56, **year)], "USD/shares": [fact(0.15, **year)]}})
    run()
    item, period = "Wipro, group, IFRS", ("financial year", "2024-25")
    assert shown(tmp_path, "revenue") == {
        (item, "million rupees", *period): 890884, (item, "million US dollars (the company's conversion)", *period): 10428}
    assert shown(tmp_path, "earnings_per_share") == {
        (item, "rupees a share", *period): 12.56, (item, "US dollars a share (the company's conversion)", *period): 0.15}


def test_hdfc_bank_has_deposits_and_a_half_year_from_a_6k(sec, run, tmp_path):
    filing = "0001193125-23-000001"
    serve(sec, "HDFC Bank", [(filing, "6-K", "2023-12-01", "2023-12-01T14:00:00.000Z", "2023-09-30", "INTERIM")], {
        "Revenues": {"INR": [fact(1000000000, "2023-09-30", filing, "2023-04-01")]},
        "Deposits": {"INR": [fact(27110953900000, "2023-03-31", filing)]}})
    run()
    assert shown(tmp_path, "revenue") == {("HDFC Bank, group, US GAAP", "million rupees", "half year", "2023-04 to 2023-09"): 1000}
    assert shown(tmp_path, "deposits") == {("HDFC Bank, group, US GAAP", "million rupees", "financial year", "2022-23"): 27110953.9}


def test_novelis_is_called_novelis_and_has_quarters(sec, run, tmp_path):
    filing = "0001304280-26-000100"
    serve(sec, "Novelis", [(filing, "10-Q", "2026-11-05", "2026-11-05T14:00:00.000Z", "2026-09-30", "10-Q")], {
        "RevenueFromContractWithCustomerExcludingAssessedTax": {"USD": [fact(5942000000, "2026-09-30", filing, "2026-07-01")]},
        "Assets": {"USD": [fact(23009000000, "2026-09-30", filing)]}})
    run()
    quarter = ("quarter", "2026-07 to 2026-09")
    assert shown(tmp_path, "revenue") == {("Novelis, US GAAP", "million US dollars", *quarter): 5942}
    assert shown(tmp_path, "total_assets") == {("Novelis, US GAAP", "million US dollars", *quarter): 23009}
    assert "Hindalco" not in json.dumps(held(tmp_path, "revenue"))
    assert sheet(tmp_path, "Quarterly results")[0]["Company"] == "Novelis"


def test_a_peer_abroad_says_so_and_keeps_its_own_year(sec, run, tmp_path):
    filing = "0001467373-26-000100"
    serve(sec, "Accenture", [(filing, "10-Q", "2026-12-17", "2026-12-17T14:00:00.000Z", "2026-11-30", "10-Q")], {"Revenues": {"USD": [
        fact(19436395000, "2026-11-30", filing, "2026-09-01"), fact(69672977000, "2025-08-31", filing, "2024-09-01"),
        fact(34000000000, "2026-02-28", filing, "2025-09-01")]}, "Assets": {"USD": [fact(5000000, "2026-08-31", filing)]}})
    run()
    item = "Overseas peer: Accenture, US GAAP"
    assert shown(tmp_path, "revenue") == {
        (item, "million US dollars", "quarter", "2026-09 to 2026-11"): 19436.395,
        (item, "million US dollars", "year", "2024-09 to 2025-08"): 69672.977,
        (item, "million US dollars", "half year", "2025-09 to 2026-02"): 34000}
    assert {e["financial_year"] for e in held(tmp_path, "revenue") if e["period_type"] == "year"} == {"2025"}
    assert shown(tmp_path, "total_assets") == {(item, "million US dollars", "year", "2025-09 to 2026-08"): 5}
    assert [row["Period type"] for row in sheet(tmp_path, "Yearly results")] == ["year", "year"]
    status = Tables(tmp_path, FEEDS["sec"]).status(FRIDAY)
    assert (status["first_month"], status["last_month"], status["companies"]) == ("2024-09", "2026-11", [])


OLD = [("0001104659-12-000001", "10-Q", "2012-06-28", "2012-06-28T10:30:00.000Z", "2012-05-31", "10-Q")]


def with_an_older_list(sec):
    return serve(sec, "Accenture", [("0001467373-26-000100", "10-Q", "2026-12-17", "2026-12-17T14:00:00.000Z", "2026-11-30", "10-Q")],
                 {"Revenues": {"USD": [fact(7000000000, "2012-05-31", OLD[0][0], "2012-03-01")]}}, older=OLD)


def test_the_time_of_an_older_filing_comes_from_the_older_list(sec, run, tmp_path):
    asked = with_an_older_list(sec)
    run()
    assert sorted(sec.asked) == sorted(asked)
    [entry] = held(tmp_path, "revenue")
    assert (entry["filing_number"], entry["known_at"]) == (OLD[0][0], "2012-06-28T16:00:00+05:30")


def test_older_lists_are_not_asked_for_if_no_figure_needs_them(sec, run):
    asked = with_an_older_list(sec)
    sec.answers[asked[-1]]["facts"]["us-gaap"] = {"Revenues": {"units": {"USD": [fact(1000000, "2026-11-30", "0001467373-26-000100", "2026-09-01")]}}}
    run()
    assert asked[1] not in sec.asked


def test_a_figure_whose_filing_is_on_no_list_is_reported(sec):
    with_an_older_list(sec)
    rows = sec.answers["https://data.sec.gov/api/xbrl/companyfacts/CIK0001467373.json"]["facts"]["us-gaap"]["Revenues"]["units"]["USD"]
    rows += [{**fact(1, "2011-05-31", "0000000000-11-000001", "2011-03-01"), "form": "10-Q"}, {**fact(1, "2011-05-31", "0000000000-11-000002", "2011-03-01"), "form": "DEF 14A"}]
    [(_, _), figures] = FEEDS["sec"].tables(FRIDAY)
    told = FEEDS["sec"].fetch(*figures, lambda content: None).needs_review
    assert "1 filing with figures is on no list, so they are left out: 0000000000-11-000001" in told


def test_older_filings_come_with_history_and_are_in_the_excel_file(sec, tmp_path):
    with_an_older_list(sec)
    feed = FEEDS["sec"]
    tables = feed.history(FRIDAY)
    assert tables == [*feed.tables(FRIDAY), ("Accenture older filings", 1)]
    assert [r["error"] for r in collect(tmp_path, feed, tables, attempts=1)] == [None] * 3
    update(tmp_path)
    export(tmp_path, feed)
    assert [row["Filing number"] for row in sheet(tmp_path, "Filings")] == ["0001467373-26-000100", OLD[0][0]]


def test_a_company_that_left_the_us_is_asked_for_only_once(sec, tmp_path, monkeypatch):
    monkeypatch.setattr(notify, "send", lambda message: None)
    filing = "0000950170-23-000001"
    asked = serve(sec, "Tata Motors", [(filing, "20-F", "2023-07-31", "2023-07-31T14:00:00.000Z", "2023-03-31", "20-F")], {
        "Revenue": {"INR": [fact(3442205300000, "2023-03-31", filing, "2022-04-01")]}})
    for _ in range(2):
        sec.new_run()
        assert main(["--data-dir", str(tmp_path), "--feed", "sec"]) == 0
    assert sec.asked == asked
    assert shown(tmp_path, "revenue") == {("Tata Motors, group, IFRS", "million rupees", "financial year", "2022-23"): 3442205.3}
    assert len(sheet(tmp_path, "Filings")) == 1


def test_the_page_can_tell_the_accounting_standards_apart(run, tmp_path):
    run()
    rows = Tables(tmp_path, FEEDS["sec"]).figures("revenue", "million US dollars", FRIDAY)["rows"]
    assert {row["standard"] for row in rows} == {"IFRS"}


def test_a_figure_left_out_for_its_period_is_not_called_missing(sec):
    filing = "0001304280-26-000001"
    serve(sec, "Novelis", [(filing, "10-Q", "2026-02-11", "2026-02-11T14:00:00.000Z", "2025-12-31", "10-Q")], {
        concept: {"USD": [fact(5000000, "2025-12-31", filing, "2025-04-01")]} for concept in REAL["Novelis"].items.values()})
    [(_, _), figures] = FEEDS["sec"].tables(FRIDAY)
    found = FEEDS["sec"].fetch(*figures, lambda content: None)
    assert (found.needs_review, found.odd_periods, found.counts) == ([], 5, [])


def test_the_same_number_with_fewer_digits_is_not_a_change_by_the_company(sec, run, tmp_path):
    first, second = "0001058290-14-000001", "0001058290-15-000001"
    quarter = {"end": "2014-03-31", "start": "2014-01-01"}
    serve(sec, "Cognizant", [(second, "10-Q", "2015-05-04", "2015-05-04T14:00:00.000Z", "2015-03-31", "10-Q"),
                             (first, "10-Q", "2014-05-07", "2014-05-07T14:00:00.000Z", "2014-03-31", "10-Q")],
          {"NetIncomeLoss": {"USD": [fact(348878000, filing=first, **quarter), fact(348900000, filing=second, **quarter)]}})
    run()
    assert [(e["value"], e["only_digits_differ"]) for e in held(tmp_path, "net_profit")] == [(348.878, None), (348.9, True)]
    assert Tables(tmp_path, FEEDS["sec"]).changes(FRIDAY)["total"] == 0


def test_the_company_page_has_the_companys_own_figures(sec, run, tmp_path):
    filing = "0000950170-25-000001"
    year = {"filing": filing, "end": "2025-03-31", "start": "2024-04-01"}
    serve(sec, "Wipro", [(filing, "20-F", "2025-05-22", "2025-05-22T14:00:00.000Z", "2025-03-31", "20-F")],
          {"Revenue": {"INR": [fact(890884000000, **year)], "USD": [fact(10428000000, **year)]}})
    run()
    held_by = Tables(tmp_path, FEEDS["sec"]).companies(FRIDAY)
    assert [(r["company"], r["measure"], r["value"], r["unit"], r["quarters_add_up"]) for r in held_by["results"]] == [
        ("Wipro", "Revenue", 890884, "million rupees", None), ("Wipro", "Revenue", 10428, "million US dollars (the company's conversion)", None)]
    assert (held_by["beside_official"], held_by["beside_fuel_use"]) == ([], [])


# How much it asks


@pytest.fixture
def morning(sec, tmp_path, monkeypatch):
    """One look of the scheduled morning run, on the made-up site."""
    monkeypatch.setattr(notify, "send", lambda message: None)
    monkeypatch.setattr(schedule, "_wait_for_the_evening", lambda run: None)

    def look(hour):
        sec.day = datetime(2027, 1, 1, hour, tzinfo=IST)
        monkeypatch.setattr(schedule, "datetime", sec_feed.datetime)
        sec.new_run()
        sec.asked.clear()
        assert schedule.main(["run", "--run", "morning", "--data-dir", str(tmp_path)]) in (0, 1)
        return list(sec.asked)

    return look


def test_once_all_is_saved_the_later_looks_ask_nothing(morning):
    assert morning(6) == [LIST_PAGE, FACTS_PAGE]
    assert [morning(7), morning(8), morning(9)] == [[], [], []]


def test_a_later_look_asks_again_for_what_failed(morning, sec):
    figures = sec.answers.pop(FACTS_PAGE)
    morning(6)
    sec.answers[FACTS_PAGE] = figures
    assert morning(7) == [LIST_PAGE, FACTS_PAGE]
    assert morning(8) == []


def test_a_later_look_asks_again_if_the_list_failed(morning, sec):
    listed = sec.answers.pop(LIST_PAGE)
    morning(6)
    sec.answers[LIST_PAGE] = listed
    assert morning(7) == [LIST_PAGE, FACTS_PAGE]


def test_the_next_morning_asks_for_the_list_again(morning, sec, tmp_path):
    morning(6)
    sec.day = datetime(2027, 1, 2, 6, tzinfo=IST)
    sec.new_run()
    sec.asked.clear()
    schedule.main(["run", "--run", "morning", "--data-dir", str(tmp_path)])
    assert sec.asked == [LIST_PAGE]
