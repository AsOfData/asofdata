"""What the collector and the dashboard need to know about a source of data."""

from __future__ import annotations

import calendar
import json
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any

Table = tuple[str, int]  # a breakdown and a year, such as ("maker", 2026)
Keep = Callable[[bytes], None]
Link = dict[str, str]  # one row of a company map: nse_symbol, listed_parent, relation, verified, note and dates
Links = dict[str, list[Link]]  # name at the source -> the listed company behind it, one row for each stretch of time

FREQUENCIES = {"D": "daily", "M": "monthly", "Q": "quarterly", "H": "half-yearly", "A": "yearly"}  # the codes FRED uses
RUNS = ("evening", "morning")  # when a feed is collected; schedule.py has the hours


class SourceRefused(RuntimeError):
    """The site will not serve us. The feed stops for this run, because asking again would be rude."""


def _check_frequency(frequency: str) -> None:
    if frequency not in FREQUENCIES:
        raise ValueError(f"{frequency!r} is not one of {', '.join(FREQUENCIES)}")


def period_end(frequency: str, start: date, own_years: bool = False) -> date:
    """The last day of the period that starts on this day.

    own_years: whether a quarter can start in any month, as some companies' years do.
    """
    if frequency == "D":
        return start
    if start.day != 1 or (frequency == "Q" and start.month % 3 != 1 and not own_years):
        raise ValueError(f"{start} does not start a period")
    if frequency == "A":  # a year can start in any month, as financial years do
        return start.replace(year=start.year + 1) - timedelta(days=1)
    months = {"M": 1, "Q": 3, "H": 6}[frequency]
    years, month = divmod(start.month + months - 2, 12)
    year = start.year + years
    return date(year, month + 1, calendar.monthrange(year, month + 1)[1])


def link_on(links: Links, name: str, day: date) -> Link | None:
    """The company a name belonged to on a day. valid_from and valid_to are both included; empty means no limit."""
    for link in links.get(name, []):
        if (link["valid_from"] or "0001-01-01") <= day.isoformat() <= (link["valid_to"] or "9999-12-31"):
            return link
    return None


def load_page(feed_id: str) -> dict[str, Any]:
    """A feed's wording for the dashboard, from feed_pages/<id>.json."""
    path = Path(__file__).resolve().parent / "feed_pages" / f"{feed_id}.json"
    page: dict[str, Any] = json.loads(path.read_text(encoding="utf-8"))
    return page


@dataclass(frozen=True)
class Count:
    """One number as the source gives it."""

    name: str
    period_start: date  # the day itself, or the first day of the month, quarter or year
    value: int | Decimal  # never a float, which cannot hold a number like 0.1 exactly
    # When the source says it published this number, with a time zone. Leave it out if the source does not say.
    # If it gives only a date, use the last second of that day there, so no number looks public too early.
    published_at: datetime | None = None
    unit: str | None = None  # if it is not the same for the whole table
    frequency: str | None = None  # the same

    def __post_init__(self) -> None:
        if self.frequency is not None:
            _check_frequency(self.frequency)


@dataclass(frozen=True)
class Measure:
    """What one table's numbers are, in a feed whose tables differ. The words mean the same as in Feed."""

    metric: str
    unit: str
    additive: bool = True
    frequency: str = "M"
    url: str | None = None  # the page this table is on, if it has its own

    def __post_init__(self) -> None:
        _check_frequency(self.frequency)


@dataclass(frozen=True)
class Recovered:
    """Where a report stands in time, by its file name or its own date. None of this is when we saw it."""

    uploaded_at: datetime  # with a time zone; some files were put up again later than this report first came out
    report: date  # the first day of the month it is about
    older_date: date | None = None  # an earlier date that is also in the file name
    basis: str = "file name"  # what says so


@dataclass(frozen=True)
class Draft:
    """A sentence from a document, exactly as it is there. It counts only once a person has approved it."""

    kind: str  # statement, or promise
    said: str
    about: str = ""  # the sentence before it, because "it will be ready in May" does not say what
    said_on: date | None = None  # by the document's own date
    said_by: str = ""
    document: str = ""
    page: int | None = None
    companies: list[str] = field(default_factory=list)
    topics: list[str] = field(default_factory=list)
    due: str | None = None  # the words that say until when
    due_by: date | None = None  # the last day these allow


@dataclass(frozen=True)
class Filing:
    """A paper that a company gave to an official register."""

    number: str
    form: str
    filed: date  # the register's own date for it
    public_at: datetime  # when anybody could first read it, with a time zone
    address: str
    company: str
    about: str = ""
    period: date | None = None  # the last day of what it reports on
    standard: str | None = None  # accounting standard
    board_time: datetime | None = None  # when the board approved it, if the paper says so
    board_day: date | None = None  # the same, if it gives only the day


