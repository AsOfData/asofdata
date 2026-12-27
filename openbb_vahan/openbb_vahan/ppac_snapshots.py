"""Read PPAC's old monthly Snapshot reports, which show what the figures were at the time.

They are PDFs whose tables have ruled lines, so every cell is read from its own box. A table is refused, and
marked for a person to look at, if a cell is not a number, a row is unknown, its month is not the
report's, or its parts do not add up. The other tables of the report still count. Nothing is guessed:
a report that is only pictures gives no numbers.

PPAC prints most of them in million tonnes with one decimal, and every number is kept exactly as printed. Those
have a unit of their own, so that they are never taken for a change of the longer figures on the site.
"""

from __future__ import annotations

import io
import re
from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal
from html import unescape
from urllib.parse import unquote

import pdfplumber

from openbb_vahan.client import IST
from openbb_vahan.feed import Count, Item, Reading, Recovered
from openbb_vahan.ppac_tables import (
    GAS,
    TONNES,
    Cells,
    PpacError,
    Sum,
    all_parts,
    check_sums,
    company_of,
    company_rows,
    is_total,
    one_of,
)

PRINTED = "million tonnes (as printed)"
# Gas had two decimals until 2015.
PRINTED_TO = {PRINTED: Decimal("0.1"), GAS: Decimal(1), f"{GAS} (as printed)": Decimal(1)}
# From this report on, some of ONGC's condensate is in its crude oil, for past years too. It may have moved a report or
# two before, which ONGC's figure for 2015-16 shows: 18.5 million tonnes without it, and 21.1 with it.
CONDENSATE_MOVED = date(2017, 7, 1)
ONGC_2015 = ("crude_produced: ONGC", ("A", date(2015, 4, 1)))
MONTHS = ("jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec")

Table = list[list[str | None]]
Page = list[Table]
Period = tuple[str, date]  # frequency, and its first day
Column = tuple[Period, str]  # and "prod" or "cons", in the table that has both


@dataclass(frozen=True)
class Kind:
    """One table of the report."""

    what: str  # in words, for a person
    title: str  # patterns, for a text without spaces and in small letters
    rows: dict[str, str]  # a row's name in the report -> dataset and item, named as on the site
    unit: str
    leave_out: str = r"$^"  # rows that are not figures of their own
    units: dict[str, str] = field(default_factory=dict)  # for items that have another one
    sums: tuple[Sum, ...] = ()
    step: Decimal = Decimal("0.1")


REFINERIES = {
    "barauni": "IOCL-BARAUNI,BIHAR", "koyali": "IOCL-KOYALI, GUJARAT", "haldia": "IOCL-HALDIA, WEST BENGAL",
    "mathura": "IOCL-MATHURA, UTTAR PRADESH", "panipat": "IOCL-PANIPAT, HARYANA", "guwahati": "IOCL-GUWAHATI,ASSAM",
    "digboi": "IOCL-DIGBOI,ASSAM", "bongaigaon": "IOCL-BONGAIGAON,ASSAM", "paradip": "IOCL-PARADIP,ODISHA",
    "manali": "CPCL-MANALI, TAMILNADU", "cbr": "CPCL-NARIMANAM,TAMILNADU", "kochi": "BPCL-KOCHI, KERALA",
    "bina": "BPCL-BINA", "numaligarh": "NRL-NUMALIGARH, ASSAM", "tatipaka": "ONGC-TATIPAKA,ANDHRA PRADESH",
    "mangalore": "MRPL-MANGALORE,KARNATAKA", "visakh": "HPCL-VISAKH,ANDHRA PRADESH",
    "bathinda": "HMEL-GGSR, BATHINDA, PUNJAB", "bhatinda": "HMEL-GGSR, BATHINDA, PUNJAB",
    "pachpadra": "HRRL, PACHPADRA, RAJASTHAN", "jamnagar(dta)": "RIL,JAMNAGAR,GUJARAT",
    "jamnagar(sez)": "RIL-(SEZ), JAMNAGAR,GUJARAT", "vadinar": "NEL-VADINAR,GUJARAT",
    # Two companies have one in Mumbai. The year it opened tells them apart.
    "mumbai(1954)": "HPCL-MUMBAI,MAHARASHTRA", "mumbai(1955)": "BPCL-MUMBAI, MAHARASHTRA",
}
REFINERY = r"(?:iocl|hpcl|bpcl|borl|cpcl|mrpl|ongc|nrl|hmel|hrrl|ril|eol|nel|nayara)?[-*#@]*"
YEAR_OPENED = r"(?:\(\d{4}\)?)?[*#@]*"
FUELS = {"lpg": "LPG", "ms": "MS", "naphtha": "Naphtha", "atf": "ATF", "sko": "SKO", "hsd": "HSD", "ldo": "LDO"}


