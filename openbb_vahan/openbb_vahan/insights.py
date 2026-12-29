"""Answer "what did we know at this time?" from the collector's archive.

Read-only. Every answer uses, for each table, the latest copy that had arrived by the chosen time,
so replaying a past day never shows a number that came later.
"""

from __future__ import annotations

import csv
import hashlib
import io
import json
import re
from collections import defaultdict
from collections.abc import Iterable, Iterator
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from decimal import Decimal
from functools import lru_cache
from pathlib import Path
from typing import Any

import pyarrow as pa  # type: ignore[import-untyped]
import pyarrow.compute as pc  # type: ignore[import-untyped]
import pyarrow.parquet as pq  # type: ignore[import-untyped]

from openbb_vahan.archive import ArchiveError
from openbb_vahan.client import IST
from openbb_vahan.cloud import CloudCopy
from openbb_vahan.feed import FREQUENCIES, Feed, Link, Links, Table, link_on
from openbb_vahan.joined import JoinedFile, joined_name, open_joined
from openbb_vahan.record_index import INDEX, load, record_names
from openbb_vahan.vahan_feed import VAHAN

Number = int | float

RUN_GAP = timedelta(minutes=30)  # attempts closer together than this belong to one run
MANY = 3  # from this many tables of one month, a joined file is less to download
TABLE_COLUMNS = ["entity", "period_start", "is_period_complete", "value"]


@lru_cache(maxsize=1)
def sector_map() -> dict[str, dict[str, str]]:
    """NSE symbol -> its ISIN and NSE sector, from sector_map.csv."""
    path = Path(__file__).resolve().parent / "sector_map.csv"
    with path.open(encoding="utf-8", newline="") as f:
        return {row["nse_symbol"]: row for row in csv.DictReader(f)}


@dataclass(frozen=True)
class Snapshot:
    """One table as it arrived at one time."""

    id: str
    known_at: datetime
    dimension: str
    year: int
    sha256: str

    def proof(self) -> dict[str, str]:
        return {"id": self.id, "known_at": self.known_at.isoformat(), "sha256": self.sha256}


@dataclass
class _Counts:
    """The part of a table the dashboard needs. Months are written 2026-11."""

    complete: dict[str, bool] = field(default_factory=dict)
    totals: dict[str, Number] = field(default_factory=lambda: defaultdict(int))
    # Company symbol (or the name itself, for other breakdowns) -> month -> source name -> count
    parts: dict[str, dict[str, dict[str, Number]]] = field(default_factory=dict)


def _plain(value: int | Decimal) -> Number:
    """A number the page can read. The archive keeps the exact one."""
    return int(value) if value == int(value) else float(value)


def _add(values: Iterable[Number]) -> Number:
    """A total, without the stray digits that adding floats leaves (0.1 + 0.2 is not quite 0.3)."""
    total = sum(values)
    return round(total, 10) if isinstance(total, float) else total


def _growth(now: Number | None, before: Number | None) -> float | None:
    """Change as a fraction. Unknown, not zero, when either side is missing or there was nothing before."""
    return None if now is None or not before else now / before - 1


def _first_day(month: str) -> date:
    return date.fromisoformat(f"{month}-01")


def _months_back(month: str, count: int) -> str:
    year, number = map(int, month.split("-"))
    year, number = divmod(year * 12 + number - 1 - count, 12)
    return f"{year}-{number + 1:02}"


def _sum_or_none(values: list[Number | None]) -> Number | None:
    """A total with a missing part is unknown, not smaller."""
    known = [v for v in values if v is not None]
    return _add(known) if len(known) == len(values) else None


