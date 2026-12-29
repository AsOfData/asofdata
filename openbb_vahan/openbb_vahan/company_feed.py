"""Companies' own filings as a feed: the results of each quarter, annual reports and presentations.

A company is in here only once somebody has read its site's terms and they allow this. Every file is asked for once.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Iterator, Mapping
from dataclasses import replace
from datetime import date, datetime
from functools import lru_cache
from html import unescape
from typing import NamedTuple
from urllib.parse import urljoin, urlsplit
from zlib import crc32

import pypdfium2  # type: ignore[import-untyped]
import requests

from openbb_vahan.client import IST
from openbb_vahan.company_results import KINDS, describe, read_results, reader
from openbb_vahan.feed import Feed, Keep, Measure, Reading, SourceRefused, Table, load_page
from openbb_vahan.polite import ask
from openbb_vahan.quotes import promises

PAUSE_SECONDS = 5  # before every question
YEARS_OF_REPORTS = 2  # annual reports in a normal run; the rest come with --history
# Annual reports were saved as "annual report" before promises were read from them. Another name reads them once more.
LIST, REPORT, SLIDES = " list of filings", " yearly report", " presentation"
LAST_MONTHS = {"mar": 1, "jun": 4, "sep": 7, "dec": 10}  # the month a quarter ends in, and the one it began in


class CompanyError(RuntimeError):
    """The company's site did not serve what we expected."""


class Filing(NamedTuple):
    """A results file on a company's page."""

    quarter: date  # its first day
    address: str
    kinds: tuple[str, ...] = tuple(KINDS)  # some companies file the group's results by themselves


class File(NamedTuple):
    """Something a company lists today."""

    address: str
    filing: Filing | None = None
    content: bytes | None = None  # if we already have it
    error: Exception | None = None  # why it could not be used


def _walk(page: str) -> Iterator[tuple[str, str, str]]:
    """Each PDF on a page: the heading it is under, the words of its link, and its address."""
    heading = ""
    for title, address, link in re.findall(r'(?s)<h\d[^>]*>(.*?)</h\d>|<a\s[^>]*href="([^"]+\.pdf)"[^>]*>(.*?)</a>', page):
        words = _words(title or link)
        if address:
            yield heading, words, unescape(address)
        else:
            heading = words


def _words(html: str) -> str:
    return " ".join(re.sub(r"<[^>]*>", " ", unescape(html)).split())


def results(page: str) -> list[Filing]:
    """Links called Quarter 1, under the financial year."""
    found = []
    for heading, link, address in _walk(page):
        year, number = re.match(r"Financial Year (20\d\d)", heading), re.fullmatch(r"Quarter ([1-4])", link)
        if year and number:
            found.append(Filing(_quarter(int(year[1]), int(number[1])), address))
    return found


