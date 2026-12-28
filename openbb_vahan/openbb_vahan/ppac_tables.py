"""Read the tables and files of PPAC, the Indian oil ministry's data cell, and refuse any that changed shape.

A table is refused if a row has a new name or is gone, a cell is not a number, or the rows no longer
add up to their total. The collector has kept the original by then, so nothing is lost.
"""

from __future__ import annotations

import io
import json
import re
from collections import defaultdict
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal
from html import unescape
from typing import Any

import openpyxl
import xlrd  # type: ignore[import-untyped]

from openbb_vahan.feed import Count, Measure, Reading

SITE = "https://ppac.gov.in"
MONTHS = ["april", "may", "june", "july", "august", "september",
          "october", "november", "december", "january", "february", "march"]
PLACES = Decimal("1e-10")  # as many as the archive keeps; Excel's own noise starts after these

TONNES = "thousand tonnes"
GAS = "million standard cubic metres"
LNG_UNITS = {"MMT": "million tonnes", "MMSCM": GAS, "Million USD": "million US dollars", "Rs Crore": "crore rupees"}


class PpacError(RuntimeError):
    """PPAC did not serve the table we expected."""


Cells = dict[tuple[str, date], int | Decimal]  # (row, first day of the period) -> number


@dataclass(frozen=True)
class Sum:
    """A total, and which rows it is made of."""

    total: str
    parts: Callable[[str], bool]
    or_parts: Callable[[str], bool] | None = None  # what it was made of in some other years


@dataclass(frozen=True)
class ReplyTable:
    """One table on PPAC's site: how to ask for it, and what must be in it."""

    call: str
    report_by: int
    page_id: int
    measure: Measure
    names: frozenset[str]  # rows that every year has
    sometimes: frozenset[str] = frozenset()  # rows that only some years have
    # Rows that PPAC names differently from year to year. Each group has the names of today first, and every
    # year has exactly one of them.
    styles: tuple[tuple[frozenset[str], ...], ...] = ()
    sections: dict[str, str] = field(default_factory=dict)  # headings that tell rows of the same name apart
    sums: tuple[Sum, ...] = ()
    step: Decimal = Decimal(1)  # what PPAC rounds to


@dataclass(frozen=True)
class FileTable:
    """One file on PPAC's site, whose name changes with every version."""

    page: str
    file_name: str  # a pattern, after the upload time in front of it
    measure: Measure
    read: Callable[[dict[str, list[list[Any]]]], Reading]


def first_of_april(day: date) -> date:
    """When the financial year of a day began."""
    return date(day.year if day.month >= 4 else day.year - 1, 4, 1)


def _month(year: int, index: int) -> date:
    """The month at a place in the financial year that starts in April of `year`."""
    return date(year, index + 4, 1) if index < 9 else date(year + 1, index - 8, 1)


def _text(value: object) -> str:
    """A cell's words, without HTML and extra spaces."""
    return " ".join(re.sub(r"<[^>]*>", "", unescape(str(value if value is not None else ""))).split())


def _name(value: object) -> str:
    """A row's name, without the footnote marks that come and go."""
    return _text(value).rstrip("^&@!$#%*, ")


def _number(value: object) -> int | Decimal | None:
    """The exact number in a cell, or None for a blank. A blank is not a zero."""
    if isinstance(value, float):
        value = format(Decimal(repr(value)).quantize(PLACES), "f")
    text = _text(value)
    if not text:
        return None
    if not re.fullmatch(r"-?\d+(\.\d+)?", text):
        raise PpacError(f"{text!r} is not a number")
    number = Decimal(text)
    return int(number) if number == number.to_integral_value() else number


def is_total(name: str) -> bool:
    """Whether a row adds up others, so that nobody counts it twice."""
    return bool(re.search(r"total|PRODUCT IMPORT|NET IMPORT|^REFINERIES$|^FRACTIONATORS$", name, re.IGNORECASE))