class _Known:
    """One breakdown as it was known at one time, with its years joined together."""

    def __init__(self, tables: dict[int, tuple[Snapshot, _Counts]], links: Links):
        self._tables = tables
        self.links = links
        self.company_names = {row["nse_symbol"]: row["listed_parent"] for rows in links.values() for row in rows}
        self.complete = {m: done for _, counts in tables.values() for m, done in counts.complete.items()}
        self.months = sorted(self.complete)
        self.names = sorted({name for _, counts in tables.values() for name in counts.parts})
        finished = [m for m in self.months if self.complete[m]]
        if not finished:
            raise LookupError("no finished month had been collected by then")
        self.month = finished[-1]
        self.open_month = self.months[-1] if self.months[-1] > self.month else None

    def link(self, name: str, month: str) -> Link:
        """The link behind a number we show, so there is one."""
        link = link_on(self.links, name, _first_day(month))
        if link is None:
            raise LookupError(f"{name} belonged to no listed company in {month}")
        return link

    def was_listed(self, symbol: str, month: str) -> bool:
        """Whether any name belonged to this company then. If not, it has no number, rather than a missing one."""
        links = (link_on(self.links, name, _first_day(month)) for name in self.links)
        return any(link is not None and link["nse_symbol"] == symbol for link in links)

    def _table(self, month: str) -> tuple[Snapshot, _Counts] | None:
        return self._tables.get(int(month[:4]))

    def parts(self, name: str, month: str) -> dict[str, Number]:
        table = self._table(month)
        return table[1].parts.get(name, {}).get(month, {}) if table else {}

    def value(self, name: str, month: str | None) -> Number | None:
        parts = self.parts(name, month) if month else {}
        return _add(parts.values()) if parts else None

    def total(self, month: str) -> Number:
        table = self._table(month)
        return _add([table[1].totals[month]]) if table else 0

    def share(self, name: str, month: str) -> float | None:
        value, total = self.value(name, month), self.total(month)
        return value / total if value is not None and total else None

    def snapshot(self, month: str) -> Snapshot:
        return self._tables[int(month[:4])][0]

    @property
    def known_at(self) -> datetime:
        return self.snapshot(self.month).known_at


