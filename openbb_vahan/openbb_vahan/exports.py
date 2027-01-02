"""JSON and Excel made from the archive: every version of every number, and the day we first saw it.

The archive stays the truth. These files are made from it after each run and replaced whole, so an
old value can only leave them if it left the archive, and then they are not made at all.
A source's links and fingerprints are in here so that we can prove a number. They are for us, not for
the dashboard.
"""

from __future__ import annotations

import io
import json
from collections import Counter, defaultdict
from collections.abc import Callable, Iterable, Iterator
from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any

import openpyxl
import pyarrow as pa  # type: ignore[import-untyped]
import pyarrow.compute as pc  # type: ignore[import-untyped]
import pyarrow.parquet as pq  # type: ignore[import-untyped]
from openpyxl.styles import Font
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.worksheet import Worksheet

from openbb_vahan import drafts
from openbb_vahan.archive import (
    ArchiveError,
    exports_folder,
    is_wrong_half,
    raw_name,
    replace_file,
    table_name,
)
from openbb_vahan.client import IST
from openbb_vahan.feed import Feed, Filing, Item
from openbb_vahan.insights import RUN_GAP
from openbb_vahan.joined import joined_name, open_joined
from openbb_vahan.record_index import saved_records

FROM_FILE_NAME = "from file name"
NEEDS_REVIEW, CONFIRMED = "needs review", "confirmed by a later filing"
# How a figure from a scan was checked: somebody compared it with the page, or the collector found that it agrees.
CHECKED, AGREES, ADDS_UP = "checked against the filing", "checked: another filing agrees", "checked: sums agree"
MONTHS_OF = {"quarter": 3, "half year": 6, "year": 12}  # a year that starts in April is a financial year instead
COLUMNS = ["entity", "unit", "frequency", "period_start", "value", "source_hash"]
OUR_DOWNLOAD = "our download"
REGISTER = "register's time"

Record = dict[str, Any]
Entry = dict[str, Any]
Key = tuple[str, str, str, str]  # dataset, item, unit and period


@dataclass
class Summary:
    """What the latest run brought."""

    new: int = 0
    recovered: int = 0
    changes: list[str] = field(default_factory=list)


def records_of(root: Path, source: str) -> list[Record]:
    """Every attempt of a feed, oldest first."""
    records = []
    for name, text in saved_records(root, source).items():
        try:
            record = json.loads(text)
            record["known_at"] = datetime.fromisoformat(record["known_at"])
            if "recovered" in record:
                record["uploaded_at"] = datetime.fromisoformat(record["recovered"]["uploaded_at"])
            records.append(record)
        except (ValueError, KeyError, TypeError) as e:
            raise ArchiveError(f"{name} is damaged: {type(e).__name__}") from e
    return sorted(records, key=lambda r: (r["known_at"], r["snapshot_id"]))


def _with_new_files(records: list[Record]) -> Iterator[Record]:
    """The saved tables, without those made from the same original file as the one before, unless it was read again."""
    last: dict[tuple[str, int], str] = {}
    for record in records:
        table = record["dimension"], record["year"]
        if record["error"] is None and (last.get(table) != record["sha256"] or record.get("read_again")):
            last[table] = record["sha256"]
            yield record


def _in_order_known(records: list[Record]) -> list[Record]:
    """Oldest knowledge first: old reports by the month they are about, and among our downloads by their dates.

    A report that was put up again late did not bring its old numbers back, so it does not come after the
    reports that followed it.
    """
    reports = sorted((r for r in records if "recovered" in r), key=lambda r: (r["recovered"]["report"], r["uploaded_at"]))
    places = []
    earliest = None
    for place, record in reversed(list(enumerate(reports))):
        earliest = min(earliest or record["uploaded_at"], record["uploaded_at"])
        places.append((earliest, 0, place, record))
    places += [(r["known_at"], 1, place, r) for place, r in enumerate(records) if "recovered" not in r]
    return [place[-1] for place in sorted(places, key=lambda place: place[:-1])]


def rows_of(root: Path, record: Record) -> list[dict[str, Any]]:
    """One saved table, once we know it came from the file its record names."""
    month, snapshot = f"{record['known_at']:%Y-%m}", record["snapshot_id"]
    path = root / table_name(record["source"], month, snapshot)
    try:
        if path.is_file():
            table = pq.ParquetFile(path).read(columns=COLUMNS)
        else:
            joined = open_joined(root / joined_name(record["source"], month))
            if joined is None or snapshot not in joined:
                raise ArchiveError(f"{path.name} is missing on this PC, so its values would be lost")
            table = joined.read(snapshot, COLUMNS)
        if set(pc.unique(table["source_hash"]).to_pylist()) - {record["sha256"]}:
            raise ArchiveError(f"{path.name} came from a different original file than its record says")
    except (pa.ArrowException, OSError) as e:
        raise ArchiveError(f"{path.name} is damaged: {type(e).__name__}") from e
    rows: list[dict[str, Any]] = table.to_pylist()
    return rows


