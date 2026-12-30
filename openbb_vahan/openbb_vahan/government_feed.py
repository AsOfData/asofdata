"""The petroleum ministry's press releases as a feed. Many are ministers' written replies in Parliament.

Source: Press Information Bureau (PIB), Government of India. Its copyright policy, read on 28 Dec 2026, allows its
material to be reproduced free of charge and without asking, if the source is acknowledged. Parliament's own site does
not allow that without permission, so it is not asked.
"""

from __future__ import annotations

import re
from datetime import date, datetime
from functools import cache, lru_cache
from html import unescape

from openbb_vahan.feed import Feed, Item, Keep, Reading, Table, load_page
from openbb_vahan.polite import ask
from openbb_vahan.quotes import MONTHS, promises, statements

SITE = "https://www.pib.gov.in"
LIST_PAGE = f"{SITE}/allRel.aspx?reg=3&lang=1"
RELEASE_PAGE = f"{SITE}/PressReleasePage.aspx?PRID={{}}&reg=3&lang=1"
PAUSE_SECONDS = 5  # before every question
MINISTRY = "20"  # Petroleum & Natural Gas, in the list page's own numbers
FIRST = (2023, 4)  # as far back as PPAC's tables
LIST, RELEASE = "PIB releases of a month", "PIB release"
_FIELD = "ctl00$ContentPlaceHolder1$ddl"


class GovernmentError(RuntimeError):
    """The press office's site did not serve what we expected."""


def _ask(method: str, address: str, data: dict[str, str] | None = None) -> bytes:
    return ask("PIB", method, address, PAUSE_SECONDS, GovernmentError, data)


@lru_cache(maxsize=1)
def form() -> dict[str, str]:
    """The hidden fields that the list page wants back."""
    page = _ask("GET", LIST_PAGE).decode("utf-8", "replace")
    fields = {name: unescape(value) for name, value in re.findall(r'<input type="hidden" name="(__\w+)"[^>]*?value="([^"]*)"', page)}
    if "__VIEWSTATE" not in fields or f'value="{MINISTRY}"' not in page:
        raise GovernmentError("the list of releases has no form any more")
    return fields


@cache
def listing(year: int, month: int) -> bytes:
    """The page that lists the ministry's releases of a month."""
    page = _ask("POST", LIST_PAGE, {
        **form(), "__EVENTTARGET": f"{_FIELD}Month", "__EVENTARGUMENT": "", "ctl00$Bar1$ddlregion": "3", "ctl00$Bar1$ddlLang": "1",
        f"{_FIELD}Ministry": MINISTRY, f"{_FIELD}day": "0", f"{_FIELD}Month": str(month), f"{_FIELD}Year": str(year)})
    chosen = re.findall(r'<option selected="selected" value="(\w+)"', page.decode("utf-8", "replace"))
    if chosen[2:3] + chosen[-2:] != [MINISTRY, str(month), str(year)]:
        raise GovernmentError(f"asked for {year}-{month:02}, but the list is of another month or ministry")
    return page


def _month(year: int, month: int, day: int) -> list[Table]:
    """The list of a month, as it was on that day, and its releases."""
    numbers = sorted({int(number) for number in re.findall(rb"PressReleaseDetail\.aspx\?PRID=(\d+)", listing(year, month))})
    return [(LIST, (year * 100 + month) * 100 + day), *((RELEASE, number) for number in numbers)]


def _tables(now: datetime) -> list[Table]:
    """This month's releases, and last month's, because some appear late."""
    last = (now.year, now.month - 1) if now.month > 1 else (now.year - 1, 12)
    return [*_month(*last, now.day), *_month(now.year, now.month, now.day)]


def _history(now: datetime) -> list[Table]:
    first, end = FIRST[0] * 12 + FIRST[1] - 1, now.year * 12 + now.month - 2
    return [table for n in range(first, end) for table in _month(n // 12, n % 12 + 1, 0)]


def read_release(page: str) -> Reading:
    """What a release says, for a person to approve."""
    title = re.search(r'(?is)<h1 id="Titleh2">(.*?)</h1>', page)
    start = re.search(r'(?is)id="PrDateTime"[^>]*>\s*Posted On:\s*(\d\d?) ([A-Z]{3})[A-Z]* (20\d\d)', page)
    if not title or not start:
        raise GovernmentError("the release has no title or date")
    month = next((i for i, name in enumerate(MONTHS, start=1) if name.startswith(start[2].lower())), 0)
    posted = date(int(start[3]), month, int(start[1]))
    end = page.find('id="ReleaseId"', start.end())
    body = re.sub(r"(?is)<(script|style)\b.*?</\1>", " ", page[page.find("</div>", start.end()):end if end > 0 else None])
    body = re.sub(r"(?i)</(?:p|div|li|td|th|tr|h\d)>|<br[^>]*>", "\n", body)
    paragraphs = unescape(re.sub(r"<[^>]*>", "", body)).split("\n")
    document = " ".join(unescape(re.sub(r"<[^>]*>", " ", title[1])).split())
    reply = re.search(r"\breply\b.{0,80}\b(?:Lok|Rajya) Sabha\b", " ".join(paragraphs))
    said_by = "Government, in a reply in Parliament" if reply else "Government"
    return Reading([], modified=posted, drafts=[
        *statements(paragraphs, document, posted, said_by),
        *promises(paragraphs, document, after=posted, said_on=posted, said_by=said_by)])


def _fetch(name: str, number: int, keep: Keep) -> Reading:
    if name == LIST:
        year, month = divmod(number // 100, 100)
        keep(listing(year, month))
        return Reading([], address=LIST_PAGE)
    address = RELEASE_PAGE.format(number)
    content = _ask("GET", address)
    keep(content)
    reading = read_release(content.decode("utf-8", "replace"))
    return Reading([], modified=reading.modified, drafts=reading.drafts, address=address)


def _describe(table: str, name: str) -> Item:
    return Item(table, name)  # it has no numbers


GOVERNMENT = Feed(
    id="government", number=3, name="Government statements", url=LIST_PAGE, metric="statements", unit="none", main=RELEASE,
    time_limit=10 * 60,  # a day takes two minutes; the history goes on at the next run
    tables=_tables, fetch=_fetch, links=dict, page=load_page("government"), attempts=2, history=_history, once=True, looks=LIST,
    describe=_describe, workbook=False,
)
