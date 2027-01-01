"""US filings of Indian companies as a feed: the list of what each filed, and the figures the SEC has ready.

Source: the data pages of the US Securities and Exchange Commission (SEC), which need no key. The SEC asks every
program to say whose it is, so each question carries the contact line kept in this PC's password store.
"""

from __future__ import annotations

import json
import re
from collections.abc import Callable, Iterator
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from functools import cache
from typing import Any, NamedTuple

import keyring
import requests
from keyring.errors import KeyringError

from openbb_vahan.client import IST
from openbb_vahan.feed import Count, Feed, Filing, Item, Keep, Reading, Table, load_page, period_end
from openbb_vahan.polite import ask

LIST_PAGE = "https://data.sec.gov/submissions/CIK{:010}.json"
OLDER_PAGE = "https://data.sec.gov/submissions/{}"
FIGURES_PAGE = "https://data.sec.gov/api/xbrl/companyfacts/CIK{:010}.json"
FILING_PAGE = "https://www.sec.gov/Archives/edgar/data/{}/{}/{}-index.htm"
KEYRING = ("asofdata-collector", "sec-contact")  # service and name
PAUSE_SECONDS = 0.5  # before every question. The SEC allows ten a second
LIST, OLDER, CLOSED, FIGURES = " list of filings", " older filings", " filings until it left the US", " ready-made figures"
IN = " in "  # between a figure's name and its filing, because one look brings the figures of every filing
MILLIONS = 6  # filings print money in millions
UNITS = {  # the SEC's name -> ours, the currency, and how many digits to move
    "USD": ("million US dollars", "USD", MILLIONS), "USD/shares": ("US dollars a share", "USD", 0),
    "INR": ("million rupees", "INR", MILLIONS), "INR/shares": ("rupees a share", "INR", 0)}
CONVERTED = " (the company's conversion)"  # Indian companies also print the newest year in dollars
FREQUENCIES = ("A", "H", "Q")  # the periods we keep
INDIAN, AMERICAN = ("6-K", "20-F"), ("8-K", "10-Q", "10-K")  # we list these. Forms about named people, and letters, stay out
REPORTS = ("20-F", "10-Q", "10-K")  # the ones the SEC makes figures from


class SecError(RuntimeError):
    """The SEC's site did not serve what we expected, or it cannot be asked."""


class Company(NamedTuple):
    """One company, and what its figures are called."""

    cik: int  # its number at the SEC
    label: str  # how its figures are named
    items: dict[str, str]  # our table -> its exact name at the SEC. A period without it stays blank
    names: str = "ifrs-full"  # the SEC's set of names for its accounting standard
    forms: tuple[str, ...] = INDIAN
    currency: str = "INR"
    year_ends: int = 3  # the month
    left: date | None = None  # its last filing, if it is no longer listed there. It is then asked for once

    @property
    def standard(self) -> str:
        return {"ifrs-full": "IFRS", "us-gaap": "US GAAP"}[self.names]


def _ifrs(revenue: str, **more: str) -> dict[str, str]:
    return {"revenue": revenue, "net_profit": "ProfitLossAttributableToOwnersOfParent", "earnings_per_share": "BasicEarningsLossPerShare",
            "total_assets": "Assets", "equity": "Equity", "operating_cash_flow": "CashFlowsFromUsedInOperatingActivities", **more}


ALL_EQUITY = "StockholdersEquityIncludingPortionAttributableToNoncontrollingInterest"  # as IFRS counts it
REVENUE = "RevenueFromContractWithCustomerExcludingAssessedTax"


def _us(revenue: str, equity: str, **more: str) -> dict[str, str]:
    return {"revenue": revenue, "net_profit": "NetIncomeLoss", "earnings_per_share": "EarningsPerShareBasic", "total_assets": "Assets",
            "equity": equity, "operating_cash_flow": "NetCashProvidedByUsedInOperatingActivities", **more}


