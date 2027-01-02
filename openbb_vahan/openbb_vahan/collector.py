"""Daily collector: keep each day's tables, because the sources overwrite old counts.

It works for any feed in feeds.py. For every table it saves, under the data folder:
  raw/       the exact original file, named by its SHA-256
  table/     the counts as Parquet rows, each with the time we knew it
  captures/  one JSON record per attempt, failures included

Those files are only added, never changed. joined/ holds each finished month's tables in one file,
made from them. index.parquet is a copy of every record in one file,
for speed.

Run it with: python -m openbb_vahan.collector --data-dir PATH
"""

from __future__ import annotations

import argparse
import io
import json
import logging
import re
import sys
import threading
import time
from collections.abc import Callable
from datetime import datetime
from decimal import Decimal
from email.message import EmailMessage
from pathlib import Path
from typing import Any

import pyarrow as pa  # type: ignore[import-untyped]
import pyarrow.parquet as pq  # type: ignore[import-untyped]
from keyring.errors import KeyringError

from openbb_vahan import catalogue, notify
from openbb_vahan.archive import ArchiveError, save_raw, table_name, write_once
from openbb_vahan.client import IST
from openbb_vahan.drafts import as_record
from openbb_vahan.exports import export
from openbb_vahan.feed import Count, Feed, Keep, Reading, SourceRefused, Table, period_end
from openbb_vahan.feeds import FEEDS
from openbb_vahan.hf_upload import UploadError, upload
from openbb_vahan.joined import join_months
from openbb_vahan.record_index import saved_records, update

log = logging.getLogger(__name__)

STATE = "ALL"
SILENCES = 3  # old reports in a row without an answer, after which we leave the site alone
SCHEMA_VERSION = 3  # 2 added is_additive, 3 added published_at; raise this whenever the columns or their meaning change

DIGITS, PLACES = 38, 10  # of a decimal: 28 digits before the point and 10 after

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
    ("value", pa.int64()),  # a decimal in feeds that have them
    ("unit", pa.string()),
    ("known_at", pa.timestamp("us", tz="+05:30")),
    ("source_hash", pa.string()),
    ("snapshot_id", pa.string()),
    ("schema_version", pa.int32()),
    ("is_additive", pa.bool_()),
    ("published_at", pa.timestamp("us", tz="+05:30")),  # by the source; empty if it does not say
])
DECIMAL_SCHEMA = SCHEMA.set(SCHEMA.get_field_index("value"), pa.field("value", pa.decimal128(DIGITS, PLACES)))


def _is_exact(value: object, decimals: bool) -> bool:
    """Whether the table can hold this number without changing it. Parquet itself would cut 1.5 to 1."""
    if type(value) is int:
        return abs(value) < (10 ** (DIGITS - PLACES) if decimals else 2**63)
    if not decimals or not isinstance(value, Decimal) or not value.is_finite():
        return False
    return value.as_tuple().exponent >= -PLACES and abs(value) < 10 ** (DIGITS - PLACES)  # type: ignore[operator]


def _to_rows(feed: Feed, dimension: str, counts: list[Count], asked: datetime, **same: Any) -> list[dict[str, Any]]:
    """One row per count, leaving out periods that had not started when we asked. `same` is on every row."""
    measure = feed.measure(dimension)
    rows = []
    for count in counts:
        frequency = count.frequency or measure.frequency
        end = period_end(frequency, count.period_start, feed.own_years)
        if count.period_start > asked.date():
            continue
        if not _is_exact(count.value, feed.decimals):
            raise ValueError(f"{count.value!r} for {count.name}, {count.period_start} cannot be kept exactly")
        if count.published_at is not None and count.published_at.utcoffset() is None:
            raise ValueError(f"the published time of {count.name}, {count.period_start} has no time zone")
        rows.append({
            "source": feed.id,
            "metric": measure.metric,
            "dimension": dimension,
            "state": STATE,
            "entity": count.name,
            "period_start": count.period_start,
            "period_end": end,
            "frequency": frequency,
            # Judged by when we asked: the source may have counted before a midnight that passed since.
            "is_period_complete": end < asked.date(),
            "value": count.value,
            "unit": count.unit or measure.unit,
            "schema_version": SCHEMA_VERSION,
            "is_additive": measure.additive,
            "published_at": count.published_at,
            **same,
        })
    return rows


