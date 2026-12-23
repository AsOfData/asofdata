"""Write small archives with the real collector, from made-up tables."""

from datetime import datetime

from openbb_vahan import collector
from openbb_vahan.client import DIMENSIONS, IST, MONTHS, VahanError, VahanTable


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