def _by_filing(root: Path, feed: Feed, records: list[Record]) -> Iterator[tuple[Record, list[dict[str, Any]]]]:
    """Each filing's own numbers, in the order the filings became public, as if each were a table by itself.

    A later look brings the same filings again. Only what it says differently, or for the first time, counts.
    """
    parts = []
    for record in records:
        rows: dict[str, list[dict[str, Any]]] = defaultdict(list)
        for row in rows_of(root, record):
            rows[feed.filing_of(row["entity"])].append(row)  # type: ignore[misc]
        for number, own in rows.items():
            about = record["filings"][number]
            parts.append(({
                **record, "year": number, "source_url": about["address"],
                "recovered": {"uploaded_at": about["public_at"], "report": None, "older_date_in_file_name": None, "basis": REGISTER},
                "filing": {"filing_number": number, "form": about["form"], "accounting_standard": about["standard"],
                           "board_time": about["board_time"], "board_day": about.get("board_day")},
            }, own))
    held: dict[tuple[str, str], list[Any]] = {}
    for part, own in sorted(parts, key=lambda p: (datetime.fromisoformat(p[0]["recovered"]["uploaded_at"]), p[0]["year"], p[0]["known_at"])):
        said = sorted((row["entity"], row["unit"], row["frequency"], row["period_start"], row["value"]) for row in own)
        if held.get((part["dimension"], part["year"])) != said:
            held[part["dimension"], part["year"]] = said
            yield part, own


def plain(value: int | Decimal | None, decimals: bool = False) -> int | float | None:
    """A number as JSON and Excel have them."""
    if value is None:
        return None
    return int(value) if value == int(value) and not decimals else float(value)


def _digits(value: int | Decimal) -> int:
    """How many decimals a number has."""
    exponent = Decimal(value).normalize().as_tuple().exponent
    return max(0, -exponent) if isinstance(exponent, int) else 0


def _only_digits_differ(old: int | Decimal, new: int | Decimal, fewest: Decimal) -> bool:
    """Whether one number is the other with fewer decimals, such as 0.28 and 0.3."""
    places = max(_digits(fewest), min(_digits(old), _digits(new)))
    return _digits(old) != _digits(new) and abs(Decimal(new) - old) <= Decimal(5).scaleb(-places - 1)


def financial_year(day: date) -> str:
    """India's, from April to March: January 2027 is in 2026-27."""
    start = day.year if day.month >= 4 else day.year - 1
    return f"{start}-{(start + 1) % 100:02}"


def _period(frequency: str, start: date) -> tuple[str, str]:
    kinds = {"M": ("month", f"{start:%Y-%m}"), "D": ("date", start.isoformat())}
    for code, name in (("Q", "quarter"), ("H", "half year"), ("A", "year")):
        last = start.year * 12 + start.month + MONTHS_OF[name] - 2
        kinds[code] = name, f"{start:%Y-%m} to {last // 12}-{last % 12 + 1:02}"
    if start.month == 4:
        kinds["A"] = "financial year", financial_year(start)
    if frequency not in kinds:
        raise ValueError(f"no JSON or Excel yet for numbers with frequency {frequency!r}")
    return kinds[frequency]


def _is_recovered(record: Record) -> bool:
    """Whether a table came from an old report, and not from today's figures or a filing."""
    return "recovered" in record and record["recovered"].get("basis", "file name") == "file name"