def _peer(cik: int, name: str, items: dict[str, str], year_ends: int = 12) -> Company:
    """An overseas rival of Indian IT companies. It is never linked to one of them."""
    return Company(cik, f"Overseas peer: {name}", items, "us-gaap", AMERICAN, "USD", year_ends)


COMPANIES = {
    "Infosys": Company(1067491, "Infosys, group", _ifrs("RevenueFromContractsWithCustomers"), currency="USD"),
    "Wipro": Company(1123799, "Wipro, group", _ifrs("Revenue")),
    "HDFC Bank": Company(1144967, "HDFC Bank, group", _us("Revenues", ALL_EQUITY, deposits="Deposits"), "us-gaap"),
    "Dr. Reddy's": Company(1135951, "Dr. Reddy's, group", _ifrs("Revenue")),
    # Hindalco owns all of it, so it has no shares to give earnings for. Its figures are not Hindalco's.
    "Novelis": Company(1304280, "Novelis", {k: v for k, v in _us(REVENUE, ALL_EQUITY).items() if k != "earnings_per_share"},
                       "us-gaap", AMERICAN, "USD"),
    "Tata Motors": Company(926042, "Tata Motors, group", _ifrs("Revenue"), left=date(2024, 1, 24)),
    "Vedanta": Company(1370431, "Vedanta, group", _ifrs("Revenue", net_profit="ProfitLossAttributableToOrdinaryEquityHoldersOfParentEntity"),
                       left=date(2022, 12, 1)),
    "Accenture": _peer(1467373, "Accenture", _us("Revenues", ALL_EQUITY), year_ends=8),
    "Cognizant": _peer(1058290, "Cognizant", _us("Revenues", "StockholdersEquity")),
    "EPAM": _peer(1352010, "EPAM", _us(REVENUE, "StockholdersEquity")),
    "Genpact": _peer(1398659, "Genpact", _us(REVENUE, "StockholdersEquity")),
}


class Listed(NamedTuple):
    """What the SEC lists of a company today."""

    content: bytes | None
    filings: list[Filing]
    older: tuple[str, ...] = ()  # the files that hold those before these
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

def _filings(name: str, columns: dict[str, list[str]]) -> list[Filing]:
    """The filings of the forms we want, from the columns of a list, newest first."""
    company = COMPANIES[name]
    rows = zip(*(columns[column] for column in (
        "accessionNumber", "form", "filingDate", "acceptanceDateTime", "reportDate", "primaryDocDescription")), strict=True)
    return [Filing(
        number=number, form=form, filed=date.fromisoformat(filed),
        public_at=made_public(date.fromisoformat(filed), datetime.fromisoformat(accepted)),
        address=FILING_PAGE.format(company.cik, number.replace("-", ""), number),
        company=name, about=about, period=date.fromisoformat(period) if period else None, standard=company.standard,
    ) for number, form, filed, accepted, period, about in rows if _kind(form) in company.forms]


def _kind(form: str) -> str:
    """The form, without the mark of a corrected version."""
    return form.removesuffix("/A")


def read_list(name: str, content: bytes) -> Listed:
    """What the SEC lists of a company. An older file has only the columns, and does not say whose they are."""
    try:
        page = json.loads(content)
        if "filings" not in page and "accessionNumber" in page:
            return Listed(content, _filings(name, page))
        if int(page["cik"]) != COMPANIES[name].cik:
            raise SecError("the list is of another company")
        return Listed(content, _filings(name, page["filings"]["recent"]), tuple(file["name"] for file in page["filings"]["files"]))
    except (ValueError, KeyError, TypeError, AttributeError) as e:
        raise SecError(f"the list of filings has another shape: {type(e).__name__}") from e


@cache
def _look(name: str) -> Listed:
    """What a company has filed. A refusal stops the whole feed, other trouble costs only this company."""
    content = None
    try:
        content = _ask(LIST_PAGE.format(COMPANIES[name].cik))
        return read_list(name, content)
    except (SecError, requests.RequestException) as e:
        return Listed(content, [], error=e)


