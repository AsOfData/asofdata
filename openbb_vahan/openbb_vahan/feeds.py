"""The data feeds we collect. Each one describes itself, so the same dashboard can show any of them.

To add a feed: save its tables in the archive under its id, put its wording in feed_pages/<id>.json,
and add it to FEEDS. A feed holds monthly amounts that add up, such as registrations or passengers.
"""

from __future__ import annotations

import json
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any

from openbb_vahan.collector import SOURCE, daily_tables
from openbb_vahan.models.registrations import maker_map


@dataclass(frozen=True)
class Feed:
    """One source of data, and how to read it."""

    id: str  # the name it is archived under
    main: str  # the table whose names are linked to listed companies
    tables: Callable[[datetime], list[tuple[str, int]]]  # what a full run at that time collects
    links: Callable[[], dict[str, dict[str, str]]]  # name at the source -> the listed company behind it
    page: dict[str, Any]  # its wording and breakdowns, for the dashboard


def _page(feed_id: str) -> dict[str, Any]:
    path = Path(__file__).resolve().parent / "feed_pages" / f"{feed_id}.json"
    page: dict[str, Any] = json.loads(path.read_text(encoding="utf-8"))
    return page


VAHAN = Feed(id=SOURCE, main="maker", tables=daily_tables, links=maker_map, page=_page(SOURCE))
FEEDS = {feed.id: feed for feed in (VAHAN,)}
