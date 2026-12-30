"""Vahan as a feed: which tables to collect each day, and how to check one."""

from __future__ import annotations

from datetime import date, datetime

from openbb_vahan.client import DIMENSIONS, MONTHS, REPORT_URL, VahanError, VahanTable, fetch_month_wise
from openbb_vahan.feed import Count, Feed, Keep, Table, load_page
from openbb_vahan.models.registrations import maker_map


def daily_tables(today: datetime) -> list[Table]:
    """Every breakdown for this year and last, whose months still rise as late entries arrive."""
    return [(dimension, year) for year in (today.year, today.year - 1) for dimension in DIMENSIONS]


def _check_table(table: VahanTable) -> None:
    """Stop if the site served some other table than the one we asked for, or an empty one."""
    wanted = f"{DIMENSIONS[table.dimension]} Month Wise Data For All State ({table.year})"
    if " ".join(table.title.split()) != wanted:
        raise VahanError(f"asked for {wanted!r}, got {table.title!r}")
    asked = table.fetched_at
    if not table.rows and (table.year, 1) != (asked.year, asked.month):
        raise VahanError("table is empty, which is normal only in January of its year")


def _fetch(dimension: str, year: int, keep: Keep) -> list[Count]:
    table = fetch_month_wise(dimension, year, on_export=keep)
    _check_table(table)
    return [Count(cell["name"], date(year, MONTHS.index(cell["month"]) + 1, 1), cell["value"])
            for cell in table.rows]


VAHAN = Feed(
    id="vahan", number=1, name="Vahan", url=REPORT_URL, metric="registrations", unit="vehicles", main="maker",
    tables=daily_tables, fetch=_fetch, links=maker_map, page=load_page("vahan"),
)