@cache
def _older(file: str) -> bytes:
    return _ask(OLDER_PAGE.format(file))


def listed() -> dict[str, Listed]:
    """The companies that still file, and what each has filed."""
    _contact()  # without it nobody is asked
    return {name: _look(name) for name, company in COMPANIES.items() if not company.left}


def new_run() -> None:
    """Forget what the SEC answered."""
    for held in (_look, _older, ready_made):
        held.cache_clear()


def _plan(now: datetime, found: dict[str, Listed]) -> list[Table]:
    """Each list, and the figures as of the last Sunday or report, whichever is later.

    The figures can be ready some days after the filing, so every Sunday looks again.
    """
    today = now.astimezone(IST).date()
    sunday = today - timedelta(days=(today.weekday() + 1) % 7)
    tables = []
    for name, held in found.items():
        tables.append(_list_today(name, now))
        if not held.error:
            look = max([sunday, *(filing.filed for filing in held.filings if _kind(filing.form) in REPORTS and filing.filed <= today)])
            tables.append((name + FIGURES, int(f"{look:%Y%m%d}")))
    gone = {name: int(f"{company.left:%Y%m%d}") for name, company in COMPANIES.items() if company.left}
    return tables + [(name + kind, day) for name, day in gone.items() for kind in (CLOSED, FIGURES)]


def _list_today(name: str, now: datetime) -> Table:
    return name + LIST, int(f"{now.astimezone(IST):%Y%m%d}")


def _tables(now: datetime) -> list[Table]:
    return _plan(now, listed())


def _tables_from(now: datetime, saved: Callable[[Table], bytes | None]) -> list[Table] | None:
    """The same from the lists that this run saved, or None if one is not there."""
    found = {}
    for name, company in COMPANIES.items():
        if not company.left:
            content = saved(_list_today(name, now))
            if content is None:
                return None
            found[name] = read_list(name, content)
    return _plan(now, found)


def _history(now: datetime) -> list[Table]:
    """The older files of filings too."""
    tables = _tables(now)
    return tables + [(name + OLDER, number) for name in COMPANIES for number in range(1, len(_look(name).older) + 1)]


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
            if period_end(frequency, first, own_years=True) == last:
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


def _is_wanted(company: Company, row: dict[str, Any]) -> bool:
    return _kind(row["form"]) in company.forms


def _known(name: str, facts: dict[str, Any], found: Listed) -> dict[str, Filing]:
    """A company's filings by number. The older files are asked for only if a figure is from one of them."""
    company = COMPANIES[name]
    known = {filing.number: filing for filing in found.filings}
    needed = {row["accn"] for concept in company.items.values() for _, row in _values(facts, concept) if _is_wanted(company, row)}
    for file in found.older:
        if needed <= known.keys():
            break
        known |= {filing.number: filing for filing in read_list(name, _older(file)).filings}
    return known


def read_figures(name: str, content: bytes, found: Listed) -> Reading:
    """Every filing's own version of each figure."""
    company = COMPANIES[name]
    facts = _facts(content, company)
    known = _known(name, facts, found)
    counts: dict[tuple[str, str, date, str], Count] = {}
    odd = 0
    unlisted = set()
    named = set()  # what each filing has, also for a period we do not keep
    for concept in company.items.values():
        for unit, row in _values(facts, concept):
            filing = known.get(row["accn"])
            if filing is None:
                unlisted |= {row["accn"]} if _is_wanted(company, row) else set()
                continue
            named.add(f"{concept}{IN}{filing.number}")
            period = _period(row.get("start"), row["end"], company.year_ends)
            if period is None:
                odd += 1
                continue
            frequency, start = period
            words, currency, move = UNITS[unit]
            words += "" if currency == company.currency else CONVERTED
            value = Decimal(row["val"]).scaleb(-move)
            count = Count(f"{concept}{IN}{filing.number}", start, value, filing.public_at, words, frequency)
            if counts.setdefault((count.name, words, start, frequency), count) != count:
                raise SecError(f"{concept} has two values for the period to {row['end']} in one filing")
    used = {row["accn"] for concept in facts for rows in facts[concept]["units"].values() for row in rows}
    review = list(_missing(company, list(known.values()), used, named))
    if unlisted:
        review.append(f"{_many(len(unlisted), 'filing')} with figures {'is' if len(unlisted) == 1 else 'are'} on no list, "
                      f"so they are left out: {', '.join(sorted(unlisted))}")
    return Reading(list(counts.values()), address=FIGURES_PAGE.format(company.cik), odd_periods=odd, needs_review=review,
                   filings=[filing for filing in known.values() if filing.number in used])