def _snapshot_id(feed: Feed, known_at: datetime, dimension: str, year: int, attempt: int) -> str:
    """Names one attempt at one table. Its Parquet file and its record are called this too."""
    return f"{feed.id}-{known_at:%Y%m%dT%H%M%S%f}-{dimension}-{year}-{STATE}-try{attempt}"


def _to_parquet(rows: list[dict[str, Any]], decimals: bool) -> bytes:
    out = io.BytesIO()
    pq.write_table(pa.Table.from_pylist(rows, schema=DECIMAL_SCHEMA if decimals else SCHEMA), out)
    return out.getvalue()


def _fetch_until(feed: Feed, dimension: str, year: int, keep: Keep, until: float | None) -> list[Count] | Reading:
    """Fetch a table, but stop waiting for it at a time on the monotonic clock.

    Python cannot stop a call that hangs, so it is left behind in a thread that ends with the program.
    A file it brings later is refused, because no record would lead to it.
    """
    if until is None:
        return feed.fetch(dimension, year, keep)
    outcome: dict[str, Any] = {}
    given_up = threading.Event()
    saving = threading.Lock()

    def keep_in_time(content: bytes) -> None:
        with saving:
            if given_up.is_set():
                raise TimeoutError("the file came after the time limit")
            keep(content)

    def work() -> None:
        try:
            outcome["read"] = feed.fetch(dimension, year, keep_in_time)
        except BaseException as e:  # raised again below, where the collector can see it
            log.debug("%s: fetching %s %s failed", feed.name, dimension, year, exc_info=True)
            outcome["error"] = e

    worker = threading.Thread(target=work, daemon=True)
    worker.start()
    worker.join(max(0, until - time.monotonic()))
    with saving:  # a file that is being saved right now is finished first
        if not outcome:
            given_up.set()
            raise TimeoutError(f"no answer within {feed.name}'s time limit")
    if "error" in outcome:
        raise outcome["error"]
    read: list[Count] | Reading = outcome["read"]
    return read