def _check_names(found: Iterable[str], names: frozenset[str], sometimes: frozenset[str] = frozenset()) -> None:
    held = set(found)
    new, missing = sorted(held - names - sometimes), sorted(names - held)
    if new or missing:
        raise PpacError(f"the rows changed; new names: {', '.join(new) or 'none'}; missing: {', '.join(missing) or 'none'}")


def _difference(total: int | Decimal | None, values: dict[str, int | Decimal], check: Sum,
                is_part: Callable[[str], bool], step: Decimal) -> Decimal | None:
    """What the parts add up to, if that is not the total within rounding."""
    parts = [value for name, value in values.items() if name != check.total and is_part(name)]
    added = Decimal(sum(parts))
    if total is None:
        return added if parts else None
    return added if abs(total - added) > step * (len(parts) + 1) / 2 else None


def _in_this_style(found: Iterable[str], table: ReplyTable) -> frozenset[str]:
    """The rows a table must have, in the names that this year uses."""
    held = set(found)
    return table.names.union(*(next((style for style in group if style <= held), group[0]) for group in table.styles))


def _check_sums(cells: Cells, names: Iterable[str], sums: Iterable[Sum], step: Decimal) -> None:
    """Compare each total with its parts, allowing for each of them having been rounded.

    names: every row, because a total this year does not have is not checked, but an empty one is.
    """
    held = set(names)
    sums = [check for check in sums if check.total in held]
    by_period: dict[date, dict[str, int | Decimal]] = defaultdict(dict)
    for (name, period), value in cells.items():
        by_period[period][name] = value
    for period, values in by_period.items():
        for check in sums:
            total = values.get(check.total)
            problem = _difference(total, values, check, check.parts, step)
            if problem is not None and check.or_parts and _difference(total, values, check, check.or_parts, step) is None:
                problem = None
            if problem is not None:
                raise PpacError(f"{check.total} for {period:%Y-%m} is {total}, but its parts do not add up: {problem}")


def _add(cells: Cells, name: str, period: date, value: int | Decimal | None) -> None:
    if value is None:
        return
    if (name, period) in cells:
        raise PpacError(f"{name} is there twice")
    cells[name, period] = value


def _counts(cells: Cells) -> list[Count]:
    return [Count(name, period, value) for (name, period), value in cells.items()]


def _status(notes: Iterable[str]) -> str | None:
    """Provisional if a note says so of the figures. A note that only explains the letter P does not."""
    said = any(re.search(r"figures are provisional|^\*\s*provisional", note, re.IGNORECASE) for note in notes)
    return "provisional" if said else None


# Tables on the site


def _rows_of(content: bytes) -> list[dict[str, Any]]:
    try:
        rows = json.loads(content, parse_float=Decimal)["result"]
        rows = list(rows.values()) if isinstance(rows, dict) else rows
        if isinstance(rows, list) and all({*MONTHS, "title", "colspan", "modified_date"} <= row.keys() for row in rows):
            return rows
    except (ValueError, KeyError, TypeError, AttributeError):
        pass
    raise PpacError("the reply is not a table")