def _many(number: int, thing: str) -> str:
    return f"{number} {thing}{'s' * (number != 1)}"


def _missing(company: Company, filings: list[Filing], used: set[str], found: set[str]) -> Iterator[str]:
    """What a report does not have. Those from before the SEC had any figures are left out."""
    first = min((filing.filed for filing in filings if filing.number in used), default=date.max)
    reports = sorted((f for f in filings if _kind(f.form) in REPORTS and f.filed >= first), key=lambda f: f.filed)
    for filing in reports:
        if filing.number not in used:
            yield f"the {filing.form} filed on {filing.filed} has no ready-made figures"
    for item, concept in company.items.items():
        if without := [f for f in reports if f.number in used and f"{concept}{IN}{f.number}" not in found]:
            ends = [without[0], without[-1]][:len(without)]
            yield f"{item}: no {concept} in {_many(len(without), 'filing')}: {' to '.join(f'{f.form} of {f.filed}' for f in ends)}"


def _company_of(table: str) -> tuple[str, str]:
    """A table's company, and which kind it is."""
    return next((name, table.removeprefix(name)) for name in COMPANIES if table.startswith(name + " ")
                and table.removeprefix(name) in (LIST, OLDER, CLOSED, FIGURES))


def _fetch(table: str, number: int, keep: Keep) -> Reading:
    name, kind = _company_of(table)
    found = _look(name)
    if kind == FIGURES:
        content = ready_made(name)
        keep(content)
        if found.error:
            raise found.error
        return read_figures(name, content, found)
    if kind == OLDER:
        address = OLDER_PAGE.format(found.older[number - 1])
        found = Listed(_older(found.older[number - 1]), [])
    else:
        address = LIST_PAGE.format(COMPANIES[name].cik)
    if found.content is not None:
        keep(found.content)
        if kind == OLDER:
            read_list(name, found.content)
    if found.error:
        raise found.error
    return Reading([], address=address)


def _describe(table: str, entity: str) -> Item:
    name, _ = _company_of(table)
    company = COMPANIES[name]
    concept = entity.split(IN)[0]
    item = next(item for item, known in company.items.items() if known == concept)
    return Item(item, f"{company.label}, {company.standard}", name)


def _list_of(table: str, content: bytes) -> list[Filing] | None:
    name, kind = _company_of(table)
    return None if kind == FIGURES else read_list(name, content).filings


SEC = Feed(
    id="sec", number=5, name="US Securities and Exchange Commission filings", url="https://www.sec.gov/search-filings",
    metric="figures as filed", unit="see each row", main="Infosys", tables=_tables, fetch=_fetch, links=dict,
    page=load_page("sec"), additive=False, frequency="A", decimals=True, own_years=True, time_limit=20 * 60, attempts=2, once=True, looks=LIST,
    # Cognizant, for one, went from thousands to whole millions. That does not change a number.
    printed_to={"million US dollars": Decimal(1), "million rupees": Decimal(1)},
    tables_from=_tables_from, history=_history, run="morning", describe=_describe, filing_of=lambda entity: entity.split(IN)[1], list_of=_list_of,
)
