"""US filings of Indian companies as a feed: the list of what each filed, and the yearly figures the SEC has ready.

Source: the data pages of the US Securities and Exchange Commission (SEC), which need no key. The SEC asks every
program to say whose it is, so each question carries the contact line kept in this PC's password store.
"""

from __future__ import annotations

import json
import re
from collections.abc import Iterator
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from functools import cache, lru_cache
from typing import Any, NamedTuple

import keyring
import requests
from keyring.errors import KeyringError

from openbb_vahan.client import IST
from openbb_vahan.feed import Count, Feed, Filing, Item, Keep, Reading, Table, load_page, period_end
from openbb_vahan.polite import ask

LIST_PAGE = "https://data.sec.gov/submissions/CIK{:010}.json"
FIGURES_PAGE = "https://data.sec.gov/api/xbrl/companyfacts/CIK{:010}.json"
FILING_PAGE = "https://www.sec.gov/Archives/edgar/data/{}/{}/{}-index.htm"
KEYRING = ("asofdata-collector", "sec-contact")  # service and name
PAUSE_SECONDS = 0.5  # before every question. The SEC allows ten a second
LIST, FIGURES = " list of filings", " ready-made figures"
IN = " in "  # between a figure's name and its filing, because one look brings the figures of every filing
UNITS = {"USD": ("million US dollars", 6), "USD/shares": ("US dollars a share", 0)}  # filings print dollars in millions
FREQUENCIES = ("A", "H", "Q")  # the periods we keep


class SecError(RuntimeError):
    """The SEC's site did not serve what we expected, or it cannot be asked."""


class Company(NamedTuple):
    """One company, and what its figures are called."""

    cik: int  # its number at the SEC
    yearly: str  # the form of its yearly report
    forms: tuple[str, ...]  # what we list. Forms about named people, and letters, stay out
    standard: str  # its accounting standard, as people write it
    names: str  # the standard's own set of names, in the SEC's figures
    items: dict[str, str]  # our table -> its exact name there. A year without it stays blank


COMPANIES = {
    "Infosys": Company(1067491, "20-F", ("6-K", "20-F"), "IFRS", "ifrs-full", {
        "revenue": "RevenueFromContractsWithCustomers",
        "net_profit": "ProfitLossAttributableToOwnersOfParent",
        "earnings_per_share": "BasicEarningsLossPerShare",
        "total_assets": "Assets",
        "equity": "Equity",
        "operating_cash_flow": "CashFlowsFromUsedInOperatingActivities",
    }),
}


class Listed(NamedTuple):
    """What the SEC lists of a company today."""

    content: bytes | None
    filings: list[Filing]
    error: Exception | None = None  # why it could not be used


def _contact() -> str:
    """Whose program this is. Its text never goes into a message, a file or a log."""
    try:
        line = (keyring.get_password(*KEYRING) or "").strip()
    except KeyringError:
        line = ""
    if not re.fullmatch(r"[ -~]*[^\s@]+@[^\s@]+\.[^\s@]+[ -~]*", line):
        raise SecError("the SEC was not asked, because this PC has no contact line with an email address for it. "
                       f"Run: python -m keyring set {' '.join(KEYRING)}")
    return line


def _ask(address: str) -> bytes:
    return ask("the SEC", "GET", address, PAUSE_SECONDS, SecError, headers={"User-Agent": _contact()})


# Times

def _sunday(year: int, month: int, number: int) -> date:
    """The first, second or later Sunday of a month."""
    first = date(year, month, 1)
    return first + timedelta(days=(6 - first.weekday()) % 7 + 7 * (number - 1))


def _summer(year: int) -> tuple[date, date]:
    """The days New York's clocks go forward and back, since 1987. Windows has no list of these for Python."""
    if year >= 2007:
        return _sunday(year, 3, 2), _sunday(year, 11, 1)
    return _sunday(year, 4, 1), _sunday(year, 11, 1) - timedelta(days=7)


def in_new_york(moment: datetime) -> datetime:
    """The clock there, without a time zone. It changes at 2 am."""
    winter = moment.astimezone(UTC).replace(tzinfo=None) - timedelta(hours=5)
    forward, back = (datetime(day.year, day.month, day.day) for day in _summer(winter.year))
    is_summer = forward + timedelta(hours=2) <= winter < back + timedelta(hours=1)
    return winter + timedelta(hours=is_summer)