class _Versions:
    """Follows every number through the archive and notes each time it changed."""

    def __init__(self, feed: Feed):
        self._feed = feed
        self._found: dict[Key, list[Entry]] = defaultdict(list)
        self._held: dict[tuple[str, int], set[Key]] = defaultdict(set)  # what each table last had
        self.recovered: Counter[str] = Counter()  # values that each download of an old report brought
        self._exact: dict[Key, int | Decimal | None] = {}

    def entries(self) -> list[Entry]:
        return [entry for key in sorted(self._found) for entry in self._found[key]]

    def add(self, record: Record, rows: list[dict[str, Any]], describe: Callable[[str, str], Item]) -> None:
        now: set[Key] = set()
        years = set()
        for row in rows:
            kind, period = _period(row["frequency"], row["period_start"])
            if is_wrong_half(kind, period) and not self._feed.filing_of:
                continue
            item = describe(record["dimension"], row["entity"])
            key = item.dataset, item.name, row["unit"], period
            if key in now:
                raise ArchiveError(f"{record['snapshot_id']} has {item.name} for {period} twice")
            now.add(key)
            year = financial_year(row["period_start"]) if kind != "year" else period[-7:-3]  # named by the year it ends in
            years.add(year)
            self._note(key, row["value"], record, {
                "source": self._feed.name, "dataset": item.dataset, "company": item.company, "item": item.name,
                "source_item": row["entity"], "is_total": item.is_total, "period_type": kind, "period": period,
                "financial_year": year, "unit": row["unit"]})
        table = record["dimension"], record["year"]
        gone = {key for key in self._held[table] - now if self._found[key][-1]["financial_year"] in years}
        for key in sorted(gone):
            self._note(key, None, record, self._found[key][-1])
        # A file that has moved on to a new year has not taken the old year back.
        self._held[table] = now | (self._held[table] - gone)

    def _note(self, key: Key, value: int | Decimal | None, record: Record, about: Entry) -> None:
        versions = self._found[key]
        before = self._exact.get(key)
        old = record.get("recovered")
        seen = record["known_at"].isoformat()
        scanned = about["source_item"] in record.get("from_scans", [])
        if versions and before == value:
            if versions[-1]["status"] in (NEEDS_REVIEW, AGREES) and not scanned:
                versions[-1]["status"] = CONFIRMED
            elif versions[-1]["status"] == NEEDS_REVIEW and versions[-1]["raw_sha256"] != record["sha256"]:
                versions[-1]["status"] = AGREES
            if record["known_at"] < datetime.fromisoformat(versions[-1]["first_seen_at"]):
                versions[-1]["first_seen_at"] = seen  # we had it before we saw it in an older report or filing
            return
        fewest = self._feed.printed_to.get(about["unit"])
        decimals = fewest is not None and fewest < 1
        changed = None if value is None or before is None else value - before
        self._exact[key] = value
        self.recovered[seen] += _is_recovered(record)
        self._found[key].append({
            **{name: about[name] for name in (
                "source", "dataset", "company", "item", "source_item", "is_total", "period_type", "period",
                "financial_year")},
            "value": plain(value, decimals),
            "unit": about["unit"],
            "status": NEEDS_REVIEW if scanned else record.get("source_status"),
            "first_seen_at": seen,
            "known_at": old["uploaded_at"] if old else seen,
            "source_modified": record.get("source_modified"),
            "known_on_basis": f"from {old.get('basis', 'file name')}" if old else OUR_DOWNLOAD,
            "source_report": old["report"] if old else None,
            "older_date_in_file_name": old["older_date_in_file_name"] if old else None,
            "version": len(versions) + 1,
            "previous_value": plain(before, decimals),
            "difference": plain(changed, decimals),
            "only_digits_differ": None if value is None or before is None else bool(
                fewest and _only_digits_differ(before, value, fewest)),
            "source_url": record["source_url"],
            "raw_sha256": record["sha256"],
            **record.get("filing", {}),
        })


@dataclass
class _Run:
    """One run of the collector, and what it brought."""

    records: list[Record]
    entries: list[Entry] = field(default_factory=list)
    recovered: int = 0

    @property
    def new(self) -> int:
        return sum(entry["version"] == 1 for entry in self.entries)

    @property
    def changed(self) -> list[Entry]:
        return [entry for entry in self.entries if entry["version"] > 1]


def _runs(records: list[Record], entries: list[Entry], recovered: Counter[str]) -> list[_Run]:
    """entries: what our own downloads brought. recovered: how many old values each download of a report did."""
    runs: list[_Run] = []
    by_time = defaultdict(list)
    for entry in entries:
        by_time[entry["first_seen_at"]].append(entry)
    seen = set()
    tried: set[tuple[str, int]] = set()
    for record in records:
        table = record["dimension"], record["year"]
        again = table in tried and record["snapshot_id"].endswith("-try1")  # one run starts each table once
        if not runs or again or record["known_at"] - runs[-1].records[-1]["known_at"] > RUN_GAP:
            runs.append(_Run([]))
            tried = set()
        tried.add(table)
        runs[-1].records.append(record)
        time = record["known_at"].isoformat()
        if time not in seen:
            seen.add(time)
            runs[-1].entries += by_time[time]
            runs[-1].recovered += recovered[time]
    return runs


# Excel

Row = dict[str, Any]