class Archive:
    """Reads one feed from an archive folder. New collections show up without a restart.

    cloud: fills the folder from Hugging Face as files are needed. Without it, the folder is the archive.
    """

    def __init__(self, root: Path, feed: Feed = VAHAN, cloud: CloudCopy | None = None):
        self._root = root
        self._feed = feed
        self._cloud = cloud
        self._record_cache: dict[str, dict[str, Any]] = {}
        self._count_cache: dict[str, _Counts] = {}
        self._joined_cache: dict[str, JoinedFile] = {}
        if cloud:
            cloud.refresh()
        elif not (root / "captures").is_dir():
            raise ArchiveError(f"no archive in {root}; run the collector first")

    def _records(self) -> list[dict[str, Any]]:
        """Every attempt, oldest first. A record never changes, so each is read once."""
        if self._cloud:
            self._cloud.refresh()
        for name, text in self._new_records():
            try:
                record = json.loads(text)
                record["source"]  # every record names its feed
                record["known_at"] = datetime.fromisoformat(record["known_at"])
            except (ValueError, KeyError, TypeError) as e:
                raise ArchiveError(f"{Path(name).name} is damaged: {type(e).__name__}") from e
            self._record_cache[name] = record
        mine = [r for r in self._record_cache.values() if r["source"] == self._feed.id]
        return sorted(mine, key=lambda r: (r["known_at"], r["snapshot_id"]))

    def _new_records(self) -> Iterator[tuple[str, bytes | str]]:
        """This feed's records that were not read yet: from the index if it has them, else one by one."""
        indexed = self._cloud.records if self._cloud else None
        names = record_names(self._root, self._feed.id)
        if indexed:
            names += [name for name in indexed if name.split("/")[-1].startswith(f"{self._feed.id}-")]
        new = [name for name in names if name not in self._record_cache]
        if new and indexed is None:
            indexed = load(self._root / INDEX)
        for name in new:
            yield name, indexed[name] if indexed and name in indexed else (self._root / name).read_bytes()

    def _snapshots(self, dimension: str, as_of: datetime) -> list[Snapshot]:
        if as_of.tzinfo is None:
            raise ValueError("as_of needs a time zone, for example 2026-12-13T20:00:00+05:30")
        found = [
            Snapshot(r["snapshot_id"], r["known_at"], r["dimension"], r["year"], r["sha256"])
            for r in self._records()
            if r["error"] is None and r["dimension"] == dimension and r["known_at"] <= as_of
        ]
        if not found:
            raise LookupError(f"nothing had been collected for {dimension} by {as_of.astimezone(IST):%d %b %Y, %H:%M} IST")
        if self._feed.frequency != "M":  # every view here is by month
            raise ArchiveError(f"{self._feed.name} holds {FREQUENCIES[self._feed.frequency]} numbers, "
                               "which the dashboard cannot show yet")
        if not self._feed.additive:  # every view here adds names together
            raise ArchiveError(f"{self._feed.name} holds numbers that cannot be added up, "
                               "which the dashboard cannot show yet")
        return found

    def _table_name(self, snapshot: Snapshot) -> str:
        return f"table/source={self._feed.id}/known_month={snapshot.known_at:%Y-%m}/{snapshot.id}.parquet"

    def _fetch(self, snapshots: Iterable[Snapshot]) -> None:
        """Bring the tables we have not read yet from the cloud, side by side."""
        if not self._cloud:
            return
        months: dict[str, list[Snapshot]] = defaultdict(list)
        for snapshot in snapshots:
            if snapshot.id not in self._count_cache:
                months[f"{snapshot.known_at:%Y-%m}"].append(snapshot)
        self._cloud.fetch([joined_name(self._feed.id, month) for month, wanted in months.items() if len(wanted) >= MANY])
        self._cloud.fetch([self._table_name(s) for wanted in months.values() for s in wanted if not self._joined(s)])

    def _joined(self, snapshot: Snapshot) -> JoinedFile | None:
        """The joined file that holds this table, if there is one."""
        name = joined_name(self._feed.id, f"{snapshot.known_at:%Y-%m}")
        if name not in self._joined_cache and (file := open_joined(self._root / name)):
            self._joined_cache[name] = file
        joined = self._joined_cache.get(name)
        return joined if joined and snapshot.id in joined else None

    def _table_cells(self, snapshot: Snapshot) -> pa.Table:
        """The columns we need from one table, once we know it came from the file its record names."""
        path = self._root / self._table_name(snapshot)
        columns = [*TABLE_COLUMNS, "source_hash"]
        joined = self._joined(snapshot)
        if not joined and not path.is_file():
            raise ArchiveError(f"{path.name} is missing from the archive")
        try:
            cells = joined.read(snapshot.id, columns) if joined else pq.ParquetFile(path).read(columns=columns)
        except (pa.ArrowException, OSError) as e:
            where = f" in {joined_name(self._feed.id, f'{snapshot.known_at:%Y-%m}')}" if joined else ""
            raise ArchiveError(f"{path.name}{where} is damaged: {type(e).__name__}") from e
        if set(pc.unique(cells["source_hash"]).to_pylist()) - {snapshot.sha256}:
            raise ArchiveError(f"{path.name} came from a different original file than its record says")
        return cells

    def _counts(self, snapshot: Snapshot) -> _Counts:
        """Add up one table. It never changes, so it is read once.

        Arrow does the adding, because a table can have tens of thousands of rows.
        """
        if snapshot.id in self._count_cache:
            return self._count_cache[snapshot.id]
        cells = self._table_cells(snapshot)
        companies = self._feed.links() if snapshot.dimension == self._feed.main else None
        counts = _Counts()
        months = cells.group_by("period_start").aggregate([("is_period_complete", "all"), ("value", "sum")])
        for row in months.to_pylist():
            month = f"{row['period_start']:%Y-%m}"
            counts.complete[month] = row["is_period_complete_all"]
            counts.totals[month] = _plain(row["value_sum"])
        if companies is not None:
            cells = cells.filter(pc.is_in(cells["entity"], value_set=pa.array(list(companies), pa.string())))
        for row in cells.select(["entity", "period_start", "value"]).to_pylist():
            name, month = row["entity"], f"{row['period_start']:%Y-%m}"
            key = name
            if companies is not None:
                link = link_on(companies, name, row["period_start"])
                if link is None:
                    continue  # it belonged to no listed company then
                key = link["nse_symbol"]
            counts.parts.setdefault(key, {}).setdefault(month, {})[name] = _plain(row["value"])
        self._count_cache[snapshot.id] = counts
        return counts

    def _known(self, dimension: str, as_of: datetime) -> _Known:
        latest = {s.year: s for s in self._snapshots(dimension, as_of)}  # oldest first, so the last one wins
        self._fetch(latest.values())
        return _Known({year: (s, self._counts(s)) for year, s in latest.items()}, self._feed.links())

    def overview(self, as_of: datetime) -> dict[str, Any]:
        """Every listed company we cover, grouped by NSE sector."""
        known = self._known(self._feed.main, as_of)
        groups: dict[str, list[dict[str, Any]]] = defaultdict(list)
        for symbol in known.names:
            groups[sector_map()[symbol]["nse_sector"]].append(_summary(known, symbol))
        sectors = [_sector(known, name, companies) for name, companies in groups.items()]
        return {
            "as_of": as_of.isoformat(),
            "known_at": known.known_at.isoformat(),
            "month": known.month,
            "open_month": known.open_month,
            "total": known.total(known.month),
            "months": [{"month": m, "value": known.total(m), "complete": known.complete[m]} for m in known.months],
            "sectors": sorted(sectors, key=lambda s: s["value"] or 0, reverse=True),
        }

    def company(self, symbol: str, as_of: datetime) -> dict[str, Any]:
        """One company's months, with the names and the file behind each number."""
        known = self._known(self._feed.main, as_of)
        if symbol not in known.names:
            raise LookupError(f"no data for {symbol} at that time")
        months = []
        for month in known.months:
            if (value := known.value(symbol, month)) is None:
                continue
            months.append({
                "month": month,
                "value": value,
                "share": known.share(symbol, month),
                "complete": known.complete[month],
                "makers": [_maker(known.link(name, month), name, count) for name, count in known.parts(symbol, month).items()],
                "snapshot": known.snapshot(month).proof(),
            })
        return {**_summary(known, symbol), "month": known.month, "open_month": known.open_month, "months": months}

    def revisions(self, symbol: str, month: str, as_of: datetime) -> list[dict[str, Any]]:
        """Each value we have held for one month, by when we learned it."""
        points = []
        snapshots = [s for s in self._snapshots(self._feed.main, as_of) if s.year == int(month[:4])]
        self._fetch(snapshots)
        for snapshot in snapshots:
            counts = self._counts(snapshot)
            if parts := counts.parts.get(symbol, {}).get(month):
                points.append({"value": _add(parts.values()), "complete": counts.complete[month],
                               **snapshot.proof()})
        return points

    def compare(self, start: datetime, end: datetime) -> dict[str, Any]:
        """Company counts that differ between two times, biggest change first."""
        if start >= end:
            raise ValueError("the first time must be earlier than the second")
        before, after = self._known(self._feed.main, start), self._known(self._feed.main, end)
        changes: list[dict[str, Any]] = []
        for symbol in before.names:
            for month in before.months:
                old, new = before.value(symbol, month), after.value(symbol, month)
                if old is not None and new is not None and old != new:
                    changes.append({
                        "symbol": symbol,
                        "sector": sector_map()[symbol]["nse_sector"],
                        "month": month,
                        "before": old,
                        "after": new,
                        "change": _growth(new, old),
                        "was_complete": before.complete[month],
                    })
        changes.sort(key=lambda c: abs(c["after"] - c["before"]), reverse=True)
        return {"start": before.known_at.isoformat(), "end": after.known_at.isoformat(), "changes": changes}

    def breakdown(self, dimension: str, as_of: datetime) -> dict[str, Any]:
        """The whole market split another way, such as by fuel."""
        if dimension not in self._feed.page["breakdowns"]:
            raise LookupError(f"no breakdown called {dimension}")
        known = self._known(dimension, as_of)
        finished = [m for m in known.months if known.complete[m]]
        rows: list[dict[str, Any]] = [{
            "name": name,
            "value": known.value(name, known.month) or 0,
            "share": known.share(name, known.month) or 0,
            "year_on_year": _growth(known.value(name, known.month),
                                    known.value(name, _months_back(known.month, 12))),
            "series": [{"month": m, "value": known.value(name, m), "share": known.share(name, m)}
                       for m in finished],
        } for name in known.names]
        rows.sort(key=lambda r: r["value"], reverse=True)
        return {"dimension": dimension, "month": known.month, "known_at": known.known_at.isoformat(), "rows": rows}

    def runs(self) -> list[dict[str, Any]]:
        """Each time the collector ran, oldest first: what it saved, what failed and what it never tried."""
        groups: list[list[dict[str, Any]]] = []
        for record in self._records():
            if not groups or record["known_at"] - groups[-1][-1]["known_at"] > RUN_GAP:
                groups.append([])
            groups[-1].append(record)
        runs = []
        for group in groups:
            last = {(r["dimension"], r["year"]): r["error"] for r in group}  # a retry replaces the try before
            failures = [f"{name} {year}: {error}" for (name, year), error in last.items() if error is not None]
            runs.append({"as_of": group[-1]["known_at"].isoformat(), "saved": len(last) - len(failures),
                         "failures": failures,
                         "missing": [f"{name} {year}" for name, year in self._expected(group[0]["known_at"])
                                     if (name, year) not in last]})
        return runs

    def _expected(self, when: datetime) -> list[Table]:
        """What a full run then should have collected. A feed of files that never change gets its list from the
        source's own site, and looking at the dashboard must not ask a source anything."""
        return [] if self._feed.once else self._feed.tables(when)

    def status(self) -> dict[str, Any] | None:
        """What this feed holds now, or None if there is nothing to show yet."""
        try:
            known = self._known(self._feed.main, datetime.now(IST))
        except LookupError:
            return None
        runs = self.runs()
        return {
            "collections": len(runs),
            "latest": runs[-1]["as_of"],
            "complete": not (runs[-1]["failures"] or runs[-1]["missing"]),
            "first_month": known.months[0],
            "last_month": known.month,
            "companies": [{"symbol": symbol, "name": known.company_names[symbol]} for symbol in known.names],
        }

    def verify(self, snapshot_id: str) -> dict[str, Any]:
        """Fingerprint the original file again and compare it with the one recorded when it arrived."""
        recorded = next((r["sha256"] for r in self._records() if r["snapshot_id"] == snapshot_id), None)
        if not recorded or not re.fullmatch(r"[0-9a-f]{64}", recorded):
            raise LookupError(f"no original file is recorded for {snapshot_id}")
        content = self._original(f"raw/{recorded[:2]}/{recorded}")
        computed = None if content is None else hashlib.sha256(content).hexdigest()
        return {"snapshot_id": snapshot_id, "recorded": recorded, "computed": computed,
                "matches": computed == recorded}

    def _original(self, name: str) -> bytes | None:
        if self._cloud:
            return self._cloud.original(name)
        path = self._root / name
        return path.read_bytes() if path.is_file() else None

    def export(self, as_of: datetime) -> str:
        """Every company and month as CSV, each row with when we knew it and its source file."""
        known = self._known(self._feed.main, as_of)
        out = io.StringIO()
        writer = csv.writer(out, lineterminator="\n")
        writer.writerow(["nse_symbol", "company", "isin", "nse_sector", "month", self._feed.metric,
                         "month_complete", "known_at", "source_sha256"])
        for symbol in known.names:
            sector = sector_map()[symbol]
            for month in known.months:
                if (value := known.value(symbol, month)) is not None:
                    snapshot = known.snapshot(month)
                    writer.writerow([symbol, known.company_names[symbol], sector["isin"], sector["nse_sector"], month,
                                     value, known.complete[month], snapshot.known_at.isoformat(), snapshot.sha256])
        return out.getvalue()


