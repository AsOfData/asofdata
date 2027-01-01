"""Finding companies' filings on their own sites, with a stand-in for the site."""

from datetime import date, datetime
from types import SimpleNamespace

import pytest
import requests

from openbb_vahan import company_feed, company_results, polite
from openbb_vahan.client import IST
from openbb_vahan.company_feed import COMPANIES, CompanyError, annual_reports, dated_results, results
from openbb_vahan.feeds import FEEDS
from openbb_vahan.ppac_feed import PPAC
from pdf_maker import pdf, words

FILES = "https://www.cpcl.co.in/wp-content/uploads"
RESULTS = f"""<h2>Financial Performance</h2><a href="{FILES}/2026/12/ESG.pdf">ESG Rationale</a>
<h3><span>Financial Year</span> <span>2026 &#8211; 2027</span></h3>
<a href="{FILES}/2026/07/Q1-Results.pdf"><span>Quarter 1</span></a><a href="{FILES}/2026/10/Q2.pdf"><span>Quarter 2</span></a>
<h3>Financial Year 2025 &#8211; 2026</h3><a href="{FILES}/2026/04/Q4.pdf"><span>Quarter 4</span></a>
<h4>For the Investors</h4><a href="{FILES}/2026/12/ESG.pdf">ESG Rationale</a>"""
REPORTS = f"""<a href="{FILES}/2026/08/IAR.pdf">View Integrated Annual Report 2025-2026 in Single Page Format</a>
<h3>ANNUAL REPORT<br /> <span>2024 &#8211; 2025</span></h3><a href="{FILES}/2025/08/2425.pdf"><span>Learn more</span></a>
<h3>ANNUAL REPORT 2008 &#8211; 2009</h3><a href="{FILES}/Annual%20Reports/2008-2009.pdf"><span>Learn more</span></a>
<h4>For the Investors</h4><a href="{FILES}/2026/12/ESG.pdf">ESG Rationale</a>"""
VEEDOL = """<h2>Financial Results</h2><ul><li><a href="/sites/default/files/Q2.pdf" target="_blank">UNAUDITED FINANCIAL RESULTS -
30th September, 2026</a></li><li><a href="/sites/default/files/Q1.pdf">UNAUDITED FINANCIAL RESULTS - 30th June, 2026</a></li></ul>
<a href="/sites/default/files/Whistle.pdf">Whistle Blower Policy, October 2026</a>"""
GANDHAR = """<div><span>Financial Results for the Quarter and Year ended March 31, 2026</span></div>
<a href="https://gandharoil.com/wp-content/uploads/2026/05/a.pdf"><span>View PDF File</span></a>
<div>Financia<span>L Results For The Quarter Ended December 2024</span></div>
<a href="https://gandharoil.com/wp-content/uploads/2025/02/b.pdf"><span>View PDF File</span></a>
<div>Gandhar Shippings F.Y. 2024-25 Audit Report</div>
<a href="https://gandharoil.com/wp-content/uploads/2025/07/c.pdf"><span>View PDF File</span></a>"""
BY_KIND = """<button>Consolidated Report</button><ul>
<li><div>Consolidated Un-Audited Financial Results for the Quarter/ Half Year Ended September 30, 2026</div>
<a href="https://company.example/uploads/documents/1.pdf">View</a></li>
<li><div>Disclosure of Related Party Transactions for the half year ended 31st March, 2020</div>
<a href="https://company.example/uploads/documents/2.pdf">View</a></li></ul><button>Standalone Report</button><ul>
<li><div>Standalone Un-Audited Financial Results for the Quarter December 31, 2025</div>
<a href="https://company.example/uploads/documents/3.pdf">View</a></li></ul>
<button>Newspaper Clippings</button><li><div>29 May 2026</div><a href="https://company.example/uploads/documents/4.pdf">View</a></li>"""
AGARWAL = """<h5>2026-27</h5><h6>Q2</h6><ul><li><a href="https://aicltd.in/wp-content/uploads/2026/11/Outcome-of-Board-Meeting.pdf">Outcome
of Board Meeting</a></li><li><a href="https://aicltd.in/wp-content/uploads/2026/11/Notice.pdf">Notice of Board Meeting</a></li></ul>
<h5>2025-26</h5><h6>Q4</h6><a href="https://aicltd.in/wp-content/uploads/2026/05/Outcome-of-BM.pdf">Outcome of BM</a>
<h6>Q1</h6><a href="https://drive.google.com/file/d/1/view">Outcome FS June2025</a>
<a href="https://elsewhere.example/Outcome.pdf">Outcome of Board Meeting</a>
<h5>Corporate Action</h5><a href="https://aicltd.in/wp-content/uploads/2026/03/Outcome_Other.pdf">Outcome of Board Meeting</a>"""
PAGES = {"Veedol": VEEDOL, "Gandhar Oil": GANDHAR, "Agarwal Industrial": AGARWAL}
ORDER = list(FEEDS)  # before other tests put their own in and out
TODAY = datetime(2026, 12, 27, 20, tzinfo=IST)