def read_reply(name: str, year: int, content: bytes, today: date) -> Reading:
    """The numbers of one table for the financial year that starts in April of `year`."""
    table = REPLIES[name]
    rows = _rows_of(content)
    if not rows:
        # April's figures come out in late May or June.
        if year == first_of_april(today).year and 4 <= today.month <= 7:
            return Reading([])
        raise PpacError("the table is empty")

    cells: Cells = {}
    names: list[str] = []
    notes = []
    section = ""
    for row in rows:
        if _text(row["colspan"]):  # a heading or a note runs across the whole table
            notes.append(_text(row["title"]))
            section = table.sections.get(_name(row["title"]), section)
            continue
        title = _name(row["title"])
        title = f"{section}: {title}" if section and title != "NET IMPORT" else title
        if title in names:
            raise PpacError(f"{title} is there twice")
        names.append(title)
        for index, month in enumerate(MONTHS):
            _add(cells, title, _month(year, index), _number(row[month]))

    if name == "crude_price":  # its one row is named after the year
        _check_names(names, frozenset({f"{year}-{(year + 1) % 100:02}"}))
        names = ["Indian basket"]
        cells = {("Indian basket", period): value for (_, period), value in cells.items()}
    else:
        _check_names(names, _in_this_style(names, table), table.sometimes)
    late = min((period for _, period in cells if period > today), default=None)
    if late:
        raise PpacError(f"the table has numbers for {late:%Y-%m}, which has not started; is it another year's?")
    _check_sums(cells, names, table.sums, table.step)
    try:
        modified = max(datetime.strptime(_text(row["modified_date"]), "%d-%m-%Y").date() for row in rows)
    except ValueError as e:
        raise PpacError(f"the date of the table cannot be read: {e}") from e
    return Reading(_counts(cells), modified, _status(notes))


def _within(section: str, *leave_out: str) -> Callable[[str], bool]:
    """Every row of a section but these."""
    out = {f"{section}: {name}" for name in leave_out}
    return lambda name: name.startswith(f"{section}: ") and name not in out


def _company_rows(*starts: str) -> Callable[[str], bool]:
    return lambda name: name.startswith(starts) and not is_total(name)


def _all_parts(name: str) -> bool:
    return not is_total(name)


def _one_of(*names: str) -> Callable[[str], bool]:
    return lambda name: name in names


def _trade(report_by: int, unit: str) -> ReplyTable:
    imports = ("LPG", "MS", "Naphtha", "ATF", "SKO", "HSD", "LOBS/ Lube oil", "Fuel Oil", "Bitumen", "Petcoke", "Others")
    exports = ("LPG", "MS", "Naphtha", "ATF", "SKO", "HSD", "LDO", "LOBS/ Lube Oil", "Fuel Oil", "Bitumen",
               "Petcoke / CBFS", "Others")
    return ReplyTable(
        "getImportExports", report_by, 14, Measure("imports and exports", unit, url=f"{SITE}/import-export"),
        frozenset([*(f"Import: {n}" for n in ("CRUDE OIL", *imports, "PRODUCT IMPORT", "TOTAL IMPORT")),
                   *(f"Export: {n}" for n in (*exports, "TOTAL PRODUCT EXPORT")), "NET IMPORT"]),
        sections={"IMPORT": "Import", "PRODUCT EXPORT": "Export"},
        sums=(Sum("Import: PRODUCT IMPORT", _one_of(*(f"Import: {n}" for n in imports))),
              Sum("Import: TOTAL IMPORT", _one_of("Import: CRUDE OIL", "Import: PRODUCT IMPORT")),
              Sum("Export: TOTAL PRODUCT EXPORT", _within("Export"))))


ONSHORE = ("Arunachal Pradesh", "Assam", "Rajasthan", "Gujarat", "Tamil Nadu", "Andhra Pradesh", "Tripura",
           "Jharkhand (CBM)", "Madhya Pradesh (CBM)", "West Bengal (CBM)")
OFFSHORE = ("Mumbai Off shore", "Gujarat Off shore", "Eastern Off shore", "Western Off shore")
GAS_TOTALS = ("Onshore Total (A)", "Offshore Total (B)", "Total (A+B), incl. CBM")
GAS_PARTS = ("Gross production", "Net production")