def _quarter(year: int, number: int) -> date:
    """The first day of a quarter of a financial year that began in April."""
    month = number * 3 + 1
    return date(year + month // 13, (month - 1) % 12 + 1, 1)


def dated_results(page: str) -> list[Filing]:
    """Links that say, or stand after words that say, when the period of the results ended."""
    found = []
    before = ""
    for address, link, text in re.findall(r'(?is)<a\s[^>]*?href="([^"]+\.pdf)"[^>]*>(.*?)</a>|<[^>]*>|([^<]+)', page):
        if not address:
            before = _words(text) or before
            continue
        title = before if _words(link).lower().startswith("view") else _words(link)
        ended = re.search(rf"({'|'.join(LAST_MONTHS)})[a-z]*[^a-z]*?(20\d\d)", title, re.IGNORECASE)
        if ended and re.search(r"\bresults\b", title, re.IGNORECASE):
            kinds = tuple(kind for kind in KINDS if kind in title.lower())
            found.append(Filing(date(int(ended[2]), LAST_MONTHS[ended[1].lower()], 1), unescape(address), kinds or tuple(KINDS)))
    return found


def board_meetings(page: str) -> list[Filing]:
    """What a board decided, under the financial year and the quarter. The results are part of it."""
    found = []
    year = number = None
    for title, address, link in re.findall(r'(?is)<h[56][^>]*>(.*?)</h[56]>|<a\s[^>]*?href="([^"]+\.pdf)"[^>]*>(.*?)</a>', page):
        words = _words(title or link)
        if not address:
            quarter = re.fullmatch(r"Q([1-4])", words)
            if not quarter:
                year = re.fullmatch(r"(20\d\d)-\d\d", words)
            number = quarter
        elif year and number and re.match(r"outcome of (board meeting|bm)$", words, re.IGNORECASE):
            found.append(Filing(_quarter(int(year[1]), int(number[1])), unescape(address)))
    return found


class Company(NamedTuple):
    """Where a company puts its filings, and what they hold."""

    results: str
    find: Callable[[str], list[Filing]]  # the results on that page
    annual_reports: str = ""
    presentation: str = ""  # one address, whose file changes
    refiner: bool = False
    sells: str = ""  # PPAC's name for its main product


# Before a company is added, somebody reads what its site says about copying. On 27 and 28 Dec 2026 none of these had a
# rule against it, and nothing there blocked us.
LUBRICANTS = "Lubricants & Greases"
COMPANIES = {
    "CPCL": Company("https://www.cpcl.co.in/investors/financials/financial-performance/", results,
                    "https://www.cpcl.co.in/investors/financials/annual-reports/",
                    "https://pms.cpcl.co.in/GemRequirements/OHCUBLE/Investor.pdf", refiner=True),
    # Its older years are behind addresses with a question mark, which its robots.txt asks us not to visit.
    "Veedol": Company("https://www.veedolindia.com/investor/financial-results", dated_results, sells=LUBRICANTS),
    "Gandhar Oil": Company("https://gandharoil.com/investor-relations/financial-statements/", dated_results, sells=LUBRICANTS),
    "Panama Petrochem": Company("https://panamapetro.com/investor/1/98765432", dated_results, sells=LUBRICANTS),
    # Its older results are on Google Drive, which we leave alone.
    "Agarwal Industrial": Company("https://aicltd.in/investor-relation/", board_meetings, sells="Bitumen"),
}
_refused: dict[str, str] = {}  # companies whose site refused us in this run, which are not asked again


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


def _ask(code: str, address: str) -> bytes:
    """One answer from a company's site. After a refusal we leave that site alone, and go on with the others."""
    if code not in _refused:
        try:
            return ask(code, "GET", address, PAUSE_SECONDS, CompanyError)
        except SourceRefused as e:
            _refused[code] = str(e)
    raise CompanyError(f"{code} refused us, so it is not asked again in this run: {_refused[code]}")


def _own(company: Company, address: str) -> str | None:
    """The full address of a file, if it is on the company's own site."""
    full = urljoin(company.results, address.strip())
    site, own = (urlsplit(url) for url in (full, company.results))
    same = (site.hostname or "").removeprefix("www.") == (own.hostname or "").removeprefix("www.")
    return full if same and site.scheme == "https" else None


def _listed_by(code: str, company: Company, day: date) -> dict[Table, File]:
    """What one company lists. Trouble with a page is told by the table of that page, and costs only its own files."""
    found: dict[Table, File] = {}
    listing = code + LIST, int(f"{day:%Y%m%d}")  # saved each day too, as proof that we looked
    page = None
    try:
        page = _ask(code, company.results)
        filings = [filing._replace(address=own) for filing in company.find(page.decode("utf-8", "replace"))
                   if (own := _own(company, filing.address))]
        if not filings:
            raise CompanyError("no results on the page that had them")
        found[listing] = File(company.results, content=page)
        for filing in sorted(filings):
            found[code, _number(int(f"{filing.quarter:%Y%m}"), filing.address)] = File(filing.address, filing)
        if company.annual_reports:
            reports = annual_reports(_ask(code, company.annual_reports).decode("utf-8", "replace"))
            for year, address in sorted(reports):
                if own := _own(company, address):
                    found[code + REPORT, _number(year, own)] = File(own)
    except (CompanyError, requests.RequestException) as e:
        found[listing] = File(company.results, content=page, error=e)
    if company.presentation and code not in _refused:
        # Its address stays the same, so it is looked at once a month.
        found[code + SLIDES, _number(int(f"{day:%Y%m}"), company.presentation)] = File(company.presentation)
    return found


@lru_cache(maxsize=1)
def listed() -> Mapping[Table, File]:
    """Every file the companies list today."""
    _refused.clear()
    day = datetime.now(IST).date()
    return {table: file for code, company in COMPANIES.items() for table, file in _listed_by(code, company, day).items()}


def _everything(now: datetime) -> list[Table]:
    reader()  # without it, scanned filings could not be read, and this says how to get it
    return list(listed())


def _tables(now: datetime) -> list[Table]:
    tables = _everything(now)
    recent = sorted({number // 10000 for name, number in tables if name.endswith(REPORT)})[-YEARS_OF_REPORTS:]
    return [(name, number) for name, number in tables if not name.endswith(REPORT) or number // 10000 in recent]


def _texts(content: bytes) -> list[str]:
    """The words of each page. Annual reports have hundreds, so this uses the quicker of our two readers."""
    try:
        with pypdfium2.PdfDocument(content) as document:
            return [page.get_textpage().get_text_range() for page in document]
    except pypdfium2.PdfiumError as e:
        raise CompanyError(f"the PDF cannot be read: {e}") from e


def _fetch(name: str, number: int, keep: Keep) -> Reading:
    file = listed()[name, number]
    code = next(code for code in COMPANIES if name == code or name.startswith(f"{code} "))
    content = file.content
    if content is None:
        if file.error:
            raise file.error
        content = _ask(code, file.address)
    keep(content)
    if file.error:
        raise file.error
    if file.content is None and file.filing is None and not content.startswith(b"%PDF"):
        raise CompanyError("not a PDF")  # such as a page about maintenance; the next run asks again
    if name.endswith(REPORT):
        year = number // 10000
        drafts = promises(_texts(content), f"Annual report {year}-{(year + 1) % 100:02}", after=date(year + 1, 3, 31), company=code)
        return Reading([], address=file.address, drafts=drafts)
    if file.filing is None:
        return Reading([], address=file.address)
    reading = read_results(code, file.filing.quarter, content, kinds=file.filing.kinds, refiner=COMPANIES[code].refiner)
    return replace(reading, address=file.address)


def _reread(name: str, number: int, content: bytes) -> Reading:
    """A saved results file again. Its number begins with the year and month in which its quarter began."""
    if name not in COMPANIES:
        raise ValueError(f"{name}: only results can be read again")
    quarter = date(number // 1000000, number // 10000 % 100, 1)
    return read_results(name, quarter, content, refiner=COMPANIES[name].refiner)


FILINGS = Feed(
    id="companies", name="Company filings", url="https://www.cpcl.co.in", metric="results", unit="see each row",
    main="CPCL", tables=_tables, fetch=_fetch, links=dict, page=load_page("companies"), decimals=True, frequency="Q",
    measures={code: Measure("results as filed", "see each row", frequency="Q", url=company.results)
              for code, company in COMPANIES.items()},
    sells={code: company.sells for code, company in COMPANIES.items() if company.sells},
    attempts=2, history=_everything, reread=_reread, once=True, describe=describe, workbook=False,
)
