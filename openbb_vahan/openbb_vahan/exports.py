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

from openbb_vahan.archive import ArchiveError, exports_folder, replace_file, table_name
from openbb_vahan.client import IST
from openbb_vahan.feed import Feed, Item
from openbb_vahan.insights import RUN_GAP
from openbb_vahan.joined import joined_name, open_joined
from openbb_vahan.record_index import saved_records

FROM_FILE_NAME = "from file name"
COLUMNS = ["entity", "unit", "frequency", "period_start", "value", "source_hash"]
OUR_DOWNLOAD = "our download"

Record = dict[str, Any]
Entry = dict[str, Any]
Key = tuple[str, str, str, str]  # dataset, item, unit and period


@dataclass
class Summary:
    """What the latest run brought."""

    new: int = 0
    recovered: int = 0
    changes: list[str] = field(default_factory=list)


def _records(root: Path, source: str) -> list[Record]:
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
    """The saved tables, without those made from the same original file as the one before."""
    last: dict[tuple[str, int], str] = {}
    for record in records:
        table = record["dimension"], record["year"]
        if record["error"] is None and last.get(table) != record["sha256"]:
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


def _rows(root: Path, record: Record) -> list[dict[str, Any]]:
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


def _plain(value: int | Decimal | None, decimals: bool = False) -> int | float | None:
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
    if start.month == 4:
        kinds["A"] = "financial year", financial_year(start)
    if frequency not in kinds:
        raise ValueError(f"no JSON or Excel yet for numbers with frequency {frequency!r}")
    return kinds[frequency]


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
            item = describe(record["dimension"], row["entity"])
            kind, period = _period(row["frequency"], row["period_start"])
            key = item.dataset, item.name, row["unit"], period
            if key in now:
                raise ArchiveError(f"{record['snapshot_id']} has {item.name} for {period} twice")
            now.add(key)
            year = financial_year(row["period_start"])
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
        if versions and before == value:
            if not old and record["known_at"] < datetime.fromisoformat(versions[-1]["first_seen_at"]):
                versions[-1]["first_seen_at"] = seen  # we had it before we saw it in an old report
            return
        fewest = self._feed.printed_to.get(about["unit"])
        decimals = fewest is not None and fewest < 1
        changed = None if value is None or before is None else value - before
        self._exact[key] = value
        self.recovered[seen] += bool(old)
        self._found[key].append({
            **{name: about[name] for name in (
                "source", "dataset", "company", "item", "source_item", "is_total", "period_type", "period",
                "financial_year")},
            "value": _plain(value, decimals),
            "unit": about["unit"],
            "status": record.get("source_status"),
            "first_seen_at": seen,
            "known_at": old["uploaded_at"] if old else seen,
            "source_modified": record.get("source_modified"),
            "known_on_basis": FROM_FILE_NAME if old else OUR_DOWNLOAD,
            "source_report": old["report"] if old else None,
            "older_date_in_file_name": old["older_date_in_file_name"] if old else None,
            "version": len(versions) + 1,
            "previous_value": _plain(before, decimals),
            "difference": _plain(changed, decimals),
            "only_digits_differ": None if value is None or before is None else bool(
                fewest and _only_digits_differ(before, value, fewest)),
            "source_url": record["source_url"],
            "raw_sha256": record["sha256"],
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


def _first_day(entry: Entry) -> date:
    if entry["period_type"] == "financial year":
        return date(int(entry["period"][:4]), 4, 1)
    return date.fromisoformat(entry["period"] if entry["period_type"] == "date" else f"{entry['period']}-01")


def _about(entry: Entry, period: str = "Period") -> Row:
    return {"Source": entry["source"], "Dataset": entry["dataset"], "Company": entry["company"], "Item": entry["item"],
            "Is a total": "yes" if entry["is_total"] else "no", "Financial year": entry["financial_year"],
            "Period type": entry["period_type"], period: _first_day(entry)}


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
    old: Record = {}
    return [{
        "Table": table, "Financial year": None if "recovered" in record else f"{year}-{(year + 1) % 100:02}",
        "Report": record.get("recovered", old).get("report"),
        "Date in file name (IST)": _maybe_time(record.get("recovered", old).get("uploaded_at")),
        "Needs review": "; ".join(record.get("needs_review", [])) or None, "What it is": feed.measure(table).metric,
        "Credit": f"Source: {feed.name}. Compiled by AsOfData.", "Status": record.get("source_status"),
        "First seen (IST)": _time(record["known_at"]), "Last checked (IST)": _time(last[table, year]),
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
_LATER = ["Company", "First seen (IST)", "Source link"]  # until we collect them


def _fill(sheet: Worksheet, head: list[str], rows: Iterable[Row]) -> None:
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


def _workbook(feed: Feed, records: list[Record], entries: list[Entry], runs: list[_Run]) -> bytes:
    latest = list({(e["dataset"], e["item"], e["unit"], e["period"]): e for e in entries}.values())
    changes = sorted((e for e in entries if e["version"] > 1), key=lambda e: datetime.fromisoformat(e["known_at"]))
    monthly = [_value_row(e, "Month") for e in latest if e["period_type"] == "month"]
    sheets: dict[str, tuple[list[str], Iterable[Row]]] = {
        "Latest values": (_VALUE_HEAD, map(_value_row, latest)),
        "Changes": (_CHANGE_HEAD, map(_change_row, changes)),
        "PPAC monthly": ([name if name != "Period" else "Month" for name in _VALUE_HEAD], monthly),
        "Company results": (_LATER, []),
        "Promises": (_LATER, []),
        "Government statements": (_LATER, []),
        "PPAC against company": (_LATER, []),
        "Sources": (_SOURCE_HEAD, _source_rows(feed, records)),
        "Run log": (_RUN_HEAD, [_run_row(feed, run) for run in runs]),
    }
    book = openpyxl.Workbook()
    book.remove(book.worksheets[0])
    for title, (head, rows) in sheets.items():
        _fill(book.create_sheet(title), head, rows)
    out = io.BytesIO()
    book.save(out)
    return out.getvalue()


def _change_text(entry: Entry) -> str:
    old, new = ("blank" if value is None else value for value in (entry["previous_value"], entry["value"]))
    return f"{entry['item']}, {entry['dataset']}, {entry['period']}: {old} to {new} {entry['unit']}"


def export(root: Path, feed: Feed) -> Summary:
    """Make a feed's JSON and Excel files again from the archive. Says what the latest run brought.

    Raises ArchiveError, and leaves the files as they are, if any table they need is not on this PC.
    """
    if feed.describe is None:
        raise ValueError(f"{feed.name} does not say what its rows are")
    records = _records(root, feed.id)
    versions = _Versions(feed)
    ours = _Versions(feed)  # only what we downloaded as today's numbers, which is what a run is judged by
    for record in _in_order_known(list(_with_new_files(records))):
        rows = _rows(root, record)
        versions.add(record, rows, feed.describe)
        if "recovered" not in record:
            ours.add(record, rows, feed.describe)
    entries = versions.entries()
    runs = _runs(records, ours.entries(), versions.recovered)

    files: dict[str, list[Entry]] = defaultdict(list)
    for entry in entries:
        files[f"{entry['dataset']}/{entry['financial_year']}.json"].append(entry)
    folder = root / exports_folder(feed.id)
    workbook = _workbook(feed, records, entries, runs)
    for name, held in files.items():
        content = (json.dumps(held, indent=1, ensure_ascii=False) + "\n").encode()
        if not (folder / name).is_file() or (folder / name).read_bytes() != content:
            replace_file(folder / name, content)
    replace_file(folder / f"{feed.id}.xlsx", workbook)
    return Summary(runs[-1].new, runs[-1].recovered, [_change_text(entry) for entry in runs[-1].changed]) if runs else Summary()
