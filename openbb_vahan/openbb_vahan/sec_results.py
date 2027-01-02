"""Quarterly results from the papers that Indian companies attach to Form 6-K.

One filing is one text file with all its papers in it. A table counts only if the words right above it name the company,
the accounting standard and the unit, and a figure only if its row has the name we look for.
"""

from __future__ import annotations

import re
from calendar import monthrange
from collections.abc import Iterator
from dataclasses import replace
from datetime import date, timedelta
from decimal import Decimal
from html import unescape
from typing import NamedTuple

from bs4 import BeautifulSoup, Tag

from openbb_vahan.feed import Count, Filing, Reading

IND_AS, IFRS = "Ind AS", "IFRS"
IN = " in "  # between a figure's name and its filing, because one look can bring the figures of many filings
OF = " | "  # between our table and whose figure it is
MONTHS = ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")
FULL_MONTHS = ("January", "February", "March", "April", "May", "June", "July", "August", "September", "October", "November", "December")
LENGTHS = {"quarter": 3, "3 months": 3, "three months": 3, "half-year": 6, "half year": 6, "6 months": 6, "six months": 6,
           "9 months": 9, "nine months": 9, "year": 12}
FREQUENCIES = {3: "Q", 6: "H", 12: "A"}  # nine months are left out, and counted
READ_SINCE = date(2018, 7, 1)  # older papers have another layout. They are saved, and not read
ABOUT_RESULTS = "RESULTS OF OPERATION"  # in the subject of a filing that has them
LATEST = timedelta(days=150)  # results come out within months of the period's end, so a table that is older is another one
HEADING_ROWS = 3  # at most
BLANKS = ("", "-", "\u2013", "\u2014")  # a dash is no figure. It is not zero


class SecError(RuntimeError):
    """The SEC's site did not serve what we expected, or it cannot be asked."""


class Paper(NamedTuple):
    """One paper of a filing."""

    kind: str
    file: str
    subject: str
    text: str


class Row(NamedTuple):
    """Where a figure is in a table."""

    name: str  # a pattern for the whole name of its row, in small letters
    under: str = ""  # what the heading above it in the table starts with, if the name alone is not enough


class Results(NamedTuple):
    """One set of figures, and how to tell its table."""

    label: str
    standard: str
    paper: str  # a pattern in the paper's subject
    above: str  # a pattern for the words right above the table, which give the company, the standard and the unit
    unit: str
    each: str  # the unit of earnings per share
    rows: dict[str, tuple[Row, ...]]  # our table -> its row, best first


_RELEASE = "RELEASE TO STOCK EXCHANGES|FORM OF ADVERTISEMENT"
_CRORE = r"\(in \W{0,3}crore"
_SHARE = Row(r"basic.*", "earnings per")
_OWNERS = Row("owners of the company", "profit attributable to")
RESULTS = {  # for each company whose 6-K we read
    "Infosys": (
        Results("Infosys, group", IND_AS, _RELEASE,
                r"consolidated audited (financial )?results of infosys limited and its subsidiaries [^()]*\(ind-as\) " + _CRORE + r",? except per equity share data\)",
                "crore rupees", "rupees a share",
                {"revenue": (Row("revenues? from operations"),), "net_profit": (_OWNERS,), "earnings_per_share": (_SHARE,)}),
        Results("Infosys, company only", IND_AS, _RELEASE,
                r"audited financial results of infosys limited \(standalone information\) " + _CRORE + r"\)",
                "crore rupees", "rupees a share", {"revenue": (Row("revenues? from operations"),), "net_profit": (Row("profit for the period"),)}),
        Results("Infosys, group", IFRS, "PRESS RELEASE",
                r"statement of comprehensive income (under ifrs )?for( the)?( period)?:? \((in \$ |dollars in )millions?,? except [^()]*per equity share data\)",
                "million US dollars", "US dollars a share",
                {"revenue": (Row("revenues"),), "net_profit": (Row(r"net profit \(after (non-controlling|minority) interests?\)"), _OWNERS),
                 "earnings_per_share": (Row(r"basic eps \(\$\)"), _SHARE)}),
    ),
}


