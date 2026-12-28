"""Oil and gas for the dashboard, from the JSON files the collector makes.

Those files say where each number came from. That is for us, to check a number or answer a buyer. The page
gets only the fields named here, so no link, file name or fingerprint can reach a browser. Of the promises
and government statements, it gets only those that a person has approved.
"""

from __future__ import annotations

import json
import re
import threading
from collections import defaultdict
from collections.abc import Callable
from datetime import datetime
from decimal import Decimal
from pathlib import Path
from typing import Any

from openbb_vahan import drafts
from openbb_vahan.archive import ArchiveError, exports_folder
from openbb_vahan.client import IST
from openbb_vahan.cloud import CloudCopy
from openbb_vahan.company_feed import FILINGS
from openbb_vahan.exports import Entry, beside_rows, exactly, fuel_rows, latest_versions, plain, result_rows
from openbb_vahan.government_feed import GOVERNMENT
from openbb_vahan.ppac_feed import PPAC

CREDIT = "Source: PPAC, company filings. Compiled by AsOfData."
AS_PRINTED = "(as printed)"  # units of old reports, which have fewer digits
TONNES = "thousand tonnes"

OFFICIAL = {
    "fuel_use": "Fuel used in India",
    "crude_processed": "Crude oil processed, by refinery",
    "fuel_produced": "Fuel produced",
    "crude_produced": "Crude oil produced",
    "crude_price": "Crude oil price, Indian basket",
    "gas_produced": "Natural gas produced",
    "gas_use": "Natural gas used, by sector",
    "lng_imports": "LNG imports",
    "lpg_use": "Cooking gas (LPG) used",
    "trade_quantity": "Imports and exports, quantity",
    "trade_value": "Imports and exports, value",
    "fuel_outlets": "Fuel outlets, by state",
    "refinery_capacity": "Refining capacity",
}
FILED = ("revenue", "net_profit", "crude_processed", "refining_margin")
HEADLINES = [  # title, table, item and unit
    ("Fuel used in India", "fuel_use", "TOTAL", TONNES),
    ("Crude oil processed", "crude_processed", "GRAND TOTAL", TONNES),
    ("Crude oil price, Indian basket", "crude_price", "Indian basket", "US dollars a barrel"),
    ("Crude oil produced", "crude_produced", "Total ( Crude oil + Condensate)", "million tonnes"),
    ("Natural gas produced, net", "gas_produced", "Net production: Total (A+B), incl. CBM", "million standard cubic metres"),
    ("LNG imports", "lng_imports", "LNG imports", "million tonnes"),
]
KNOWN_FROM = {
    "our download": "our download",
    "from file name": "PPAC's old monthly report",
    "from filing date": "the company's filing",
}
SAME = ("item", "company", "is_total", "period_type", "period", "financial_year", "value", "status")
CHANGE = ("version", "previous_value", "difference", "only_digits_differ")
SAID = ("companies", "topics", "said", "words_before", "document", "said_on", "said_by", "due", "due_by", "status", "what_happened")
ADDRESS = re.compile(r"(?:https?://|www\.)[^\s,;]+|[\w.@-]*\w\.(?:com|org|net|gov|nic|co|in)\b(?:/[^\s,;]*)?")

Row = dict[str, Any]


def _day(moment: str) -> str:
    return datetime.fromisoformat(moment).astimezone(IST).date().isoformat()


def _shown(entry: Entry) -> Row:
    """What the page may have of a value. Every field is named, so a new one in the files stays out."""
    return {**{name: entry[name] for name in SAME},
            "first_seen": _day(entry["first_seen_at"]), "known_on": _day(entry["known_at"]),
            "known_from": KNOWN_FROM[entry["known_on_basis"]], **{name: entry[name] for name in CHANGE}}


def _without_address(value: Any) -> Any:
    """A sentence can have a web address in it, and the page shows none."""
    return ADDRESS.sub("[address left out]", value) if isinstance(value, str) else value


def _said(entry: Entry) -> Row:
    """What the page may have of a promise or statement."""
    return {**{name: _without_address(entry[name]) for name in SAID}, "first_seen": _day(entry["first_seen_at"])}


def _headline(title: str, now: Entry, before: Entry | None) -> Row:
    growth = now["value"] / before["value"] - 1 if before and before["value"] else None
    return {"title": title, "unit": now["unit"], "period": now["period"], "value": now["value"],
            "status": now["status"], "first_seen": _day(now["first_seen_at"]), "on_year": growth}


def _headlines(entries: list[Entry], this_month: str) -> list[Row]:
    """The latest finished month of the main figures. One that is blank is left out."""
    found: dict[tuple[str, str, str], dict[str, Entry]] = defaultdict(dict)
    for entry in entries:
        if entry["period_type"] == "month" and entry["period"] < this_month and entry["value"] is not None:
            found[entry["dataset"], entry["item"], entry["unit"]][entry["period"]] = entry
    rows = []
    for title, *key in HEADLINES:
        months = found.get((key[0], key[1], key[2]))
        if months:
            last = max(months)
            rows.append(_headline(title, months[last], months.get(f"{int(last[:4]) - 1}{last[4:]}")))
    return rows


