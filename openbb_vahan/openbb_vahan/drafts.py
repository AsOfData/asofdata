"""Rows made of sentences: a draft until a person has approved it. Every draft and decision stays in the archive."""

from __future__ import annotations

import hashlib
from collections.abc import Iterable
from datetime import date, datetime
from typing import Any

from openbb_vahan.client import IST

DECISION = "decision"  # the table that decisions are archived as
DECIDED_IN = "government"  # the feed whose archive has them, for every feed's drafts
FOLDERS = {"statement": "government_statements", "promise": "promises"}
NOT_DUE = "not due yet"
STATUSES = ("met", "below target", "date moved", NOT_DUE)
DRAFT, APPROVED, REJECTED = "draft", "approved", "rejected"

Record = dict[str, Any]
Entry = dict[str, Any]


def as_record(draft: Any) -> Entry:
    """A draft as a capture record has it."""
    return {name: value.isoformat() if isinstance(value, date) else value for name, value in vars(draft).items()}


def decisions_in(records: Iterable[Record]) -> dict[str, Record]:
    """The last decision about each row. records: oldest first."""
    return {record[DECISION]["id"]: {**record[DECISION], "at": record["known_at"].isoformat()}
            for record in records if record["error"] is None and DECISION in record}


def checks_in(records: Iterable[Record]) -> set[tuple[Any, ...]]:
    """The scanned figures that somebody compared with the page, each with the number it had then."""
    return {figure_key(figure) for record in records if record["error"] is None
            for figure in record.get(DECISION, {}).get("checked", [])}


def figure_key(figure: Entry) -> tuple[Any, ...]:
    return tuple(figure[name] for name in ("dataset", "item", "unit", "period", "value"))


def _status(draft: Record, decision: Record, day: date) -> str | None:
    """What a person said, or that the day has not come yet. Nothing else is known."""
    if draft["kind"] != "promise":
        return None
    if (said := decision.get("status")) and said != NOT_DUE:
        return str(said)
    return NOT_DUE if date.fromisoformat(draft["due_by"]) >= day else None


def entries(records: Iterable[Record], decisions: dict[str, Record], day: date) -> list[Entry]:
    """Every draft that the documents of a feed gave, with what was decided about it. day: the one to judge due dates by."""
    found: dict[str, Entry] = {}
    for record in records:
        for draft in record.get("drafts", []) if record["error"] is None else []:
            name = hashlib.sha256(f"{record['source_url']}\n{draft['page']}\n{draft['said']}".encode()).hexdigest()[:12]
            decision = decisions.get(name, {})
            found.setdefault(name, {
                "id": name, "item": name, "source": record["source"], "kind": draft["kind"],
                "companies": decision.get("companies") or draft["companies"], "topics": draft["topics"],
                "said": draft["said"], "words_before": draft["about"], "document": draft["document"], "page": draft["page"],
                "said_on": draft["said_on"], "said_by": draft["said_by"], "due": draft["due"], "due_by": draft["due_by"],
                "status": _status(draft, decision, day), "what_happened": decision.get("what_happened"),
                "review": decision.get("review", DRAFT), "decided_at": decision.get("at"),
                "first_seen_at": record["known_at"].isoformat(), "source_url": record["source_url"],
                "result_url": decision.get("result_url"), "raw_sha256": record["sha256"]})
    return sorted(found.values(), key=lambda e: (e["due_by"] or "", e["said_on"] or "", e["first_seen_at"]))


def file_of(entry: Entry) -> str:
    """The JSON file a row is in: by the financial year in which it was said, or else first seen."""
    day = date.fromisoformat((entry["said_on"] or entry["first_seen_at"])[:10])
    year = day.year - (day.month < 4)
    return f"{FOLDERS[entry['kind']]}/{year}-{(year + 1) % 100:02}.json"


# Excel

_ENDS = ["Review", "First seen (IST)", "Source link", "Link to the result", "Fingerprint of the original", "ID"]
PROMISE_HEAD = ["Companies", "What was said", "Words before it", "Said on", "Said by", "Document", "Page", "Due", "Due by",
                "Status", "What happened", *_ENDS]
STATEMENT_HEAD = ["Said on", "Topics", "Companies", "What was said", "Words before it", "Said by", "Document",
                  *(name for name in _ENDS if name != "Link to the result")]


def _day(text: str | None) -> date | None:
    return date.fromisoformat(text) if text else None


def rows(found: Iterable[Entry], kind: str) -> list[dict[str, Any]]:
    """The rows of a sheet. Those a person rejected are only in the JSON files."""
    return [{
        "Companies": "; ".join(e["companies"]) or None, "Topics": "; ".join(e["topics"]) or None, "What was said": e["said"],
        "Words before it": e["words_before"] or None, "Said on": _day(e["said_on"]), "Said by": e["said_by"] or None,
        "Document": e["document"], "Page": e["page"], "Due": e["due"], "Due by": _day(e["due_by"]), "Status": e["status"],
        "What happened": e["what_happened"], "Review": e["review"],
        "First seen (IST)": datetime.fromisoformat(e["first_seen_at"]).astimezone(IST).replace(tzinfo=None, microsecond=0),
        "Source link": e["source_url"], "Link to the result": e["result_url"], "Fingerprint of the original": e["raw_sha256"],
        "ID": e["id"],
    } for e in found if e["kind"] == kind and e["review"] != REJECTED]