def _named(dataset: str, names: dict[str, str]) -> dict[str, str]:
    return {pattern: f"{dataset}: {name}" for pattern, name in names.items()}


def _within(dataset: str, part: Callable[[str], bool]) -> Callable[[str], bool]:
    return lambda name: name.startswith(f"{dataset}: ") and part(name.removeprefix(f"{dataset}: "))


def _sum(dataset: str, total: str, parts: Callable[[str], bool], or_parts: Callable[[str], bool] | None = None) -> Sum:
    return Sum(f"{dataset}: {total}", _within(dataset, parts), _within(dataset, or_parts) if or_parts else None)


KINDS = {
    "crude_produced": Kind(
        "crude oil produced", r"^\d*\.?indigenouscrudeoilproduction\(",
        _named("crude_produced", {
            "ongc": "ONGC", r"oilindialimited\(oil\)|oil": "OIL", r"private/(jointventures\(jvs\)|jvs)": "JVC/ Private",
            r"outofwhich:?,?crudeoil|totalcrudeoil": "Total crude oil", "ongccondensate": "Condensate: ONGC",
            "psccondensate": "Condensate: PSC", "(total)?condensate": "Condensate",
            r"totalcrudeoil&condensate|total\(crude(oil)?\+condensate\)\(mmt\)": "Total ( Crude oil + Condensate)",
            "nomination": "Nomination", "dsf": "DSF", "pre-?nelp": "PRE-NELP", "nelp": "NELP", "oalp": "OALP"}),
        PRINTED, leave_out=r"bbl|barrel",
        sums=(_sum("crude_produced", "Total crude oil", one_of("ONGC", "OIL", "JVC/ Private")),
              _sum("crude_produced", "Condensate", one_of("Condensate: ONGC", "Condensate: PSC")),
              _sum("crude_produced", "Total ( Crude oil + Condensate)", one_of("Total crude oil", "Condensate")),
              _sum("crude_produced", "Total ( Crude oil + Condensate)", one_of("Nomination", "DSF", "PRE-NELP", "NELP", "OALP")))),
    "crude_processed": Kind(
        "crude processed", r"^\d*\.?refineries:installedcapacity|^(sl\.?no\.?|com-?pany)refineryinstalled",
        _named("crude_processed", {
            **{f"{REFINERY}{re.escape(place)}{YEAR_OPENED}": name for place, name in REFINERIES.items()},
            **{f"{company}-?total": f"{company.upper()}{dash}TOTAL" for company, dash in (
                ("iocl", " "), ("cpcl", "-"), ("bpcl", "-"), ("ongc", " "), ("hpcl", "-"), ("ril", " "))},
            r"allindia(\(mmt\))?": "GRAND TOTAL"}),
        PRINTED, leave_out=r"bbl|barrel",
        sums=(*(_sum("crude_processed", total, company_rows(f"{total[:4]}-")) for total in ("IOCL TOTAL", "CPCL-TOTAL")),
              # What PPAC put in these two totals changed over the years.
              _sum("crude_processed", "BPCL-TOTAL", company_rows("BPCL-"), company_rows("BPCL-", "NRL-")),
              _sum("crude_processed", "ONGC TOTAL", company_rows("ONGC-", "MRPL-")),
              _sum("crude_processed", "HPCL-TOTAL", company_rows("HPCL-"), company_rows("HPCL-", "HMEL-")),
              _sum("crude_processed", "RIL TOTAL", company_rows("RIL")),
              _sum("crude_processed", "GRAND TOTAL", all_parts))),
    "fuel": Kind(
        "fuel produced and used", r"^\d*\.?productionandconsumptionofpetroleumproducts\(million",
        {**{pattern: f"fuel: {name}" for pattern, name in FUELS.items()}, "lubes": "fuel: LUBES", "fo/lshs": "fuel: FO/LSHS",
         "bitumen": "fuel: Bitumen", "petcoke": "fuel: PETCOKE", "others": "fuel: Others", "allindia": "fuel: TOTAL"},
        PRINTED, leave_out=r"growth",
        sums=(_sum("fuel_use", "TOTAL", all_parts), _sum("fuel_produced", "TOTAL", all_parts))),
    "fuel_exact": Kind(
        "fuel used, exact", r"^11\(a\):?polconsumptionreport.*\(tmt\)",
        _named("fuel_use", {**FUELS, "bitumen": "Bitumen", "fo/lshs": "FO & LSHS", r"lubes\+greases": "Lubricants & Greases",
                            r"pet\.?coke": "Petroleum coke", "others": "Others", "total": "TOTAL"}),
        TONNES, leave_out=r"subtotal", sums=(_sum("fuel_use", "TOTAL", all_parts),), step=Decimal(1)),
    "lpg_use": Kind(
        "cooking gas used, by kind", r"^\d*\.?lpgconsumption\(thousand",
        _named("lpg_use", {
            "lpg-packeddomestic": "LPG-Packed Domestic", "lpg-packednon-domestic": "LPG-Packed Non-Domestic",
            "lpg-bulk": "LPG-Bulk", "autolpg": "Auto LPG", r"sub-?total\(psusales\)": "Sub-Total (PSU Sales)",
            r"(2\.)?directprivateimports": "Direct Private Imports", r"total(\(1\+2\))?": "Total"}),
        TONNES, leave_out=r"^1\.psusales",
        sums=(_sum("lpg_use", "Sub-Total (PSU Sales)", lambda name: name.startswith(("LPG", "Auto"))),
              _sum("lpg_use", "Total", one_of("Sub-Total (PSU Sales)", "Direct Private Imports")))),
    "gas": Kind(
        "natural gas", r"^\d*\.?naturalgasataglance",
        {r"(\(a\))?grossproduction": "gas_produced: Gross production: Total (A+B), incl. CBM",
         "-?ongc": "gas_produced: Gross production: ONGC", r"-?oilindialimited\(oil\)": "gas_produced: Gross production: OIL",
         "-?nominationfield": "gas_produced: Gross production: Nomination",
         r"-?private/jointventures\(jvs\)": "gas_produced: Gross production: JVC/ Private",
         r"(\(b\))?net(production|availability)(\(excludingflaregas(andloss)?\))?":
             "gas_produced: Net production: Total (A+B), incl. CBM",
         r"(\(c\))?lngimport": "lng_imports: LNG imports"},
        GAS, leave_out=r"^(\(d\))?totalconsumption|^\(e\)|^\(f\)|^importdependency",
        # The site gives LNG imports with more digits, so these are not the same figures.
        units={"lng_imports: LNG imports": f"{GAS} (as printed)"},
        sums=(_sum("gas_produced", "Gross production: Total (A+B), incl. CBM", one_of(
            *(f"Gross production: {name}" for name in ("ONGC", "OIL", "Nomination", "JVC/ Private")))),),
        step=Decimal(1)),
}
FUEL_NAMES = {  # which the table of production and of use name differently on the site
    "prod": {"Naphtha": "NAPHTHA", "Bitumen": "BITUMEN", "PETCOKE": "RPC/Petcoke"},
    "cons": {"LUBES": "Lubricants & Greases", "FO/LSHS": "FO & LSHS", "PETCOKE": "Petroleum coke"},
}


