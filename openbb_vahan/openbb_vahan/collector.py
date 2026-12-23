"""Daily collector: keep each day's Vahan tables, because the site overwrites old counts.

For every table it saves, under the data folder:
  raw/       the exact Excel export, named by its SHA-256
  table/     the counts as Parquet rows, each with the time we knew it
  captures/  one JSON record per attempt, failures included

Files are only added, never changed. Run it with: python -m openbb_vahan.collector --data-dir PATH
"""

from __future__ import annotations

import argparse
import calendar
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
from keyring.errors import KeyringError

from openbb_vahan import notify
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
from openbb_vahan.hf_upload import UploadError, upload

SOURCE = "vahan"
STATE = "ALL"
SCHEMA_VERSION = 1  # raise this whenever the columns or their meaning change

SCHEMA = pa.schema([
    ("source", pa.string()),
    ("metric", pa.string()),
    ("dimension", pa.string()),
    ("state", pa.string()),
    ("entity", pa.string()),
    ("period_start", pa.date32()),
    ("period_end", pa.date32()),  # the last day itself, not the day after
    ("frequency", pa.string()),
    ("is_period_complete", pa.bool_()),
    ("value", pa.int64()),
    ("unit", pa.string()),
    ("known_at", pa.timestamp("us", tz="+05:30")),
    ("source_hash", pa.string()),
    ("snapshot_id", pa.string()),
    ("schema_version", pa.int32()),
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


def _to_rows(table: VahanTable, known_at: datetime, source_hash: str,
             snapshot_id: str) -> list[dict[str, Any]]:
    """One row per count, leaving out months that had not started when we asked."""
    asked = table.fetched_at
    rows = []
    for cell in table.rows:
        month = MONTHS.index(cell["month"]) + 1
        if (table.year, month) > (asked.year, asked.month):
            continue
        last_day = calendar.monthrange(table.year, month)[1]
        rows.append({
            "source": SOURCE,
            "metric": "registrations",
            "dimension": table.dimension,
            "state": STATE,
            "entity": cell["name"],
            "period_start": date(table.year, month, 1),
            "period_end": date(table.year, month, last_day),
            "frequency": "M",
            # Judged by when we asked: Vahan may have counted before a midnight that passed since.
            "is_period_complete": (table.year, month) < (asked.year, asked.month),
            "value": cell["value"],
            "unit": "vehicles",
            "known_at": known_at,
            "source_hash": source_hash,
            "snapshot_id": snapshot_id,
            "schema_version": SCHEMA_VERSION,
        })
    return rows


def _snapshot_id(known_at: datetime, dimension: str, year: int, attempt: int) -> str:
    """Names one attempt at one table. Its Parquet file and its record are called this too."""
    return f"{SOURCE}-{known_at:%Y%m%dT%H%M%S%f}-{dimension}-{year}-{STATE}-try{attempt}"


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
        snapshot_id = _snapshot_id(arrived["known_at"], dimension, year, attempt)
        rows = _to_rows(table, arrived["known_at"], arrived["sha256"], snapshot_id)
    except Exception as e:  # one table's surprise must not cost us the others
        # Network errors are OSErrors too. Any other OSError is our disk, and trying again won't help.
        if isinstance(e, (ArchiveError, OSError)) and not isinstance(e, requests.RequestException):
            raise
        error = f"{type(e).__name__}: {e}"

    known_at = arrived.get("known_at") or datetime.now(IST)
    snapshot_id = _snapshot_id(known_at, dimension, year, attempt)
    if error is None:
        folder = root / "table" / f"source={SOURCE}" / f"known_month={known_at:%Y-%m}"
        write_once(folder / f"{snapshot_id}.parquet", _to_parquet(rows))
    record = {
        "snapshot_id": snapshot_id,
        "schema_version": SCHEMA_VERSION,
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
    write_once(root / "captures" / f"{known_at:%Y-%m-%d}" / f"{snapshot_id}.json", text.encode())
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


def _finish(args: argparse.Namespace, started: datetime, tables: list[tuple[str, int]],
            results: list[dict[str, Any]], stopped: str | None = None) -> int:
    """Upload what was saved, then print and email how the run went. Returns the exit code."""
    failed = [r for r in results if r["error"] is not None]
    for r in failed:
        print(f"FAILED {r['dimension']} {r['year']}: {r['error']}", file=sys.stderr)
    print(f"{len(results) - len(failed)} of {len(tables)} tables saved")

    outcome: dict[str, str] = {}
    stored = [f"This PC: {args.data_dir.resolve()}"]
    if args.hf_dataset:
        try:
            outcome["upload"] = upload(args.data_dir, args.hf_dataset)
            print(f"Upload: {outcome['upload']}")
            stored.append(f"Hugging Face (private): https://huggingface.co/datasets/{args.hf_dataset}")
        except UploadError as e:
            outcome["upload_error"] = str(e)
            print(f"UPLOAD FAILED: {e}", file=sys.stderr)

    emailed = True
    try:
        notify.send(notify.build_report(started, datetime.now(IST), tables, results, stopped,
                                        stored=stored, **outcome))
    except (OSError, ValueError, KeyringError, notify.EmailNotSet) as e:  # SMTP errors are OSErrors
        emailed = False
        print(f"EMAIL NOT SENT: {type(e).__name__}: {e}", file=sys.stderr)

    if failed:
        return 1
    if "upload_error" in outcome:
        return 3
    return 0 if emailed else 2


def main(argv: list[str] | None = None) -> int:
    """Collect the daily tables, upload them if asked, then email a report.

    Returns 1 if any table could not be saved, 3 if they were saved but not uploaded,
    or 2 if only the email failed.
    """
    parser = argparse.ArgumentParser(description="Save today's Vahan tables to an append-only archive.")
    parser.add_argument("--data-dir", type=Path, required=True, help="folder that holds the archive")
    parser.add_argument("--hf-dataset", metavar="OWNER/NAME",
                        help="private Hugging Face dataset to copy the archive to")
    args = parser.parse_args(argv)

    started = datetime.now(IST)
    tables = daily_tables(started)
    results: list[dict[str, Any]] = []
    try:
        for table in tables:
            results += collect(args.data_dir, [table], sleep=time.sleep)
    except Exception as e:
        _finish(args, started, tables, results, stopped=f"{type(e).__name__}: {e}")
        raise
    return _finish(args, started, tables, results)


if __name__ == "__main__":
    sys.exit(main())
