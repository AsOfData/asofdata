"""Daily collector: keep each day's Vahan tables, because the site overwrites old counts.

For every table it saves, under the data folder:
  raw/       the exact Excel export, named by its SHA-256
  table/     the counts as Parquet rows, each with the time we knew it
  captures/  one JSON record per attempt, failures included

Files are only added, never changed. Run it with: python -m openbb_vahan.collector --data-dir PATH
"""

from __future__ import annotations

import argparse
import io
import json
import sys
import time
from collections.abc import Callable
from datetime import date, datetime
from pathlib import Path
from typing import Any

import pyarrow as pa  # type: ignore[import-untyped]
import pyarrow.parquet as pq  # type: ignore[import-untyped]
import requests

from openbb_vahan.archive import ArchiveError, save_raw, write_once
from openbb_vahan.client import (
    DIMENSIONS,
    IST,
    MONTHS,
    REPORT_URL,
    VahanError,
    VahanTable,
    fetch_month_wise,
)

SOURCE = "vahan"
STATE = "ALL"

SCHEMA = pa.schema([
    ("source", pa.string()),
    ("metric", pa.string()),
    ("dimension", pa.string()),
    ("state", pa.string()),
    ("entity", pa.string()),
    ("period", pa.date32()),
    ("value", pa.int64()),
    ("known_at", pa.timestamp("us", tz="+05:30")),
    ("source_hash", pa.string()),
])


def daily_tables(today: datetime) -> list[tuple[str, int]]:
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


def _to_rows(table: VahanTable, known_at: datetime, source_hash: str) -> list[dict[str, Any]]:
    """One row per count, leaving out months that had not started when we asked."""
    asked = table.fetched_at
    rows = []
    for cell in table.rows:
        month = MONTHS.index(cell["month"]) + 1
        if (table.year, month) > (asked.year, asked.month):
            continue
        rows.append({
            "source": SOURCE,
            "metric": "registrations",
            "dimension": table.dimension,
            "state": STATE,
            "entity": cell["name"],
            "period": date(table.year, month, 1),
            "value": cell["value"],
            "known_at": known_at,
            "source_hash": source_hash,
        })
    return rows


def _to_parquet(rows: list[dict[str, Any]]) -> bytes:
    out = io.BytesIO()
    pq.write_table(pa.Table.from_pylist(rows, schema=SCHEMA), out)
    return out.getvalue()


def _capture(root: Path, dimension: str, year: int, attempt: int) -> dict[str, Any]:
    """Try one table once. Save what arrived and a record of how it went."""
    arrived: dict[str, Any] = {}

    def keep(content: bytes) -> None:
        arrived["known_at"] = datetime.now(IST)
        arrived["sha256"] = save_raw(root, content)

    rows: list[dict[str, Any]] = []
    error = None
    try:
        table = fetch_month_wise(dimension, year, on_export=keep)
        _check_table(table)
        rows = _to_rows(table, arrived["known_at"], arrived["sha256"])
    except Exception as e:  # one table's surprise must not cost us the others
        # Network errors are OSErrors too. Any other OSError is our disk, and trying again won't help.
        if isinstance(e, (ArchiveError, OSError)) and not isinstance(e, requests.RequestException):
            raise
        error = f"{type(e).__name__}: {e}"

    known_at = arrived.get("known_at") or datetime.now(IST)
    name = f"{known_at:%Y%m%dT%H%M%S%f}-{dimension}-{year}-{STATE}-try{attempt}"
    if error is None:
        folder = root / "table" / f"source={SOURCE}" / f"known_month={known_at:%Y-%m}"
        write_once(folder / f"{name}.parquet", _to_parquet(rows))
    record = {
        "source": SOURCE,
        "source_url": REPORT_URL,
        "dimension": dimension,
        "year": year,
        "state": STATE,
        "known_at": known_at.isoformat(),
        "sha256": arrived.get("sha256"),
        "rows": len(rows),
        "error": error,
    }
    text = json.dumps(record, indent=2, ensure_ascii=False) + "\n"
    write_once(root / "captures" / f"{known_at:%Y-%m-%d}" / f"{name}.json", text.encode())
    return record


def collect(root: Path, tables: list[tuple[str, int]], attempts: int = 3, wait: float = 30,
            sleep: Callable[[float], None] = time.sleep) -> list[dict[str, Any]]:
    """Save each table, trying again after a wait. Returns the last record for each one."""
    results = []
    for dimension, year in tables:
        for attempt in range(1, attempts + 1):
            record = _capture(root, dimension, year, attempt)
            if record["error"] is None or attempt == attempts:
                break
            sleep(wait)
        results.append(record)
    return results


def main(argv: list[str] | None = None) -> int:
    """Collect the daily tables. Returns 1 if any table could not be saved."""
    parser = argparse.ArgumentParser(description="Save today's Vahan tables to an append-only archive.")
    parser.add_argument("--data-dir", type=Path, required=True, help="folder that holds the archive")
    args = parser.parse_args(argv)

    results = collect(args.data_dir, daily_tables(datetime.now(IST)), sleep=time.sleep)
    failed = [r for r in results if r["error"] is not None]
    for r in failed:
        print(f"FAILED {r['dimension']} {r['year']}: {r['error']}", file=sys.stderr)
    print(f"{len(results) - len(failed)} of {len(results)} tables saved in {args.data_dir}")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