def _plain(text: str) -> str:
    return re.sub("[\u2010-\u2015]", "-", text).lower()


def _squeeze(text: str | None) -> str:
    """Words without spaces, in small letters and with plain dashes, because the spaces come and go."""
    return re.sub(r"\s+", "", _plain(text or ""))


def _column(header: str) -> Column | None:
    """The period a column is about. None if it is not a figure for one month or one financial year.

    header: its headings from top to bottom, squeezed.
    """
    if re.search(r"target|growth|gr\(%\)|share|capacity", header):
        return None
    header = re.sub(r"(20\d\d)-20(\d\d)", r"\1-\2", header)
    side = (found := re.search(r"prod|cons", header)) and found[0] or ""
    words = re.sub(r"\(p\)|\(actual\)|prodn?|cons(umpn)?|crudeoilprocessing(\(mmt\))?|['’‘*]", "", header)
    months = re.findall(rf"(?:{'|'.join(MONTHS)})[a-z]*", words)
    years = re.findall(r"20\d\d-\d\d(?!\d)|20\d\d|(?<!\d)\d\d(?!\d)", re.sub("[a-z]+-?", " ", words))
    rest = re.sub(r"20\d\d-\d\d(?!\d)|20\d\d|(?<!\d)\d\d(?!\d)", "", re.sub(rf"(?:{'|'.join(MONTHS)})[a-z]*", "", words))
    if re.sub(r"\W", "", rest):
        return None
    if [name[:3] for name in months] == ["apr", "mar"]:  # a whole year, if it says which
        whole = {y[:4] for y in years} if len(years) == 1 and "-" in years[0] else set()
        if len(years) == 2 and all(re.fullmatch(r"20\d\d", y) for y in years) and int(years[1]) == int(years[0]) + 1:
            whole = {years[0]}
        return (("A", date(int(whole.pop()), 4, 1)), side) if whole else None
    if len(months) > 1 or len(years) != 1:
        return None
    year = years[0]
    if not months:
        return (("A", date(int(year[:4]), 4, 1)), side) if "-" in year and _follows(year) else None
    month = MONTHS.index(months[0][:3]) + 1
    if "-" in year:
        if not _follows(year):
            return None
        return ("M", date(int(year[:4]) + (month < 4), month, 1)), side
    return ("M", date(int(year) % 100 + 2000, month, 1)), side


