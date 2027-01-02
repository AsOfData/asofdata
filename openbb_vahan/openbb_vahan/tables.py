"""A feed of many tables, such as PPAC's oil and gas figures, for the dashboard's Workbench.

The tables differ in unit, and prices or stocks cannot be added up, so nothing here adds across them. The feed's
page file (feed_pages/<id>.json) names its tables and main figures, so another such feed needs no code here.

It reads the JSON files the collector makes. Those say where each number came from, which is for us, to check a
number or answer a buyer. The page gets only the fields named here, so no link, file name or fingerprint can reach
a browser. Of the promises and government statements, it gets only those that a person has approved.
"""

from __future__ import annotations

import csv
import io
import json
import re
import threading
from collections import Counter, defaultdict
from collections.abc import Callable
from datetime import datetime
from decimal import Decimal
from pathlib import Path
from typing import Any

from openbb_vahan import drafts
from openbb_vahan.archive import ArchiveError, exports_folder
from openbb_vahan.client import IST
from openbb_vahan.cloud import CloudCopy
from openbb_vahan.exports import Entry, beside_rows, exactly, fuel_rows, latest_versions, plain, result_rows
from openbb_vahan.feed import Feed
from openbb_vahan.insights import Archive

AS_PRINTED = "(as printed)"  # units of old reports, which have fewer digits
KNOWN_FROM = {
    "our download": "our download",
    "from file name": "an old report of the source",
    "from filing date": "the company's filing",
    "from register's time": "the SEC’s filing time",
}
SAME = ("item", "company", "is_total", "period_type", "period", "financial_year", "value", "status")
CHANGE = ("version", "previous_value", "difference", "only_digits_differ")
SAID = ("companies", "topics", "said", "words_before", "document", "said_on", "said_by", "due", "due_by", "status", "what_happened")
ADDRESS = re.compile(r"(?:https?://|www\.)[^\s,;]+|[\w.@-]*\w\.(?:com|org|net|gov|nic|co|in)\b(?:/[^\s,;]*)?")
EXPORTED = ("item", "company", "period_type", "period", "value", "unit", "status", "known_on", "first_seen", "known_from")

Row = dict[str, Any]


def _day(moment: str) -> str:
    return datetime.fromisoformat(moment).astimezone(IST).date().isoformat()


def _shown(entry: Entry) -> Row:
    """What the page may have of a value. Every field is named, so a new one in the files stays out."""
    return {**{name: entry[name] for name in SAME},
            **({"standard": entry["accounting_standard"]} if "accounting_standard" in entry else {}),
            "first_seen": _day(entry["first_seen_at"]), "known_on": _day(entry["known_at"]),
            "known_from": KNOWN_FROM[entry["known_on_basis"]], **{name: entry[name] for name in CHANGE}}


def _without_address(value: Any) -> Any:
    """A sentence can have a web address in it, and the page shows none."""
    return ADDRESS.sub("[address left out]", value) if isinstance(value, str) else value


def _said(entry: Entry) -> Row:
    """What the page may have of a promise or statement."""
    return {**{name: _without_address(entry[name]) for name in SAID}, "first_seen": _day(entry["first_seen_at"])}


def _headline(about: Row, now: Entry, before: Entry | None) -> Row:
    growth = now["value"] / before["value"] - 1 if before and before["value"] else None
    return {**about, "period_type": now["period_type"], "period": now["period"], "value": now["value"],
            "status": now["status"], "first_seen": _day(now["first_seen_at"]), "on_year": growth}


def _last_month(entry: Entry) -> str:
    """The month a month or financial year ends in."""
    return f"{int(entry['period'][:4]) + 1}-03" if entry["period_type"] == "financial year" else entry["period"]


def _year_before(period: str, kind: str) -> str:
    year = int(period[:4]) - 1
    return f"{year}-{(year + 1) % 100:02}" if kind == "financial year" else f"{year}{period[4:]}"