@pytest.fixture
def site(monkeypatch):
    """Serves the pages and files, on one day, and notes what it was asked and how long we waited."""

    class Clock(datetime):
        @classmethod
        def now(cls, tz=None):
            return TODAY

    fake = SimpleNamespace(asked=[], waits=[], status=200, refused=None, answers={
        COMPANIES["CPCL"].results: RESULTS, COMPANIES["CPCL"].annual_reports: REPORTS,
        **{COMPANIES[name].results: page for name, page in PAGES.items()}})

    def request(method, url, data=None, headers=None, timeout=None, allow_redirects=True):
        fake.asked.append(url)
        reply = requests.Response()
        reply.status_code, reply._content = fake.status, fake.answers.get(url, "%PDF-1.4").encode()
        if fake.refused and fake.refused in url:
            reply.status_code = 403
        return reply

    monkeypatch.setattr(polite.requests, "request", request)
    monkeypatch.setattr(polite.time, "sleep", fake.waits.append)
    monkeypatch.setattr(company_feed, "reader", lambda: None)
    monkeypatch.setattr(company_feed, "datetime", Clock)
    company_feed.listed.cache_clear()
    yield fake
    company_feed.listed.cache_clear()


def test_each_results_file_is_found_with_its_quarter():
    assert [(quarter, address.rsplit("/", 1)[1]) for quarter, address, _ in results(RESULTS)] == [
        (date(2026, 4, 1), "Q1-Results.pdf"), (date(2026, 7, 1), "Q2.pdf"), (date(2026, 1, 1), "Q4.pdf")]


def test_each_annual_report_is_found_with_its_year():
    assert [(year, address.rsplit("/", 1)[1]) for year, address in annual_reports(REPORTS)] == [
        (2025, "IAR.pdf"), (2024, "2425.pdf"), (2008, "2008-2009.pdf")]