def _capture(root: Path, feed: Feed, dimension: str, year: int, attempt: int,
             until: float | None = None) -> dict[str, Any]:
    """Try one table once. Save what arrived and a record of how it went."""
    arrived: dict[str, Any] = {}
    disk_problems: list[Exception] = []

    def keep(content: bytes) -> None:
        if arrived:
            raise ValueError("the feed gave more than one original file for one table")
        arrived["known_at"] = datetime.now(IST)
        try:
            arrived["sha256"] = save_raw(root, content)
        except Exception as e:
            disk_problems.append(e)
            raise

    rows: list[dict[str, Any]] = []
    said: dict[str, Any] = {}
    error = None
    asked = datetime.now(IST)
    try:
        read = _fetch_until(feed, dimension, year, keep, until)
        reading = read if isinstance(read, Reading) else Reading(read)
        if disk_problems:
            raise disk_problems[0]  # the feed must not hide it
        if not arrived:
            raise ValueError("the feed gave no original file")
        rows = _to_rows(
            feed, dimension, reading.counts, asked, known_at=arrived["known_at"], source_hash=arrived["sha256"],
            snapshot_id=_snapshot_id(feed, arrived["known_at"], dimension, year, attempt))
        if reading.modified:
            said["source_modified"] = reading.modified.isoformat()
        if reading.status:
            said["source_status"] = reading.status
        if about := reading.recovered:
            said["recovered"] = {
                "uploaded_at": about.uploaded_at.isoformat(), "report": f"{about.report:%Y-%m}",
                "older_date_in_file_name": about.older_date.isoformat() if about.older_date else None,
                "basis": about.basis}
        if reading.from_scans:
            said["from_scans"] = reading.from_scans
        if reading.address:
            said["source_url"] = reading.address
        if reading.needs_review:
            said["needs_review"] = reading.needs_review
        if reading.drafts:
            said["drafts"] = [as_record(draft) for draft in reading.drafts]
        if reading.decision:
            said["decision"] = reading.decision
        if reading.odd_periods:
            said["odd_periods"] = reading.odd_periods
        if reading.filings:
            said["filings"] = {filing.number: {
                "form": filing.form, "public_at": filing.public_at.isoformat(), "address": filing.address, "standard": filing.standard,
                "board_time": filing.board_time.isoformat() if filing.board_time else None,
                "board_day": filing.board_day.isoformat() if filing.board_day else None} for filing in reading.filings}
        if reading.papers:
            said["papers"] = reading.papers
        if reading.again:
            said["read_again"] = True
    except Exception as e:  # one table's surprise must not cost us the others
        if disk_problems:
            raise  # trying again won't help
        error = f"{type(e).__name__}: {e}"

    known_at = arrived.get("known_at") or datetime.now(IST)
    snapshot_id = _snapshot_id(feed, known_at, dimension, year, attempt)
    if error is None:
        write_once(root / table_name(feed.id, f"{known_at:%Y-%m}", snapshot_id), _to_parquet(rows, feed.decimals))
    record = {
        "snapshot_id": snapshot_id,
        "schema_version": SCHEMA_VERSION,
        "source": feed.id,
        "source_url": feed.measure(dimension).url or feed.url,
        "dimension": dimension,
        "year": year,
        "state": STATE,
        "known_at": known_at.isoformat(),
        "sha256": arrived.get("sha256"),
        "rows": len(rows),
        "error": error,
        **said,
    }
    text = json.dumps(record, indent=2, ensure_ascii=False) + "\n"
    write_once(root / "captures" / f"{known_at:%Y-%m-%d}" / f"{snapshot_id}.json", text.encode())
    return record


def _is_refusal(record: dict[str, Any]) -> bool:
    return str(record["error"]).startswith(f"{SourceRefused.__name__}:")


def _is_silent(results: list[dict[str, Any]]) -> bool:
    """Whether the site let the last few connections go unanswered."""
    last = results[-SILENCES:]
    return len(last) == SILENCES and all(
        re.match("(Connect|Read)?(Timeout|ConnectionError)", str(record["error"])) for record in last)


def collect(root: Path, feed: Feed, tables: list[Table], attempts: int | None = None,
            wait: float | None = None, sleep: Callable[[float], None] = time.sleep,
            until: float | None = None) -> list[dict[str, Any]]:
    """Save each table, trying again after a wait. Returns the last record for each one.

    If the source refuses us, it is not asked again, and the tables after that have no record.

    attempts, wait: used in place of the feed's own.
    until: when to give up, on the monotonic clock.
    """
    attempts = feed.attempts if attempts is None else attempts
    wait = feed.wait if wait is None else wait
    results = []
    for dimension, year in tables:
        for attempt in range(1, attempts + 1):
            record = _capture(root, feed, dimension, year, attempt, until)
            if record["error"] is None or attempt == attempts or _is_refusal(record):
                break
            if until is not None and time.monotonic() + wait >= until:
                break  # the next try would come too late
            sleep(wait)
        results.append(record)
        if _is_refusal(record):
            break
    return results


def _left_behind(args: argparse.Namespace, feed: Feed) -> list[Feed]:
    """The feeds whose Excel file shows this feed's figures, and that do not run after it to make it again."""
    return [other for name, other in FEEDS.items()
            if other.beside and other.beside.id == feed.id and args.feed and name not in args.feed]


def _send(message: EmailMessage) -> bool:
    """Whether the email went out."""
    try:
        notify.send(message)
    except (OSError, ValueError, KeyringError, notify.EmailNotSet) as e:  # SMTP errors are OSErrors
        print(f"EMAIL NOT SENT: {type(e).__name__}: {e}", file=sys.stderr)
        return False
    return True