def _maker(row: dict[str, str], name: str, value: Number) -> dict[str, Any]:
    return {"maker": name, "value": value, "relation": row["relation"], "verified": row["verified"],
            "note": row["note"]}


def _summary(known: _Known, symbol: str) -> dict[str, Any]:
    month = known.month
    value = known.value(symbol, month)
    links = [known.link(name, m) for m in known.months for name, count in known.parts(symbol, m).items() if count]
    return {
        "symbol": symbol,
        "name": known.company_names[symbol],
        "isin": sector_map()[symbol]["isin"],
        "sector": sector_map()[symbol]["nse_sector"],
        "value": value,
        "month_on_month": _growth(value, known.value(symbol, _months_back(month, 1))),
        "year_on_year": _growth(value, known.value(symbol, _months_back(month, 12))),
        "share": known.share(symbol, month),
        "month_to_date": known.value(symbol, known.open_month),
        "needs_check": any(link["verified"] != "yes" for link in links),
        "trend": [known.value(symbol, m) for m in known.months if known.complete[m]],
    }


def _sector(known: _Known, name: str, companies: list[dict[str, Any]]) -> dict[str, Any]:
    def total(month: str | None) -> Number | None:
        there = [c["symbol"] for c in companies if month and known.was_listed(c["symbol"], month)]
        return _sum_or_none([known.value(symbol, month) for symbol in there]) if there else None

    value = total(known.month)
    return {
        "name": name,
        "value": value,
        "month_on_month": _growth(value, total(_months_back(known.month, 1))),
        "year_on_year": _growth(value, total(_months_back(known.month, 12))),
        "month_to_date": total(known.open_month),
        "months": [{"month": m, "value": total(m), "complete": known.complete[m]} for m in known.months],
        "companies": sorted(companies, key=lambda c: c["value"] or 0, reverse=True),
    }