REPLIES: dict[str, ReplyTable] = {
    "crude_processed": ReplyTable(
        "getCrudeProcessingData", 1, 41, Measure("crude oil processed", TONNES, url=f"{SITE}/production/crude-processing"),
        frozenset({
            "IOCL-BARAUNI,BIHAR", "IOCL-KOYALI, GUJARAT", "IOCL-HALDIA, WEST BENGAL", "IOCL-MATHURA, UTTAR PRADESH",
            "IOCL-PANIPAT, HARYANA", "IOCL-GUWAHATI,ASSAM", "IOCL-DIGBOI,ASSAM", "IOCL-BONGAIGAON,ASSAM",
            "IOCL-PARADIP,ODISHA", "IOCL TOTAL", "CPCL-MANALI, TAMILNADU", "CPCL-NARIMANAM,TAMILNADU", "CPCL-TOTAL",
            "BPCL-MUMBAI, MAHARASHTRA", "BPCL-KOCHI, KERALA", "BPCL-TOTAL", "NRL-NUMALIGARH, ASSAM",
            "ONGC-TATIPAKA,ANDHRA PRADESH", "MRPL-MANGALORE,KARNATAKA", "ONGC TOTAL", "HPCL-MUMBAI,MAHARASHTRA",
            "HPCL-VISAKH,ANDHRA PRADESH", "HMEL-GGSR, BATHINDA, PUNJAB", "RIL,JAMNAGAR,GUJARAT",
            "RIL-(SEZ), JAMNAGAR,GUJARAT", "RIL TOTAL", "NEL-VADINAR,GUJARAT", "GRAND TOTAL"}),
        sometimes=frozenset({"HRRL, PACHPADRA, RAJASTHAN"}),  # it started in 2026
        styles=((frozenset({"BPCL-BINA"}), frozenset({"BORL-BINA"})),
                (frozenset({"HPCL-TOTAL"}), frozenset({"HPCL & JV-TOTAL"}))),
        sums=(Sum("IOCL TOTAL", _company_rows("IOCL-")), Sum("CPCL-TOTAL", _company_rows("CPCL-")),
              Sum("BPCL-TOTAL", _company_rows("BPCL-", "BORL-")), Sum("ONGC TOTAL", _company_rows("ONGC-", "MRPL-")),
              # Until 2025-26 this total had the HMEL joint venture in it.
              Sum("HPCL-TOTAL", _company_rows("HPCL-"), or_parts=_company_rows("HPCL-", "HMEL-")),
              Sum("HPCL & JV-TOTAL", _company_rows("HPCL-", "HMEL-")),
              Sum("RIL TOTAL", _company_rows("RIL")),
              Sum("GRAND TOTAL", _all_parts))),
    "fuel_use": ReplyTable(
        "getConsumptionPetroleumProductsData", 1, 43, Measure("fuel used", TONNES, url=f"{SITE}/consumption/products-wise"),
        frozenset({"LPG", "Naphtha", "MS", "ATF", "SKO", "HSD", "LDO", "Lubricants & Greases", "FO & LSHS", "Bitumen",
                   "Petroleum coke", "Others", "TOTAL"}),
        sums=(Sum("TOTAL", _all_parts),)),
    "fuel_produced": ReplyTable(
        "getPetroleumProductData", 1, 42, Measure("fuel produced", TONNES, url=f"{SITE}/production/petroleum-products"),
        frozenset({"LPG", "NAPHTHA", "MS-VI", "MS Others", "ATF", "SKO", "HSD-VI", "HSD Others", "LDO", "LUBES", "FO",
                   "BITUMEN", "RPC/Petcoke", "Others", "TOTAL", "REFINERIES", "FRACTIONATORS"}),
        sometimes=frozenset({"HSD-IV"}),
        styles=((frozenset({"LSHS"}), frozenset({"LSHS/HPS"})),),
        sums=(Sum("TOTAL", _all_parts), Sum("TOTAL", _one_of("REFINERIES", "FRACTIONATORS")))),
    "crude_produced": ReplyTable(
        "getProduction", 1, 3, Measure("crude oil produced", "million tonnes", url=f"{SITE}/production/indigenous-crude-oil"),
        frozenset({"Total crude oil", "Condensate", "Total ( Crude oil + Condensate)"}),
        # From 2025-26, for 2024-25, and until 2023-24. Nothing says that these groups are the same.
        styles=((frozenset({"ONGC (Nomination)", "OIL (Nomination)", "Nomination Blocks Total (Crude Oil)",
                            "PSC/RSC Regime"}),
                 frozenset({"Nomination Blocks-ONGC", "Nomination Blocks-OIL", "Nomination total (Crude Oil)",
                            "PSC/RSC -PSU/Pvt/JV"}),
                 frozenset({"ONGC", "OIL", "PSU total (Crude Oil)", "JVC/ Private"})),),
        sums=(Sum("Nomination Blocks Total (Crude Oil)", _one_of("ONGC (Nomination)", "OIL (Nomination)")),
              Sum("Nomination total (Crude Oil)", _one_of("Nomination Blocks-ONGC", "Nomination Blocks-OIL")),
              Sum("PSU total (Crude Oil)", _one_of("ONGC", "OIL")),
              Sum("Total crude oil", _one_of("Nomination Blocks Total (Crude Oil)", "PSC/RSC Regime",
                                             "Nomination total (Crude Oil)", "PSC/RSC -PSU/Pvt/JV",
                                             "PSU total (Crude Oil)", "JVC/ Private")),
              Sum("Total ( Crude oil + Condensate)", _one_of("Total crude oil", "Condensate"))),
        step=Decimal("0.01")),
    "trade_quantity": _trade(1, TONNES),
    "trade_value": _trade(3, "million US dollars"),
    "gas_produced": ReplyTable(
        "getGasProduction", 4, 170, Measure("natural gas produced", GAS, url=f"{SITE}/natural-gas/gas-production"),
        frozenset(f"{part}: {name}" for part in GAS_PARTS for name in (*ONSHORE, *OFFSHORE, *GAS_TOTALS)),
        sections={"Gross Production :": GAS_PARTS[0], "Net Production1": GAS_PARTS[1]},
        sums=tuple(check for part in GAS_PARTS for check in (
            Sum(f"{part}: {GAS_TOTALS[0]}", _one_of(*(f"{part}: {name}" for name in ONSHORE))),
            Sum(f"{part}: {GAS_TOTALS[1]}", _one_of(*(f"{part}: {name}" for name in OFFSHORE))),
            Sum(f"{part}: {GAS_TOTALS[2]}", _one_of(*(f"{part}: {name}" for name in GAS_TOTALS[:2])))))),
    "crude_price": ReplyTable(
        "getInternationalPricesCrudeOil", 4, 30,
        Measure("crude oil price", "US dollars a barrel", additive=False, url=f"{SITE}/prices/international-prices-of-crude-oil"),
        frozenset()),
}


