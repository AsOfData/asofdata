"""Read a company's results filing: revenue, net profit, crude oil processed and refining margin.

Every number is found by where it stands on the page: in the column under its date, on the line of its label. A
table counts only if its sums hold in every column. A scanned page is read as a picture, on this PC, and its
numbers are marked for a person to look at. Text that a scanner added to a page is not used, because its
mistakes cannot be seen.
"""

from __future__ import annotations

import calendar
import io
import re
from collections import Counter
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from decimal import Decimal
from difflib import SequenceMatcher
from functools import lru_cache
from itertools import combinations, pairwise
from typing import Any

import pdfplumber

from openbb_vahan.client import IST
from openbb_vahan.feed import Count, Item, Reading, Recovered

TONNES, DOLLARS = "million tonnes", "US dollars a barrel"
RUPEES = {"cror": "crore rupees", "lakh": "lakh rupees", "lac": "lakh rupees",
          "million": "million rupees"}  # how a table says what it counts in
KINDS = {"standalone": "company only", "consolidated": "group"}
SPANS = {"quarter": ("Q", 3), "threemonths": ("Q", 3), "sixmonths": ("H", 6), "halfyear": ("H", 6),
         "ninemonths": ("9", 9), "year": ("A", 12)}
LAST_MONTH = {"H": 9, "9": 12, "A": 3}  # in which each stretch ends, because the year begins in April
LABELS = {  # how a row of the table can begin, without spaces and in small letters
    "revenue": ["revenuefromoperations"], "other": ["otherincome"], "income": ["totalincome", "totalrevenue"],
    "before_tax": ["profit/(loss)beforetax", "profitbeforetax"],
    "profit": ["profit/(loss)fortheperiod", "profitfortheperiod", "netprofitfortheperiod"],
    "crude": ["crudethroughput(inmmt"],
}
NOT_IN_ALL = {"crude"}
TOTAL_TAX = "totaltaxexpense"
ALIKE = 0.8  # how much of a label must be there, because letters in pictures are sometimes misread
CENT = Decimal("0.02")  # what a sum may be off by, because the company rounded each part
LONGEST_WAIT = 100  # days after a quarter in which a company must publish its results, with some to spare
WIDTH = 1000.0  # every page is measured as if it were this wide
LINE = 6.0  # how far apart two words on one line can be, up and down
MONTHS = ["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"]
FEW_LETTERS = 20  # a page with fewer is a picture with a page number, or empty
SCAN_DOTS = 200  # to an inch, when a page is read as a picture

Period = tuple[str, date]


class FilingError(RuntimeError):
    """The filing cannot be read at all."""


class _Unclear(RuntimeError):
    """A part of a filing that a person must look at."""


@dataclass(frozen=True)
class Bit:
    """A word, and where it is on the page."""

    left: float
    right: float
    height: float
    text: str

    @property
    def middle(self) -> float:
        return (self.left + self.right) / 2


@dataclass(frozen=True)
class _Page:
    lines: list[list[Bit]]  # from top to bottom, each from left to right
    scanned: bool

    @property
    def text(self) -> str:
        return "\n".join(" ".join(bit.text for bit in line) for line in self.lines)


def _squeeze(text: str) -> str:
    return re.sub(r"\s+", "", re.sub("[\u2010-\u2015]", "-", text)).lower()