@dataclass(frozen=True)
class Reading:
    """A table's numbers, with what the source says about the whole file."""

    counts: list[Count]
    modified: date | None = None  # the source's own date for the file, which is not when we saw it
    status: str | None = None  # such as provisional
    recovered: Recovered | None = None  # for an old report
    address: str | None = None  # of the file itself, if the table's page has many
    from_scans: list[str] = field(default_factory=list)  # names of counts read from a picture, not from text
    needs_review: list[str] = field(default_factory=list)  # parts that a person must look at, and why
    drafts: list[Draft] = field(default_factory=list)
    decision: dict[str, Any] | None = None  # what a person decided about a draft
    papers: dict[str, list[str]] = field(default_factory=dict)  # a filing's number -> the subjects of its papers
    filings: list[Filing] = field(default_factory=list)  # those the numbers are from, in a feed with `filing_of`
    odd_periods: int = 0  # numbers left out because their period is not a quarter, half year or year
    again: bool = False  # whether this is another reading of a file we had already read


@dataclass(frozen=True)
class Item:
    """What a row is, for the JSON and Excel files."""

    dataset: str
    name: str  # the same through renames at the source
    company: str | None = None
    is_total: bool = False  # whether it adds up other rows


@dataclass(frozen=True)
class Feed:
    """One source of data: how to collect it, and how to show it."""

    id: str  # the name it is archived under
    number: int  # shown beside its name. It is permanent: never change it, and never give it to another feed
    name: str  # what people call it
    url: str  # where the numbers come from
    metric: str
    unit: str
    main: str  # the breakdown whose names are linked to listed companies
    tables: Callable[[datetime], list[Table]]  # what a full run at that time collects
    # Reads one table. It must give the exact original file to `keep` before reading it, and raise an
    # error if anything about the table looks wrong. The collector does everything else.
    fetch: Callable[[str, int, Keep], list[Count] | Reading]
    links: Callable[[], Links]
    page: dict[str, Any]  # its wording for the dashboard, and the kind of Workbench it needs; see feed_pages
    # Whether its numbers may be added, across names and periods. Counts and sales may. Prices, rates and
    # levels, such as stock at the end of a month, may not.
    additive: bool = True
    frequency: str = "M"  # a key of FREQUENCIES
    decimals: bool = False  # whether its numbers can have decimals; do not change it once a feed has data
    time_limit: float = 30 * 60  # seconds for all its tables together, so a stuck source cannot hold up the next feed
    attempts: int = 3  # tries at each table
    wait: float = 30  # seconds between tries
    measures: dict[str, Measure] = field(default_factory=dict)  # for each breakdown that is not as described above
    history: Callable[[datetime], list[Table]] | None = None  # every table there is, for a first run with --history
    reread: Callable[[str, int, bytes], Reading] | None = None  # reads a saved original again; see reread.py
    recover: Callable[[datetime], list[Table]] | None = None  # old reports, saved once with --recover
    recover_limit: float = 6 * 60 * 60  # seconds for those; a run that stops here goes on at the next
    # What a breakdown's row is. A feed that has this gets JSON and Excel files after each run.
    describe: Callable[[str, str], Item] | None = None
    # Units of numbers that a source prints with more digits in one report than in another, and the fewest it uses:
    # 0.1 is one decimal. Every number is kept as printed. A difference that comes only from fewer digits is marked.
    printed_to: dict[str, Decimal] = field(default_factory=dict)
    once: bool = False  # whether its files never change, so that one we have saved is not asked for again
    looks: str = ""  # with `once`: how the names of its lists of files end. Every run looks at those again
    own_years: bool = False  # whether its quarters can start in any month, as some companies' years do
    # For a feed whose one table holds the numbers of many filings: the number of the filing a row is from. Each
    # filing is then a version of its own, known from when that filing became public.
    filing_of: Callable[[str], str] | None = None
    # Reads a saved list of filings, for the Excel file. It gets a way to read the file, because most files are no list.
    list_of: Callable[[str, Callable[[], bytes]], list[Filing] | None] | None = None
    # What a run collects, from the lists of files it has saved, or None if they are not all there. With this, a later look
    # at a finished run asks the source nothing.
    tables_from: Callable[[datetime, Callable[[Table], bytes | None]], list[Table] | None] | None = None
    run: str = "evening"  # which of the RUNS collects it
    workbook: bool = True  # whether it has an Excel file of its own, besides the JSON
    beside: Feed | None = None  # companies' own figures, which this feed's Excel file sets against its official ones
    quotes: tuple[Feed, ...] = ()  # feeds whose drafts of promises and statements are in this feed's Excel file
    sells: dict[str, str] = field(default_factory=dict)  # a company -> the official name of the fuel it mainly sells

    def __post_init__(self) -> None:
        _check_frequency(self.frequency)
        if self.number < 1:
            raise ValueError("number must be 1 or more")
        if self.run not in RUNS:
            raise ValueError(f"run must be one of {', '.join(RUNS)}")
        if self.time_limit <= 0 or self.attempts < 1 or self.wait < 0:
            raise ValueError("time_limit must be above 0, attempts at least 1, and wait not below 0")

    def is_look(self, dimension: str) -> bool:
        """Whether a table is only a look at what the source lists."""
        return bool(self.looks) and dimension.endswith(self.looks)

    def measure(self, dimension: str) -> Measure:
        """What the numbers of one breakdown are."""
        return self.measures.get(dimension) or Measure(self.metric, self.unit, self.additive, self.frequency, self.url)
