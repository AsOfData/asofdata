"""The petroleum ministry's press releases, with a stand-in for the press office's site."""

from datetime import date, datetime
from types import SimpleNamespace

import pytest
import requests

from openbb_vahan import government_feed, polite
from openbb_vahan.client import IST
from openbb_vahan.feed import SourceRefused
from openbb_vahan.feeds import FEEDS
from openbb_vahan.government_feed import GovernmentError, read_release

NOW = datetime(2026, 1, 5, 20, tzinfo=IST)
FORM = '<input type="hidden" name="__VIEWSTATE" id="__VIEWSTATE" value="a&amp;b" /><option value="20">Petroleum</option>'
LINK = """<li><a title='x' href='/PressReleaseDetail.aspx?PRID={0}' target="_blank">LPG</a></li>"""
RELEASE = """<title>x</title><script>prices 1</script><h1 id="Titleh2"> LPG SUPPLY &amp; PRICES </h1>
<div id="PrDateTime" class="x"> Posted On: 24 DEC 2025 6:55PM by PIB Delhi </div>
<p><span>Government has paid to the OMCs a </span><span>compensation of Rs. 22,000 crore in FY 2022-23.</span></p>
<table><tr><td>Price in Delhi</td><td>942</td></tr></table>
<p>HPCL's new refinery is expected to be commissioned by March 2027.</p>
<p>This information was given in a written reply in Lok Sabha today.</p>
<span id="ReleaseId">(Release ID: 11)</span><p>Refining capacity of another release is 267.1 MMTPA in all.</p>"""


@pytest.fixture
def site(monkeypatch):
    fake = SimpleNamespace(asked=[], status=200, chosen=None, months={(2026, 1): [13], (2025, 12): [11, 12]}, release=RELEASE)

    def request(method, url, data=None, headers=None, timeout=None, allow_redirects=True):
        fake.asked.append((method, url, data))
        reply = requests.Response()
        reply.status_code = fake.status
        if "allRel" not in url:
            text = fake.release
        elif method == "GET":
            text = FORM
        else:
            month = int(data["ctl00$ContentPlaceHolder1$ddlYear"]), int(data["ctl00$ContentPlaceHolder1$ddlMonth"])
            chosen = fake.chosen or ("20", str(month[1]), str(month[0]))
            text = FORM + "".join(f'<option selected="selected" value="{value}">x</option>' for value in ("3", "1", *chosen)) + "".join(LINK.format(number) for number in fake.months.get(month, []))
        reply._content = text.encode()
        return reply

    monkeypatch.setattr(polite.requests, "request", request)
    monkeypatch.setattr(polite.time, "sleep", lambda seconds: None)
    government_feed.listing.cache_clear()
    government_feed.form.cache_clear()
    yield fake
    government_feed.listing.cache_clear()
    government_feed.form.cache_clear()


def test_a_day_looks_at_this_month_and_the_last_one(site):
    tables = FEEDS["government"].tables(NOW)
    assert tables == [("PIB releases of a month", 20251205), ("PIB release", 11), ("PIB release", 12),
                      ("PIB releases of a month", 20260105), ("PIB release", 13)]


def test_it_asks_for_the_petroleum_ministry_with_the_forms_own_fields(site):
    FEEDS["government"].tables(NOW)
    method, _, data = site.asked[1]
    assert method == "POST"
    assert data["__VIEWSTATE"] == "a&b"
    assert data["ctl00$ContentPlaceHolder1$ddlMinistry"] == "20"


def test_the_history_goes_back_as_far_as_ppacs_tables(site):
    months = [number // 100 for name, number in FEEDS["government"].history(NOW) if name == "PIB releases of a month"]
    assert (months[0], months[-1], len(months)) == (202304, 202511, 32)
    assert {number % 100 for name, number in FEEDS["government"].history(NOW) if name == "PIB releases of a month"} == {0}


def test_a_list_is_kept_as_it_came(site):
    table, *_ = FEEDS["government"].tables(NOW)
    kept = []
    assert FEEDS["government"].fetch(*table, kept.append).drafts == []
    assert b"PRID=11" in kept[0]


def test_a_release_gives_drafts_with_its_own_date(site):
    FEEDS["government"].tables(NOW)
    kept = []
    reading = FEEDS["government"].fetch("PIB release", 11, kept.append)
    assert kept == [RELEASE.encode()]
    assert reading.counts == []
    assert reading.modified == date(2025, 12, 24)
    assert reading.address == "https://www.pib.gov.in/PressReleasePage.aspx?PRID=11&reg=3&lang=1"
    assert [(d.kind, d.said_on, d.document) for d in reading.drafts] == [
        ("statement", date(2025, 12, 24), "LPG SUPPLY & PRICES"), ("promise", date(2025, 12, 24), "LPG SUPPLY & PRICES")]
    assert reading.drafts[0].said == "Government has paid to the OMCs a compensation of Rs. 22,000 crore in FY 2022-23."
    assert {d.said_by for d in reading.drafts} == {"Government, in a reply in Parliament"}


def test_a_release_that_is_not_a_reply_is_said_by_the_government():
    drafts = read_release(RELEASE.replace("written reply in Lok Sabha", "speech")).drafts
    assert {d.said_by for d in drafts} == {"Government"}


def test_a_release_without_its_date_has_changed():
    with pytest.raises(GovernmentError, match="date"):
        read_release("<html>Under maintenance</html>")


def test_a_list_page_without_its_form_has_changed(site, monkeypatch):
    monkeypatch.setattr(government_feed, "ask", lambda *a, **k: b"<html>New design</html>")
    with pytest.raises(GovernmentError, match="form"):
        FEEDS["government"].tables(NOW)


@pytest.mark.parametrize("other", [("20", "1", "2025"), ("0", "12", "2025"), ("20", "12", "2024")])
def test_a_list_of_something_else_is_not_used(site, other):
    """Else we would take another ministry's releases for the petroleum ministry's."""
    site.chosen = other
    with pytest.raises(GovernmentError, match="another"):
        FEEDS["government"].tables(NOW)


def test_a_refusal_stops_it(site):
    site.status = 403
    with pytest.raises(SourceRefused):
        FEEDS["government"].tables(NOW)
    assert len(site.asked) == 1


def test_parliaments_own_site_is_not_asked():
    """Its terms do not allow its contents to be reproduced without permission."""
    assert "sansad" not in government_feed.LIST_PAGE + government_feed.RELEASE_PAGE