def _add_months(start: date, months: int) -> date:
    index = start.year * 12 + start.month - 1 + months
    return date(index // 12, index % 12 + 1, 1)


@lru_cache(maxsize=1)
def reader() -> Any:
    """The program that reads words in pictures. It works on this PC and asks nobody."""
    try:
        from rapidocr import RapidOCR  # type: ignore[import-not-found,unused-ignore]
    except ImportError as e:
        raise FilingError('a page is scanned, and reading those needs: pip install "openbb-vahan[scans]"') from e
    return RapidOCR()


def recognise(page: Any) -> list[Bit]:
    """The words in the picture of a page."""
    picture = page.to_image(resolution=SCAN_DOTS).original.convert("RGB")
    seen = reader()(picture)
    if seen.boxes is None:
        return []
    bits = []
    scale = page.width / picture.width
    for box, text in zip(seen.boxes, seen.txts, strict=True):
        left, right = float(min(x for x, _ in box)) * scale, float(max(x for x, _ in box)) * scale
        height = float(sum(y for _, y in box)) / len(box) * scale
        wide = (right - left) / max(len(text), 1)
        # One box can hold several words, which can be in several columns.
        bits += [Bit(left + m.start() * wide, left + m.end() * wide, height, m[0]) for m in re.finditer(r"\S+", text)]
    return bits


def _has_text(page: Any) -> bool:
    """Whether a page has real text, and not a picture or letters without a meaning."""
    if any(image["width"] > page.width * 0.75 and image["height"] > page.height * 0.6 for image in page.images):
        return False
    text = page.extract_text() or ""
    return len(text.strip()) >= FEW_LETTERS and text.count("(cid:") < 20


def _tilt(bits: list[Bit]) -> float:
    """How crooked a scanned page lies: the slope at which its words fall on the fewest lines."""
    def order(slope: float) -> tuple[int, float]:
        rows = Counter(round((bit.height - slope * bit.left) / 3) for bit in bits)
        return -sum(count * count for count in rows.values()), abs(slope)

    return min((step / 500 for step in range(-35, 36)), key=order)


def _lines(bits: list[Bit], width: float, scanned: bool = False) -> list[list[Bit]]:
    scale = WIDTH / width
    bits = [Bit(bit.left * scale, bit.right * scale, bit.height * scale, bit.text) for bit in bits]
    if scanned:
        slope = _tilt(bits)
        bits = [Bit(bit.left, bit.right, bit.height - slope * bit.left, bit.text) for bit in bits]
    lines: list[list[Bit]] = []
    for bit in sorted(bits, key=lambda bit: bit.height):
        if lines and bit.height - lines[-1][0].height < LINE:
            lines[-1].append(bit)
        else:
            lines.append([bit])
    return [sorted(line, key=lambda bit: bit.left) for line in lines]


def _pages(content: bytes) -> Iterator[_Page]:
    """The pages one by one, because reading a picture takes seconds."""
    if not content.startswith(b"%PDF"):
        raise FilingError("not a PDF")
    try:
        with pdfplumber.open(io.BytesIO(content)) as pdf:
            for page in pdf.pages:
                scanned = not _has_text(page)
                bits = recognise(page) if scanned else [
                    Bit(w["x0"], w["x1"], (w["top"] + w["bottom"]) / 2, w["text"]) for w in page.extract_words()]
                yield _Page(_lines(bits, float(page.width), scanned), scanned)
                page.close()
    except FilingError:
        raise
    except Exception as e:  # the libraries raise many kinds for a damaged file
        raise FilingError(f"not a PDF that can be read: {type(e).__name__}") from e


def _number(text: str) -> Decimal | None:
    """The number in a column. Brackets mean below zero, and a dash means that there is none."""
    # The edge of a box can look like a letter, and a bracket like another one.
    plain = re.sub(r"^\((.*)[\]}]$", r"(\1)", _squeeze(text).strip("|!'")).strip("][")
    # Some files split a number; the sums show if two were joined.
    if plain in ("-", ""):
        return None
    if not (found := re.fullmatch(r"(\()?-?(\d[\d,]*(?:\.\d+)?)(\))?", plain)) or bool(found[1]) != bool(found[3]):
        raise _Unclear(f"{text!r} is not a number")
    number = Decimal(found[2].replace(",", ""))
    return -number if found[1] or plain.startswith("-") else number


def _day(text: str) -> date | None:
    """The day a column is about, which is the last one of a month. It is the last date in the words over the column.

    A | stands between two lines, and a date can go over both.
    """
    names = "|".join(MONTHS)
    found: list[tuple[int, int, int, int]] = []
    words = _squeeze(text)
    for m in re.finditer(r"(?<!\d)(\d\d?)[./-](\d\d)[./-](20\d\d)(?!\d)", words):
        found.append((m.start(), int(m[3]), int(m[2]), int(m[1])))
    for m in re.finditer(rf"({names})[a-z]*\.?\|?(\d\d?),?\|?(20\d\d)(?!\d)", words):
        found.append((m.start(), int(m[3]), MONTHS.index(m[1]) + 1, int(m[2])))
    for m in re.finditer(rf"(?<!\d)(\d\d?)(?:st|nd|rd|th)?({names})[a-z]*[.,]*\|?(20\d\d)(?!\d)", words):
        found.append((m.start(), int(m[3]), MONTHS.index(m[2]) + 1, int(m[1])))
    if not found:
        return None
    _, year, month, day = max(found)
    if not 1 <= month <= 12 or day != calendar.monthrange(year, month)[1]:
        return None
    return date(year, month, day)


def _groups(line_bits: list[Bit]) -> list[Bit]:
    """The words of a line that stand together, such as QUARTER ENDED, each group as one.

    What comes after ENDED is the next heading, however close it is.
    """
    groups: list[Bit] = []
    for bit in line_bits:
        begins = _squeeze(bit.text).startswith(("quarter", "three", "six", "half", "nine", "year"))
        if groups and bit.left - groups[-1].right < 15 and not (begins and _squeeze(groups[-1].text).endswith("ended")):
            last = groups.pop()
            bit = Bit(last.left, bit.right, last.height, f"{last.text} {bit.text}")
        groups.append(bit)
    return groups


def _span(text: str) -> tuple[str, int] | None:
    """The stretch of time that a heading begins with, even if a few of its letters were misread."""
    words = _squeeze(text)
    for name, span in SPANS.items():
        if words.startswith(name):
            return span
    likeness, name = max((SequenceMatcher(None, f"{name}ended", words[:len(name) + 5], autojunk=False).ratio(), name)
                         for name in SPANS)
    return SPANS[name] if likeness > 0.75 else None


def _years(line: list[Bit]) -> list[Bit]:
    """The words of a line that end in a year, as those over a column do. A title that has a date is longer."""
    whole = [bit for bit in line if _day(bit.text)]
    return whole or [group for group in _groups(line) if re.search(r"(?<!\d)20\d\d$", group.text) and len(group.text) < 25]


def _columns(lines: list[list[Bit]]) -> tuple[int, list[Bit]] | None:
    """The last line with years over the columns of a table, and where each column is."""
    for first, line in enumerate(lines):
        ends, last = _years(line), first
        if not ends:
            continue
        # In a scan, or if some dates are longer, the other columns' years can stand a little lower.
        for at in range(first + 1, len(lines)):
            if lines[at][0].height - line[0].height > 4 * LINE:
                break
            lower = [bit for bit in _years(lines[at]) if all(bit.left > end.right or bit.right < end.left for end in ends)]
            if lower:
                ends, last = [*ends, *lower], at
        if len(ends) >= 3:
            return last, sorted(ends, key=lambda end: end.left)
    return None


def _edges(columns: list[Bit]) -> list[float]:
    middles = [column.middle for column in columns]
    return [middles[0] - (middles[1] - middles[0]) / 2, *((a + b) / 2 for a, b in pairwise(middles)),
            middles[-1] + (middles[-1] - middles[-2]) / 2]


def _spans(columns: list[Bit], headings: list[Bit]) -> list[tuple[str, int] | None]:
    """Which heading each column is under: the split in which every heading is over the middle of its columns."""
    best: tuple[float, list[int]] | None = None
    for cuts in combinations(range(1, len(columns)), len(headings) - 1):
        edges = [0, *cuts, len(columns)]
        off = sum(abs((columns[a].middle + columns[b - 1].middle) / 2 - heading.middle)
                  for a, b, heading in zip(edges, edges[1:], headings, strict=False))
        if best is None or off < best[0]:
            best = off, edges
    if best is None or best[0] > 40 * len(headings):
        raise _Unclear("the headings are not over their columns")
    return [_span(heading.text) for a, b, heading in zip(best[1], best[1][1:], headings, strict=False) for _ in range(a, b)]


def _periods(lines: list[list[Bit]], at: int, columns: list[Bit]) -> list[Period]:
    """What each column is about: how long, and up to which day."""
    over = lines[max(0, at - 4):at + 1]
    edges = _edges(columns)
    own: list[tuple[str, int] | None] = []
    days = []
    for left, right in pairwise(edges):
        words = [" ".join(bit.text for bit in line if left <= bit.middle < right) for line in over]
        own.append(next((span for text in reversed(words) if (span := _span(text))), None))
        days.append(_day("|".join(filter(None, words))))
    # One day and month can stand over the years of two columns.
    dates = [group for line in over for group in _groups(line) if _day(f"{group.text}|{columns[0].text[-4:]}")]
    for i, column in enumerate(columns):
        if days[i] is None and dates:
            nearest = min(dates, key=lambda group: abs(group.middle - column.middle))
            days[i] = _day(f"{nearest.text}|{column.text}")
    if not all(own):  # then a heading is over several columns
        headings: list[Bit] = []
        for line in reversed(over):  # headings side by side can stand a little higher or lower than each other
            for group in _groups([bit for bit in line if bit.left > columns[0].left - 60]):
                near = not headings or headings[0].height - group.height < 5 * LINE
                if near and _span(group.text) and all(group.left > h.right or group.right < h.left for h in headings):
                    headings.append(group)
        if not headings:
            raise _Unclear("the headings do not say which periods the columns are about")
        own = _spans(columns, sorted(headings, key=lambda heading: heading.left))
    periods = []
    for column, day, span in zip(columns, days, own, strict=True):
        if day is None or span is None or day.month % 3 or day.month != LAST_MONTH.get(span[0], day.month):
            raise _Unclear(f"the column headed {column.text} is not about a period we know")
        periods.append((span[0], _add_months(day.replace(day=1), 1 - span[1])))
    if len(set(periods)) != len(periods):
        raise _Unclear("two columns are about the same period")
    return periods


def _unit(lines: list[list[Bit]]) -> str:
    """What the numbers of a table count, from the words above it. They are kept as printed, so this is too."""
    words = _squeeze(" ".join(bit.text for line in lines for bit in line))
    once = re.sub(r"(.)\1+", r"\1", words)  # some files print a letter several times to make it bold
    form = rf"(?:in|rs\.?|\u20b9)\W*({'|'.join(RUPEES)})"
    if not (found := re.search(form, words) or re.search(form, once)):
        raise _Unclear("its table does not say its unit")
    return RUPEES[found[1]]


def _read_table(lines: list[list[Bit]], quarter: date) -> tuple[str, dict[str, dict[Period, Decimal]]]:
    """The unit of a table, and every row we know, for every quarter, half year and year in it."""
    if (place := _columns(lines)) is None:
        raise _Unclear("its table has no line of dates")
    at, columns = place
    periods = _periods(lines, at, columns)
    if max((start for kind, start in periods if kind == "Q"), default=None) != quarter:
        raise _Unclear("its table is about another quarter")
    edges = _edges(columns)
    places: dict[str, float] = {}
    below = lines[at + 1:]
    labels = [(line, _squeeze("".join(bit.text for bit in line if bit.middle < edges[0]))) for line in below]
    for name, ways in LABELS.items():
        likeness, line = max(((max(_likeness(label, words) for words in ways), line) for line, label in labels),
                             key=lambda found: found[0], default=(0.0, []))
        if likeness >= ALIKE:
            places[name] = next(bit.height for bit in line if bit.middle < edges[0])
    if "revenue" not in places and "other" in places:  # it is the row above, and the sum will show whether that is right
        over = [line[-1].height for line, _ in labels if line[0].height < places["other"] - LINE and line[-1].middle > edges[0]]
        places |= {"revenue": max(over)} if over else {}
    if missing := LABELS.keys() - places.keys() - NOT_IN_ALL:
        raise _Unclear(f"no row for {', '.join(sorted(missing))}")
    unit = _unit(lines[:at + 1])

    def number(height: float, left: float, right: float) -> Decimal | None:
        here = [bit for line in below for bit in line if left <= bit.middle < right and abs(bit.height - height) < LINE
                and not re.search("[A-Za-z]{4}", bit.text)]  # the end of a long label
        return _number("".join(bit.text for bit in sorted(here, key=lambda bit: bit.left)))

    # Companies split the tax in different ways, but all of it stands between the profit before and after it.
    between = [(_likeness(label, TOTAL_TAX), line[0].height) for line, label in labels
               if places["before_tax"] < line[0].height < places["profit"]]
    likeness, total = max(between, default=(0.0, 0.0))
    taxes = [bit for line in below for bit in line if places["before_tax"] + LINE <= bit.height <= places["profit"] - LINE]
    found: dict[str, dict[Period, Decimal]] = {name: {} for name in places}
    for period, left, right in zip(periods, edges, edges[1:], strict=False):
        values = {name: number(height, left, right) for name, height in places.items()}
        values["tax"] = number(total, left, right) if likeness >= ALIKE else None
        if values["tax"] is None:
            rows = _lines([bit for bit in taxes if left <= bit.middle < right], WIDTH)
            values["tax"] = sum((_number("".join(bit.text for bit in row)) or Decimal(0) for row in rows), Decimal(0))
        _check(values, period)
        for name, value in values.items():
            if name in found and value is not None and period[0] in ("Q", "H", "A"):
                found[name][period] = value
    return unit, found


def _likeness(label: str, words: str) -> float:
    """How well a row begins with these words, after its number."""
    return max(SequenceMatcher(None, words, label[skip:skip + len(words)], autojunk=False).ratio() for skip in range(7))


def _check(values: dict[str, Decimal | None], period: Period) -> None:
    def off(total: str, *parts: tuple[int, str]) -> bool:
        added = sum((sign * (values[name] or Decimal(0)) for sign, name in parts), Decimal(0))
        return abs((values[total] or Decimal(0)) - added) > CENT

    if values["revenue"] is None:
        raise _Unclear(f"no revenue in the column from {period[1]:%Y-%m}")
    if off("income", (1, "revenue"), (1, "other")):
        raise _Unclear(f"total income from {period[1]:%Y-%m} is not revenue and other income together")
    if off("profit", (1, "before_tax"), (-1, "tax")):
        raise _Unclear(f"profit from {period[1]:%Y-%m} is not the profit before tax less tax")


_MONTH = "|".join(MONTHS)
_AMOUNT = r"us[$s]{1,2}(\(?\d+[.,]\d\d?\)?)(?:per|/)b(?:bl|arrel)"
_PERIOD = (rf"(?:(?:period|quarter)?(?P<first>{_MONTH})[a-z]*-?(?P<last>{_MONTH})[a-z]*(?P<year>20\d\d)"
           rf"|(?P<span>quarter|year)ended(?P<month>{_MONTH})[a-z]*(?P<end>20\d\d)"
           r"|(?:financialyear)?(?P<fy>20\d\d)-\d\d|(?:period)?q(?P<number>[1-4])(?P<qy>20\d\d)-\d\d)")


def _margin_period(words: str) -> Period | None:
    """The quarter, half year or year that a note names. Nine months are not a period we keep."""
    if not (named := re.fullmatch(_PERIOD, words)):
        return None
    if named["fy"]:
        return "A", date(int(named["fy"]), 4, 1)
    if named["qy"]:
        return "Q", _add_months(date(int(named["qy"]), 4, 1), 3 * (int(named["number"]) - 1))
    end = date(int(named["year"] or named["end"]), MONTHS.index(named["last"] or named["month"]) + 1, 1)
    if named["span"]:
        length = {"quarter": 3, "year": 12}[named["span"]]
    else:
        length = (end.month - MONTHS.index(named["first"]) - 1) % 12 + 1
    kind = {3: "Q", 6: "H", 12: "A"}.get(length)
    start = _add_months(end, 1 - length)
    fits = start.month == 4 or (kind == "Q" and start.month % 3 == 1)
    return (kind, start) if kind and fits else None


def margins(text: str, quarter: date) -> dict[Period, Decimal]:
    """The refining margins that a note states. Each counts only as a pair: a period that ends with this quarter, and the
    same one a year before. In another pair the company, or we, could have the wrong period."""
    words = re.sub("['\u2018\u2019*]", "", _squeeze(re.sub("[\u00ad\ufffe]", "-", text)))
    if not (note := re.search(r"grossrefin(?:ing|ery)margin(?:\(grm\))?(for.{0,400})", words)):
        return {}
    pairs = []
    for named, value, before, old in re.findall(rf"for(?:the)?([^:(]{{6,45}}?)is{_AMOUNT}\(([^:(]{{6,45}}?):?{_AMOUNT}", note[1]):
        about = _margin_period(named)
        same = "correspondingquarterofpreviousyear" == before and about is not None and about[0] == "Q"
        pairs.append((about, value, (about[0], _add_months(about[1], -12)) if same and about else _margin_period(before), old))
    both = re.search(rf"for(?:the)?(?:period)?quarterandyearended([a-z]+20\d\d)is{_AMOUNT}and{_AMOUNT}respectively\.?"
                     rf"\(([^:(]+):{_AMOUNT},([^:(]+):{_AMOUNT}", note[1])
    if both:
        pairs += [(_margin_period(f"quarterended{both[1]}"), both[2], _margin_period(both[4]), both[5]),
                  (_margin_period(f"yearended{both[1]}"), both[3], _margin_period(both[6]), both[7])]
    found: dict[Period, Decimal] = {}
    for period, value, earlier, old in pairs:
        if period is None or earlier != (period[0], _add_months(period[1], -12)):
            continue
        if _add_months(period[1], {"Q": 0, "H": 3, "A": 9}[period[0]]) == quarter:
            found |= {period: _amount(value), earlier: _amount(old)}
    return found


def _amount(text: str) -> Decimal:
    value = Decimal(text.strip("()").replace(",", "."))
    return -value if text.startswith("(") else value


def _dates(text: str, before: str = "") -> list[date]:
    """The dates in a text, in the order they are read. before: what must stand in front of them."""
    words = re.sub(r"(\d) ?(st|nd|rd|th)\b", r"\1", text)
    # A filing can mention an earlier letter, whose date is not its own.
    words = re.sub(r"(?is)\bletter\b.{0,40}?\bdated?\b\W*\S+", "", words)
    names = "|".join(MONTHS)
    forms: list[tuple[str, Callable[[re.Match[str]], tuple[int, int, int]]]] = [
        (r"(?<!\d)(\d\d)[./-](\d\d)[./-](20\d\d)(?!\d)", lambda m: (int(m[3]), int(m[2]), int(m[1]))),
        (rf"({names})[a-z]*\.? ?(\d{{1,2}}), ?(20\d\d)", lambda m: (int(m[3]), MONTHS.index(m[1].lower()) + 1, int(m[2]))),
        (rf"(?<!\d)(\d{{1,2}}) ?({names})[a-z]*,? ?(20\d\d)", lambda m: (int(m[3]), MONTHS.index(m[2].lower()) + 1, int(m[1]))),
    ]
    found = []
    for form, parts in forms:
        for match in re.finditer(before + form, words, re.IGNORECASE):
            try:
                found.append((match.start(), date(*parts(match))))
            except ValueError:
                continue
    return [day for _, day in sorted(found)]


def _filed_on(pages: list[_Page], quarter: date) -> date | None:
    """When the filing was made. The first page is the letter to the exchange, and begins with its date.

    Without one, it is the day the auditor signed or the board met, which is the same day.
    """
    end = _add_months(quarter, 3) - timedelta(days=1)
    last = end + timedelta(days=LONGEST_WAIT)
    letter = _dates(pages[0].text) if pages else []
    signed = [day for page in pages for day in _dates(page.text, r"dated? ?: ?")]
    others = [day for page in pages for day in _dates(page.text)]
    return next((day for day in (*letter, *signed, *others) if end < day <= last), None)


def _kind(lines: list[list[Bit]], kinds: tuple[str, ...]) -> str | None:
    """Whether the table on a page has the results of the company alone or of its group.

    Its title is above its columns. If it does not say, a file that should have one kind has that one.
    """
    if (place := _columns(lines)) is None:
        return None
    title = _squeeze(" ".join(bit.text for line in lines[:place[0]] for bit in line))
    found = re.search(r"(standalone|consolidated)[a-z]{0,12}(?:financial)?results", title)
    if found:
        return found[1]
    return kinds[0] if len(kinds) == 1 and "results" in title else None


def read_results(company: str, quarter: date, content: bytes, kinds: tuple[str, ...] = tuple(KINDS),
                 refiner: bool = True) -> Reading:
    """What a filing says.

    quarter: the first day of the quarter that the company's site says it is about.
    kinds: the results the filing should have, because some companies file those of the group by themselves.
    refiner: whether it should also have crude oil processed and a refining margin.
    """
    counts: list[Count] = []
    scanned: list[str] = []
    review: list[str] = []
    problems: dict[str, str] = {}
    done: set[str] = set()
    margin: dict[Period, Decimal] = {}
    pages: list[_Page] = []
    filed = None

    def add(name: str, unit: str, values: dict[Period, Decimal], page: _Page) -> None:
        counts.extend(Count(name, start, value, unit=unit, frequency=kind) for (kind, start), value in values.items())
        if values and page.scanned:
            scanned.append(name)

    for page in _pages(content):
        pages.append(page)
        filed = filed or _filed_on(pages, quarter)
        kind = _kind(page.lines, kinds)
        if kind and kind not in done:
            try:
                unit, found = _read_table(page.lines, quarter)
            except _Unclear as e:
                problems.setdefault(kind, str(e))
            else:
                done.add(kind)
                add(f"revenue: {company}, {KINDS[kind]}", unit, found["revenue"], page)
                add(f"net_profit: {company}, {KINDS[kind]}", unit, found["profit"], page)
                if refiner and kind == "standalone":  # the refineries are the company's own
                    add(f"crude_processed: {company}", TONNES, found.get("crude", {}), page)
        if refiner and not margin and (margin := margins(page.text, quarter)):
            add(f"refining_margin: {company}", DOLLARS, margin, page)
        if done.issuperset(kinds) and (margin or not refiner) and filed:
            break
    review += [f"{KINDS[kind]}: {problems.get(kind, 'its table was not found')}" for kind in kinds if kind not in done]
    if refiner and not margin and quarter.month != 10:  # the third quarter's note is about nine months, which we do not keep
        review.append("refining margin: not found")
    if filed is None:
        return Reading([], needs_review=["the date of the filing cannot be read", *review])
    if not counts:
        return Reading([], modified=filed, needs_review=review)
    # The filing gives a day. Its last second is used, so that no number looks public too early.
    when = datetime.combine(filed, time(23, 59, 59), IST)
    return Reading(counts, modified=filed, needs_review=review, from_scans=scanned,
                   recovered=Recovered(when, _add_months(quarter, 2), basis="filing date"))


def describe(company: str, entity: str) -> Item:
    dataset, _, name = entity.partition(": ")
    return Item(dataset, name, company)