def _from_new_york(day: date, hour: int, minute: int, second: int) -> datetime:
    """A time of day there, away from the hours when the clocks change."""
    forward, back = _summer(day.year)
    return datetime(day.year, day.month, day.day, hour, minute, second, tzinfo=UTC) + timedelta(hours=4 if forward <= day < back else 5)


def made_public(filed: date, accepted: datetime) -> datetime:
    """When anybody could first read a filing, in India's time. This is not when we first saw it."""
    there = in_new_york(accepted)
    if (there.hour, there.minute, there.second) == (0, 0, 0):  # only the date is known, so not a moment too early
        return _from_new_york(max(filed, there.date()), 23, 59, 59).astimezone(IST)
    if filed > there.date():  # it came too late in the day
        return _from_new_york(filed, 6, 0, 0).astimezone(IST)
    return accepted.astimezone(IST)


# The list of filings

def read_list(name: str, content: bytes) -> list[Filing]:
    """A company's filings of the forms we want, newest first."""
    company = COMPANIES[name]
    try:
        page = json.loads(content)
        if int(page["cik"]) != company.cik:
            raise SecError("the list is of another company")
        recent = page["filings"]["recent"]
        columns = [recent[column] for column in (
            "accessionNumber", "form", "filingDate", "acceptanceDateTime", "reportDate", "primaryDocDescription")]
        return [Filing(
            number=number, form=form, filed=date.fromisoformat(filed),
            public_at=made_public(date.fromisoformat(filed), datetime.fromisoformat(accepted)),
            address=FILING_PAGE.format(company.cik, number.replace("-", ""), number),
            company=name, about=about, period=date.fromisoformat(period) if period else None, standard=company.standard,
        ) for number, form, filed, accepted, period, about in zip(*columns, strict=True) if form.removesuffix("/A") in company.forms]
    except (ValueError, KeyError, TypeError, AttributeError) as e:
        raise SecError(f"the list of filings has another shape: {type(e).__name__}") from e


@lru_cache(maxsize=1)
def listed() -> dict[str, Listed]:
    """What each company has filed. A refusal stops the whole feed, other trouble costs only that company."""
    found = {}
    for name, company in COMPANIES.items():
        content = None
        try:
            content = _ask(LIST_PAGE.format(company.cik))
            found[name] = Listed(content, read_list(name, content))
        except (SecError, requests.RequestException) as e:
            if content is None and isinstance(e, SecError):
                raise
            found[name] = Listed(content, [], e)
    return found


def _yearly(name: str) -> list[Filing]:
    return [filing for filing in listed()[name].filings if filing.form.removesuffix("/A") == COMPANIES[name].yearly]


def _tables(now: datetime) -> list[Table]:
    """Each list, and the figures as of the last Sunday or yearly filing, whichever is later.

    The figures can be ready some days after the filing, so every Sunday looks again.
    """
    today = now.astimezone(IST).date()
    sunday = today - timedelta(days=(today.weekday() + 1) % 7)
    tables = []
    for name, found in listed().items():
        tables.append((name + LIST, int(f"{today:%Y%m%d}")))
        if not found.error:
            look = max([sunday, *(filing.filed for filing in _yearly(name) if filing.filed <= today)])
            tables.append((name + FIGURES, int(f"{look:%Y%m%d}")))
    return tables


# The figures

@cache
def ready_made(name: str) -> bytes:
    return _ask(FIGURES_PAGE.format(COMPANIES[name].cik))


