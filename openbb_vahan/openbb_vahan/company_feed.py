"""Companies' own filings as a feed: the results of each quarter, annual reports and presentations.

A company is in here only once somebody has read its site's terms and they allow this. Every file is asked for once.
"""

from __future__ import annotations

import re
from collections.abc import Iterator, Mapping
from dataclasses import replace
from datetime import date, datetime
from functools import lru_cache
from html import unescape
from typing import NamedTuple
from zlib import crc32

from openbb_vahan.client import IST
from openbb_vahan.company_results import describe, read_results, reader
from openbb_vahan.feed import Feed, Keep, Measure, Reading, Table
from openbb_vahan.polite import ask

PAUSE_SECONDS = 5  # before every question
YEARS_OF_REPORTS = 2  # annual reports in a normal run; the rest come with --history
LIST, REPORT, SLIDES = " list of filings", " annual report", " presentation"


class CompanyError(RuntimeError):
    """The company's site did not serve what we expected."""


class Company(NamedTuple):
    """Where a company puts its filings."""

    results: str
    annual_reports: str
    presentation: str  # one address, whose file changes


COMPANIES = {
    # Its disclaimer, read on 27 Dec 2026, has no rule against saving or copying, and nothing there blocks us.
    "CPCL": Company("https://www.cpcl.co.in/investors/financials/financial-performance/",
                    "https://www.cpcl.co.in/investors/financials/annual-reports/",
                    "https://pms.cpcl.co.in/GemRequirements/OHCUBLE/Investor.pdf"),
}


def _walk(page: str) -> Iterator[tuple[str, str, str]]:
    """Each PDF on a page: the heading it is under, the words of its link, and its address."""
    heading = ""
    for title, address, link in re.findall(r'(?s)<h\d[^>]*>(.*?)</h\d>|<a\s[^>]*href="([^"]+\.pdf)"[^>]*>(.*?)</a>', page):
        words = " ".join(re.sub(r"<[^>]*>", " ", unescape(title or link)).split())
        if address:
            yield heading, words, unescape(address)
        else:
            heading = words


def results(page: str) -> list[tuple[date, str]]:
    """The first day of each quarter there is, and the address of its results."""
    found = []
    for heading, link, address in _walk(page):
        year, number = re.match(r"Financial Year (20\d\d)", heading), re.fullmatch(r"Quarter ([1-4])", link)
        if year and number:
            month = int(number[1]) * 3 + 1
            found.append((date(int(year[1]) + month // 13, (month - 1) % 12 + 1, 1), address))
    if not found:
        raise CompanyError("no results on the page that had them")
    return found


def annual_reports(page: str) -> list[tuple[int, str]]:
    """The year each annual report began in, and its address. The newest report can be there twice."""
    found: dict[int, str] = {}
    for heading, link, address in _walk(page):
        words = link if re.search(r"annual report", link, re.IGNORECASE) else heading
        if year := re.search(r"annual report\D*(20\d\d)\s*[-\u2013]\s*20\d\d", words, re.IGNORECASE):
            found.setdefault(int(year[1]), address)
    if not found:
        raise CompanyError("no annual reports on the page that had them")
    return list(found.items())


def _number(when: int, address: str) -> int:
    """Names a file by its time and its address, so a corrected one put up elsewhere is another table."""
    return when * 10000 + crc32(address.encode()) % 10000


@lru_cache(maxsize=1)
def listed() -> Mapping[Table, tuple[str, date | bytes | None]]:
    """Every file the companies list today: its address, with its quarter, or its content if we already have it."""
    day = datetime.now(IST).date()
    found: dict[Table, tuple[str, date | bytes | None]] = {}
    for code, company in COMPANIES.items():
        page = ask(code, "GET", company.results, PAUSE_SECONDS, CompanyError)
        # Saved each day too, as proof that we looked.
        found[code + LIST, int(f"{day:%Y%m%d}")] = company.results, page
        for quarter, address in sorted(results(page.decode("utf-8", "replace"))):
            found[code, _number(int(f"{quarter:%Y%m}"), address)] = address, quarter
        page = ask(code, "GET", company.annual_reports, PAUSE_SECONDS, CompanyError)
        for year, address in sorted(annual_reports(page.decode("utf-8", "replace"))):
            found[code + REPORT, _number(year, address)] = address, None
        # Its address stays the same, so it is looked at once a month.
        found[code + SLIDES, _number(int(f"{day:%Y%m}"), company.presentation)] = company.presentation, None
    return found


def _everything(now: datetime) -> list[Table]:
    reader()  # without it, scanned filings could not be read, and this says how to get it
    return list(listed())


def _tables(now: datetime) -> list[Table]:
    tables = _everything(now)
    recent = sorted({number // 10000 for name, number in tables if name.endswith(REPORT)})[-YEARS_OF_REPORTS:]
    return [(name, number) for name, number in tables if not name.endswith(REPORT) or number // 10000 in recent]


def _fetch(name: str, number: int, keep: Keep) -> Reading:
    address, about = listed()[name, number]
    content = about if isinstance(about, bytes) else ask(name, "GET", address, PAUSE_SECONDS, CompanyError)
    keep(content)
    if about is None and not content.startswith(b"%PDF"):
        raise CompanyError("not a PDF")  # such as a page about maintenance; the next run asks again
    if not isinstance(about, date):
        return Reading([], address=address)
    reading = read_results(name, about, content)
    return replace(reading, address=address)


FILINGS = Feed(
    id="companies", name="Company filings", url="https://www.cpcl.co.in", metric="results", unit="see each row",
    main="CPCL", tables=_tables, fetch=_fetch, links=dict, page={}, decimals=True, frequency="Q",
    measures={code: Measure("results as filed", "see each row", frequency="Q", url=company.results)
              for code, company in COMPANIES.items()},
    attempts=2, history=_everything, once=True, shown=False, describe=describe, workbook=False,
)