def _follows(years: str) -> bool:
    return int(years[-2:]) == (int(years[2:4]) + 1) % 100


def _headers(rows: Table) -> list[str]:
    """Each column's headings from top to bottom. An empty box belongs to the heading on its left."""
    width = max(map(len, rows), default=0)
    texts = [""] * width
    for row in rows:
        if row[0] is not None and sum(cell is not None for cell in row) == 1:
            continue  # a line across the whole table
        left = ""
        for column in range(width):
            text = row[column] if column < len(row) else None
            left = left if text is None else _squeeze(text)
            texts[column] += left
    return texts


def _number(text: str | None) -> int | Decimal | None:
    """The number in a cell, or None for a blank. A missing cell is an error, and not a blank."""
    if text is None:
        raise ValueError("no cell")
    plain = re.sub(r"\(p\)", "", _plain(text)).strip()  # spaces inside stay, because they part two numbers
    if plain in ("", "-"):
        return None
    if not re.fullmatch(r"-?(\d+|\d{1,3}(,\d{2,3})*,\d{3})(\.\d+)?", plain):
        raise ValueError(f"{text!r} is not a number")
    number = Decimal(plain.replace(",", ""))
    return int(number) if number == number.to_integral_value() else number


@dataclass
class _Piece:
    """A table as it stands on one page."""

    kind: Kind
    cells: dict[tuple[str, Period], int | Decimal] = field(default_factory=dict)
    names: list[str] = field(default_factory=list)
    provisional: bool = False

    @property
    def month(self) -> date:
        return max((start for _, (frequency, start) in self.cells if frequency == "M"), default=date.min)