def _by_company(entries: list[Entry]) -> dict[str, list[Row]]:
    """Each month added up by company, from its parts: what a source's own company totals include can change."""
    parts: dict[str, dict[str, list[Any]]] = defaultdict(lambda: defaultdict(list))
    for entry in entries:
        if entry["period_type"] == "month" and entry["company"] and not entry["is_total"]:
            parts[entry["period"]][entry["company"]].append(entry["value"])
    months = {}
    for month, companies in parts.items():
        rows: list[Row] = [{"company": company, "value": plain(sum(map(exactly, values), Decimal(0)))}
                for company, values in companies.items() if None not in values]  # part of a company is not the company
        months[month] = sorted(rows, key=lambda row: -(row["value"] or 0))
    return months


def _moved(entries: list[Entry], since: datetime, as_of: datetime) -> list[Row]:
    """What we first saw between two collections, newest period first. One printed with fewer digits is not a change."""
    came = [e for e in entries if since < datetime.fromisoformat(e["first_seen_at"]) <= as_of and not e["only_digits_differ"]]
    return sorted(map(_shown, came), key=lambda row: row["period"], reverse=True)


class Tables:
    """One feed of many tables, in one archive folder or in its copy on Hugging Face."""

    def __init__(self, root: Path, feed: Feed, cloud: CloudCopy | None = None):
        self.root = root
        self.feed = feed
        self.cloud = cloud
        self.archive = Archive(root, feed, cloud)  # knows when the collector ran
        self.titles: dict[str, str] = feed.page.get("tables", {})
        self.lock = threading.Lock()
        self.read: dict[str, tuple[Any, list[Entry]]] = {}  # each file, as it was when we read it

    def _file(self, name: str, show: Callable[[Entry], Row]) -> list[Entry]:
        """The rows of one file, read again only if it changed."""
        path = self.root / name
        try:
            found = path.stat()
            state = found.st_mtime_ns, found.st_size
            held = self.read.get(name)
            if held is None or held[0] != state:
                entries = json.loads(path.read_text(encoding="utf-8"))
                for entry in entries:
                    show(entry)  # has every field, or it is refused here
                held = self.read[name] = state, entries
        except (OSError, ValueError, KeyError, TypeError) as e:
            raise ArchiveError(f"{path.name} of {path.parent.name} is damaged: {type(e).__name__}") from e
        return held[1]

    def _rows(self, feed: Feed, datasets: tuple[str, ...], show: Callable[[Entry], Row], known: str, as_of: datetime) -> list[Entry]:
        """The rows of some of a feed's tables that were known at a time. `known` is the field that says when."""
        if as_of.tzinfo is None:
            raise ValueError("as_of needs a time zone, for example 2026-12-13T20:00:00+05:30")
        folder = exports_folder(feed.id)
        with self.lock:
            names = self.cloud.exports(feed.id) if self.cloud else [
                path.relative_to(self.root).as_posix() for path in (self.root / folder).rglob("*.json")]
            wanted = [name for name in sorted(names) if name.removeprefix(f"{folder}/").split("/")[0] in datasets]
            entries = [entry for name in wanted for entry in self._file(name, show)]
        return [entry for entry in entries if datetime.fromisoformat(entry[known]) <= as_of]

    def _figures(self, feed: Feed, as_of: datetime) -> list[Entry]:
        rows = self._rows(feed, tuple(feed.page.get("tables", {})), _shown, "known_at", as_of)
        return sorted(rows, key=lambda e: e["version"])

    def overview(self, as_of: datetime) -> Row:
        """The tables there are, and the main figures of the latest finished month or year."""
        entries = latest_versions(self._figures(self.feed, as_of))
        units: dict[str, set[str]] = defaultdict(set)
        for entry in entries:
            units[entry["dataset"]].add(entry["unit"])
        return {
            "datasets": [{"id": name, "title": title, "units": sorted(units[name], key=lambda unit: (AS_PRINTED in unit, unit))}
                         for name, title in self.titles.items() if name in units],
            "headlines": self._headlines(entries, f"{as_of.astimezone(IST):%Y-%m}"),
        }

    def _headlines(self, entries: list[Entry], this_month: str) -> list[Row]:
        """The latest finished month, or year if the page file says so, of the main figures. One that is blank is left out."""
        found: dict[tuple[str, str, str, str], dict[str, Entry]] = defaultdict(dict)
        for entry in entries:
            kind = entry["period_type"]
            if kind in ("month", "financial year") and _last_month(entry) < this_month and entry["value"] is not None:
                found[entry["dataset"], entry["item"], entry["unit"], kind][entry["period"]] = entry
        rows = []
        for about in self.feed.page["headlines"]:
            if held := found.get((about["table"], about["item"], about["unit"], about.get("period_type", "month"))):
                last = max(held)
                rows.append(_headline(about, held[last], held.get(_year_before(last, about.get("period_type", "month")))))
        return rows

    def figures(self, dataset: str, unit: str, as_of: datetime, since: datetime | None = None) -> Row:
        """The latest version of every value of one table. since: the collection before, to also say what came after it."""
        if since and since.tzinfo is None:
            raise ValueError("since needs a time zone, for example 2026-12-13T20:00:00+05:30")
        every = [e for e in self._figures(self.feed, as_of) if e["dataset"] == dataset and e["unit"] == unit]
        entries = latest_versions(every)
        if not entries:
            raise LookupError(f"no figures called {dataset} in {unit}")
        note = self.feed.page.get("by_company", {}).get(dataset)
        return {"title": self.titles[dataset], "unit": unit,
                "rows": sorted(map(_shown, entries), key=lambda row: (row["period"], row["item"])),
                "by_company": {"note": note, "months": _by_company(entries)} if note else None,
                "moved": None if since is None else _moved(every, since, as_of)}

    def changes(self, as_of: datetime, dataset: str | None = None, most: int = 500) -> Row:
        """Past figures that the source changed, newest first. One printed with fewer digits is not a change."""
        changed = [e for e in self._figures(self.feed, as_of)
                   if e["version"] > 1 and not e["only_digits_differ"] and dataset in (None, e["dataset"])]
        changed.sort(key=lambda e: datetime.fromisoformat(e["known_at"]), reverse=True)
        return {"total": len(changed),
                "rows": [{"title": self.titles[e["dataset"]], "unit": e["unit"], **_shown(e)} for e in changed[:most]]}

    def companies(self, as_of: datetime) -> Row:
        """What companies filed, by itself and next to the official figures."""
        filings = self.feed.beside
        if not filings:  # the feed's own figures are the companies'
            own = [{"measure": self.titles[e["dataset"]], "unit": e["unit"], "quarters_add_up": None, **_shown(e)}
                   for e in latest_versions(self._figures(self.feed, as_of)) if e["company"]]
            own.sort(key=lambda row: "(" in row["unit"])  # a company's conversion comes after its own currency
            return {"results": own, "beside_official": [], "beside_fuel_use": []}
        official, filed = self._figures(self.feed, as_of), self._figures(filings, as_of)
        adds_up = [row["Quarters add up"] for row in result_rows(filed)]
        results = [{"measure": e["dataset"].replace("_", " "), "unit": e["unit"], "quarters_add_up": says, **_shown(e)}
                   for e, says in zip(latest_versions(filed), adds_up, strict=True)]
        beside = [{"company": r["Company"], "period_type": r["Period type"], "period": r["Period"], "official": r["PPAC"],
                   "own": r["Company's own"], "difference": r["Difference"], "unit": r["Unit"], "status": r["Company's status"],
                   "first_seen": r["First seen (IST)"].date().isoformat()} for r in beside_rows(official, filed)]
        fuel = [{"company": r["Company"], "item": r["Item"], "period_type": r["Period type"], "period": r["Period"],
                 "revenue": r["Revenue"], "net_profit": r["Net profit"], "unit": r["Unit"], "status": r["Status"],
                 "product": r["PPAC product"], "fuel_use": r["Fuel use"], "fuel_use_unit": r["Fuel use unit"],
                 "fuel_use_is_for": r["Fuel use is for"], "first_seen": r["First seen (IST)"].date().isoformat()}
                for r in fuel_rows(official, filed, filings.sells)]
        return {"results": results, "beside_official": beside, "beside_fuel_use": fuel}

    def said(self, as_of: datetime) -> Row:
        """The promises and government statements that a person has approved, and how many wait for one."""
        folders = tuple(drafts.FOLDERS.values())
        found = [entry for feed in self.feed.quotes for entry in self._rows(feed, folders, _said, "first_seen_at", as_of)]
        approved = [entry for entry in found if entry["review"] == drafts.APPROVED]
        promises = sorted((e for e in approved if e["kind"] == "promise"), key=lambda e: e["due_by"])
        statements = sorted((e for e in approved if e["kind"] == "statement"), key=lambda e: e["said_on"], reverse=True)
        return {"promises": [_said(e) for e in promises], "statements": [_said(e) for e in statements],
                "waiting": sum(entry["review"] == drafts.DRAFT for entry in found)}

    def runs(self) -> list[Row]:
        """Each time the collector ran. The reason a file failed can name it, so only its table is given."""
        return [{**run, "tried": run["saved"] + len(run["failures"]) + len(run["missing"]), "failures": self._named(run["failures"], ": could not be read"),
                 "missing": self._named(run["missing"])} for run in self.archive.runs()]

    def _named(self, tables: list[str], ending: str = "") -> list[str]:
        """Tables by their titles, and the rest, such as old reports, only counted."""
        found = Counter(self.titles.get(text.split(" ")[0].removesuffix("_past")) for text in tables)
        others = found.pop(None, 0)
        return [*(f"{title}{ending}" for title in found), *([f"{others} other files{ending}"] if others else [])]

    def status(self, now: datetime | None = None) -> Row | None:
        """What this feed holds now, or None if it was never collected."""
        now = now or datetime.now(IST)
        runs = self.runs()
        if not runs:
            return None
        this_month = f"{now.astimezone(IST):%Y-%m}"
        months: set[str] = set()
        years: set[str] = set()
        companies: set[str] = set()
        for entry in self._figures(self.feed, now):
            if entry["company"]:
                companies.add(entry["company"])
            # A period is a month, a date, or months such as 2026-04 to 2026-06. A financial year covers those.
            if entry["period_type"] == "financial year":
                if _last_month(entry) < this_month:
                    years |= {f"{entry['period'][:4]}-04", _last_month(entry)}
            elif entry["period"].split(" to ")[-1][:7] < this_month:
                months |= {entry["period"][:7], entry["period"].split(" to ")[-1][:7]}
        months = months or years  # in a feed that has only years
        listed: dict[str, Row] = self.feed.page.get("companies", {})
        return {
            "collections": len(runs),
            "latest": runs[-1]["as_of"],
            "complete": not (runs[-1]["failures"] or runs[-1]["missing"]),
            "first_month": min(months, default=None),
            "last_month": max(months, default=None),
            "companies": [company for code, company in listed.items() if code in companies],
        }

    def export(self, as_of: datetime) -> str:
        """The latest version of every figure as CSV, each row with when it was known and the credit."""
        out = io.StringIO()
        writer = csv.writer(out, lineterminator="\n")
        writer.writerow(["table", *EXPORTED, "source"])
        for entry in latest_versions(self._figures(self.feed, as_of)):
            row = {**_shown(entry), "unit": entry["unit"]}
            writer.writerow([self.titles[entry["dataset"]], *(row[name] for name in EXPORTED), self.feed.page["credit"]])
        return out.getvalue()