def number(words: str, symbol: str) -> Decimal | None:
    """A number as printed, or None if the cell is empty. Brackets mean it is below zero. Commas can be as in 178,650 or 1,78,650."""
    if not words:
        return None
    said = re.fullmatch(r"([^\w\s(.,-]+ ?)?(\()?(\d{1,3}(?:,\d{3})*|\d{1,2}(?:,\d{2})+,\d{3}|\d+)(\.\d+)?(\))?", words)
    if not said or bool(said[2]) != bool(said[5]):
        raise SecError(f"a cell is not a number: {words}")
    if said[1] and said[1].strip() != symbol:
        raise SecError(f"a cell has another currency than its column: {words}")
    return Decimal(said[3].replace(",", "") + (said[4] or "")) * (-1 if said[2] else 1)


def papers(content: bytes) -> list[Paper]:
    """The papers of a filing, without its pictures."""
    found = []
    for document in re.findall(r"<DOCUMENT>(.*?)</DOCUMENT>", content.decode("utf-8", "replace"), re.DOTALL):
        head, _, text = document.partition("<TEXT>")
        kind, file, subject = (said[1].strip() if (said := re.search(rf"<{name}>([^\n]*)", head)) else "" for name in ("TYPE", "FILENAME", "DESCRIPTION"))
        if kind != "GRAPHIC":
            found.append(Paper(kind, file, unescape(subject), text))
    if not found:
        raise SecError("the filing has no papers in it")
    return found


def board_day(text: str) -> date | None:
    """The day the board approved the results, if the paper says so. None of them prints the time."""
    if "taken on record" not in " ".join(text.split()):
        return None
    plain = " ".join(unescape(re.sub(r"<[^>]+>", " ", text)).split())
    said = re.search(r"taken on record by the Board of Directors at its meeting held on ([A-Z][a-z]+) (\d{1,2}), (\d{4})", plain)
    if not said or said[1] not in FULL_MONTHS:
        return None
    return date(int(said[3]), FULL_MONTHS.index(said[1]) + 1, int(said[2]))


def _words(part: Tag) -> str:
    return " ".join(part.get_text(" ").split())


def _above(table: Tag) -> str:
    """The words right above a table."""
    texts = table.find_all_previous(string=True, limit=40)
    return " ".join(" ".join(str(text) for text in reversed(texts)).split())[-700:].lower()


class _Line(NamedTuple):
    name: str
    cells: list[str]


def _lines(table: Tag) -> list[_Line]:
    """The rows of a table. A cell over more than one column or row is repeated in each."""
    lines = []
    below: dict[int, tuple[str, int]] = {}  # a column -> the words that reach down into it, and for how many rows more
    for row in table.find_all("tr"):
        cells: list[str] = []
        new: dict[int, tuple[str, int]] = {}
        given = iter(row.find_all(["td", "th"]))
        while True:
            if len(cells) in below:
                words, more = below[len(cells)]
                new |= {len(cells): (words, more - 1)} if more > 1 else {}
                cells.append(words)
                continue
            cell = next(given, None)
            if cell is None:
                break
            more = int(str(cell.get("rowspan") or 1)) - 1
            for _ in range(int(str(cell.get("colspan") or 1))):
                new |= {len(cells): (_words(cell), more)} if more else {}
                cells.append(_words(cell))
        below = new
        if any(cells):
            lines.append(_Line(cells[0], cells[1:]))
    return lines


def _ends(lines: list[_Line]) -> list[tuple[int, date]]:
    """How many months each column covers, and its last day. The words can be spread over the first few rows."""
    heads = [""] * len(lines[0].cells)
    for line in lines[:HEADING_ROWS]:
        if len(line.cells) != len(heads):
            raise SecError(f"the table has {len(line.cells)} headings over {len(heads)} columns")
        heads = [" ".join(re.sub(r"\b(un)?audited\b", "", f"{head} {cell}", flags=re.IGNORECASE).split()) for head, cell in zip(heads, line.cells, strict=True)]
        said = [re.fullmatch(rf"({'|'.join(LENGTHS)}) ?ended ({'|'.join(FULL_MONTHS)}) (\d{{1,2}}), (\d{{4}})", head, re.IGNORECASE) for head in heads]
        if all(said):
            return [_end(one) for one in said if one]
    raise SecError(f"a column has a heading we do not know: {heads}")


