"""Finding companies' filings on their own sites, with a stand-in for the site."""

from datetime import date, datetime
from types import SimpleNamespace

import pytest
import requests

from openbb_vahan import company_feed, company_results, polite
from openbb_vahan.client import IST
from openbb_vahan.company_feed import COMPANIES, CompanyError, annual_reports, results
from openbb_vahan.feed import SourceRefused
from openbb_vahan.feeds import FEEDS
from openbb_vahan.ppac_feed import PPAC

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
ORDER = list(FEEDS)  # before other tests put their own in and out
TODAY = datetime(2026, 12, 27, 20, tzinfo=IST)


@pytest.fixture
def site(monkeypatch):
    """Serves the pages and files, on one day, and notes what it was asked and how long we waited."""

    class Clock(datetime):
        @classmethod
        def now(cls, tz=None):
            return TODAY

    fake = SimpleNamespace(asked=[], waits=[], status=200, answers={
        COMPANIES["CPCL"].results: RESULTS, COMPANIES["CPCL"].annual_reports: REPORTS})

    def request(method, url, data=None, timeout=None, allow_redirects=True):
        fake.asked.append(url)
        reply = requests.Response()
        reply.status_code, reply._content = fake.status, fake.answers.get(url, "%PDF-1.4").encode()
        return reply

    monkeypatch.setattr(polite.requests, "request", request)
    monkeypatch.setattr(polite.time, "sleep", fake.waits.append)
    monkeypatch.setattr(company_feed, "reader", lambda: None)
    monkeypatch.setattr(company_feed, "datetime", Clock)
    company_feed.listed.cache_clear()
    yield fake
    company_feed.listed.cache_clear()


def test_each_results_file_is_found_with_its_quarter():
    assert [(quarter, address.rsplit("/", 1)[1]) for quarter, address in results(RESULTS)] == [
        (date(2026, 4, 1), "Q1-Results.pdf"), (date(2026, 7, 1), "Q2.pdf"), (date(2026, 1, 1), "Q4.pdf")]


def test_each_annual_report_is_found_with_its_year():
    assert [(year, address.rsplit("/", 1)[1]) for year, address in annual_reports(REPORTS)] == [
        (2025, "IAR.pdf"), (2024, "2425.pdf"), (2008, "2008-2009.pdf")]


def test_a_page_without_results_has_changed():
    with pytest.raises(CompanyError, match="no results"):
        results("<html></html>")


def test_a_day_looks_at_the_list_and_every_filing_oldest_first(site):
    tables = FEEDS["companies"].tables(TODAY)
    assert tables[0] == ("CPCL list of filings", 20261227)
    assert [number // 10000 for name, number in tables if name == "CPCL"] == [202601, 202604, 202607]
    assert [number // 10000 for name, number in tables if name == "CPCL annual report"] == [2024, 2025]
    assert [number // 10000 for name, number in tables if name == "CPCL presentation"] == [202612]


def test_the_history_has_every_annual_report(site):
    tables = FEEDS["companies"].history(TODAY)
    assert [number // 10000 for name, number in tables if name == "CPCL annual report"] == [2008, 2024, 2025]


def test_a_file_put_up_again_elsewhere_is_another_table(site):
    before = FEEDS["companies"].tables(TODAY)
    company_feed.listed.cache_clear()
    site.answers[COMPANIES["CPCL"].results] = RESULTS.replace("Q2.pdf", "Q2-revised.pdf")
    after = FEEDS["companies"].tables(TODAY)
    assert len(set(after) - set(before)) == 1


def test_a_filing_is_read_for_its_quarter(site, monkeypatch):
    asked = []
    monkeypatch.setattr(company_feed, "read_results", lambda *a: asked.append(a) or company_results.Reading([]))
    table = next(t for t in FEEDS["companies"].tables(TODAY) if t[1] // 10000 == 202607)
    kept = []
    reading = FEEDS["companies"].fetch(*table, kept.append)
    assert asked == [("CPCL", date(2026, 7, 1), b"%PDF-1.4")]
    assert kept == [b"%PDF-1.4"]
    assert reading.address == f"{FILES}/2026/10/Q2.pdf"


@pytest.mark.parametrize("name", ["CPCL list of filings", "CPCL annual report", "CPCL presentation"])
def test_other_documents_are_saved_and_not_read(site, name):
    table = next(t for t in FEEDS["companies"].tables(TODAY) if t[0] == name)
    kept = []
    assert FEEDS["companies"].fetch(*table, kept.append).counts == []
    assert len(kept) == 1


@pytest.mark.parametrize("name", ["CPCL annual report", "CPCL presentation"])
def test_a_page_in_place_of_a_document_is_not_taken_for_it(site, name):
    """Else it would count as saved, and the document would never be asked for again."""
    table = next(t for t in FEEDS["companies"].tables(TODAY) if t[0] == name)
    site.answers[company_feed.listed()[table][0]] = "<html>Under maintenance</html>"
    kept = []
    with pytest.raises(CompanyError, match="not a PDF"):
        FEEDS["companies"].fetch(*table, kept.append)
    assert len(kept) == 1


@pytest.mark.parametrize("status", [401, 403, 406, 429])
def test_a_company_that_refuses_is_left_alone(site, status):
    site.status = status
    with pytest.raises(SourceRefused, match=str(status)):
        FEEDS["companies"].tables(TODAY)
    assert len(site.asked) == 1


def test_it_waits_before_every_question(site):
    FEEDS["companies"].tables(TODAY)
    assert site.waits == [company_feed.PAUSE_SECONDS] * 2
    assert company_feed.PAUSE_SECONDS >= 5


def test_only_companies_whose_terms_we_read_are_asked():
    assert set(COMPANIES) == {"CPCL"}
    assert not any("nse" in address for company in COMPANIES.values() for address in company)


def test_it_runs_before_ppac_which_shows_its_figures_beside_its_own():
    assert ORDER == ["vahan", "companies", "ppac"]
    assert PPAC.beside is FEEDS["companies"]
    assert not FEEDS["companies"].shown
    assert FEEDS["companies"].once