def _time(moment: str | datetime) -> datetime:
    """Excel has no time zones. The heading says IST."""
    moved = datetime.fromisoformat(moment) if isinstance(moment, str) else moment
    return moved.astimezone(IST).replace(tzinfo=None, microsecond=0)


def _maybe_time(moment: str | None) -> datetime | None:
    return _time(moment) if moment else None


def _day(text: str | None) -> date | None:
    return date.fromisoformat(text) if text else None


def first_day(entry: Entry) -> date:
    if entry["period_type"] == "financial year":
        return date(int(entry["period"][:4]), 4, 1)
    if entry["period_type"] in MONTHS_OF:
        return date.fromisoformat(f"{entry['period'][:7]}-01")
    return date.fromisoformat(entry["period"] if entry["period_type"] == "date" else f"{entry['period']}-01")


def _about(entry: Entry, period: str = "Period") -> Row:
    return {"Source": entry["source"], "Dataset": entry["dataset"], "Company": entry["company"], "Item": entry["item"],
            "Is a total": "yes" if entry["is_total"] else "no", "Financial year": entry["financial_year"],
            "Period type": entry["period_type"], period: first_day(entry)}


def _proof(entry: Entry) -> Row:
    return {"Status": entry["status"], "Version": entry["version"], "First seen (IST)": _time(entry["first_seen_at"]),
            "Known on (IST)": _time(entry["known_at"]), "Date known from": entry["known_on_basis"],
            "Report": entry["source_report"], "Older date in file name": _day(entry["older_date_in_file_name"]),
            "Source changed on": _day(entry["source_modified"]),
            "Source link": entry["source_url"], "Fingerprint of the original": entry["raw_sha256"]}


def _value_row(entry: Entry, period: str = "Period") -> Row:
    return {**_about(entry, period), "Value": entry["value"], "Unit": entry["unit"], **_proof(entry)}


def _change_row(entry: Entry) -> Row:
    return {**_about(entry), "Old value": entry["previous_value"], "New value": entry["value"],
            "Difference": entry["difference"],
            "Only digits differ": "yes" if entry["only_digits_differ"] else "no", "Unit": entry["unit"], **_proof(entry)}


def _source_rows(feed: Feed, records: list[Record]) -> list[Row]:
    """The current version of each table."""
    first: dict[tuple[str, int], Record] = {(r["dimension"], r["year"]): r for r in _with_new_files(records)}
    last = {(r["dimension"], r["year"]): r["known_at"] for r in records if r["error"] is None}
    seen: dict[tuple[str, int, str], datetime] = {}
    for r in records:
        if r["error"] is None:
            seen.setdefault((r["dimension"], r["year"], r["sha256"]), r["known_at"])  # a file read again is not a new one
    old: Record = {}
    return [{
        "Table": table, "Financial year": None if year > 2100 else f"{year}-{(year + 1) % 100:02}",
        "Report": record.get("recovered", old).get("report"),
        "Date in file name (IST)": _maybe_time(record.get("recovered", old).get("uploaded_at")),
        "Needs review": "; ".join(record.get("needs_review", [])) or None, "What it is": feed.measure(table).metric,
        "Credit": f"Source: {feed.name}. Compiled by AsOfData.", "Status": record.get("source_status"),
        "First seen (IST)": _time(seen[table, year, record["sha256"]]), "Last checked (IST)": _time(last[table, year]),
        "Source changed on": _day(record.get("source_modified")), "Source link": record["source_url"],
        "Fingerprint of the original": record["sha256"],
    } for (table, year), record in sorted(first.items())]


def _run_row(feed: Feed, run: _Run) -> Row:
    last = {(r["dimension"], r["year"]): r["error"] for r in run.records}  # a retry replaces the try before
    failed = [f"{name} {year}: {error}" for (name, year), error in last.items() if error is not None]
    parts = [f"{run.new} new, {len(run.changed)} changed"] if run.entries else []
    if run.recovered:
        parts.append(f"{run.recovered} recovered")
    if not parts and not failed:
        parts.append("Nothing changed")
    if failed:
        parts.append(f"Failed: {'; '.join(failed)}")
    return {"Started (IST)": _time(run.records[0]["known_at"]), "Ended (IST)": _time(run.records[-1]["known_at"]),
            "Tables saved": len(last) - len(failed), "New values": run.new, "Changed values": len(run.changed),
            "Recovered values": run.recovered, "Result": ". ".join(parts), "Source link": feed.url}


_VALUE_HEAD = ["Source", "Dataset", "Company", "Item", "Is a total", "Financial year", "Period type", "Period", "Value",
               "Unit", "Status", "Version", "First seen (IST)", "Known on (IST)", "Date known from", "Report",
               "Older date in file name", "Source changed on", "Source link", "Fingerprint of the original"]
