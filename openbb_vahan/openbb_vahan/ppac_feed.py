"""PPAC as a feed: India's official monthly oil and gas figures, by refinery, product, area and sector.

Source: Petroleum Planning & Analysis Cell (PPAC), Ministry of Petroleum and Natural Gas.
"""

from __future__ import annotations

import time
from collections.abc import Mapping
from datetime import datetime
from functools import lru_cache
from typing import Any
from urllib.parse import quote

import requests

from openbb_vahan.client import IST
from openbb_vahan.feed import Feed, Item, Keep, Measure, Reading, SourceRefused, Table
from openbb_vahan.ppac_snapshots import PRINTED_TO, links, read_snapshot
from openbb_vahan.ppac_snapshots import describe as describe_old
from openbb_vahan.ppac_tables import (
    FILES,
    REPLIES,
    SITE,
    PpacError,
    company_of,
    find_link,
    first_of_april,
    is_total,
    read_file,
    read_reply,
)

FIRST_YEAR = 2023  # the oldest financial year PPAC's tables offer
PAUSE_SECONDS = 2  # before every question, so we are no burden to the site
REPORT_PAUSE_SECONDS = 10  # before an old report, because those are large
TRIES = 3  # the site often lets a connection time out, then answers the next one
TIMEOUT_SECONDS = (15, 45)  # to connect, and between two parts of the answer
SUNDAY = 6
SNAPSHOT = "snapshot"  # an old monthly report; in place of a year it has the date in its file name, in seconds
REPORTS = f"{SITE}/archives/reports"


def _ask(method: str, address: str, data: dict[str, Any] | None = None, pause: float = PAUSE_SECONDS) -> bytes:
    """One answer from the site. A lost connection is tried again, a refusal is not."""
    for attempt in range(1, TRIES + 1):
        time.sleep(pause)
        try:
            reply = requests.request(method, address, data=data, timeout=TIMEOUT_SECONDS, allow_redirects=False)
            break
        except (requests.ConnectionError, requests.Timeout):
            if attempt == TRIES:
                raise
    if reply.status_code in (401, 403, 429):
        raise SourceRefused(f"PPAC answered {reply.status_code}")
    if reply.status_code != 200:
        raise PpacError(f"PPAC answered {reply.status_code}")
    return reply.content


@lru_cache(maxsize=1)
def snapshot_links() -> Mapping[int, str]:
    """Every old report on the archive page, which is asked for once."""
    return links(_ask("GET", REPORTS).decode("utf-8", "replace"))


def _recover(now: datetime) -> list[Table]:
    return [(SNAPSHOT, stamp) for stamp in sorted(snapshot_links(), reverse=True)]


def _fetch(name: str, year: int, keep: Keep) -> Reading:
    """Read one table for a financial year, or the current version of one file."""
    today = datetime.now(IST).date()
    if table := REPLIES.get(name):
        content = _ask("POST", f"{SITE}/AjaxController/{table.call}", {
            "financialYear": f"{year}-{year + 1}", "reportBy": table.report_by, "pageId": table.page_id})
        keep(content)
        return read_reply(name, year, content, today)
    if name == SNAPSHOT:
        path = snapshot_links()[year]
        content = _ask("GET", f"{SITE}/download.php?file={quote(path)}", pause=REPORT_PAUSE_SECONDS)
        keep(content)
        return read_snapshot(path.rsplit("/", 1)[-1], content)
    page = _ask("GET", f"{SITE}/{FILES[name].page}")
    content = _ask("GET", find_link(name, page.decode("utf-8", "replace")))
    keep(content)
    return read_file(name, content, today)


def _recent(now: datetime) -> list[Table]:
    """This financial year and the last, which PPAC still changes, and the files."""
    year = first_of_april(now.date()).year
    return [*((name, y) for y in (year, year - 1) for name in REPLIES),
            *((name, year) for name in FILES if name != "lng_imports_past")]


def _everything(now: datetime) -> list[Table]:
    year = first_of_april(now.date()).year
    return [*_recent(now), ("lng_imports_past", year),
            *((name, y) for y in range(year - 2, FIRST_YEAR - 1, -1) for name in REPLIES)]


def _tables(now: datetime) -> list[Table]:
    """Older years seldom change, so they are looked at once a week."""
    return _everything(now) if now.weekday() == SUNDAY else _recent(now)


def _describe(table: str, name: str) -> Item:
    """Bina refinery had another name until 2023-24, and older LNG months come from a file of their own."""
    if table == SNAPSHOT:
        return describe_old(name)
    return Item(table.removesuffix("_past"), "BPCL-BINA" if name == "BORL-BINA" else name,
                company_of(table, name), is_total(name))


PPAC = Feed(
    id="ppac", name="PPAC", url=SITE, metric="oil and gas", unit="see each table", main="crude_processed",
    tables=_tables, fetch=_fetch, links=dict, page={}, decimals=True,
    measures={**{name: table.measure for name, table in REPLIES.items()},
              **{name: file.measure for name, file in FILES.items()},
              SNAPSHOT: Measure("figures as they were in an old report", "see each row", url=REPORTS)},
    history=_everything, recover=_recover, printed_to=PRINTED_TO, shown=False, describe=_describe,
)
