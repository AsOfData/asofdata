"""One file that lists every feed: its number, tables, units, companies, dates, and where its files are.

The AI lab starts from it. It is made from the archive after each run, so it is safe to delete.
"""

from __future__ import annotations

import json
from collections import defaultdict
from datetime import date
from pathlib import Path
from typing import Any

from openbb_vahan import drafts
from openbb_vahan.archive import exports_folder, replace_file
from openbb_vahan.exports import first_day, records_of, rows_of
from openbb_vahan.feed import Feed, period_end
from openbb_vahan.feeds import FEEDS
from openbb_vahan.hf_upload import CATALOGUE as NAME

CODES = {"date": "D", "month": "M", "quarter": "Q", "half year": "H", "year": "A", "financial year": "A"}

Row = dict[str, Any]


class _Held:
    """What was found of one feed."""

    def __init__(self) -> None:
        self.units: dict[str, set[str]] = defaultdict(set)
        self.days: dict[str, list[date]] = defaultdict(list)
        self.companies: set[str] = set()

    def tables(self, titles: Row) -> list[Row]:
        return [{"id": name, "title": titles.get(name, name), "units": sorted(self.units[name]),
                 "first": min(days).isoformat(), "last": max(days).isoformat()} for name, days in sorted(self.days.items())]


def _months(root: Path, feed: Feed, records: list[Row]) -> tuple[_Held, list[Row]]:
    """A feed without JSON files: the newest copy of each table, and only periods that were over by then."""
    held, listed = _Held(), {}
    links = feed.links()
    for record in {(r["dimension"], r["year"]): r for r in records}.values():
        table = record["dimension"]
        for row in rows_of(root, record):
            end = period_end(row["frequency"], row["period_start"])
            if end >= record["known_at"].date():
                continue
            held.units[table].add(row["unit"])
            held.days[table] += [row["period_start"], end]
            for link in links.get(row["entity"], []) if table == feed.main else []:
                listed[link["nse_symbol"]] = link["listed_parent"]
    return held, [{"symbol": symbol, "name": name} for symbol, name in sorted(listed.items())]


def _values(root: Path, feed: Feed) -> tuple[_Held, list[Row]]:
    """A feed with JSON files. Of its sentences, only those that a person has approved."""
    held = _Held()
    folder = root / exports_folder(feed.id)
    for path in sorted(folder.rglob("*.json")):
        table = path.relative_to(folder).parts[0]
        for entry in json.loads(path.read_text(encoding="utf-8")):
            if "review" in entry:
                if entry["review"] == drafts.APPROVED:
                    held.days[table].append(date.fromisoformat((entry["said_on"] or entry["first_seen_at"])[:10]))
                    held.companies |= set(entry["companies"])
                continue
            start = first_day(entry)
            held.units[table].add(entry["unit"])
            held.days[table] += [start, period_end(CODES[entry["period_type"]], start, feed.own_years)]
            if entry["company"]:
                held.companies.add(entry["company"])
    known: Row = feed.page.get("companies", {})
    return held, [about for code, about in known.items() if code in held.companies]


def _holds(root: Path, feed: Feed) -> Row:
    """What the archive has of a feed."""
    records = [record for record in records_of(root, feed.id) if record["error"] is None]
    held, companies = _values(root, feed) if feed.describe else _months(root, feed, records)
    tables = held.tables(feed.page.get("tables", {}))
    return {
        "tables": tables,
        "companies": companies,
        "first": min((table["first"] for table in tables), default=None),
        "last": max((table["last"] for table in tables), default=None),
        "last_collected": records[-1]["known_at"].isoformat() if records else None,
    }


def _earlier(root: Path) -> dict[str, Row]:
    """What the last catalogue said that each feed holds. Without a good one, every feed is looked at again."""
    try:
        return {feed["id"]: {name: feed[name] for name in ("tables", "companies", "first", "last", "last_collected")}
                for feed in json.loads((root / NAME).read_text(encoding="utf-8"))["feeds"]}
    except (OSError, ValueError, KeyError, TypeError):
        return {}


def write(root: Path, changed: Feed) -> None:
    """Make the catalogue again after a run of one feed. Only that feed's files are read."""
    held = _earlier(root)
    rows = []
    for feed in sorted(FEEDS.values(), key=lambda feed: feed.number):
        holds = _holds(root, feed) if feed.id == changed.id or feed.id not in held else held[feed.id]
        rows.append({
            "number": feed.number, "id": feed.id, "name": feed.page["name"], "run": feed.run,
            "category": feed.page.get("category"), "about": feed.page.get("about"),
            "credit": feed.page.get("credit") or f"Source: {feed.page.get('source', feed.name)}. Compiled by AsOfData.",
            **holds,
            "files": {"tables": f"table/source={feed.id}", "values": exports_folder(feed.id) if feed.describe else None},
        })
    replace_file(root / NAME, (json.dumps({"feeds": rows}, indent=1, ensure_ascii=False) + "\n").encode())
