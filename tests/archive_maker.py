"""Write small archives with the real collector, from made-up tables."""

from dataclasses import replace
from datetime import date, datetime

from openbb_vahan import collector, vahan_feed
from openbb_vahan.client import DIMENSIONS, IST, MONTHS, VahanError, VahanTable
from openbb_vahan.feed import Count, Feed
from openbb_vahan.vahan_feed import VAHAN


def at(day, hour=20, month=12, year=2026):
    return datetime(year, month, day, hour, 0, tzinfo=IST)


def _collect_at(patch, root, when, feed, tables):
    class Clock(datetime):
        @classmethod
        def now(cls, tz=None):
            return when

    patch.setattr(collector, "datetime", Clock)
    return collector.collect(root, feed, tables, attempts=1)


def save(monkeypatch, root, when, tables):
    """Collect `tables` at `when`. Each is (dimension, year) -> {name: [Jan, Feb, ...]}, or an error text."""

    def fetch(dimension, year, on_export):
        table = tables[(dimension, year)]
        if isinstance(table, str):
            raise VahanError(table)
        on_export(repr((when, dimension, year, table)).encode())
        rows = [{"name": name, "month": MONTHS[i], "value": value}
                for name, values in table.items() for i, value in enumerate(values)]
        title = f"{DIMENSIONS[dimension]} Month Wise Data For All State ({year})"
        return VahanTable(dimension, year, "-1", "All", title, rows, when)

    with monkeypatch.context() as patch:
        patch.setattr(vahan_feed, "fetch_month_wise", fetch)
        return _collect_at(patch, root, when, VAHAN, list(tables))


def _nothing_served(dimension, year, keep):
    raise NotImplementedError("each test says what this feed serves")


FLIGHTS = Feed(
    id="flights", number=90, name="Flights", url="https://flights.example", metric="passengers", unit="passengers",
    main="airline", tables=lambda now: [("airline", now.year)], fetch=_nothing_served,
    links=lambda: {"BIG AIR": [{"nse_symbol": "MARUTI", "listed_parent": "Big Air Limited", "relation": "self",
                                "valid_from": "", "valid_to": "", "verified": "yes", "note": ""}]},
    page={"name": "Air passengers", "breakdowns": {}},
)


def save_flights(monkeypatch, root, when, values, feed=FLIGHTS):
    """Add one collection of a made-up second feed, in the same archive."""

    def fetch(dimension, year, keep):
        keep(repr((when, values)).encode())
        return [Count(name, date(year, i + 1, 1), value)
                for name, months in values.items() for i, value in enumerate(months)]

    with monkeypatch.context() as patch:
        _collect_at(patch, root, when, replace(feed, fetch=fetch), feed.tables(when))
