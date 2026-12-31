"""Asking PPAC for its tables and files, with a stand-in for the site."""

from datetime import date, datetime
from pathlib import Path

import pytest
import requests

from openbb_vahan import polite, ppac_feed
from openbb_vahan.client import IST
from openbb_vahan.feed import SourceRefused
from openbb_vahan.feeds import FEEDS
from openbb_vahan.ppac_feed import PPAC
from openbb_vahan.ppac_tables import FILES, REPLIES, PpacError

SAVED = Path(__file__).resolve().parent / "ppac"
LINK = "https://ppac.gov.in/uploads/page-images/1786541385_Refining-capacity-April-2026.xlsx"
SATURDAY, SUNDAY = datetime(2026, 12, 26, 20, tzinfo=IST), datetime(2026, 12, 27, 20, tzinfo=IST)


class Site:
    """Answers with what each test queues, and remembers what it was asked."""

    def __init__(self):
        self.answers, self.asked, self.waits = [], [], []

    def request(self, method, url, data=None, headers=None, timeout=None, allow_redirects=True):
        assert timeout and not allow_redirects
        self.asked.append((method, url, data))
        answer = self.answers.pop(0)
        if isinstance(answer, Exception):
            raise answer
        status, content = answer
        reply = requests.Response()
        reply.status_code, reply._content, reply.url = status, content, url
        return reply


@pytest.fixture
def site(monkeypatch):
    fake = Site()

    class Clock(datetime):
        @classmethod
        def now(cls, tz=None):
            return SUNDAY

    monkeypatch.setattr(polite.requests, "request", fake.request)
    monkeypatch.setattr(polite.time, "sleep", fake.waits.append)
    monkeypatch.setattr(ppac_feed, "datetime", Clock)
    return fake


CRUDE = (SAVED / "crude_processed_2026.json").read_bytes()
CAPACITY = (SAVED / "refinery_capacity.xlsx").read_bytes()


def test_it_asks_for_a_table_the_way_the_site_does(site):
    site.answers = [(200, CRUDE)]
    kept = []
    reading = PPAC.fetch("crude_processed", 2026, kept.append)
    assert site.asked == [("POST", "https://ppac.gov.in/AjaxController/getCrudeProcessingData",
                           {"financialYear": "2026-2027", "reportBy": 1, "pageId": 41})]
    assert kept == [CRUDE]
    assert reading.modified == date(2026, 12, 15)


def test_it_finds_a_file_on_its_page(site):
    site.answers = [(200, f'<a href="{LINK}">Download</a>'.encode()), (200, CAPACITY)]
    kept = []
    assert PPAC.fetch("refinery_capacity", 2026, kept.append).counts
    assert [url for _, url, _ in site.asked] == ["https://ppac.gov.in/infrastructure/installed-refinery-capacity", LINK]
    assert kept == [CAPACITY]


def test_the_original_is_kept_even_if_it_cannot_be_read(site):
    site.answers = [(200, b"<html>new layout</html>")]
    kept = []
    with pytest.raises(PpacError):
        PPAC.fetch("crude_processed", 2026, kept.append)
    assert kept == [b"<html>new layout</html>"]


def test_it_waits_before_every_question(site):
    site.answers = [(200, f'<a href="{LINK}">Download</a>'.encode()), (200, CAPACITY)]
    PPAC.fetch("refinery_capacity", 2026, lambda content: None)
    assert site.waits == [ppac_feed.PAUSE_SECONDS] * 2
    assert ppac_feed.PAUSE_SECONDS >= 2


def test_a_lost_connection_is_tried_again(site):
    site.answers = [requests.ConnectTimeout("slow"), requests.ConnectionError("reset"), (200, CRUDE)]
    assert PPAC.fetch("crude_processed", 2026, lambda content: None).counts


def test_a_connection_that_stays_lost_is_an_error(site):
    site.answers = [requests.ConnectTimeout("slow")] * 9
    with pytest.raises(requests.ConnectTimeout):
        PPAC.fetch("crude_processed", 2026, lambda content: None)
    assert len(site.asked) == 3


@pytest.mark.parametrize("status", [401, 403, 429])
def test_a_refusal_is_not_tried_again(site, status):
    site.answers = [(status, b"no")]
    kept = []
    with pytest.raises(SourceRefused, match=str(status)):
        PPAC.fetch("crude_processed", 2026, kept.append)
    assert kept == []