def _item(kind: Kind, name: str) -> str | None:
    return next((item for pattern, item in kind.rows.items() if re.fullmatch(pattern, name)), None)


def _is_row(kind: Kind, name: str) -> bool:
    return _item(kind, name) is not None or bool(re.search(kind.leave_out, name))


def _row_name(row: list[str | None], before: int) -> str:
    """The first cells with words in them, without the footnote marks and the number in front."""
    words = [text for cell in row[:max(before, 1)] if re.search("[a-z]", text := _squeeze(cell))]
    return re.sub(r"^\d+(?=[a-z])|[*#@^]+$", "", "".join(words[:2]))


def _read_piece(kind: Kind, rows: Table) -> _Piece:
    """The numbers under one title, up to the next title."""
    piece = _Piece(kind)
    top = next((i for i, row in enumerate(rows) if _is_row(kind, _row_name(row, 2))), len(rows))
    headers = _headers(rows[:top])
    columns: dict[Column, list[int]] = {}
    for index, header in enumerate(headers):
        if column := _column(header):
            columns.setdefault(column, []).append(index)
    if not any(frequency == "M" for (frequency, _), _ in columns):
        raise PpacError("no column is about one month")
    first = min(indexes[0] for indexes in columns.values())
    last_month = max(start for (frequency, start), _ in columns if frequency == "M")
    piece.provisional = any("(p)" in headers[i] for (period, _), found in columns.items()
                            for i in found if period == ("M", last_month))
    for row in rows[top:]:
        name = _row_name(row, first)
        item = _item(kind, name)
        filled = [cell for cell in row[first:] if _squeeze(cell)]
        if item is None:
            if len(filled) < 2 or re.search(kind.leave_out, name):
                continue  # a heading, a note, or a row we leave out
            raise PpacError(f"an unknown row: {name or filled}")
        for (period, side), indexes in columns.items():
            found = [row[i] for i in indexes if row[i] is not None]
            try:
                value = _number(next((cell for cell in found if _squeeze(cell)), found[0] if found else None))
                if len([cell for cell in found if _squeeze(cell)]) > 1:
                    raise ValueError("two numbers in one place")
            except ValueError as e:
                raise PpacError(f"{name} for {period[1]:%Y-%m}: {e}") from e
            full = _side(item, side)
            if full not in piece.names:
                piece.names.append(full)
            if value is None:
                continue
            if (full, period) in piece.cells:
                raise PpacError(f"{full} is there twice")
            piece.cells[full, period] = value
    if not piece.cells:
        raise PpacError("no numbers")
    return piece


def _side(item: str, side: str) -> str:
    """The table of production and use has one row for both."""
    if not item.startswith("fuel: "):
        return item
    if not side:
        raise PpacError("a column that is neither production nor use")
    name = item.removeprefix("fuel: ")
    return f"{'fuel_produced' if side == 'prod' else 'fuel_use'}: {FUEL_NAMES[side].get(name, name)}"


def _title(row: list[str | None]) -> str:
    return "".join(_squeeze(cell) for cell in row)


def _find(pages: list[Page]) -> list[tuple[str, Table]]:
    """Every table we read, from its title to the next one, in the order of the pages."""
    found = []
    for table in (table for page in pages for table in page):
        kind = None
        for row in table:
            title = _title(row)
            started = next((name for name, k in KINDS.items() if re.search(k.title, title)), None)
            if re.search(r"\d$", title) and sum(bool(_squeeze(cell)) for cell in row) < 4:
                started = None  # a line of the contents page, with its page number
            if started and started != kind:
                kind = started
                found.append((started, [row] if title.startswith(("sl", "com")) else []))
            elif kind and sum(cell is not None for cell in row) == 1 and re.match(
                    r"\d+(\(a\)|\(b\))?[.\-:]+[a-z]", title) and not re.search(KINDS[kind].leave_out, title):
                kind = None  # the title of a table we do not read
            elif kind:
                found[-1][1].append(row)
    return found