def _end(said: re.Match[str]) -> tuple[int, date]:
    last = date(int(said[4]), FULL_MONTHS.index(said[2].capitalize()) + 1, int(said[3]))
    if last.day != monthrange(last.year, last.month)[1]:
        raise SecError(f"a column does not end with a month: {said[0]}")
    return LENGTHS[said[1].lower()], last


def _start(months: int, last: date) -> date:
    first = last.year * 12 + last.month - months
    return date(first // 12, first % 12 + 1, 1)


def _named(lines: list[_Line], row: Row) -> list[_Line]:
    """The lines with this name, under this heading. A line without figures is a heading."""
    found, heading = [], ""
    for line in lines:
        name = re.sub(r"\s*(\(refer .*\)|\(\d\)$|[*#^]+)\s*", "", line.name.lower()).strip()
        if not any(line.cells):
            heading = name
        elif re.fullmatch(row.name, name) and heading.startswith(row.under):
            found.append(line)
    return found


def _read_table(wanted: Results, table: Tag, filing: Filing) -> Iterator[tuple[str, int, date, Decimal]]:
    """Our table, months, last day and value of each figure."""
    lines = _lines(table)
    ends = _ends(lines)
    newest = max(last for _, last in ends)
    if not filing.filed - LATEST <= newest <= filing.filed:
        raise SecError(f"the newest column ends on {newest}, which does not fit a filing of {filing.filed}")
    for item, rows in wanted.rows.items():
        for line in next((found for row in rows if (found := _named(lines, row))), []):
            if len(line.cells) != len(ends):
                raise SecError(f"{item} has {len(line.cells)} cells under {len(ends)} columns")
            for (months, last), cell in zip(ends, line.cells, strict=True):
                value = number("" if cell in BLANKS else cell, "$")
                if value is not None:
                    yield item, months, last, value


def read_results(name: str, standard: str, content: bytes, filing: Filing) -> Reading:
    """A company's results in one accounting standard, from a filing. A filing without that paper is not an error."""
    sets = [results for results in RESULTS[name] if results.standard == standard]
    held = papers(content)
    found = [paper for paper in held if re.search(sets[0].paper, paper.subject.upper())]
    filing = replace(filing, standard=standard, board_day=next((day for paper in held if (day := board_day(paper.text))), None))
    if not found:
        return Reading([], filings=[filing], needs_review=[f"no paper in this filing has the results in {standard}"])
    tables = [(_above(table), table) for paper in found for table in BeautifulSoup(paper.text, "html.parser").find_all("table")]
    counts: dict[tuple[str, date, str], Count] = {}
    odd, review = 0, []
    for wanted in sets:
        own = [table for above, table in tables if re.search(wanted.above + "$", above)]
        if not own:
            missing = f"no table has the heading of {wanted.label}, {standard}"
            if wanted == sets[0]:  # the main one is always there, so the layout has changed
                raise SecError(missing)
            review.append(missing)
            continue
        seen = set()
        for item, months, last, value in (figure for table in own for figure in _read_table(wanted, table, filing)):
            seen.add(item)
            if months not in FREQUENCIES:
                odd += 1
                continue
            count = Count(f"{item}{OF}{wanted.label}, {standard}{IN}{filing.number}", _start(months, last), value, filing.public_at,
                          wanted.each if item == "earnings_per_share" else wanted.unit, FREQUENCIES[months])
            if counts.setdefault((count.name, count.period_start, FREQUENCIES[months]), count) != count:
                raise SecError(f"{item} of {wanted.label} has two values for the period to {last}")
        review += [f"{wanted.label}, {standard}: no {item} in the paper" for item in wanted.rows if item not in seen]
    return Reading(list(counts.values()), filings=[filing], needs_review=review, odd_periods=odd)