_CHANGE_HEAD = [name for head in _VALUE_HEAD for name in (
    ["Old value", "New value", "Difference", "Only digits differ"] if head == "Value" else [head])]
_SOURCE_HEAD = ["Table", "Financial year", "Report", "Date in file name (IST)", "Needs review", "What it is", "Credit",
                "Status", "First seen (IST)", "Last checked (IST)", "Source changed on", "Source link",
                "Fingerprint of the original"]
_RUN_HEAD = ["Started (IST)", "Ended (IST)", "Tables saved", "New values", "Changed values", "Recovered values", "Result",
             "Source link"]
_RESULT_HEAD = ["Company", "Measure", "Item", "Financial year", "Period type", "Period", "Value", "Unit", "Quarters add up",
                "Status", "Version", "First seen (IST)", "Known on (IST)", "Date known from", "Source link",
                "Fingerprint of the original"]
_BESIDE_HEAD = ["Company", "Measure", "Period type", "Period", "Financial year", "PPAC", "Company's own", "Difference", "Unit",
                "Company's status", "First seen (IST)", "PPAC link", "Company link"]

_FILING_MORE = ["Filing number", "Form", "Accounting standard", "Board approved (IST)", "Board approved on"]
_FILING_HEAD = ["Company", "Form", "About", "Papers in it", "Reports on the period to", "Filed on", "Public since (IST)", "First seen (IST)",
                "Filing number", "Source link"]
_FUEL_HEAD = ["Company", "Item", "Period type", "Period", "Financial year", "Revenue", "Net profit", "Unit", "Status",
              "PPAC product", "Fuel use is for", "Fuel use", "Fuel use unit", "First seen (IST)", "Company link", "PPAC link"]


def fill(sheet: Worksheet, head: list[str], rows: Iterable[Row]) -> None:
    widths = [len(name) for name in head]
    for column, name in enumerate(head, start=1):
        sheet.cell(1, column, name).font = Font(bold=True)
    for line, row in enumerate(rows, start=2):
        for column, name in enumerate(head, start=1):
            value = row[name]
            if value is None:
                continue
            cell = sheet.cell(line, column, value)
            if isinstance(value, str):
                cell.data_type = "s"  # so that text from a source can never run as a formula
            elif isinstance(value, float) and value.is_integer():
                cell.number_format = "0.0#########"  # 8.0 was printed as 8.0
            elif isinstance(value, datetime):
                cell.number_format = "yyyy-mm-dd hh:mm:ss"
            elif isinstance(value, date):
                cell.number_format = "yyyy-mm-dd"
            widths[column - 1] = max(widths[column - 1], len(str(value)))
    for column, width in enumerate(widths, start=1):
        sheet.column_dimensions[get_column_letter(column)].width = min(width + 2, 50)
    sheet.freeze_panes = "A2"
    sheet.auto_filter.ref = sheet.dimensions


def latest_versions(entries: list[Entry]) -> list[Entry]:
    return list({(e["dataset"], e["item"], e["unit"], e["period"]): e for e in entries}.values())


def exactly(value: float) -> Decimal:
    return Decimal(str(value))


def _quarters_add_up(year: Entry, held: dict[tuple[str, str, str, str], Entry]) -> str | None:
    """Whether a year's four quarters make the year, for figures that can be added and are in the same unit."""
    if year["period_type"] != "financial year" or year["dataset"] == "refining_margin" or year["value"] is None:
        return None
    start = first_day(year)
    names = [_period("Q", date(start.year + (month > 12), (month - 1) % 12 + 1, 1))[1] for month in (4, 7, 10, 13)]
    quarters = [held.get((year["dataset"], year["item"], year["unit"], name)) for name in names]
    values = [exactly(q["value"]) for q in quarters if q and q["value"] is not None]
    if len(values) < 4:
        return None
    added = sum(values, Decimal(0))
    off = Decimal("0.003") if year["dataset"] == "crude_processed" else Decimal("0.05")  # each was rounded by the company
    return "yes" if abs(added - exactly(year["value"])) <= off else f"no, they make {plain(added)}"