def _check_piece(kind: Kind, pieces: list[_Piece], whole: bool) -> None:
    """Whether the parts add up to their totals. The grand total needs every page of the table."""
    names = [name for piece in pieces for name in piece.names]
    cells: dict[tuple[str, Period], int | Decimal] = {}
    for piece in pieces:
        if held := cells.keys() & piece.cells.keys():
            raise PpacError(f"{min(held)[0]} is there twice")
        cells |= piece.cells
    grand = tuple(check for check in kind.sums if check.total.endswith("GRAND TOTAL"))
    # The two pages of a table do not always have the same years.
    shared = set.intersection(*({period for _, period in piece.cells} for piece in pieces))
    for frequency in ("M", "A"):
        chosen: Cells = {(name, start): value for (name, (kind_of, start)), value in cells.items() if kind_of == frequency}
        have = {name for name, _ in chosen}
        # An older table may have a total alone, such as condensate.
        totals = [c for c in kind.sums if c not in grand and any(name != c.total and c.parts(name) for name in have)]
        check_sums(chosen, names, totals, kind.step)
        if whole:
            check_sums({(name, start): value for (name, start), value in chosen.items() if (frequency, start) in shared},
                       names, grand, kind.step)


def _renamed(name: str, pieces: list[_Piece], month: date) -> dict[str, str]:
    """Other names for rows that meant something else in this report, so that nobody takes the difference for a change."""
    cells = {cell: value for piece in pieces for cell, value in piece.cells.items()}
    names = {item for item, _ in cells}
    if name == "crude_produced" and month < CONDENSATE_MOVED and cells.get(ONGC_2015, 0) < 20:
        return {f"crude_produced: {row}": f"crude_produced: {row}, before July 2017"
                for row in ("ONGC", "Total crude oil", "Condensate")}
    if name == "fuel" and "fuel_use: Petroleum coke" not in names:
        return {f"{side}: Others": f"{side}: Others, with petroleum coke" for side in ("fuel_use", "fuel_produced")}
    if name != "crude_processed":
        return {}
    others = {"BPCL-TOTAL": ("BPCL-", "NRL-"), "HPCL-TOTAL": ("HPCL-", "HMEL-")}
    found = {}
    for total, (own, venture) in others.items():
        off = {"alone": Decimal(0), "joined": Decimal(0)}  # over all columns, because one can be off by rounding
        for period in {period for item, period in cells if item == f"crude_processed: {total}"}:
            parts = {item.split(": ", 1)[1]: value for (item, when), value in cells.items() if when == period}
            alone = Decimal(sum(value for part, value in parts.items() if part.startswith(own) and part != total))
            joined = alone + sum(value for part, value in parts.items() if part.startswith(venture))
            off["alone"] += abs(parts[total] - alone)
            off["joined"] += abs(parts[total] - joined)
        if off["joined"] < off["alone"]:
            new = f"{own[:-1]} & {'NRL' if venture == 'NRL-' else 'JV'}-TOTAL"
            found[f"crude_processed: {total}"] = f"crude_processed: {new}"
    return found