def test_a_day_looks_at_the_list_and_every_filing_oldest_first(site):
    tables = FEEDS["companies"].tables(TODAY)
    assert tables[0] == ("CPCL list of filings", 20261227)
    assert [number // 10000 for name, number in tables if name == "CPCL"] == [202601, 202604, 202607]
    assert [number // 10000 for name, number in tables if name == "CPCL yearly report"] == [2024, 2025]


def test_the_history_has_every_annual_report(site):
    tables = FEEDS["companies"].history(TODAY)
    assert [number // 10000 for name, number in tables if name == "CPCL yearly report"] == [2008, 2024, 2025]


def test_a_file_put_up_again_elsewhere_is_another_table(site):
    before = FEEDS["companies"].tables(TODAY)
    company_feed.listed.cache_clear()
    site.answers[COMPANIES["CPCL"].results] = RESULTS.replace("Q2.pdf", "Q2-revised.pdf")
    after = FEEDS["companies"].tables(TODAY)
    assert len(set(after) - set(before)) == 1


def test_a_filing_is_read_for_its_quarter(site, monkeypatch):
    asked = []
    monkeypatch.setattr(company_feed, "read_results", lambda *a, **more: asked.append(a) or company_results.Reading([]))
    table = next(t for t in FEEDS["companies"].tables(TODAY) if t[1] // 10000 == 202607)
    kept = []
    reading = FEEDS["companies"].fetch(*table, kept.append)
    assert asked == [("CPCL", date(2026, 7, 1), b"%PDF-1.4")]
    assert kept == [b"%PDF-1.4"]
    assert reading.address == f"{FILES}/2026/10/Q2.pdf"


@pytest.mark.parametrize("name", ["CPCL list of filings", "CPCL yearly report"])
def test_other_documents_are_saved(site, name):
    table = next(t for t in FEEDS["companies"].tables(TODAY) if t[0] == name)
    if name == "CPCL yearly report":
        site.answers[company_feed.listed()[table].address] = pdf([words("Our year.")]).decode("latin-1")
    kept = []
    assert FEEDS["companies"].fetch(*table, kept.append).counts == []
    assert len(kept) == 1


def test_a_page_in_place_of_a_document_is_not_taken_for_it(site):
    """Else it would count as saved, and the document would never be asked for again."""
    table = next(t for t in FEEDS["companies"].tables(TODAY) if t[0] == "CPCL yearly report")
    site.answers[company_feed.listed()[table][0]] = "<html>Under maintenance</html>"
    kept = []
    with pytest.raises(CompanyError, match="not a PDF"):
        FEEDS["companies"].fetch(*table, kept.append)
    assert len(kept) == 1


@pytest.mark.parametrize("status", [401, 403, 406, 429])
def test_a_company_that_refuses_is_asked_once(site, status):
    site.status = status
    tables = FEEDS["companies"].tables(TODAY)
    assert len(site.asked) == len(COMPANIES)
    assert tables == [(f"{name} list of filings", 20261227) for name in COMPANIES]
    with pytest.raises(CompanyError, match=f"refused us.*{status}"):
        FEEDS["companies"].fetch(*tables[0], lambda content: None)


def test_a_company_that_refuses_does_not_stop_the_others(site):
    site.refused = "veedol"
    tables = FEEDS["companies"].tables(TODAY)
    assert {name for name, _ in tables if " " not in name.replace("Gandhar Oil", "G")
            .replace("Agarwal Industrial", "A")} == {"CPCL", "Gandhar Oil", "Agarwal Industrial"}
    assert [name for name, _ in tables if name.startswith("Veedol")] == ["Veedol list of filings"]


def test_after_a_refusal_no_other_file_of_that_company_is_asked_for(site):
    tables = [table for table in FEEDS["companies"].tables(TODAY) if table[0] == "Veedol"]
    site.refused = "veedol"
    before = len(site.asked)
    for table in tables * 2:
        with pytest.raises(CompanyError, match="refused us"):
            FEEDS["companies"].fetch(*table, lambda content: None)
    assert len(site.asked) == before + 1


def test_a_page_that_changed_is_kept_and_does_not_stop_the_others(site):
    site.answers[COMPANIES["Veedol"].results] = "<html>New design</html>"
    tables = FEEDS["companies"].tables(TODAY)
    assert ("Veedol list of filings", 20261227) in tables
    assert any(name == "Gandhar Oil" for name, _ in tables)
    kept = []
    with pytest.raises(CompanyError, match="no results"):
        FEEDS["companies"].fetch("Veedol list of filings", 20261227, kept.append)
    assert kept == [b"<html>New design</html>"]


@pytest.mark.parametrize(("name", "expected"), [
    ("Veedol", [(date(2026, 4, 1), "Q1.pdf", 2), (date(2026, 7, 1), "Q2.pdf", 2)]),
    ("Gandhar Oil", [(date(2024, 10, 1), "b.pdf", 2), (date(2026, 1, 1), "a.pdf", 2)]),
    ("Agarwal Industrial", [(date(2026, 1, 1), "Outcome-of-BM.pdf", 2), (date(2026, 7, 1), "Outcome-of-Board-Meeting.pdf", 2)]),
])
def test_each_companys_results_are_found_with_their_quarter(site, monkeypatch, name, expected):
    """Files on another site, such as Google Drive, are left alone."""
    asked = []
    monkeypatch.setattr(company_feed, "read_results", lambda company, quarter, content, kinds, refiner: asked.append(
        (company, quarter, len(kinds) if len(kinds) > 1 else kinds[0], refiner)) or company_results.Reading([]))
    for table in [table for table in FEEDS["companies"].tables(TODAY) if table[0] == name]:
        FEEDS["companies"].fetch(*table, lambda content: None)
    assert asked == [(name, quarter, kinds, False) for quarter, _, kinds in expected]
    assert [address.rsplit("/", 1)[1] for address in site.asked[-len(expected):]] == [file for _, file, _ in expected]


def test_a_company_may_file_the_groups_results_by_themselves():
    assert [(quarter, address.rsplit("/", 1)[1], kinds) for quarter, address, kinds in dated_results(BY_KIND)] == [
        (date(2026, 7, 1), "1.pdf", ("consolidated",)), (date(2025, 10, 1), "3.pdf", ("standalone",))]


def test_sources_that_refused_us_or_never_answered_are_not_asked(site):
    """Panama Petrochem answered 406 and CPCL's presentation 500, every time until they were dropped on 29 Dec 2026."""
    tables = FEEDS["companies"].tables(TODAY)
    assert not [name for name, _ in tables if name.startswith("Panama") or name.endswith("presentation")]
    assert not [address for address in site.asked if "panama" in address or "pms.cpcl" in address]
    assert set(FEEDS["companies"].page["companies"]) == set(COMPANIES)


def test_a_yearly_report_gives_promises_for_a_person_to_approve(site):
    table = next(t for t in FEEDS["companies"].tables(TODAY) if t[0] == "CPCL yearly report" and t[1] // 10000 == 2025)
    page = words("Laying of a pipeline of 22 km is in progress.", "The anticipated completion will be end of May 2028.",
                 "Another line was expected to be completed by December 2025.")
    site.answers[company_feed.listed()[table].address] = pdf([words("Our year."), page]).decode("latin-1")
    [draft] = FEEDS["companies"].fetch(*table, lambda content: None).drafts
    assert (draft.kind, draft.companies, draft.document, draft.page, draft.due_by) == (
        "promise", ["CPCL"], "Annual report 2025-26", 2, date(2028, 5, 31))


def test_a_yearly_report_that_cannot_be_opened_is_an_error(site):
    table = next(t for t in FEEDS["companies"].tables(TODAY) if t[0] == "CPCL yearly report")
    site.answers[company_feed.listed()[table].address] = "%PDF-1.4 cut short"
    with pytest.raises(CompanyError, match="cannot be read"):
        FEEDS["companies"].fetch(*table, lambda content: None)


def test_each_smaller_company_says_which_fuel_it_sells():
    assert FEEDS["companies"].sells == {
        "Veedol": "Lubricants & Greases", "Gandhar Oil": "Lubricants & Greases",
        "Agarwal Industrial": "Bitumen"}


def test_it_waits_before_every_question(site):
    FEEDS["companies"].tables(TODAY)
    assert site.waits == [company_feed.PAUSE_SECONDS] * (len(COMPANIES) + 1)
    assert company_feed.PAUSE_SECONDS >= 5


def test_only_companies_whose_terms_we_read_are_asked():
    assert set(COMPANIES) == {"CPCL", *PAGES}
    assert not any("nse" in str(company).lower() for company in COMPANIES.values())


def test_it_runs_before_ppac_which_shows_its_figures_beside_its_own():
    assert ORDER == ["vahan", "companies", "government", "ppac", "sec"]
    assert PPAC.beside is FEEDS["companies"]
    assert FEEDS["companies"].page["part_of"] == {"feed": "ppac", "view": "company"}
    assert FEEDS["companies"].once