# Files


def _open_book(content: bytes) -> dict[str, list[list[Any]]]:
    """Every sheet's rows, from an old or a new Excel file."""
    try:
        if content.startswith(b"PK"):
            book = openpyxl.load_workbook(io.BytesIO(content), data_only=True, read_only=True)
            return {sheet.title: [list(row) for row in sheet.iter_rows(values_only=True)] for sheet in book.worksheets}
        if content.startswith(b"\xd0\xcf\x11\xe0"):
            old = xlrd.open_workbook(file_contents=content)
            return {sheet.name: [[xlrd.xldate_as_datetime(cell.value, old.datemode) if cell.ctype == xlrd.XL_CELL_DATE
                                  else cell.value for cell in sheet.row(i)] for i in range(sheet.nrows)]
                    for sheet in old.sheets()}
    except Exception as e:  # these libraries raise many kinds for a damaged file
        raise PpacError(f"not an Excel file that can be read: {type(e).__name__}") from e
    raise PpacError("not an Excel file")


def _notes(rows: list[list[Any]]) -> list[str]:
    return [text for row in rows for cell in row if isinstance(cell, str) and (text := _text(cell))]


def _updated(notes: Iterable[str]) -> date | None:
    """The date PPAC put on the file, if it did."""
    for note in notes:
        if found := re.search(r"Updated on (\d{1,2})\.(\d{1,2})\.(\d{4})", note):
            day, month, year = map(int, found.groups())
            return date(year, month, day)
    return None