def _is_news(feed: Feed, results: list[dict[str, Any]], outcome: dict[str, Any]) -> bool:
    """Whether a run brought more than another look at what we had."""
    if feed.once:
        return any(r["error"] is None and not feed.is_look(r["dimension"]) for r in results)
    return bool(results) and outcome.get("values") != notify.NOTHING_NEW


def _finish(args: argparse.Namespace, feed: Feed, started: datetime, tables: list[Table],
            results: list[dict[str, Any]], stopped: str | None = None) -> int:
    """Upload what was saved, then print and email how the run went. Returns the exit code."""
    failed = [r for r in results if r["error"] is not None]
    for r in failed:
        print(f"FAILED {feed.name} {r['dimension']} {r['year']}: {r['error']}", file=sys.stderr)
    print(f"{feed.name}: {len(results) - len(failed)} of {len(tables)} tables saved")

    try:
        update(args.data_dir)
    except OSError as e:  # the records are safe, and the next run tries again
        print(f"INDEX NOT UPDATED: {type(e).__name__}: {e}", file=sys.stderr)
    try:
        for name in join_months(args.data_dir, feed.id, started):
            print(f"Joined a finished month: {name}")
    except (OSError, ArchiveError) as e:  # it only saves time later, and the next run tries again
        print(f"MONTH NOT JOINED: {type(e).__name__}: {e}", file=sys.stderr)

    outcome: dict[str, Any] = {}
    others = _left_behind(args, feed)
    if feed.describe:
        try:
            summary = export(args.data_dir, feed)
            said = f"{summary.new} new, {len(summary.changes)} changed"
            said += f", {summary.recovered} recovered" if summary.recovered else ""
            outcome |= {"values": said, "changes": summary.changes}
            print(f"Values: {outcome['values']}")
            for other in others:
                export(args.data_dir, other)
                print(f"{other.name}: Excel file made again with these figures")
        except (ArchiveError, OSError, ValueError, KeyError, TypeError) as e:
            # The numbers are safe, and the next run makes the files again.
            outcome["values_error"] = f"{type(e).__name__}: {e}"
            print(f"JSON AND EXCEL NOT MADE: {outcome['values_error']}", file=sys.stderr)
    try:
        catalogue.write(args.data_dir, feed)
    except (ArchiveError, OSError, ValueError, KeyError, TypeError) as e:  # the numbers are safe, as above
        print(f"CATALOGUE NOT MADE: {type(e).__name__}: {e}", file=sys.stderr)
        outcome.setdefault("values_error", f"the catalogue: {type(e).__name__}: {e}")
    stored = [f"This PC: {args.data_dir.resolve()}"]
    if args.hf_dataset:
        try:
            outcome["upload"] = upload(args.data_dir, args.hf_dataset, feed.id)
            print(f"Upload: {outcome['upload']}")
            for other in others:
                print(f"Upload of the {other.name} files: {upload(args.data_dir, args.hf_dataset, other.id)}")
            stored.append(f"Hugging Face (private): https://huggingface.co/datasets/{args.hf_dataset}")
        except UploadError as e:
            outcome["upload_error"] = str(e)
            print(f"UPLOAD FAILED: {e}", file=sys.stderr)

    if args.one_email:
        args.told[feed.id] = notify.Told(tables, results, stopped, _is_news(feed, results, outcome), **outcome)
        emailed = True
    else:
        emailed = _send(notify.build_report(feed.name, started, datetime.now(IST), tables, results, stopped,
                                            stored=stored, **outcome))

    if failed or stopped is not None:
        return 1
    if "upload_error" in outcome:
        return 3
    if "values_error" in outcome:
        return 5
    return 0 if emailed else 2


def not_saved(root: Path, feed: Feed, tables: list[Table], since: datetime) -> list[Table]:
    """The files that are not in the archive yet, with those that arrived but could not be read at the end.

    since: a list of files counts only if we looked at it after this, because a source can add to it any time.
    """
    records = [json.loads(text) for text in saved_records(root, feed.id).values()]
    saved = {(record["dimension"], record["year"]) for record in records if record["error"] is None
             and (not feed.is_look(record["dimension"]) or datetime.fromisoformat(record["known_at"]) >= since)}
    arrived = {(record["dimension"], record["year"]) for record in records if record["sha256"]}
    return sorted((table for table in tables if table not in saved), key=lambda table: table in arrived)


