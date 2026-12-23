"""Write small archives with the real collector, from made-up tables."""

import json
from datetime import datetime

from openbb_vahan import collector
from openbb_vahan.client import DIMENSIONS, IST, MONTHS, VahanError, VahanTable
from openbb_vahan.feeds import Feed


def at(day, hour=20, month=12, year=2026):
    return datetime(year, month, day, hour, 0, tzinfo=IST)


def save(monkeypatch, root, when, tables):
    """Collect `tables` at `when`. Each is (dimension, year) -> {name: [Jan, Feb, ...]}, or an error text."""

    class Clock(datetime):
        @classmethod
        def now(cls, tz=None):
            return when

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
        patch.setattr(collector, "datetime", Clock)
        patch.setattr(collector, "fetch_month_wise", fetch)
        return collector.collect(root, list(tables), attempts=1)


FLIGHTS = Feed(
    id="flights", main="airline", tables=lambda now: [("airline", now.year)],
    links=lambda: {"BIG AIR": {"nse_symbol": "MARUTI", "listed_parent": "Big Air Limited", "relation": "self",
                               "verified": "yes", "note": ""}},
    page={"name": "Air passengers", "breakdowns": {}},
)


def save_flights(monkeypatch, root, when, values):
    """Add one collection of a made-up second feed, in the same archive and the same layout."""
    before = set(root.glob("captures/*/*.json"))
    save(monkeypatch, root, when, {("maker", when.year): values})
    for path in set(root.glob("captures/*/*.json")) - before:
        record = json.loads(path.read_text(encoding="utf-8"))
        old, new = record["snapshot_id"], record["snapshot_id"].replace("vahan", "flights").replace("maker", "airline")
        path.unlink()
        path.with_name(f"{new}.json").write_text(json.dumps({**record, "snapshot_id": new, "source": "flights", "dimension": "airline"}), encoding="utf-8")
        table = next(root.glob(f"table/source=vahan/*/{old}.parquet"))
        folder = root / "table" / "source=flights" / table.parent.name
        folder.mkdir(parents=True, exist_ok=True)
        table.rename(folder / f"{new}.parquet")