def read_pages(pages: list[Page]) -> tuple[list[Count], date, str | None, list[str]]:
    """The numbers in a report's tables, its month, whether it calls them provisional, and what needs review."""
    review = []
    read: list[tuple[str, _Piece]] = []
    failed = set()
    for name, rows in _find(pages):
        try:
            read.append((name, _read_piece(KINDS[name], rows)))
        except PpacError as e:
            failed.add(name)
            review.append(f"{KINDS[name].what}: {e}")
    if not read:
        raise PpacError(f"none of its tables could be read: {'; '.join(review) or 'they are not there, or are pictures'}")
    votes = Counter(piece.month for _, piece in read)
    month, _ = max(votes.items(), key=lambda vote: (vote[1], vote[0]))
    counts = []
    provisional = False
    for name, kind in KINDS.items():
        pieces = [piece for other, piece in read if other == name]
        right = [piece for piece in pieces if piece.month == month]
        review += [f"{kind.what}: a page is headed {piece.month:%Y-%m} in a report about {month:%Y-%m}"
                   for piece in pieces if piece.month != month]
        if not right:
            continue
        try:
            _check_piece(kind, right, whole=len(right) == len(pieces) and name not in failed)
        except PpacError as e:
            review.append(f"{kind.what}: {e}")
            continue
        other_names = _renamed(name, right, month)
        provisional = provisional or any(piece.provisional for piece in right)
        counts += [Count(other_names.get(item, item), start, value, unit=kind.units.get(item, kind.unit), frequency=frequency)
                   for piece in right for (item, (frequency, start)), value in piece.cells.items()]
    if not counts:
        raise PpacError(f"none of its tables could be read: {'; '.join(review)}")
    return counts, month, "provisional" if provisional else None, review


def file_dates(name: str) -> tuple[datetime, date | None]:
    """When the file was put up, by the first ten digits of its name, and any older date after those."""
    stamp = re.match(r"\d{10}(?!\d)", name)
    if stamp is None:
        raise PpacError(f"{name} does not start with a date")
    older = None
    if found := re.match(r"\d{10}_(\d{10})_", name):
        older = datetime.fromtimestamp(int(found[1]), IST).date()
    elif found := re.match(r"\d{10}_(20\d\d)(\d\d)(\d\d)\d{6}", name):
        try:
            older = date(*map(int, found.groups()))
        except ValueError:
            older = None  # other digits
    return datetime.fromtimestamp(int(stamp[0]), IST), older


def _pages_of(content: bytes) -> list[Page]:
    if not content.startswith(b"%PDF"):
        raise PpacError("not a PDF")
    pages = []
    try:
        with pdfplumber.open(io.BytesIO(content)) as pdf:
            for page in pdf.pages:
                pages.append(page.extract_tables())
                page.close()  # they are large
    except Exception as e:  # the library raises many kinds for a damaged file
        raise PpacError(f"not a PDF that can be read: {type(e).__name__}") from e
    return pages


def read_snapshot(name: str, content: bytes) -> Reading:
    """The numbers in one report, and where it stands in time by its file name."""
    uploaded_at, older = file_dates(name)
    counts, month, status, review = read_pages(_pages_of(content))
    if uploaded_at.date() <= month:
        raise PpacError(f"the file is dated {uploaded_at:%Y-%m-%d}, before the end of {month:%Y-%m}, which it is about")
    return Reading(counts, status=status, recovered=Recovered(uploaded_at, month, older), needs_review=review)


def links(page: str) -> dict[int, str]:
    """The Snapshot reports on PPAC's archive page: the date in the file name -> where the file is."""
    found = {}
    for path, title in re.findall(r'href="[^"]*/download\.php\?file=([^"]+)"[^>]*>(.*?)</a>', page, re.DOTALL):
        words = " ".join(re.sub("<[^>]*>", "", unescape(title)).split())
        stamp = re.match(r"\d{10}(?!\d)", unescape(path).rsplit("/", 1)[-1])
        if stamp and re.search("snapshot of india|monthly ready reckoner|स्नैपशॉट", words, re.IGNORECASE):
            found[int(stamp[0])] = unquote(unescape(path))
    if not found:
        raise PpacError("no Snapshot reports on the archive page")
    return found


def describe(entity: str) -> Item:
    """What a row is, with the names the site has for the same thing."""
    dataset, _, name = entity.partition(": ")
    return Item(dataset, name, company_of(dataset, name), is_total(name))