def _period(start: str | None, end: str, year_ends: int) -> tuple[str, date] | None:
    """The frequency and first day of a number's own period, or None if we do not keep such periods.

    year_ends: the last month of the company's year. A level, such as assets, has only the day it was taken. It
    belongs to the year or quarter that ended then.
    """
    last = date.fromisoformat(end)
    if start:
        first = date.fromisoformat(start)
        wanted: tuple[str, ...] = FREQUENCIES
    else:
        months = 12 if last.month == year_ends else 3
        ends = last.year * 12 + last.month - months  # counted from January of year 0
        first = date(ends // 12, ends % 12 + 1, 1)
        wanted = ("A",) if months == 12 else ("Q",)
    for frequency in wanted:
        try:
            if period_end(frequency, first) == last:
                return frequency, first
        except ValueError:
            continue
    return None


def _facts(content: bytes, company: Company) -> dict[str, Any]:
    """The figures of a company, by the names of its accounting standard."""
    try:
        page = json.loads(content, parse_float=Decimal)
        if int(page["cik"]) != company.cik:
            raise SecError("the figures are of another company")
        facts: dict[str, Any] = page["facts"][company.names]
        return facts
    except (ValueError, KeyError, TypeError) as e:
        raise SecError(f"the figures have another shape: {type(e).__name__}") from e


def _values(facts: dict[str, Any], concept: str) -> Iterator[tuple[str, dict[str, Any]]]:
    for unit, rows in facts.get(concept, {}).get("units", {}).items():
        if unit not in UNITS:
            raise SecError(f"{concept} is in a unit we do not know: {unit}")
        for row in rows:
            yield unit, row


def read_figures(name: str, content: bytes, filings: list[Filing]) -> Reading:
    """Every filing's own version of each figure. filings: the company's yearly ones."""
    company = COMPANIES[name]
    facts = _facts(content, company)
    known = {filing.number: filing for filing in filings}
    counts: dict[tuple[str, str, date, str], Count] = {}
    odd = 0
    for concept in company.items.values():
        for unit, row in _values(facts, concept):
            filing = known.get(row["accn"])
            if filing is None:
                continue
            period = _period(row.get("start"), row["end"], year_ends=3)
            if period is None:
                odd += 1
                continue
            frequency, start = period
            words, millions = UNITS[unit]
            value = Decimal(row["val"]).scaleb(-millions)
            count = Count(f"{concept}{IN}{filing.number}", start, value, filing.public_at, words, frequency)
            if counts.setdefault((count.name, words, start, frequency), count) != count:
                raise SecError(f"{concept} has two values for the period to {row['end']} in one filing")
    used = {row["accn"] for concept in facts for rows in facts[concept]["units"].values() for row in rows}
    return Reading(
        list(counts.values()), address=FIGURES_PAGE.format(company.cik), odd_periods=odd,
        needs_review=list(_missing(company, filings, used, {count.name for count in counts.values()})),
        filings=[filing for filing in filings if filing.number in used])


def _missing(company: Company, filings: list[Filing], used: set[str], found: set[str]) -> Iterator[str]:
    """What a yearly filing does not have. Those from before the SEC had any figures are left out."""
    first = min((filing.filed for filing in filings if filing.number in used), default=date.max)
    for filing in filings:
        if filing.filed < first:
            continue
        if filing.number not in used:
            yield f"the {filing.form} filed on {filing.filed} has no ready-made figures yet"
            continue
        for item, concept in company.items.items():
            if f"{concept}{IN}{filing.number}" not in found:
                yield f"{item}: no {concept} in the {filing.form} filed on {filing.filed}"


def _fetch(table: str, number: int, keep: Keep) -> Reading:
    name = next(name for name in COMPANIES if table in (name + LIST, name + FIGURES))
    found = listed()[name]
    if table.endswith(FIGURES):
        content = ready_made(name)
        keep(content)
        return read_figures(name, content, _yearly(name))
    if found.content is not None:
        keep(found.content)
    if found.error:
        raise found.error
    return Reading([], address=LIST_PAGE.format(COMPANIES[name].cik))


def _describe(table: str, entity: str) -> Item:
    name = table.removesuffix(FIGURES)
    concept = entity.split(IN)[0]
    item = next(item for item, known in COMPANIES[name].items.items() if known == concept)
    return Item(item, f"{name}, group, {COMPANIES[name].standard}", name)


def _list_of(table: str, content: bytes) -> list[Filing] | None:
    return read_list(table.removesuffix(LIST), content) if table.endswith(LIST) else None


SEC = Feed(
    id="sec", number=5, name="US Securities and Exchange Commission filings", url="https://www.sec.gov/search-filings",
    metric="figures as filed", unit="see each row", main="Infosys", tables=_tables, fetch=_fetch, links=dict,
    page=load_page("sec"), additive=False, frequency="A", decimals=True, time_limit=20 * 60, attempts=2, once=True, looks=LIST,
    run="morning", describe=_describe, filing_of=lambda entity: entity.split(IN)[1], list_of=_list_of,
)