def _check_scans(entries: list[Entry], checks: set[tuple[Any, ...]]) -> None:
    """Say how figures from scans were checked. One that nothing backs still needs review."""
    held = {(e["dataset"], e["item"], e["unit"], e["period"]): e for e in latest_versions(entries) if e["value"] is not None}
    for whole in held.values():
        if whole["period_type"] not in ("half year", "financial year") or whole["dataset"] == "refining_margin":
            continue  # a margin is an average, which does not add up
        year = first_day(whole).year
        first, second, third, fourth = (_period("Q", date(year + (month > 12), (month - 1) % 12 + 1, 1))[1] for month in (4, 7, 10, 13))
        half = _period("H", date(year, 4, 1))[1]
        ways = [[first, second]] if whole["period_type"] == "half year" else [[first, second, third, fourth], [half, third, fourth]]
        for names in ways:
            parts = [held.get((whole["dataset"], whole["item"], whole["unit"], name)) for name in names]
            found = [part for part in parts if part]
            # To the last digit: a small difference can be the company's rounding, but also a digit read wrongly.
            if len(found) == len(names) and sum((exactly(part["value"]) for part in found), Decimal(0)) == exactly(whole["value"]):
                for entry in (whole, *found):
                    if entry["status"] == NEEDS_REVIEW:
                        entry["status"] = ADDS_UP
    for entry in entries:
        if entry["status"] in (NEEDS_REVIEW, AGREES, ADDS_UP) and drafts.figure_key(entry) in checks:
            entry["status"] = CHECKED


def result_rows(entries: list[Entry]) -> list[Row]:
    """Each company's latest figures, from its own filings."""
    latest = latest_versions(entries)
    held = {(e["dataset"], e["item"], e["unit"], e["period"]): e for e in latest}
    return [{**_proof(e), "Company": e["company"], "Measure": e["dataset"].replace("_", " "), "Item": e["item"],
             "Financial year": e["financial_year"], "Period type": e["period_type"], "Period": e["period"],
             "Value": e["value"], "Unit": e["unit"], "Quarters add up": _quarters_add_up(e, held)} for e in latest]


def _months(entry: Entry) -> list[str]:
    """The months of a quarter, half year or financial year."""
    start = first_day(entry)
    first = start.year * 12 + start.month - 1
    return [f"{n // 12}-{n % 12 + 1:02}" for n in range(first, first + MONTHS_OF.get(entry["period_type"], 12))]


def beside_rows(official: list[Entry], filed: list[Entry]) -> list[Row]:
    """Crude oil processed as PPAC has it, next to the company's own number for the same months.

    PPAC's is added up from its refineries, because what its company totals include changes.
    """
    months: dict[tuple[str, str], list[Entry]] = defaultdict(list)
    for entry in latest_versions(official):
        if (entry["dataset"], entry["period_type"], entry["unit"]) == ("crude_processed", "month", "thousand tonnes") \
                and not entry["is_total"] and entry["value"] is not None:
            months[entry["company"], entry["period"]].append(entry)
    rows = []
    for own in latest_versions(filed):
        if own["dataset"] != "crude_processed" or own["unit"] != "million tonnes" or own["value"] is None:
            continue
        parts = [months.get((own["company"], name), []) for name in _months(own)]
        if not all(parts):
            continue  # a month is missing, so there is nothing to compare
        found = [entry for part in parts for entry in part]
        ppac = sum((exactly(entry["value"]) for entry in found), Decimal(0))
        company = exactly(own["value"]) * 1000
        rows.append({
            "Company": own["company"], "Measure": "crude processed", "Period type": own["period_type"], "Period": own["period"],
            "Financial year": own["financial_year"], "PPAC": plain(ppac), "Company's own": plain(company),
            "Difference": plain(ppac - company), "Unit": "thousand tonnes", "Company's status": own["status"],
            "First seen (IST)": max(_time(entry["first_seen_at"]) for entry in (*found, own)),
            "PPAC link": found[0]["source_url"], "Company link": own["source_url"]})
    return rows


def fuel_rows(official: list[Entry], filed: list[Entry], sells: dict[str, str]) -> list[Row]:
    """What a company took in, next to how much of its product all of India used in the same months.

    PPAC does not name these companies. The fuel use is not their own sales.
    """
    used = {(entry["item"], entry["period"]): entry for entry in latest_versions(official)
            if (entry["dataset"], entry["period_type"], entry["unit"]) == ("fuel_use", "month", "thousand tonnes")
            and entry["value"] is not None}
    latest = latest_versions(filed)
    profits = {(entry["item"], entry["unit"], entry["period"]): entry for entry in latest if entry["dataset"] == "net_profit"}
    rows = []
    for own in latest:
        product = sells.get(own["company"])
        if own["dataset"] != "revenue" or product is None:
            continue
        found = [used[product, name] for name in _months(own) if (product, name) in used]
        if len(found) < len(_months(own)):
            continue
        profit = profits.get((own["item"], own["unit"], own["period"]))
        both = [own, profit] if profit else [own]
        states = {entry["status"] for entry in both}
        rows.append({
            "Company": own["company"], "Item": own["item"], "Period type": own["period_type"], "Period": own["period"],
            "Financial year": own["financial_year"], "Revenue": own["value"], "Net profit": profit["value"] if profit else None,
            "Unit": own["unit"], "Status": NEEDS_REVIEW if NEEDS_REVIEW in states else own["status"],
            "PPAC product": product, "Fuel use is for": "All India",
            "Fuel use": plain(sum((exactly(entry["value"]) for entry in found), Decimal(0))), "Fuel use unit": "thousand tonnes",
            "First seen (IST)": max(_time(entry["first_seen_at"]) for entry in (*found, *both)),
            "Company link": own["source_url"], "PPAC link": found[0]["source_url"]})
    return rows