def _year_of(notes: Iterable[str]) -> int:
    """The financial year a sheet says it holds, such as 2026 for 2026-27."""
    for note in notes:
        if found := re.match(r"Financial Year (\d{4})-(\d{2}|\d{4})\b(?! to)", note):
            year = int(found[1])
            if int(found[2]) % 100 == (year + 1) % 100:
                return year
    raise PpacError("the file does not say which financial year it holds")


def _find_row(rows: list[list[Any]], first: str, column: int = 0) -> int:
    """Where the table starts."""
    for index, row in enumerate(rows):
        if len(row) > column and _text(row[column]) == first:
            return index
    raise PpacError(f"the file has no row that starts with {first!r}")


def _lng_months(rows: list[list[Any]]) -> list[Count]:
    year = _year_of(_notes(rows))
    top = _find_row(rows, "Month")
    if [_text(cell).lower() for cell in rows[top][1:13]] != MONTHS:
        raise PpacError("the months of the LNG file are not where they were")
    counts = []
    units = set()
    for row in rows[top + 1:]:
        title = _text(row[0])
        if not title.startswith("Total LNG Imports") or not any(map(_text, row[1:])):
            continue  # a note, or an empty row that PPAC left behind
        found = re.fullmatch(r"Total LNG Imports \(Long Term, Spot\) in (.+?)(?: \(P\))?", title)
        unit = LNG_UNITS.get(found[1]) if found else None
        if unit is None or unit in units:
            raise PpacError(f"a new kind of LNG row, or one that is there twice: {title}")
        units.add(unit)
        for index, cell in enumerate(row[1:13]):
            if (value := _number(cell)) is not None:
                counts.append(Count("LNG imports", _month(year, index), value, unit=unit))
    if LNG_UNITS["MMT"] not in units:
        raise PpacError("the LNG file has no quantity in tonnes")
    return counts


def _read_lng(book: dict[str, list[list[Any]]]) -> Reading:
    rows = next(iter(book.values()))
    notes = _notes(rows)
    return Reading(_lng_months(rows), _updated(notes), _status(notes))


def _read_past_lng(book: dict[str, list[list[Any]]]) -> Reading:
    sheets = [rows for name, rows in book.items() if name.startswith("Month wise")]
    if not sheets:
        raise PpacError("the file has no month-wise sheets")
    dates = [day for rows in sheets if (day := _updated(_notes(rows)))]
    return Reading([count for rows in sheets for count in _lng_months(rows)], max(dates, default=None))


SECTORS = frozenset({
    "Power", "CGD", "Refinery", "I/C for P/L System", "Agriculture(Tea Plantation)", "Industrial", "Manufacturing",
    "Other/Misc", "Fertilizer", "Petrochemical", "LPG Shrinkage", "Sponge Iron/Steel", "Total"})
KINDS = ("Domestic", "RLNG", "Total")


def _read_gas_use(book: dict[str, list[list[Any]]]) -> Reading:
    rows = next(iter(book.values()))
    notes = _notes(rows)
    year = _year_of(notes)
    top = _find_row(rows, "Domestic", column=1)
    months = {column: cell.date() for column, cell in enumerate(rows[top - 1]) if isinstance(cell, datetime)}
    if sorted(months.values()) != [_month(year, index) for index in range(12)] or any(
            tuple(map(_text, rows[top][column:column + 3])) != KINDS for column in months):
        raise PpacError("the months of the gas file are not where they were")
    table = {}
    for row in rows[top + 1:]:
        if (name := _name(row[0])) == "Grand Total":
            break
        if name and name not in ("Energy Sector", "Non Energy Sectors"):  # headings
            table[name] = row
    _check_names(table, SECTORS)
    cells: Cells = {}
    for column, month in months.items():
        if all(_number(row[column + i]) is None for name, row in table.items() if name != "Total" for i in range(3)):
            continue  # a month to come: its totals show 0, because they are formulas
        for name, row in table.items():
            for i, kind in enumerate(KINDS):
                _add(cells, f"{name}: {kind}", month, _number(row[column + i]))
    _check_sums(cells, [name for name, _ in cells], [Sum(f"Total: {kind}", lambda name, kind=kind: name.endswith(f": {kind}"))  # type: ignore[misc]
                        for kind in KINDS], Decimal(1))
    return Reading(_counts(cells), _updated(notes), _status(notes))