def _crude_by_company(entries: list[Entry]) -> Row | None:
    """Crude processed in the latest month, added up from refineries: what PPAC's company totals include changes."""
    held = [e for e in entries if e["dataset"] == "crude_processed" and e["period_type"] == "month"
            and e["unit"] == TONNES and e["company"] and not e["is_total"]]
    if not held:
        return None
    last = max(e["period"] for e in held)
    parts: dict[str, list[Any]] = defaultdict(list)
    for entry in held:
        if entry["period"] == last:
            parts[entry["company"]].append(entry["value"])
    rows = [{"company": company, "value": plain(sum(map(exactly, values), Decimal(0)))}
            for company, values in parts.items() if None not in values]  # part of a company is not the company
    return {"period": last, "unit": TONNES, "rows": sorted(rows, key=lambda row: -(row["value"] or 0))}


class OilGas:
    """The figures in one archive folder, or in its copy on Hugging Face."""

    def __init__(self, root: Path, cloud: CloudCopy | None = None):
        self.root = root
        self.cloud = cloud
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

    def _rows(self, source: str, datasets: tuple[str, ...], show: Callable[[Entry], Row]) -> list[Entry]:
        folder = exports_folder(source)
        with self.lock:
            names = self.cloud.exports(source) if self.cloud else [
                path.relative_to(self.root).as_posix() for path in (self.root / folder).rglob("*.json")]
            wanted = [name for name in sorted(names) if name.removeprefix(f"{folder}/").split("/")[0] in datasets]
            return [entry for name in wanted for entry in self._file(name, show)]

    def _entries(self, source: str, datasets: tuple[str, ...]) -> list[Entry]:
        return sorted(self._rows(source, datasets, _shown), key=lambda e: e["version"])

    def _official(self) -> list[Entry]:
        return self._entries(PPAC.id, tuple(OFFICIAL))

    def overview(self, now: datetime) -> Row:
        """The tables there are, and the main figures of the latest finished month."""
        entries = latest_versions(self._official())
        units: dict[str, set[str]] = defaultdict(set)
        for entry in entries:
            units[entry["dataset"]].add(entry["unit"])
        return {
            "credit": CREDIT,
            "datasets": [{"id": name, "title": title, "units": sorted(units[name], key=lambda unit: (AS_PRINTED in unit, unit))}
                         for name, title in OFFICIAL.items() if name in units],
            "headlines": _headlines(entries, f"{now.astimezone(IST):%Y-%m}"),
            "crude_by_company": _crude_by_company(entries),
        }

    def figures(self, dataset: str, unit: str) -> Row:
        """The latest version of every value of one table."""
        rows = [_shown(e) for e in latest_versions(self._official()) if e["dataset"] == dataset and e["unit"] == unit]
        if not rows:
            raise LookupError(f"no figures called {dataset} in {unit}")
        return {"title": OFFICIAL[dataset], "unit": unit, "rows": sorted(rows, key=lambda row: (row["period"], row["item"]))}

    def changes(self, most: int = 500) -> Row:
        """Past figures that PPAC changed, newest first. One printed with fewer digits is not a change."""
        changed = [e for e in self._official() if e["version"] > 1 and not e["only_digits_differ"]]
        changed.sort(key=lambda e: datetime.fromisoformat(e["known_at"]), reverse=True)
        return {"total": len(changed),
                "rows": [{"title": OFFICIAL[e["dataset"]], "unit": e["unit"], **_shown(e)} for e in changed[:most]]}

    def companies(self) -> Row:
        """What companies filed, by itself and next to the official figures."""
        official, filed = self._official(), self._entries(FILINGS.id, FILED)
        adds_up = [row["Quarters add up"] for row in result_rows(filed)]
        results = [{"measure": e["dataset"].replace("_", " "), "unit": e["unit"], "quarters_add_up": says, **_shown(e)}
                   for e, says in zip(latest_versions(filed), adds_up, strict=True)]
        ppac = [{"company": r["Company"], "period_type": r["Period type"], "period": r["Period"], "ppac": r["PPAC"],
                 "own": r["Company's own"], "difference": r["Difference"], "unit": r["Unit"], "status": r["Company's status"],
                 "first_seen": r["First seen (IST)"].date().isoformat()} for r in beside_rows(official, filed)]
        fuel = [{"company": r["Company"], "item": r["Item"], "period_type": r["Period type"], "period": r["Period"],
                 "revenue": r["Revenue"], "net_profit": r["Net profit"], "unit": r["Unit"], "status": r["Status"],
                 "product": r["PPAC product"], "fuel_use": r["Fuel use"], "fuel_use_unit": r["Fuel use unit"],
                 "fuel_use_is_for": r["Fuel use is for"], "first_seen": r["First seen (IST)"].date().isoformat()}
                for r in fuel_rows(official, filed, FILINGS.sells)]
        return {"results": results, "beside_ppac": ppac, "beside_fuel_use": fuel}

    def said(self) -> Row:
        """The promises and government statements that a person has approved, and how many wait for one."""
        folders = tuple(drafts.FOLDERS.values())
        found = [entry for feed in (FILINGS, GOVERNMENT) for entry in self._rows(feed.id, folders, _said)]
        approved = [entry for entry in found if entry["review"] == drafts.APPROVED]
        promises = sorted((e for e in approved if e["kind"] == "promise"), key=lambda e: e["due_by"])
        statements = sorted((e for e in approved if e["kind"] == "statement"), key=lambda e: e["said_on"], reverse=True)
        return {"promises": [_said(e) for e in promises], "statements": [_said(e) for e in statements],
                "waiting": sum(entry["review"] == drafts.DRAFT for entry in found)}