def _workbook(feed: Feed, read: _Read, runs: list[_Run], beside: _Read, quotes: list[tuple[Feed, _Read]]) -> bytes:
    entries = read.entries
    latest = latest_versions(entries)
    drafted = [entry for _, quoted in quotes for entry in quoted.drafted]
    changes = sorted((e for e in entries if e["version"] > 1), key=lambda e: datetime.fromisoformat(e["known_at"]))
    monthly = [_value_row(e, "Month") for e in latest if e["period_type"] == "month"]
    sheets: dict[str, tuple[list[str], Iterable[Row]]] = {
        "Latest values": (_VALUE_HEAD, map(_value_row, latest)),
        "Changes": (_CHANGE_HEAD, map(_change_row, changes)),
        "PPAC monthly": ([name if name != "Period" else "Month" for name in _VALUE_HEAD], monthly),
        "Company results": (_RESULT_HEAD, result_rows(beside.entries)),
        "Promises": (drafts.PROMISE_HEAD, drafts.rows(drafted, "promise")),
        "Government statements": (drafts.STATEMENT_HEAD, drafts.rows(drafted, "statement")),
        "PPAC against company": (_BESIDE_HEAD, beside_rows(entries, beside.entries)),
        "Company beside fuel use": (_FUEL_HEAD, fuel_rows(entries, beside.entries, feed.beside.sells if feed.beside else {})),
        "Sources": (_SOURCE_HEAD, [*_source_rows(feed, read.records),
                                   *(_source_rows(feed.beside, beside.records) if feed.beside else []),
                                   *(row for other, quoted in quotes if other != feed.beside
                                     for row in _source_rows(other, [r for r in quoted.records if "drafts" in r]))]),
        "Run log": (_RUN_HEAD, [_run_row(feed, run) for run in runs]),
    }
    return _book(sheets)


def _book(sheets: dict[str, tuple[list[str], Iterable[Row]]]) -> bytes:
    book = openpyxl.Workbook()
    book.remove(book.worksheets[0])
    for title, (head, rows) in sheets.items():
        fill(book.create_sheet(title), head, rows)
    out = io.BytesIO()
    book.save(out)
    return out.getvalue()


def _with_filing(row: Row, entry: Entry) -> Row:
    return {**row, "Filing number": entry["filing_number"], "Form": entry["form"], "Accounting standard": entry["accounting_standard"],
            "Board approved (IST)": _maybe_time(entry["board_time"]), "Board approved on": _day(entry["board_day"])}


def _filing_rows(root: Path, feed: Feed, records: list[Record]) -> list[Row]:
    """Every filing on the saved lists, newest first, with the first list we saw it on."""
    found: dict[str, tuple[Filing, datetime]] = {}
    for record in _with_new_files(records):
        try:
            for filing in feed.list_of(record["dimension"], (root / raw_name(record["sha256"])).read_bytes) or []:  # type: ignore[misc]
                found[filing.number] = filing, found.get(filing.number, (filing, record["known_at"]))[1]
        except OSError as e:
            raise ArchiveError(f"the saved {record['dimension']} is missing on this PC") from e
    papers = {number: "; ".join(subjects) for record in records for number, subjects in record.get("papers", {}).items()}
    return [{"Company": filing.company, "Form": filing.form, "About": filing.about, "Papers in it": papers.get(filing.number), "Reports on the period to": filing.period,
             "Filed on": filing.filed, "Public since (IST)": _time(filing.public_at), "First seen (IST)": _time(seen),
             "Filing number": filing.number, "Source link": filing.address}
            for filing, seen in sorted(found.values(), key=lambda pair: (pair[0].public_at, pair[0].number), reverse=True)]