STATES = frozenset({
    "CHANDIGARH", "DELHI", "HARYANA", "HIMACHAL PRADESH", "JAMMU & KASHMIR", "LADAKH", "PUNJAB", "RAJASTHAN",
    "UTTAR PRADESH", "UTTARAKHAND", "ARUNACHAL PRADESH", "ASSAM", "MANIPUR", "MEGHALAYA", "MIZORAM", "NAGALAND",
    "SIKKIM", "TRIPURA", "ANDAMAN & NICOBAR", "BIHAR", "JHARKHAND", "ODISHA", "WEST BENGAL", "CHHATTISGARH",
    "DADRA & NAGAR HAVELI AND DAMAN & DIU", "GOA", "GUJARAT", "MADHYA PRADESH", "MAHARASHTRA", "ANDHRA PRADESH",
    "KARNATAKA", "KERALA", "LAKSHADWEEP", "PUDUCHERRY", "TAMIL NADU", "TELANGANA"})
REGIONS = ("NORTH", "NORTH EAST", "EAST", "WEST", "SOUTH")
ALL_INDIA = "ALL INDIA TOTAL"


def _day(cell: object) -> date | None:
    """The date in a column's heading, such as 01.04.2026."""
    if isinstance(cell, datetime):
        return cell.date()
    found = re.match(r"(\d{1,2})\.(\d{1,2})\.(\d{4})", _text(cell))
    return date(int(found[3]), int(found[2]), int(found[1])) if found else None


def _read_outlets(book: dict[str, list[list[Any]]]) -> Reading:
    rows = next(iter(book.values()))
    top = _find_row(rows, "State/UT")
    days = {column: day for column, cell in enumerate(rows[top]) if (day := _day(cell))}
    if not days:
        raise PpacError("the outlets file has no dates")
    cells: Cells = {}
    names = []
    region = ""
    for row in rows[top + 1:]:
        name = _name(row[0])
        if name.startswith("REGION - "):
            region = name.removeprefix("REGION - ")
            continue
        name = f"Region total: {region}" if name == "Region Total" else name
        names.append(name)
        for column, day in days.items():
            _add(cells, name, day, _number(row[column]))
        if name == ALL_INDIA:
            break
    _check_names(names, STATES | {f"Region total: {region}" for region in REGIONS} | {ALL_INDIA})
    _check_sums(cells, names, [Sum(ALL_INDIA, _all_parts)], Decimal(1))
    return Reading(_counts(cells), _updated(_notes(rows)), _status(_notes(rows)))


REFINERIES = frozenset({
    "IOC, Digboi", "IOC, Guwahati", "IOC, Koyali", "IOC, Barauni", "IOC, Haldia", "IOC, Mathura", "IOC, Panipat",
    "IOC, Bongaigaon", "IOC, Paradip", "HPC, Mumbai", "HPC, Visakh", "BPC, Mumbai", "BPC, Kochi", "BPC, Bina",
    "CPCL,Manali", "CPCL, Cauvery Basin", "NRL, Numaligarh", "ONGC, Tatipaka", "MRPL, Mangalore", "HMEL, GGSR",
    "HRRL, Pachpadra", "RIL, Jamnagar", "RPL (SEZ), Jamnagar", "NEL, Vadinar", ALL_INDIA})