def _run_feed(args: argparse.Namespace, feed: Feed) -> int:
    """Collect one feed, upload it if asked, and report it. Returns its exit code."""
    started = datetime.now(IST)
    tables: list[Table] = []
    results: list[dict[str, Any]] = []
    limit = feed.recover_limit if args.recover else feed.time_limit
    until = time.monotonic() + limit
    attempts = 1 if args.recover else None  # a large file that cannot be read will not read better at once
    try:
        if args.recover and feed.recover:
            tables = not_saved(args.data_dir, feed, feed.recover(started), started)
        else:
            tables = feed.tables(started)
        if args.history and feed.history:
            tables += [table for table in feed.history(started) if table not in tables]
        if feed.once and not args.recover:
            tables = not_saved(args.data_dir, feed, tables, started)
        for table in tables:
            if time.monotonic() >= until:
                shown = f"{limit / 60:g} minutes" if limit >= 60 else f"{limit:g} seconds"
                return _finish(args, feed, started, tables, results, stopped=f"time limit of {shown} reached")
            results += collect(args.data_dir, feed, [table], attempts, sleep=time.sleep, until=until)
            if results and _is_refusal(results[-1]):
                return _finish(args, feed, started, tables, results, stopped="the site refused us")
            if args.recover and _is_silent(results):
                return _finish(args, feed, started, tables, results,
                               stopped="the site stopped answering; run it again later, and it goes on from here")
    except Exception as e:
        _finish(args, feed, started, tables, results, stopped=f"{type(e).__name__}: {e}")
        raise
    return _finish(args, feed, started, tables, results)


def main(argv: list[str] | None = None) -> int:
    """Run each feed from start to finish by itself, so trouble in one does not stop the next.

    Returns 1 if any table could not be saved, 3 if they were saved but not uploaded,
    5 if their JSON and Excel files could not be made, or 2 if only an email failed.
    A feed that crashed is raised again once the others are done.
    """
    parser = argparse.ArgumentParser(description="Save today's tables to an append-only archive.")
    parser.add_argument("--data-dir", type=Path, required=True, help="folder that holds the archive")
    parser.add_argument("--feed", action="append", choices=sorted(FEEDS),
                        help="collect only this feed; can be repeated (default: every feed)")
    parser.add_argument("--history", action="store_true",
                        help="also collect the earlier years of a feed that has them; needed once")
    parser.add_argument("--recover", action="store_true",
                        help="instead of today's tables, save old reports that a feed can read history from")
    parser.add_argument("--hf-dataset", metavar="OWNER/NAME",
                        help="private Hugging Face dataset to copy the archive to")
    parser.add_argument("--one-email", action="store_true",
                        help="for the morning run: send one email for all its feeds, not one for each")
    args = parser.parse_args(argv)
    args.told = {}

    started = datetime.now(IST)
    codes = []
    crashes: list[Exception] = []
    for name, feed in FEEDS.items():
        if (args.feed and name not in args.feed) or (args.recover and not feed.recover):
            continue
        try:
            codes.append(_run_feed(args, feed))
        except Exception as e:
            print(f"STOPPED {feed.name}: {type(e).__name__}: {e}", file=sys.stderr)
            log.exception("%s stopped", feed.name)
            crashes.append(e)
            if name not in args.told:
                args.told[name] = notify.Told([], [], f"{type(e).__name__}: {e}")
    if args.one_email:
        morning = [feed for feed in FEEDS.values() if feed.run == "morning" or feed.id in args.told]
        lines = [(feed.number, feed.name, args.told.get(feed.id)) for feed in sorted(morning, key=lambda feed: feed.number)]
        if not _send(notify.build_summary(started, datetime.now(IST), lines)):
            codes.append(2)
    if crashes:
        raise crashes[0]
    return next((code for code in (1, 3, 5, 2) if code in codes), 0)


if __name__ == "__main__":
    sys.exit(main())