def _filings_workbook(root: Path, feed: Feed, read: _Read, runs: list[_Run]) -> bytes:
    """The Excel file of a feed that reads filings from an official register."""
    entries = read.entries
    latest = latest_versions(entries)
    value_head, change_head = ([*head, *_FILING_MORE] for head in (_VALUE_HEAD, _CHANGE_HEAD))
    changes = sorted((e for e in entries if e["version"] > 1), key=lambda e: datetime.fromisoformat(e["known_at"]))

    def results(*kinds: str) -> tuple[list[str], Iterable[Row]]:
        return value_head, [_with_filing(_value_row(e), e) for e in latest if e["period_type"] in kinds]

    return _book({
        "Latest values": (value_head, [_with_filing(_value_row(e), e) for e in latest]),
        "Changes": (change_head, [_with_filing(_change_row(e), e) for e in changes]),
        "Quarterly results": results("quarter"),
        "Yearly results": results("financial year", "year"),
        "Filings": (_FILING_HEAD, _filing_rows(root, feed, read.records)),
        "Sources": (_SOURCE_HEAD, _source_rows(feed, read.records)),
        "Run log": ([*_RUN_HEAD, "Odd periods left out"], [
            {**_run_row(feed, run), "Odd periods left out": sum(r.get("odd_periods", 0) for r in run.records)} for run in runs]),
    })


def _change_text(entry: Entry) -> str:
    old, new = ("blank" if value is None else value for value in (entry["previous_value"], entry["value"]))
    return f"{entry['item']}, {entry['dataset']}, {entry['period']}: {old} to {new} {entry['unit']}"


@dataclass
class _Read:
    """What the archive holds of a feed."""

    records: list[Record] = field(default_factory=list)
    entries: list[Entry] = field(default_factory=list)
    ours: list[Entry] = field(default_factory=list)  # judged only by what was today's when we saw it
    recovered: Counter[str] = field(default_factory=Counter)
    drafted: list[Entry] = field(default_factory=list)


def _read(root: Path, feed: Feed) -> _Read:
    if feed.describe is None:
        raise ValueError(f"{feed.name} does not say what its rows are")
    records = records_of(root, feed.id)
    versions, ours = _Versions(feed), _Versions(feed)
    new = list(_with_new_files(records))
    parts = _by_filing(root, feed, new) if feed.filing_of else ((record, rows_of(root, record)) for record in _in_order_known(new))
    for record, rows in parts:
        versions.add(record, rows, feed.describe)
        if not _is_recovered(record):
            ours.add(record, rows, feed.describe)
    decided = records if feed.id == drafts.DECIDED_IN else records_of(root, drafts.DECIDED_IN)
    decisions = drafts.decisions_in(decided)
    day = max((record["known_at"].astimezone(IST).date() for record in records), default=date.min)
    entries = versions.entries()
    _check_scans(entries, drafts.checks_in(decided))
    return _Read(records, entries, ours.entries(), versions.recovered, drafts.entries(records, decisions, day))


def unchecked(root: Path, feed: Feed) -> list[Entry]:
    """The latest figures from scans that nothing backs yet."""
    return [entry for entry in latest_versions(_read(root, feed).entries) if entry["status"] == NEEDS_REVIEW]


def export(root: Path, feed: Feed) -> Summary:
    """Make a feed's JSON and Excel files again from the archive. Says what the latest run brought.

    Raises ArchiveError, and leaves the files as they are, if any table they need is not on this PC.
    """
    read = _read(root, feed)
    runs = _runs(read.records, read.ours, read.recovered)
    files: dict[str, list[Entry]] = defaultdict(list)
    for entry in read.entries:
        files[f"{entry['dataset']}/{entry['financial_year']}.json"].append(entry)
    for entry in read.drafted:
        files[drafts.file_of(entry)].append(entry)
    folder = root / exports_folder(feed.id)
    workbook = None
    if feed.workbook:
        beside = _read(root, feed.beside) if feed.beside else _Read()
        quotes = [(other, beside if other == feed.beside else _read(root, other)) for other in feed.quotes]
        workbook = _filings_workbook(root, feed, read, runs) if feed.list_of else _workbook(feed, read, runs, beside, quotes)
    for name, held in files.items():
        content = (json.dumps(held, indent=1, ensure_ascii=False) + "\n").encode()
        if not (folder / name).is_file() or (folder / name).read_bytes() != content:
            replace_file(folder / name, content)
    if workbook:
        replace_file(folder / f"{feed.id}.xlsx", workbook)
    return Summary(runs[-1].new, runs[-1].recovered, [_change_text(entry) for entry in runs[-1].changed]) if runs else Summary()