def _read_capacity(book: dict[str, list[list[Any]]]) -> Reading:
    rows = next(iter(book.values()))
    top = _find_row(rows, "REFINERIES", column=2)
    days = {column: day for column, cell in enumerate(rows[top]) if (day := _day(cell))}
    if len(days) != 1:
        raise PpacError("the capacity file does not have one date")
    [(column, day)] = days.items()
    cells: Cells = {}
    names = []
    for row in rows[top + 1:]:
        name = _name(row[2])
        if not name:
            continue
        names.append(name)
        _add(cells, name, day, _number(row[column]))
    _check_names(names, REFINERIES)
    _check_sums(cells, names, [Sum(ALL_INDIA, _all_parts)], Decimal(1))
    return Reading(_counts(cells), _updated(_notes(rows)), _status(_notes(rows)))


_LNG = Measure("LNG imported", LNG_UNITS["MMT"], url=f"{SITE}/natural-gas/import")

FILES: dict[str, FileTable] = {
    "lng_imports": FileTable("natural-gas/import", r"\d-NG-C-LNG-Import", _LNG, _read_lng),
    "lng_imports_past": FileTable("natural-gas/import", r"NG-H-LNG-Import", _LNG, _read_past_lng),
    "gas_use": FileTable(
        "natural-gas/sectoral-consumption", r"\d-NG-C-Sectoral-Consumption",
        Measure("natural gas used", GAS, url=f"{SITE}/natural-gas/sectoral-consumption"), _read_gas_use),
    "fuel_outlets": FileTable(
        "infrastructure/retail-outlets", r"Statewise-Retail-Outlets",
        Measure("fuel outlets", "outlets", additive=False, frequency="D", url=f"{SITE}/infrastructure/retail-outlets"),
        _read_outlets),
    "refinery_capacity": FileTable(
        "infrastructure/installed-refinery-capacity", r"Refining-capacity.*",
        Measure("refining capacity", "thousand tonnes a year", additive=False, frequency="D",
                url=f"{SITE}/infrastructure/installed-refinery-capacity"),
        _read_capacity),
}


def read_file(name: str, content: bytes, today: date) -> Reading:
    """The numbers in one of PPAC's files."""
    reading = FILES[name].read(_open_book(content))
    late = [count for count in reading.counts if count.period_start > today]
    if late or not reading.counts:
        raise PpacError("the file has numbers for a period that has not started" if late else "the file has no numbers")
    return reading


def find_link(name: str, page: str) -> str:
    """The address of a file, whose name starts with its upload time and so is new with every version."""
    links = set(re.findall(rf'{re.escape(SITE)}/uploads/page-images/\d+_[^"\'<>\s]+\.xlsx?', page))
    wanted = re.compile(rf"\d+_{FILES[name].file_name}\.xlsx?", re.IGNORECASE)
    found = [link for link in links if wanted.fullmatch(re.sub(r"[-_]+", "-", link.rsplit("/", 1)[1]).replace("-", "_", 1))]
    if len(found) != 1:
        raise PpacError(f"expected one link to the {name} file on its page, found {len(found)}")
    return found[0]


# Names in the refinery tables that are not simply the company's own.
COMPANIES = {"BORL": "BPCL", "IOC": "IOCL", "HPC": "HPCL", "BPC": "BPCL", "RPL": "RIL"}


def company_of(table: str, name: str) -> str | None:
    """The company a row belongs to. PPAC's own company totals have none, because what they include changes."""
    if is_total(name):
        return None
    if table in ("crude_processed", "refinery_capacity"):
        code = re.split(r"[-, (]", name, maxsplit=1)[0]
        return COMPANIES.get(code, code)
    if table == "crude_produced" and (found := re.match(r"(?:Nomination Blocks-)?(ONGC|OIL)\b", name)):
        return found[1]
    return None