@pytest.mark.parametrize("status", [302, 404, 500])
def test_any_other_answer_is_an_error(site, status):
    site.answers = [(status, b"oops")]
    with pytest.raises(PpacError, match=str(status)):
        PPAC.fetch("crude_processed", 2026, lambda content: None)


REPORT = "1670301973_201611191042427662597SnapshotofIhdia'sOil&Gasdata_October2016.pdf"
ARCHIVE = f"""<a href="https://ppac.gov.in/download.php?file=rep_studies/{REPORT}">Snapshot of India's Oil and Gas data</a>
<a href="https://ppac.gov.in/download.php?file=rep_studies/1789642325_July 26.pdf">Snapshot of India's Oil and Gas data</a>
""".encode()


@pytest.fixture
def reports(site):
    ppac_feed.snapshot_links.cache_clear()
    yield site
    ppac_feed.snapshot_links.cache_clear()


def test_the_old_reports_are_found_once_newest_first(reports):
    reports.answers = [(200, ARCHIVE), (200, (SAVED / "snapshot_page.pdf").read_bytes())]
    assert PPAC.recover(SUNDAY) == [("snapshot", 1789642325), ("snapshot", 1670301973)]
    kept = []
    reading = PPAC.fetch("snapshot", 1670301973, kept.append)
    assert reading.recovered.report == date(2016, 10, 1)
    assert kept == [(SAVED / "snapshot_page.pdf").read_bytes()]
    assert [address for _, address, _ in reports.asked] == [
        "https://ppac.gov.in/archives/reports",
        ("https://ppac.gov.in/download.php?file=rep_studies/1670301973_201611191042427662597"
         "SnapshotofIhdia%27sOil%26Gasdata_October2016.pdf")]


def test_it_waits_longer_before_a_large_report(reports):
    reports.answers = [(200, ARCHIVE), (200, (SAVED / "snapshot_page.pdf").read_bytes())]
    PPAC.fetch("snapshot", 1670301973, lambda content: None)
    assert reports.waits == [ppac_feed.PAUSE_SECONDS, ppac_feed.REPORT_PAUSE_SECONDS]
    assert ppac_feed.REPORT_PAUSE_SECONDS >= 10


def test_an_old_report_is_kept_even_if_it_is_only_pictures(reports):
    reports.answers = [(200, ARCHIVE), (200, b"%PDF-1.7 nothing")]
    kept = []
    with pytest.raises(PpacError):
        PPAC.fetch("snapshot", 1670301973, kept.append)
    assert kept == [b"%PDF-1.7 nothing"]


def test_old_reports_are_not_part_of_a_normal_run():
    assert not any(name == "snapshot" for name, _ in [*PPAC.tables(SUNDAY), *PPAC.history(SUNDAY)])


def test_a_row_of_an_old_report_joins_the_same_dataset():
    assert PPAC.describe("snapshot", "fuel_use: LPG") == PPAC.describe("fuel_use", "LPG")
    assert PPAC.describe("snapshot", "crude_processed: BPCL-BINA").company == "BPCL"


def test_every_day_takes_this_financial_year_and_the_last():
    tables = PPAC.tables(SATURDAY)
    assert {(name, year) for name, year in tables if name in REPLIES} == {(n, y) for n in REPLIES for y in (2026, 2025)}
    assert {name for name, _ in tables if name in FILES} == set(FILES) - {"lng_imports_past"}


def test_sunday_takes_the_older_years_too():
    extra = set(PPAC.tables(SUNDAY)) - set(PPAC.tables(SATURDAY))
    assert extra == {(name, year) for name in REPLIES for year in (2023, 2024)} | {("lng_imports_past", 2026)}
    assert len(PPAC.tables(SUNDAY)) == len(set(PPAC.tables(SUNDAY)))


def test_the_history_is_what_sunday_takes():
    assert set(PPAC.history(SATURDAY)) == set(PPAC.tables(SUNDAY))


def test_january_is_in_the_financial_year_that_began_in_april():
    assert ("crude_processed", 2026) in PPAC.tables(datetime(2027, 1, 2, 20, tzinfo=IST))
    assert ("crude_processed", 2027) not in PPAC.tables(datetime(2027, 3, 31, 20, tzinfo=IST))
    assert ("crude_processed", 2027) in PPAC.tables(datetime(2027, 4, 1, 20, tzinfo=IST))


def test_it_is_collected_and_opens_in_the_workbench():
    assert FEEDS["ppac"] is PPAC
    assert PPAC.page["workbench"] == "tables"
    assert PPAC.decimals
    assert set(PPAC.measures) == set(REPLIES) | set(FILES) | {"snapshot"}
