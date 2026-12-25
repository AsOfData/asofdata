"""What the collector and the dashboard need to know about a source of data."""

from __future__ import annotations

import json
from collections.abc import Callable
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any

Table = tuple[str, int]  # a breakdown and a year, such as ("maker", 2026)
Keep = Callable[[bytes], None]
Link = dict[str, str]  # one row of a company map: nse_symbol, listed_parent, relation, verified, note and dates
Links = dict[str, list[Link]]  # name at the source -> the listed company behind it, one row for each stretch of time

FREQUENCIES = {"D": "daily", "M": "monthly", "Q": "quarterly"}  # the codes FRED uses


def link_on(links: Links, name: str, day: date) -> Link | None:
    """The company a name belonged to on a day. valid_from and valid_to are both included; empty means no limit."""
    for link in links.get(name, []):
        if (link["valid_from"] or "0001-01-01") <= day.isoformat() <= (link["valid_to"] or "9999-12-31"):
            return link
    return None


def load_page(feed_id: str) -> dict[str, Any]:
    """A feed's wording for the dashboard, from feed_pages/<id>.json."""
    path = Path(__file__).resolve().parent / "feed_pages" / f"{feed_id}.json"
    page: dict[str, Any] = json.loads(path.read_text(encoding="utf-8"))
    return page


@dataclass(frozen=True)
class Count:
    """One number as the source gives it."""

    name: str
    period_start: date  # the day itself, or the first day of the month or quarter
    value: int | Decimal  # never a float, which cannot hold a number like 0.1 exactly


@dataclass(frozen=True)
class Feed:
    """One source of data: how to collect it, and how to show it."""

    id: str  # the name it is archived under
    name: str  # what people call it
    url: str  # where the numbers come from
    metric: str
    unit: str
    main: str  # the breakdown whose names are linked to listed companies
    tables: Callable[[datetime], list[Table]]  # what a full run at that time collects
    # Reads one table. It must give the exact original file to `keep` before reading it, and raise an
    # error if anything about the table looks wrong. The collector does everything else.
    fetch: Callable[[str, int, Keep], list[Count]]
    links: Callable[[], Links]
    page: dict[str, Any]  # its wording and breakdowns, for the dashboard
    frequency: str = "M"  # a key of FREQUENCIES
    decimals: bool = False  # whether its numbers can have decimals; do not change it once a feed has data

    def __post_init__(self) -> None:
        if self.frequency not in FREQUENCIES:
            raise ValueError(f"{self.frequency!r} is not one of {', '.join(FREQUENCIES)}")
